// touchd: the OpenVR overlay helper of hand touch (see touch/DESIGN.md).
//
// Reads the index fingertips the UmeFrame driver publishes (/dev/shm/fht-touch-tips), finds the SteamVR
// panel (any overlay: dashboard, browser window, keyboard, ...) under each fingertip with
// IVROverlay::ComputeOverlayIntersection, and publishes that panel's plane (/dev/shm/fht-touch-planes).
// It also shows a small dot on the panel under the fingertip that shrinks as the finger gets closer.
//
//   touchd                         run (about 120 Hz); status on stderr every 10 s
//   touchd --verbose               ... and print every plane change
//   touchd --list [--watch N]      probe: list every overlay found and whether intersection works, then exit
//                                  (--watch N repeats every second for N seconds)
//
// Config ~/.config/fht-touch/touchd.conf, "key = value" lines, '#' comments:
//   overlays = key1,key2   extra overlay keys to track
//   exclude  = key3,key4   overlay keys never to touch
//   candidates = 0|1       use the built-in guess list of keys (default 1)
//   dot = 0|1              show the fingertip dot (default 1)
//   v_sign = 1|-1          1: vUVs.v grows toward the top of the panel (GL convention); -1 if "up" is flipped
//   hz = 120
//
// Safety, learned on the device: never SetOverlayRaw (crashed vrcompositor). The dot picture is written to a
// file at start and loaded with SetOverlayFromFile. Teardown on SIGINT/SIGTERM: hide, destroy, VR_Shutdown.
#include <openvr.h>

#include "touch_logic.h"
#include "touch_shm.h"

#include <signal.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {

volatile sig_atomic_t g_stop = 0;
void on_signal(int) { g_stop = 1; }

// ---------------------------------------------------------------- small vector math
struct V3 {
    float x = 0, y = 0, z = 0;
};
V3 operator+(V3 a, V3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
V3 operator-(V3 a, V3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
V3 operator*(V3 a, float s) { return {a.x * s, a.y * s, a.z * s}; }
float dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
V3 cross(V3 a, V3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
float len(V3 a) { return std::sqrt(dot(a, a)); }
V3 norm(V3 a) {
    const float l = len(a);
    return l > 1e-9f ? a * (1.f / l) : V3{};
}
V3 from3(const float* p) { return {p[0], p[1], p[2]}; }
void to3(float* p, V3 v) { p[0] = v.x; p[1] = v.y; p[2] = v.z; }
V3 hv(vr::HmdVector3_t v) { return {v.v[0], v.v[1], v.v[2]}; }
vr::HmdVector3_t tv(V3 v) {
    vr::HmdVector3_t r;
    r.v[0] = v.x; r.v[1] = v.y; r.v[2] = v.z;
    return r;
}

// ---------------------------------------------------------------- config
struct Config {
    std::set<std::string> extra_keys, exclude;
    bool use_candidates = true;
    bool dot = true;
    float v_sign = 1.f;
    double hz = 120;
};

std::string trim(std::string s) {
    const char* ws = " \t\r\n";
    s.erase(0, s.find_first_not_of(ws));
    s.erase(s.find_last_not_of(ws) + 1);
    return s;
}
std::vector<std::string> split_commas(const std::string& s) {
    std::vector<std::string> out;
    std::stringstream ss(s);
    std::string item;
    while (std::getline(ss, item, ',')) {
        item = trim(item);
        if (!item.empty()) out.push_back(item);
    }
    return out;
}

Config load_config() {
    Config c;
    const char* home = std::getenv("HOME");
    const char* xdg = std::getenv("XDG_CONFIG_HOME");
    const std::string path = (xdg && *xdg ? std::string(xdg) : std::string(home ? home : "") + "/.config") +
                             "/fht-touch/touchd.conf";
    std::ifstream f(path);
    std::string line;
    while (std::getline(f, line)) {
        const size_t hash = line.find('#');
        if (hash != std::string::npos) line.erase(hash);
        const size_t eq = line.find('=');
        if (eq == std::string::npos) continue;
        const std::string k = trim(line.substr(0, eq)), v = trim(line.substr(eq + 1));
        if (k == "overlays") for (auto& s : split_commas(v)) c.extra_keys.insert(s);
        else if (k == "exclude") for (auto& s : split_commas(v)) c.exclude.insert(s);
        else if (k == "candidates") c.use_candidates = std::atoi(v.c_str()) != 0;
        else if (k == "dot") c.dot = std::atoi(v.c_str()) != 0;
        else if (k == "v_sign") c.v_sign = std::atof(v.c_str()) < 0 ? -1.f : 1.f;
        else if (k == "hz") c.hz = std::clamp(std::atof(v.c_str()), 10.0, 500.0);
    }
    return c;
}

// GUESSES, to be confirmed with `touchd --list --watch 20` on the device: likely overlay keys of other apps.
const char* const kCandidateKeys[] = {
    "valve.steam.bigpicture", "valve.steam.desktop", "valve.steam.gamescope", "system.vrdashboard",
    "system.keyboard", "valve.steam.keyboard", "system.systemui", "system.dashboard", "valve.steam.dashboard",
    "framekeyboard", "fullkeyboard", "frame.keyboard", "framecord", "frame.cord", "valve.steam.vrmanager",
};

// ---------------------------------------------------------------- dot picture (dependency-free PNG)
uint32_t crc32_of(const uint8_t* p, size_t n, uint32_t crc = 0) {
    static uint32_t table[256];
    static bool init = false;
    if (!init) {
        for (uint32_t i = 0; i < 256; ++i) {
            uint32_t c = i;
            for (int k = 0; k < 8; ++k) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
            table[i] = c;
        }
        init = true;
    }
    crc = ~crc;
    for (size_t i = 0; i < n; ++i) crc = table[(crc ^ p[i]) & 0xff] ^ (crc >> 8);
    return ~crc;
}
void put32(std::vector<uint8_t>& v, uint32_t x) {
    for (int s = 24; s >= 0; s -= 8) v.push_back(uint8_t(x >> s));
}
void chunk(std::vector<uint8_t>& png, const char* type, const std::vector<uint8_t>& data) {
    put32(png, uint32_t(data.size()));
    std::vector<uint8_t> td(type, type + 4);
    td.insert(td.end(), data.begin(), data.end());
    png.insert(png.end(), td.begin(), td.end());
    put32(png, crc32_of(td.data(), td.size()));
}
// 64x64 RGBA: white soft disc (solid core, feathered rim), alpha only varies. PNG with a stored (uncompressed) deflate block.
std::vector<uint8_t> make_dot_png() {
    constexpr int N = 64;
    std::vector<uint8_t> raw;
    for (int y = 0; y < N; ++y) {
        raw.push_back(0);  // filter none
        for (int x = 0; x < N; ++x) {
            const float dx = (x + 0.5f - N / 2) / (N / 2), dy = (y + 0.5f - N / 2) / (N / 2);
            const float r = std::sqrt(dx * dx + dy * dy);
            const float a = std::clamp((1.f - r) / 0.25f, 0.f, 1.f);
            raw.push_back(255); raw.push_back(255); raw.push_back(255);
            raw.push_back(uint8_t(a * 255 + 0.5f));
        }
    }
    std::vector<uint8_t> z = {0x78, 0x01};
    size_t pos = 0;
    while (pos < raw.size()) {  // stored blocks of at most 65535 bytes
        const size_t n = std::min<size_t>(65535, raw.size() - pos);
        const bool last = pos + n == raw.size();
        z.push_back(last ? 1 : 0);
        z.push_back(uint8_t(n)); z.push_back(uint8_t(n >> 8));
        z.push_back(uint8_t(~n)); z.push_back(uint8_t((~n) >> 8));
        z.insert(z.end(), raw.begin() + pos, raw.begin() + pos + n);
        pos += n;
    }
    uint32_t a = 1, b = 0;
    for (uint8_t c : raw) { a = (a + c) % 65521; b = (b + a) % 65521; }
    put32(z, (b << 16) | a);
    std::vector<uint8_t> png = {0x89, 'P', 'N', 'G', 0x0d, 0x0a, 0x1a, 0x0a};
    std::vector<uint8_t> ihdr;
    put32(ihdr, N); put32(ihdr, N);
    ihdr.insert(ihdr.end(), {8, 6, 0, 0, 0});  // 8 bit RGBA
    chunk(png, "IHDR", ihdr);
    chunk(png, "IDAT", z);
    chunk(png, "IEND", {});
    return png;
}
std::string write_dot_png() {
    const char* rt = std::getenv("XDG_RUNTIME_DIR");
    const std::string path = std::string(rt && *rt ? rt : "/tmp") + "/touchd-dot.png";
    const auto png = make_dot_png();
    if (FILE* f = std::fopen(path.c_str(), "wb")) {
        std::fwrite(png.data(), 1, png.size(), f);
        std::fclose(f);
        return path;
    }
    return {};
}

// ---------------------------------------------------------------- overlays
struct Ov {
    vr::VROverlayHandle_t h = 0;
    std::string key, name, via;
    bool alive = true, visible = false;
};

struct Overlays {
    vr::IVROverlay* ov;
    const Config& cfg;
    std::vector<Ov> list;  // append-only: the index is what we publish as PlaneHand::overlay
    std::map<vr::VROverlayHandle_t, size_t> index;
    std::set<vr::VROverlayHandle_t> own;
    vr::VROverlayHandle_t anchor = 0;  // an own handle: the handle scan runs around it

    Overlays(vr::IVROverlay* o, const Config& c) : ov(o), cfg(c) {}

    std::string key_of(vr::VROverlayHandle_t h) {
        char buf[256] = {};
        vr::EVROverlayError e = vr::VROverlayError_None;
        const uint32_t n = ov->GetOverlayKey(h, buf, sizeof buf, &e);
        return (n > 1 && e == vr::VROverlayError_None) ? std::string(buf) : std::string();
    }
    std::string name_of(vr::VROverlayHandle_t h) {
        char buf[256] = {};
        vr::EVROverlayError e = vr::VROverlayError_None;
        const uint32_t n = ov->GetOverlayName(h, buf, sizeof buf, &e);
        return (n > 1 && e == vr::VROverlayError_None) ? std::string(buf) : std::string();
    }
    bool add(vr::VROverlayHandle_t h, const char* via) {
        if (!h || own.count(h)) return false;
        auto it = index.find(h);
        if (it != index.end()) {
            list[it->second].alive = true;
            return false;
        }
        const std::string key = key_of(h);
        if (key.empty() || cfg.exclude.count(key) || key.rfind("fht.touchd.", 0) == 0) return false;
        Ov o;
        o.h = h; o.key = key; o.name = name_of(h); o.via = via;
        index[h] = list.size();
        list.push_back(o);
        return true;
    }
    void by_key_lists() {
        std::set<std::string> keys = cfg.extra_keys;
        if (cfg.use_candidates) keys.insert(std::begin(kCandidateKeys), std::end(kCandidateKeys));
        for (const auto& k : keys) {
            vr::VROverlayHandle_t h = 0;
            if (ov->FindOverlay(k.c_str(), &h) == vr::VROverlayError_None && h)
                add(h, cfg.extra_keys.count(k) ? "config" : "candidate");
        }
    }
    // Handle scan candidates around our own handle: low 32 bits +-1024 under our high 32 bits, and under high bits 0.
    std::vector<vr::VROverlayHandle_t> scan_handles() const {
        std::vector<vr::VROverlayHandle_t> v;
        if (!anchor) return v;
        const uint64_t hi = anchor & 0xffffffff00000000ull, lo = anchor & 0xffffffffull;
        for (int d = -1024; d <= 1024; ++d) {
            const int64_t l = int64_t(lo) + d;
            if (l <= 0 || l > 0xffffffffll) continue;
            v.push_back(hi | uint64_t(l));
            if (hi) v.push_back(uint64_t(l));
        }
        return v;
    }
    void update_state() {
        for (auto& o : list) {
            if (key_of(o.h).empty()) { o.alive = false; o.visible = false; continue; }
            o.alive = true;
            o.visible = ov->IsOverlayVisible(o.h);
            o.name = name_of(o.h);
        }
    }
    size_t alive_count() const {
        size_t n = 0;
        for (auto& o : list) n += o.alive;
        return n;
    }
};

// Progressive discovery for the run loop: every 2 s a cycle starts (key lists, state refresh, scan in slices).
struct Discovery {
    Overlays& o;
    std::vector<vr::VROverlayHandle_t> pending;
    size_t cursor = 0;
    double next_cycle = 0;
    explicit Discovery(Overlays& ov) : o(ov) {}
    void tick(double now) {
        if (cursor >= pending.size() && now >= next_cycle) {
            next_cycle = now + 2.0;
            o.by_key_lists();
            o.update_state();
            pending = o.scan_handles();
            cursor = 0;
        }
        for (int i = 0; i < 128 && cursor < pending.size(); ++i) o.add(pending[cursor++], "scan");
    }
};

// ---------------------------------------------------------------- intersection
struct Hit {
    bool ok = false;
    V3 point, normal;  // normal faces the ray origin
    float u = 0, v = 0, dist = 0;
};
Hit intersect(vr::IVROverlay* ov, vr::VROverlayHandle_t h, V3 origin, V3 dir) {
    vr::VROverlayIntersectionParams_t p{};
    p.vSource = tv(origin);
    p.vDirection = tv(dir);
    p.eOrigin = vr::TrackingUniverseRawAndUncalibrated;
    vr::VROverlayIntersectionResults_t r{};
    Hit hit;
    if (!ov->ComputeOverlayIntersection(h, &p, &r)) return hit;
    hit.ok = true;
    hit.point = hv(r.vPoint);
    hit.normal = norm(hv(r.vNormal));
    if (dot(hit.normal, origin - hit.point) < 0) hit.normal = hit.normal * -1.f;
    hit.u = r.vUVs.v[0];
    hit.v = r.vUVs.v[1];
    hit.dist = r.fDistance;
    return hit;
}

// Panel "up" (the overlay's +v direction in the plane) from the UV gradient: three parallel rays (the winning
// ray, and the same ray shifted 1 cm along a = world up projected on the plane, and along b = n x a). Shifting the
// origin of a ray in the plane shifts its hit point by the same vector, so (dv_a, dv_b) are the v changes along
// the in-plane orthonormal a,b, and the v gradient is dv_a*a + dv_b*b. Handles rotated/rolled panels.
// Returns false (caller falls back to world-up projected on the plane) if the UVs don't change.
V3 world_up_on_plane(V3 n) {
    V3 a = V3{0, 1, 0} - n * n.y;
    if (len(a) < 0.1f) a = V3{1, 0, 0} - n * n.x;  // panel lying flat: use +x as "up" reference
    return norm(a);
}
bool uv_up(vr::IVROverlay* ov, vr::VROverlayHandle_t h, const Hit& h0, V3 origin, V3 dir, float v_sign, V3& up) {
    const V3 a = world_up_on_plane(h0.normal), b = norm(cross(h0.normal, a));
    constexpr float kStep = 0.01f;
    const Hit ha = intersect(ov, h, origin + a * kStep, dir), hb = intersect(ov, h, origin + b * kStep, dir);
    if (!ha.ok || !hb.ok) return false;
    const V3 g = a * (ha.v - h0.v) + b * (hb.v - h0.v);
    if (len(g) < 1e-6f) return false;
    up = norm(g) * v_sign;
    return true;
}

// ---------------------------------------------------------------- the dot
// The dot's colour follows the driver's state machine (TipHand.state = touch::State).
constexpr uint32_t kContact = uint32_t(touch::State::Contact), kScroll = uint32_t(touch::State::Scroll),
                   kHold = uint32_t(touch::State::Hold), kFling = uint32_t(touch::State::Fling);

struct Dot {
    vr::VROverlayHandle_t h = 0;
    bool shown = false;
    int color = -1;
};

bool make_dot(vr::IVROverlay* ov, const char* key, const char* name, const std::string& png, Dot& d, bool is_dot) {
    if (ov->CreateOverlay(key, name, &d.h) != vr::VROverlayError_None) return false;
    if (is_dot && !png.empty() && ov->SetOverlayFromFile(d.h, png.c_str()) != vr::VROverlayError_None)
        std::fprintf(stderr, "touchd: can't load %s\n", png.c_str());
    ov->SetOverlayInputMethod(d.h, vr::VROverlayInputMethod_None);  // never a laser target
    ov->SetOverlayWidthInMeters(d.h, 0.01f);
    ov->SetOverlaySortOrder(d.h, 1u << 30);
    return true;
}

void place_dot(vr::IVROverlay* ov, Dot& d, V3 point, V3 n, V3 up, float depth, uint32_t state) {
    V3 x = norm(cross(up, n));
    if (len(x) < 0.5f) x = norm(cross(world_up_on_plane(n), n));
    const V3 y = cross(n, x);
    const V3 p = point + n * 0.002f;
    vr::HmdMatrix34_t m{};
    const V3 cols[3] = {x, y, n};
    for (int r = 0; r < 3; ++r) {
        m.m[r][0] = (&cols[0].x)[r];
        m.m[r][1] = (&cols[1].x)[r];
        m.m[r][2] = (&cols[2].x)[r];
    }
    m.m[0][3] = p.x; m.m[1][3] = p.y; m.m[2][3] = p.z;
    ov->SetOverlayTransformAbsolute(d.h, vr::TrackingUniverseRawAndUncalibrated, &m);
    ov->SetOverlayWidthInMeters(d.h, std::clamp(depth, 0.006f, 0.04f));
    const int c = (state == kContact || state == kHold) ? 1 : (state == kScroll || state == kFling) ? 2 : 0;
    if (c != d.color) {
        d.color = c;
        if (c == 1) ov->SetOverlayColor(d.h, 0.2f, 0.9f, 1.0f);
        else if (c == 2) ov->SetOverlayColor(d.h, 0.3f, 1.0f, 0.3f);
        else ov->SetOverlayColor(d.h, 1.f, 1.f, 1.f);
        ov->SetOverlayAlpha(d.h, c ? 0.95f : 0.75f);
    }
    if (!d.shown) { ov->ShowOverlay(d.h); d.shown = true; }
}
void hide_dot(vr::IVROverlay* ov, Dot& d) {
    if (d.shown) { ov->HideOverlay(d.h); d.shown = false; }
}

// ---------------------------------------------------------------- --list
const char* transform_name(vr::VROverlayTransformType t) {
    switch (t) {
        case vr::VROverlayTransform_Absolute: return "Absolute";
        case vr::VROverlayTransform_TrackedDeviceRelative: return "TrackedDeviceRelative";
        case vr::VROverlayTransform_TrackedComponent: return "TrackedComponent";
        case vr::VROverlayTransform_Cursor: return "Cursor";
        case vr::VROverlayTransform_DashboardTab: return "DashboardTab";
        case vr::VROverlayTransform_DashboardThumb: return "DashboardThumb";
        case vr::VROverlayTransform_Mountable: return "Mountable";
        case vr::VROverlayTransform_Projection: return "Projection";
        case vr::VROverlayTransform_Subview: return "Subview";
        default: return "Invalid";
    }
}
const char* origin_name(vr::ETrackingUniverseOrigin o) {
    return o == vr::TrackingUniverseSeated ? "Seated" : o == vr::TrackingUniverseStanding ? "Standing" : "RawAndUncalibrated";
}
void print_matrix(const vr::HmdMatrix34_t& m) {
    std::printf(" m=[%.3f %.3f %.3f %.3f | %.3f %.3f %.3f %.3f | %.3f %.3f %.3f %.3f]", m.m[0][0], m.m[0][1], m.m[0][2],
                m.m[0][3], m.m[1][0], m.m[1][1], m.m[1][2], m.m[1][3], m.m[2][0], m.m[2][1], m.m[2][2], m.m[2][3]);
}

void list_once(vr::IVRSystem* sys, Overlays& ovs) {
    vr::IVROverlay* ov = ovs.ov;
    ovs.by_key_lists();
    for (auto h : ovs.scan_handles()) ovs.add(h, "scan");
    ovs.update_state();

    // HMD ray: from the head position along its forward (-Z) in raw tracking space.
    vr::TrackedDevicePose_t pose[1];
    sys->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseRawAndUncalibrated, 0, pose, 1);
    const bool pose_ok = pose[0].bPoseIsValid;
    V3 origin, dir{0, 0, -1};
    if (pose_ok) {
        const auto& m = pose[0].mDeviceToAbsoluteTracking.m;
        origin = {m[0][3], m[1][3], m[2][3]};
        dir = norm(V3{-m[0][2], -m[1][2], -m[2][2]});
    }
    std::printf("hmd pose_valid=%d origin=%.3f,%.3f,%.3f forward=%.3f,%.3f,%.3f\n", pose_ok, origin.x, origin.y, origin.z,
                dir.x, dir.y, dir.z);
    int n = 0;
    for (const auto& o : ovs.list) {
        if (!o.alive) continue;
        ++n;
        vr::VROverlayTransformType tt = vr::VROverlayTransform_Invalid;
        ov->GetOverlayTransformType(o.h, &tt);
        float w = 0;
        ov->GetOverlayWidthInMeters(o.h, &w);
        uint32_t tw = 0, th = 0;
        ov->GetOverlayTextureSize(o.h, &tw, &th);
        std::printf("overlay handle=0x%llx key=%s name=\"%s\" via=%s visible=%d transform=%s width_m=%.3f tex=%ux%u",
                    (unsigned long long)o.h, o.key.c_str(), o.name.c_str(), o.via.c_str(), o.visible, transform_name(tt), w, tw, th);
        if (tt == vr::VROverlayTransform_Absolute) {
            vr::ETrackingUniverseOrigin org{};
            vr::HmdMatrix34_t m{};
            if (ov->GetOverlayTransformAbsolute(o.h, &org, &m) == vr::VROverlayError_None) {
                std::printf(" origin=%s", origin_name(org));
                print_matrix(m);
            }
        } else if (tt == vr::VROverlayTransform_TrackedDeviceRelative) {
            vr::TrackedDeviceIndex_t dev = 0;
            vr::HmdMatrix34_t m{};
            if (ov->GetOverlayTransformTrackedDeviceRelative(o.h, &dev, &m) == vr::VROverlayError_None) {
                std::printf(" device=%u", dev);
                print_matrix(m);
            }
        }
        const Hit hit = pose_ok ? intersect(ov, o.h, origin, dir) : Hit{};
        if (hit.ok)
            std::printf(" hit=1 point=%.3f,%.3f,%.3f normal=%.3f,%.3f,%.3f uv=%.3f,%.3f dist=%.3f", hit.point.x, hit.point.y,
                        hit.point.z, hit.normal.x, hit.normal.y, hit.normal.z, hit.u, hit.v, hit.dist);
        else
            std::printf(" hit=0");
        std::printf("\n");
    }
    std::printf("summary overlays=%d\n", n);
    std::fflush(stdout);
}

}  // namespace

int main(int argc, char** argv) {
    bool list = false, verbose = false;
    int watch = 0;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--list") list = true;
        else if (a == "--verbose") verbose = true;
        else if (a == "--watch" && i + 1 < argc) watch = std::max(0, std::atoi(argv[++i]));
        else {
            std::fprintf(stderr, "usage: touchd [--verbose] | touchd --list [--watch N]\n");
            return 1;
        }
    }
    const Config cfg = load_config();
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);

    vr::EVRInitError err = vr::VRInitError_None;
    vr::IVRSystem* sys = vr::VR_Init(&err, vr::VRApplication_Overlay);
    if (!sys) {
        std::fprintf(stderr, "touchd: VR_Init failed: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 2;
    }
    vr::IVROverlay* ov = vr::VROverlay();
    const std::string png = write_dot_png();
    Overlays ovs(ov, cfg);
    Dot dots[2];
    int rc = 0;

    const bool probe = list;
    if (probe) {
        if (!make_dot(ov, "fht.touchd.probe", "touchd probe", png, dots[0], true)) {
            std::fprintf(stderr, "touchd: CreateOverlay failed\n");
            vr::VR_Shutdown();
            return 3;
        }
        ovs.own.insert(dots[0].h);
        ovs.anchor = dots[0].h;
        for (int i = 0; i <= watch && !g_stop; ++i) {
            if (watch) std::printf("--- t=%d\n", i);
            list_once(sys, ovs);
            if (i < watch) std::this_thread::sleep_for(std::chrono::seconds(1));
        }
    } else {
        if (!make_dot(ov, "fht.touchd.dot.left", "touchd dot L", png, dots[0], true) ||
            !make_dot(ov, "fht.touchd.dot.right", "touchd dot R", png, dots[1], true)) {
            std::fprintf(stderr, "touchd: CreateOverlay failed\n");
            for (auto& d : dots) if (d.h) ov->DestroyOverlay(d.h);
            vr::VR_Shutdown();
            return 3;
        }
        for (auto& d : dots) ovs.own.insert(d.h);
        ovs.anchor = dots[0].h;

        touch::TipsShm tips_shm(touch::kTipsPath);
        touch::PlanesShm planes_shm(touch::kPlanesPath);
        if (!planes_shm.open_writer()) std::fprintf(stderr, "touchd: can't open %s for writing\n", touch::kPlanesPath);
        Discovery disc(ovs);

        struct HandState {
            bool has_n = false;
            V3 last_n, up;
            bool has_up = false;
            double up_t = 0;
            uint32_t ov_idx = ~0u;
            bool was_valid = false;
            uint64_t hits = 0, hits_last = 0;
        } hs[2];
        touch::Planes planes{};
        planes.magic = touch::kPlanesMagic;
        const auto period = std::chrono::duration<double>(1.0 / cfg.hz);
        auto next = std::chrono::steady_clock::now();
        double t_status = touch::now_s() + 10, t_last = touch::now_s();
        uint64_t loops = 0;

        while (!g_stop) {
            const double now = touch::now_s();
            disc.tick(now);

            touch::Tips tips{};
            const bool have_tips = tips_shm.read(tips);
            for (int hand = 0; hand < 2; ++hand) {
                touch::PlaneHand& out = planes.hand[hand];
                out = touch::PlaneHand{};
                out.t = now;
                HandState& s = hs[hand];
                bool valid = false;
                const touch::TipHand& th = tips.hand[hand];
                constexpr uint32_t need = touch::kTipTracked | touch::kTipExtended | touch::kTipEnabled;
                if (have_tips && tips.magic == touch::kTipsMagic && (th.flags & need) == need && std::fabs(now - th.t) < 0.2) {
                    const V3 tip = from3(th.tip), d = norm(from3(th.dir));
                    struct Best { size_t idx = 0; Hit hit; float depth = 0, absd = 1e9f; V3 org, dir; bool ok = false; } best;
                    auto consider = [&](size_t idx, V3 org, V3 dir) {
                        const Hit h = intersect(ov, ovs.list[idx].h, org, dir);
                        if (!h.ok) return false;
                        const float depth = dot(tip - h.point, h.normal);
                        if (depth < -0.05f || depth > 0.20f) return false;
                        if (std::fabs(depth) < best.absd) best = {idx, h, depth, std::fabs(depth), org, dir, true};
                        return true;
                    };
                    if (len(d) > 0.5f) {
                        for (size_t i = 0; i < ovs.list.size(); ++i) {
                            const Ov& o = ovs.list[i];
                            if (!o.alive || !o.visible) continue;
                            if (!consider(i, tip - d * 0.15f, d) && s.has_n) consider(i, tip + s.last_n * 0.15f, s.last_n * -1.f);
                        }
                    }
                    if (best.ok) {
                        valid = true;
                        ++s.hits;
                        const V3 n = best.hit.normal;
                        if (!s.has_up || s.ov_idx != best.idx || now - s.up_t > 0.06) {
                            V3 up;
                            if (uv_up(ov, ovs.list[best.idx].h, best.hit, best.org, best.dir, cfg.v_sign, up)) {
                                s.up = up;
                                s.has_up = true;
                            } else {
                                s.up = world_up_on_plane(n);
                                s.has_up = false;
                            }
                            s.up_t = now;
                        }
                        V3 up = s.up - n * dot(s.up, n);  // reproject the cached up on the current plane
                        up = len(up) > 0.1f ? norm(up) : world_up_on_plane(n);
                        s.last_n = n;
                        s.has_n = true;
                        out.flags = touch::kPlaneValid;
                        out.overlay = uint32_t(best.idx);
                        to3(out.point, best.hit.point);
                        to3(out.normal, n);
                        to3(out.up, up);
                        if (verbose && s.ov_idx != best.idx)
                            std::fprintf(stderr, "touchd: hand %d -> overlay %zu %s depth=%.3f\n", hand, best.idx,
                                         ovs.list[best.idx].key.c_str(), best.depth);
                        s.ov_idx = uint32_t(best.idx);
                        if (cfg.dot) place_dot(ov, dots[hand], best.hit.point, n, up, best.depth, th.state);
                    }
                }
                if (!valid) {
                    if (verbose && s.was_valid) std::fprintf(stderr, "touchd: hand %d -> no panel\n", hand);
                    s.ov_idx = ~0u;
                    s.has_n = false;
                    hide_dot(ov, dots[hand]);
                }
                s.was_valid = valid;
            }
            planes_shm.write(planes);
            ++loops;

            vr::VREvent_t ev;
            while (sys->PollNextEvent(&ev, sizeof ev))
                if (ev.eventType == vr::VREvent_Quit) g_stop = 1;

            if (now >= t_status) {
                const double dt = now - t_last;
                std::fprintf(stderr, "touchd: %.1f Hz overlays=%zu hits/s L=%.1f R=%.1f\n", loops / dt, ovs.alive_count(),
                             (hs[0].hits - hs[0].hits_last) / dt, (hs[1].hits - hs[1].hits_last) / dt);
                for (auto& s : hs) s.hits_last = s.hits;
                loops = 0;
                t_last = now;
                t_status = now + 10;
            }
            next += std::chrono::duration_cast<std::chrono::steady_clock::duration>(period);
            const auto nowc = std::chrono::steady_clock::now();
            if (next < nowc) next = nowc;
            std::this_thread::sleep_until(next);
        }
        // Planes off for the driver before we go.
        planes = touch::Planes{};
        planes.magic = touch::kPlanesMagic;
        planes_shm.write(planes);
    }

    // Close gently: hide, let the compositor drop the layers, then destroy and disconnect.
    for (auto& d : dots) if (d.h) ov->HideOverlay(d.h);
    std::this_thread::sleep_for(std::chrono::milliseconds(150));
    for (auto& d : dots) if (d.h) ov->DestroyOverlay(d.h);
    std::this_thread::sleep_for(std::chrono::milliseconds(150));
    vr::VR_Shutdown();
    return rc;
}
