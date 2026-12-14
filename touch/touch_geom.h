// touch_geom.h: the pure maths of touchd (no OpenVR), header-only and unit-tested (test_touch_geom.cpp).
//
//   - hit acceptance, signed depth (normal flip) and choosing the best hit across overlays
//   - the panel "up" from the UV gradient (and its fallback), the dot's transform, width and colour
//   - touchd.conf parsing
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
#include <cstdlib>
#include <set>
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

// A hit is a candidate when the fingertip is from kDepthMin (a little behind the panel) to kDepthMax in front of it.
constexpr float kDepthMin = -0.05f, kDepthMax = 0.20f;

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

// The dot is shown while the driver's state machine is engaged with the panel and the finger is within the hover
// range (hover_exit_m, 7 cm). Idle/Off: hidden, even if a panel is under the finger.
inline bool dot_visible(uint32_t state, float depth, float hover_range_m = Params{}.hover_exit_m) {
    if (state == uint32_t(State::Off) || state == uint32_t(State::Idle) || state > uint32_t(State::Fling)) return false;
    return std::isfinite(depth) && depth <= hover_range_m;
}

struct DotStyle {
    int cls;  // 0 hover, 1 contact/hold, 2 scroll/fling
    float r, g, b, a;
};
inline DotStyle dot_style(uint32_t state) {
    if (state == uint32_t(State::Contact) || state == uint32_t(State::Hold)) return {1, 0.2f, 0.9f, 1.0f, 0.95f};
    if (state == uint32_t(State::Scroll) || state == uint32_t(State::Fling)) return {2, 0.3f, 1.0f, 0.3f, 0.95f};
    return {0, 1.f, 1.f, 1.f, 0.75f};
}

// ---------------------------------------------------------------- config (touchd.conf)
struct Config {
    std::set<std::string> extra_keys, exclude;
    bool use_candidates = true;
    bool dot = true;
    float v_sign = 1.f;
    double hz = 120;
};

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
    }
    return c;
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
