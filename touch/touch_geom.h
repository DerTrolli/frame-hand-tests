// touch_geom.h: the pure maths of touchd (no OpenVR), header-only and unit-tested (test_touch_geom.cpp).
//
//   - hit acceptance, signed depth (normal flip) and choosing the best hit across overlays
//   - the panel "up" from the UV gradient (and its fallback), the dot's transform, width and colour
//   - touchd.conf parsing
//   - the IPC call budget (IpcBudget) and the --record CSV formatting
//   - a dependency-free PNG encoder (for the dot picture)
//
// Space: SteamVR raw tracking space, metres (see touch_shm.h). Vectors are touch::Vec3 (touch_logic.h).
#pragma once

#include "touch_logic.h"

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <set>
#include <sys/stat.h>
#include <sstream>
#include <string>
#include <vector>

namespace touch::geom {

// ---------------------------------------------------------------- hits
struct Hit {
    bool ok = false;
    Vec3 point, normal;  // normal: unit, faces the ray origin
    float u = 0, v = 0, dist = 0;
};

// Builds a Hit from OpenVR's intersection result. The normal is normalised and flipped to face the ray origin
// (OpenVR's normal side is not documented). Rejects non-finite results and degenerate normals.
inline Hit make_hit(Vec3 point, Vec3 raw_normal, float u, float v, float dist, Vec3 origin) {
    Hit h;
    const Vec3 n = normalized(raw_normal);
    if (!finite(point) || !finite(n) || length(n) < 0.5f || !std::isfinite(u) || !std::isfinite(v)) return h;
    h.ok = true;
    h.point = point;
    h.normal = dot(n, origin - point) < 0 ? n * -1.f : n;
    h.u = u;
    h.v = v;
    h.dist = dist;
    return h;
}

// A hit is a candidate when the fingertip is from kDepthMin (12 cm behind the panel: the push-through range of the touch state machine) to kDepthMax in front of it.
constexpr float kDepthMin = -0.12f, kDepthMax = 0.20f;  // = Params::behind_max_m: push-through must keep its plane

// Signed distance of the tip in front of the hit's plane (positive = on the normal's side).
inline float signed_depth(const Hit& h, Vec3 tip) { return dot(tip - h.point, h.normal); }

inline bool depth_in_range(float depth) { return std::isfinite(depth) && depth >= kDepthMin && depth <= kDepthMax; }

struct Best {
    size_t idx = 0;
    Hit hit;
    float depth = 0, absd = 1e9f;
    Vec3 org, dir;  // the ray that produced the hit (reused for the UV gradient)
    bool ok = false;
};

// Offers one overlay's hit. Returns true if the hit is acceptable (depth in range); keeps the one with the
// smallest |depth| (nearest panel to the fingertip, in front or just behind). Ties keep the first.
inline bool consider(Best& best, size_t idx, const Hit& h, Vec3 tip, Vec3 org, Vec3 dir) {
    if (!h.ok) return false;
    const float depth = signed_depth(h, tip);
    if (!depth_in_range(depth)) return false;
    const float a = std::fabs(depth);
    if (a < best.absd) {
        best.idx = idx;
        best.hit = h;
        best.depth = depth;
        best.absd = a;
        best.org = org;
        best.dir = dir;
        best.ok = true;
    }
    return true;
}

// ---------------------------------------------------------------- panel up
// World up projected on the plane; for a (nearly) horizontal panel +x projected instead.
inline Vec3 world_up_on_plane(Vec3 n) {
    Vec3 a = Vec3{0, 1, 0} - n * n.y;
    if (length(a) < 0.1f) a = Vec3{1, 0, 0} - n * n.x;
    return normalized(a);
}

// Reprojects a cached up on the current plane; falls back to world_up_on_plane when it became degenerate.
inline Vec3 reproject_up(Vec3 up, Vec3 n) {
    const Vec3 u = up - n * dot(up, n);
    return length(u) > 0.1f ? normalized(u) : world_up_on_plane(n);
}

// Panel "up" (the overlay's +v direction in the plane, times v_sign) from the UV gradient. `intersect(org, dir)` is
// any callable returning a Hit; it is called with the same direction and the origin shifted 1 cm along a = world up
// on the plane and along b = n x a. Shifting a ray's origin inside the plane shifts the hit point by the same
// vector, so (dv_a, dv_b) are the v changes along the orthonormal a,b and the v gradient is dv_a*a + dv_b*b.
// If a shift misses the panel it is retried towards the other side. Returns false (caller falls back to
// world_up_on_plane) when a probe misses on both sides or v doesn't change.
template <class F>
bool uv_up(F&& intersect, const Hit& h0, Vec3 origin, Vec3 dir, float v_sign, Vec3& up) {
    constexpr float kStep = 0.01f;
    const Vec3 a = world_up_on_plane(h0.normal), b = normalized(cross(h0.normal, a));
    auto dv_along = [&](Vec3 axis, float& dv) {
        for (const float s : {kStep, -kStep}) {
            const Hit h = intersect(origin + axis * s, dir);
            if (h.ok) {
                dv = (h.v - h0.v) / s * kStep;  // always "per +1 cm along axis"
                return true;
            }
        }
        return false;
    };
    float da = 0, db = 0;
    if (!dv_along(a, da) || !dv_along(b, db)) return false;
    const Vec3 g = a * da + b * db;
    if (!(length(g) > 1e-6f)) return false;
    up = normalized(g) * (v_sign < 0 ? -1.f : 1.f);
    return true;
}

// ---------------------------------------------------------------- the dot
// Transform of the dot overlay: 3x4, columns x (panel right), y (up), z = normal (toward the user), at the hit point
// lifted 2 mm off the panel. Right-handed: x = up x n, y = up (re-orthogonalised), z = n.
struct DotMatrix {
    float m[3][4];
};
inline DotMatrix dot_matrix(Vec3 point, Vec3 n, Vec3 up) {
    n = normalized(n);
    Vec3 x = normalized(cross(up, n));
    if (length(x) < 0.5f) x = normalized(cross(world_up_on_plane(n), n));
    const Vec3 y = cross(n, x);
    const Vec3 p = point + n * 0.002f;
    const Vec3 cols[3] = {x, y, n};
    DotMatrix d{};
    for (int c = 0; c < 3; ++c) {
        d.m[0][c] = cols[c].x;
        d.m[1][c] = cols[c].y;
        d.m[2][c] = cols[c].z;
    }
    d.m[0][3] = p.x;
    d.m[1][3] = p.y;
    d.m[2][3] = p.z;
    return d;
}

// The dot's diameter equals the fingertip's distance to the panel (it shrinks as the finger closes in), 6..40 mm.
inline float dot_width(float depth) {
    if (!std::isfinite(depth)) return 0.04f;
    return std::clamp(depth, 0.006f, 0.04f);
}

// Beta 5, one pointer: SteamVR's own laser cursor marks the spot in every state but Hover (the driver puts the laser on
// the projected touch point, frozen at p0 in Contact, the drag pointer in Scroll / Grab). The dot is only the approach cue:
// shown in Hover, within the hover range (hover_exit_m, 16 cm), and nowhere else (Contact, Scroll, Hold, Fling, Grab, the click).
inline bool dot_visible(uint32_t state, float depth, float hover_range_m = Params{}.hover_exit_m) {
    if (state != uint32_t(State::Hover)) return false;
    return std::isfinite(depth) && depth <= hover_range_m;
}

// Where the dot goes: the driver's touch point (TipHand::tip, already pad-offset) projected onto the panel plane, i.e. the
// point the driver's laser hits in Hover. `depth` is the touch point's distance in front of the plane (the dot's size).
struct DotTarget {
    Vec3 point;
    float depth;
};
inline DotTarget dot_target(Vec3 touch_point, Vec3 plane_point, Vec3 normal) {
    const float d = dot(touch_point - plane_point, normal);
    return {touch_point - normal * d, d};
}

struct DotStyle {
    int cls;  // 0 hover, 1 contact/hold, 2 scroll/fling, 3 grab (the dot is never shown in 1-3 since beta 5; kept for the log/colour map)
    float r, g, b, a;
};
inline DotStyle dot_style(uint32_t state) {
    if (state == uint32_t(State::Contact) || state == uint32_t(State::Hold)) return {1, 0.2f, 0.9f, 1.0f, 0.95f};
    if (state == uint32_t(State::Scroll) || state == uint32_t(State::Fling)) return {2, 0.3f, 1.0f, 0.3f, 0.95f};
    if (state == uint32_t(State::Grab)) return {3, 1.0f, 0.6f, 0.1f, 0.95f};
    return {0, 1.f, 1.f, 1.f, 0.75f};
}

// ---------------------------------------------------------------- config (touchd.conf)
struct Config {
    std::set<std::string> extra_keys, exclude;
    bool use_candidates = true;
    bool dot = true;
    float v_sign = 1.f;
    double hz = 60;
    int ipc_budget = 300;  // IVROverlay/IVRSystem calls per second touchd may spend
    // (beta 6) Pinch-only spots: a pinch may grab there, a finger may not press (window handles). One rule per entry.
    struct PinchRule {
        std::string key;        // exact overlay key, or a prefix ending in '*'
        bool whole = true;      // no uv box: the whole overlay
        float u0 = 0, v0 = 0, u1 = 1, v1 = 1;
    };
    std::vector<PinchRule> pinch_only;
    float margin_m = 0.12f;     // the plane reaches this far past a panel's edge (pinch-only there); 0 = off
    double hold_max_s = 60;     // a held plane (press / scroll / hold / grab) is let go after this long
    std::string log_path;       // compositor log to read new overlay keys from ("" = the default; "off" = don't)
};

// "key" or "key@u0/v0/u1/v1" (uv 0..1, OpenVR's v), key may end in '*'. Returns false for a malformed entry.
inline bool parse_pinch_rule(const std::string& item, Config::PinchRule& r);

// Does a rule list make (key, u, v) pinch-only?
inline bool key_matches(const std::string& pat, const std::string& key) {
    if (!pat.empty() && pat.back() == '*') return key.compare(0, pat.size() - 1, pat, 0, pat.size() - 1) == 0;
    return pat == key;
}
inline bool is_pinch_only(const std::vector<Config::PinchRule>& rules, const std::string& key, float u, float v) {
    for (const auto& r : rules) {
        if (!key_matches(r.key, key)) continue;
        if (r.whole) return true;
        if (std::isfinite(u) && std::isfinite(v) && u >= r.u0 && u <= r.u1 && v >= r.v0 && v <= r.v1) return true;
    }
    return false;
}

inline std::string trim(std::string s) {
    const char* ws = " \t\r\n\v\f";
    const size_t b = s.find_first_not_of(ws);
    if (b == std::string::npos) return {};
    s.erase(0, b);
    s.erase(s.find_last_not_of(ws) + 1);
    return s;
}
inline std::vector<std::string> split_commas(const std::string& s) {
    std::vector<std::string> out;
    std::stringstream ss(s);
    std::string item;
    while (std::getline(ss, item, ',')) {
        item = trim(item);
        if (!item.empty()) out.push_back(item);
    }
    return out;
}
inline bool parse_double(const std::string& s, double& out) {
    if (s.empty()) return false;
    char* end = nullptr;
    const double d = std::strtod(s.c_str(), &end);
    if (end == s.c_str() || *end != 0 || !std::isfinite(d)) return false;
    out = d;
    return true;
}
inline bool parse_bool(const std::string& s, bool& out) {
    std::string l;
    for (char c : s) l += char(std::tolower((unsigned char)c));
    if (l == "1" || l == "true" || l == "on" || l == "yes") { out = true; return true; }
    if (l == "0" || l == "false" || l == "off" || l == "no") { out = false; return true; }
    double d;
    if (parse_double(l, d)) { out = d != 0; return true; }
    return false;
}

// "key = value" lines, '#' starts a comment, unknown keys and unparsable values are ignored (defaults stay).
inline bool parse_pinch_rule(const std::string& item, Config::PinchRule& r) {
    r = Config::PinchRule{};
    const size_t at = item.find('@');
    r.key = trim(item.substr(0, at));
    if (r.key.empty() || r.key.find_first_of(" \t") != std::string::npos) return false;
    if (at == std::string::npos) return true;
    std::stringstream ss(item.substr(at + 1));
    std::string part;
    double d[4];
    int n = 0;
    while (std::getline(ss, part, '/')) {
        if (n >= 4 || !parse_double(trim(part), d[n])) return false;
        ++n;
    }
    if (n != 4) return false;
    r.whole = false;
    r.u0 = float(std::min(d[0], d[2])); r.u1 = float(std::max(d[0], d[2]));
    r.v0 = float(std::min(d[1], d[3])); r.v1 = float(std::max(d[1], d[3]));
    return true;
}

inline Config parse_config(const std::string& text) {
    Config c;
    std::istringstream in(text);
    std::string line;
    while (std::getline(in, line)) {
        const size_t hash = line.find('#');
        if (hash != std::string::npos) line.erase(hash);
        const size_t eq = line.find('=');
        if (eq == std::string::npos) continue;
        const std::string k = trim(line.substr(0, eq)), v = trim(line.substr(eq + 1));
        double d = 0;
        bool b = false;
        if (k == "overlays") { for (auto& s : split_commas(v)) c.extra_keys.insert(s); }
        else if (k == "exclude") { for (auto& s : split_commas(v)) c.exclude.insert(s); }
        else if (k == "candidates") { if (parse_bool(v, b)) c.use_candidates = b; }
        else if (k == "dot") { if (parse_bool(v, b)) c.dot = b; }
        else if (k == "v_sign") { if (parse_double(v, d) && d != 0) c.v_sign = d < 0 ? -1.f : 1.f; }
        else if (k == "hz") { if (parse_double(v, d)) c.hz = std::clamp(d, 10.0, 500.0); }
        else if (k == "ipc_budget") { if (parse_double(v, d)) c.ipc_budget = int(std::clamp(d, 20.0, 100000.0)); }
        else if (k == "pinch_only") {
            for (auto& it : split_commas(v)) {
                Config::PinchRule r;
                if (parse_pinch_rule(it, r)) c.pinch_only.push_back(r);
            }
        }
        else if (k == "margin_m") { if (parse_double(v, d)) c.margin_m = float(std::clamp(d, 0.0, 0.3)); }
        else if (k == "hold_max_s") { if (parse_double(v, d)) c.hold_max_s = std::clamp(d, 1.0, 600.0); }
        else if (k == "log") { if (!v.empty()) c.log_path = v; }
    }
    return c;
}

// ---------------------------------------------------------------- held plane and edge margin (beta 6)
// Driver states whose plane touchd holds until they end (touch_logic State: Contact 3, Scroll 4, Hold 5, Grab 7).
inline bool held_state(uint32_t s) { return s == 3 || s == 4 || s == 5 || s == 7; }

// Past the edge: `h` is a hit on the panel aimed at the last point the finger was over it (the anchor). The tip counts
// when it is in the depth range and its projection is no further than margin_m from that hit point. Returns the
// projection in `proj` and the signed depth in `depth`.
inline bool in_margin(const Hit& h, Vec3 tip, float margin_m, Vec3& proj, float& depth) {
    if (!h.ok || !(margin_m > 0)) return false;
    depth = signed_depth(h, tip);
    if (!depth_in_range(depth)) return false;
    proj = tip - h.normal * depth;
    return length(proj - h.point) <= margin_m;
}

// ---------------------------------------------------------------- overlay keys from the compositor log (beta 6)
// Steam's popups (valve.steam.gamepadui.barpopup.<id>, .frame.menu.<id>, .tooltip.<id>) get a new key on every open;
// vrcompositor logs each key. touchd reads new log lines (a local file: no IPC) and FindOverlay's each new key once.
// Returns the dotted tokens of a line that start with one of the prefixes (letters, digits, '_', '-', '.').
inline std::vector<std::string> keys_in_line(const std::string& line, const std::vector<std::string>& prefixes) {
    std::vector<std::string> out;
    auto keych = [](char c) { return std::isalnum((unsigned char)c) || c == '_' || c == '-' || c == '.'; };
    size_t i = 0;
    while (i < line.size()) {
        if (!keych(line[i])) { ++i; continue; }
        size_t j = i;
        while (j < line.size() && keych(line[j])) ++j;
        std::string tok = line.substr(i, j - i);
        while (!tok.empty() && (tok.back() == '.' || tok.back() == '-')) tok.pop_back();
        for (const auto& p : prefixes)
            if (tok.size() > p.size() && tok.compare(0, p.size(), p) == 0) {
                if (std::find(out.begin(), out.end(), tok) == out.end()) out.push_back(tok);
                break;
            }
        i = j;
    }
    return out;
}
inline const std::vector<std::string>& log_key_prefixes() {
    static const std::vector<std::string> p = {"valve.steam.", "system.", "org.framekeyboard."};
    return p;
}

// Follows a growing text file: returns the complete new lines since the last call. Starts `tail_bytes` before the end
// (keys of overlays already open). A shorter file (rotated / truncated) or a new inode starts over from its beginning.
class LogTail {
public:
    LogTail(std::string path, long tail_bytes) : path_(std::move(path)), tail_(tail_bytes) {}
    std::vector<std::string> poll() {
        std::vector<std::string> lines;
        FILE* f = std::fopen(path_.c_str(), "rb");
        if (!f) { open_ = false; return lines; }
        struct stat st {};
        if (fstat(fileno(f), &st) != 0) { std::fclose(f); return lines; }
        const long size = long(st.st_size);
        if (!open_ || st.st_ino != ino_ || size < pos_) {
            pos_ = (!open_ && tail_ >= 0) ? std::max(0L, size - tail_) : 0;  // first open: the tail; a new file: all
            skip_partial_ = false;
            if (!open_ && pos_ > 0 && std::fseek(f, pos_ - 1, SEEK_SET) == 0)  // starts mid-line unless after a '\n'
                skip_partial_ = std::fgetc(f) != '\n';
            partial_.clear();
            ino_ = st.st_ino;
            open_ = true;
        }
        if (size > pos_ && std::fseek(f, pos_, SEEK_SET) == 0) {
            long want = std::min(size - pos_, kMaxRead);
            std::string buf(size_t(want), '\0');
            const size_t got = std::fread(&buf[0], 1, buf.size(), f);
            buf.resize(got);
            pos_ += long(got);
            partial_ += buf;
            size_t start = 0, nl;
            while ((nl = partial_.find('\n', start)) != std::string::npos) {
                if (skip_partial_) skip_partial_ = false;  // the first line after a mid-file start is cut: drop it
                else lines.push_back(partial_.substr(start, nl - start));
                start = nl + 1;
            }
            partial_.erase(0, start);
            if (partial_.size() > 65536) partial_.clear();  // a runaway line
        }
        std::fclose(f);
        return lines;
    }
    static constexpr long kMaxRead = 1 << 20;  // per poll

private:
    std::string path_;
    long tail_;
    bool open_ = false, skip_partial_ = false;
    ino_t ino_ = 0;
    long pos_ = 0;
    std::string partial_;
};

// ---------------------------------------------------------------- IPC budget
// Every IVROverlay / IVRSystem call touchd makes is counted here. Calls are counted in one-second windows (the
// caller passes the time); when `limit` calls are used up inside a window, exhausted() is true until the window
// rolls over. last_second() is the number of calls of the previous full window (what --record logs).
class IpcBudget {
public:
    explicit IpcBudget(int limit = 300) : limit_(limit > 0 ? limit : 1) {}
    void set_limit(int limit) { limit_ = limit > 0 ? limit : 1; }
    int limit() const { return limit_; }
    // Advance the clock; rolls the window when a second has passed (a gap of 2 s or more means the last window is empty).
    void tick(double now) {
        if (start_ < 0) { start_ = now; return; }
        if (now - start_ >= 1.0) {
            last_ = now - start_ < 2.0 ? count_ : 0;
            count_ = 0;
            start_ = now;
        }
    }
    void count(int n = 1) { count_ += n; total_ += uint64_t(n); }
    bool exhausted() const { return count_ >= limit_; }
    int used() const { return count_; }
    int last_second() const { return last_; }
    uint64_t total() const { return total_; }
    // Call when a tick was skipped because of exhaustion: returns true at most once a minute (the caller logs then).
    bool should_log(double now) {
        if (next_log_ >= 0 && now < next_log_) return false;
        next_log_ = now + 60.0;
        return true;
    }

private:
    int limit_, count_ = 0, last_ = 0;
    uint64_t total_ = 0;
    double start_ = -1, next_log_ = -1;
};

// ---------------------------------------------------------------- --record CSV
// One row per tick. Per hand (L then R): tip flags, driver state, tip, dir, the driver's depth, hit (0, or the plane flags: 1 valid | 2 pinch-only | 4 held | 8 margin), overlay index,
// hit point, normal, touchd's depth, uv. Non-finite numbers (and the hit fields without a hit) are left empty.
struct RecordHand {
    uint32_t flags = 0, state = 0;
    Vec3 tip, dir;
    float driver_depth = NAN;
    bool hit = false;
    uint32_t plane_flags = 1;  // (beta 6) recorded in the hit column: 1 valid | 2 pinch-only | 4 held | 8 margin
    int overlay = -1;
    Vec3 point, normal;
    float depth = NAN, u = NAN, v = NAN;
};

inline std::string record_header() {
    std::string h = "t,mode,ipc_calls_last_s";
    for (const char* s : {"L", "R"}) {
        const std::string p = std::string(",") + s + "_";
        for (const char* c : {"flags", "state", "tip_x", "tip_y", "tip_z", "dir_x", "dir_y", "dir_z", "driver_depth", "hit",
                              "overlay", "point_x", "point_y", "point_z", "normal_x", "normal_y", "normal_z",
                              "touchd_depth", "u", "v"})
            h += p + c;
    }
    return h;
}

inline void record_num(std::string& out, double v, const char* fmt) {
    out += ',';
    if (!std::isfinite(v)) return;
    char b[48];
    std::snprintf(b, sizeof b, fmt, v);
    out += b;
}
inline void record_hand(std::string& out, const RecordHand& r) {
    char b[48];
    std::snprintf(b, sizeof b, ",%u,%u", unsigned(r.flags), unsigned(r.state));
    out += b;
    for (float f : {r.tip.x, r.tip.y, r.tip.z, r.dir.x, r.dir.y, r.dir.z, r.driver_depth}) record_num(out, f, "%.4f");
    if (r.hit) {
        std::snprintf(b, sizeof b, ",%u", unsigned(r.plane_flags | 1u));
        out += b;
    } else {
        out += ",0";
    }
    if (!r.hit) {
        out += ",-1";
        for (int i = 0; i < 9; ++i) out += ',';  // point(3) normal(3) depth u v
        return;
    }
    std::snprintf(b, sizeof b, ",%d", r.overlay);
    out += b;
    for (float f : {r.point.x, r.point.y, r.point.z, r.normal.x, r.normal.y, r.normal.z, r.depth, r.u, r.v})
        record_num(out, f, "%.4f");
}
// One complete line, ending in '\n'.
inline std::string record_line(double t, const char* mode, int ipc_last_s, const RecordHand& l, const RecordHand& r) {
    std::string out;
    char b[64];
    std::snprintf(b, sizeof b, "%.3f,%s,%d", t, mode, ipc_last_s);
    out = b;
    record_hand(out, l);
    record_hand(out, r);
    out += '\n';
    return out;
}

// ---------------------------------------------------------------- PNG (stored deflate blocks, no dependencies)
inline uint32_t crc32_of(const uint8_t* p, size_t n, uint32_t crc = 0) {
    static const auto table = [] {
        struct T { uint32_t v[256]; } t{};
        for (uint32_t i = 0; i < 256; ++i) {
            uint32_t c = i;
            for (int k = 0; k < 8; ++k) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
            t.v[i] = c;
        }
        return t;
    }();
    crc = ~crc;
    for (size_t i = 0; i < n; ++i) crc = table.v[(crc ^ p[i]) & 0xff] ^ (crc >> 8);
    return ~crc;
}
inline void put32(std::vector<uint8_t>& v, uint32_t x) {
    for (int s = 24; s >= 0; s -= 8) v.push_back(uint8_t(x >> s));
}
inline void png_chunk(std::vector<uint8_t>& png, const char* type, const std::vector<uint8_t>& data) {
    put32(png, uint32_t(data.size()));
    std::vector<uint8_t> td(type, type + 4);
    td.insert(td.end(), data.begin(), data.end());
    png.insert(png.end(), td.begin(), td.end());
    put32(png, crc32_of(td.data(), td.size()));
}
// 8-bit RGBA, w*h*4 bytes of pixels (row-major, top row first).
inline std::vector<uint8_t> png_encode_rgba(int w, int h, const std::vector<uint8_t>& rgba) {
    std::vector<uint8_t> raw;
    raw.reserve(size_t(h) * (size_t(w) * 4 + 1));
    for (int y = 0; y < h; ++y) {
        raw.push_back(0);  // filter none
        raw.insert(raw.end(), rgba.begin() + size_t(y) * w * 4, rgba.begin() + size_t(y + 1) * w * 4);
    }
    std::vector<uint8_t> z = {0x78, 0x01};
    size_t pos = 0;
    do {  // stored blocks of at most 65535 bytes (at least one block)
        const size_t n = std::min<size_t>(65535, raw.size() - pos);
        const bool last = pos + n == raw.size();
        z.push_back(last ? 1 : 0);
        z.push_back(uint8_t(n)); z.push_back(uint8_t(n >> 8));
        z.push_back(uint8_t(~n)); z.push_back(uint8_t((~n) >> 8));
        z.insert(z.end(), raw.begin() + pos, raw.begin() + pos + n);
        pos += n;
    } while (pos < raw.size());
    uint32_t a = 1, b = 0;
    for (uint8_t c : raw) { a = (a + c) % 65521; b = (b + a) % 65521; }
    put32(z, (b << 16) | a);
    std::vector<uint8_t> png = {0x89, 'P', 'N', 'G', 0x0d, 0x0a, 0x1a, 0x0a};
    std::vector<uint8_t> ihdr;
    put32(ihdr, uint32_t(w)); put32(ihdr, uint32_t(h));
    ihdr.insert(ihdr.end(), {8, 6, 0, 0, 0});
    png_chunk(png, "IHDR", ihdr);
    png_chunk(png, "IDAT", z);
    png_chunk(png, "IEND", {});
    return png;
}
// 64x64: white soft disc (solid core, feathered rim); only alpha varies, the colour comes from SetOverlayColor.
inline std::vector<uint8_t> make_dot_png() {
    constexpr int N = 64;
    std::vector<uint8_t> px;
    for (int y = 0; y < N; ++y)
        for (int x = 0; x < N; ++x) {
            const float dx = (x + 0.5f - N / 2) / (N / 2), dy = (y + 0.5f - N / 2) / (N / 2);
            const float r = std::sqrt(dx * dx + dy * dy);
            const float a = std::clamp((1.f - r) / 0.25f, 0.f, 1.f);
            px.insert(px.end(), {255, 255, 255, uint8_t(a * 255 + 0.5f)});
        }
    return png_encode_rgba(N, N, px);
}

}  // namespace touch::geom
