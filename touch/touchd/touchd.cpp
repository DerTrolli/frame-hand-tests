// touchd: the OpenVR overlay helper of hand touch (see touch/DESIGN.md).
//
// Reads the index fingertips the UmeFrame driver publishes (/dev/shm/fht-touch-tips), finds the SteamVR
// panel (any overlay: dashboard, browser window, keyboard, ...) under each fingertip with
// IVROverlay::ComputeOverlayIntersection, and publishes that panel's plane (/dev/shm/fht-touch-planes).
// It also shows a small dot on the panel under the fingertip that shrinks as the finger gets closer.
// The maths lives in touch_geom.h (unit-tested); this file is the OpenVR glue.
//
//   touchd                         run (about 120 Hz); status on stderr every 10 s
//   touchd --verbose               ... and print every plane change
//   touchd --list [--watch N]      probe: list every overlay found and whether intersection works, then exit
//                                  (--watch N repeats every second for N seconds; exit 2 if SteamVR isn't running)
//
// Config ~/.config/fht-touch/touchd.conf, "key = value" lines, '#' comments:
//   overlays = key1,key2   extra overlay keys to track
//   exclude  = key3,key4   overlay keys never to touch
//   candidates = 0|1       use the built-in guess list of keys (default 1)
//   dot = 0|1              show the fingertip dot (default 1)
//   v_sign = 1|-1          1: vUVs.v grows toward the top of the panel; -1 if "up" is flipped
//   hz = 120
//
// Lifecycle (run mode): touchd never exits because SteamVR is missing. It retries VR_Init every 3 s (quietly,
// one log line per distinct error and one per 30 s), and when SteamVR quits (VREvent_Quit /
// DriverRequestedQuit, or our own overlay handle stops answering) it tears down, publishes "no panel" and goes
// back to retrying. Exit codes: 0 after SIGINT/SIGTERM; 1 usage; 2 --list without SteamVR. So systemd's
// Restart=on-failure never has to cycle it. While SteamVR isn't up, planes are published invalid.
//
// Safety, learned on the device: never SetOverlayRaw (crashed vrcompositor). The dot picture is written to a
// file (atomically, absolute path) and loaded with SetOverlayFromFile. Teardown: hide, destroy, VR_Shutdown.
#include <openvr.h>

#include "touch_geom.h"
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
#include <iterator>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {

namespace geom = touch::geom;
using V3 = touch::Vec3;
using geom::Hit;
using touch::cross;
using touch::dot;
using touch::normalized;

volatile sig_atomic_t g_stop = 0;
void on_signal(int) { g_stop = 1; }

V3 from3(const float* p) { return {p[0], p[1], p[2]}; }
void to3(float* p, V3 v) { p[0] = v.x; p[1] = v.y; p[2] = v.z; }
V3 hv(vr::HmdVector3_t v) { return {v.v[0], v.v[1], v.v[2]}; }
vr::HmdVector3_t tv(V3 v) {
    vr::HmdVector3_t r;
    r.v[0] = v.x; r.v[1] = v.y; r.v[2] = v.z;
    return r;
}

// Sleeps up to `s` seconds, in short slices so a signal ends it early.
void interruptible_sleep(double s) {
    for (int i = 0; i < int(s * 10) && !g_stop; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
}

// ---------------------------------------------------------------- config
geom::Config load_config() {
    const char* home = std::getenv("HOME");
    const char* xdg = std::getenv("XDG_CONFIG_HOME");
    const std::string path = (xdg && *xdg ? std::string(xdg) : std::string(home ? home : "") + "/.config") +
                             "/fht-touch/touchd.conf";
    std::ifstream f(path);
    return geom::parse_config(std::string(std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>()));
}

// GUESSES, to be confirmed with `touchd --list --watch 20` on the device: likely overlay keys of other apps.
const char* const kCandidateKeys[] = {
    "valve.steam.bigpicture", "valve.steam.desktop", "valve.steam.gamescope", "system.vrdashboard",
    "system.keyboard", "valve.steam.keyboard", "system.systemui", "system.dashboard", "valve.steam.dashboard",
    "framekeyboard", "fullkeyboard", "frame.keyboard", "framecord", "frame.cord", "valve.steam.vrmanager",
};

// The dot picture, written atomically (temp file + rename) to an ABSOLUTE path (SetOverlayFromFile needs one).
std::string write_dot_png() {
    const char* rt = std::getenv("XDG_RUNTIME_DIR");
    const std::string dir = (rt && rt[0] == '/') ? rt : "/tmp";
    const std::string path = dir + "/touchd-dot.png", tmp = path + ".tmp." + std::to_string(getpid());
    const auto png = geom::make_dot_png();
    FILE* f = std::fopen(tmp.c_str(), "wb");
    if (!f) return {};
    const bool ok = std::fwrite(png.data(), 1, png.size(), f) == png.size();
    const bool closed = std::fclose(f) == 0;
    if (!ok || !closed || std::rename(tmp.c_str(), path.c_str()) != 0) {
        std::remove(tmp.c_str());
        return {};
    }
    return path;
}

// ---------------------------------------------------------------- overlays
struct Ov {
    vr::VROverlayHandle_t h = 0;
    std::string key, name, via;
    bool alive = false, visible = false;
};

struct Overlays {
    vr::IVROverlay* ov = nullptr;
    const geom::Config& cfg;
    // Append-only, keyed by overlay key: the index is what we publish as PlaneHand::overlay, so it stays the same for
    // the same overlay across rediscovery, handle changes (overlay recreated) and SteamVR restarts.
    std::vector<Ov> list;
    std::map<std::string, size_t> by_key;
    std::map<vr::VROverlayHandle_t, size_t> index;
    std::set<vr::VROverlayHandle_t> own, skip;  // skip: handles that are excluded keys / ours
    vr::VROverlayHandle_t anchor = 0;           // an own handle: the handle scan runs around it

    explicit Overlays(const geom::Config& c) : cfg(c) {}

    // New SteamVR session: handles from the old one are void, the indices are kept.
    void begin_session(vr::IVROverlay* o) {
        ov = o;
        index.clear(); own.clear(); skip.clear();
        anchor = 0;
        for (auto& e : list) { e.h = 0; e.alive = false; e.visible = false; }
    }

    std::string text_of(vr::VROverlayHandle_t h, bool name) {
        char buf[256] = {};  // > k_unVROverlayMaxKeyLength / MaxNameLength (128)
        vr::EVROverlayError e = vr::VROverlayError_None;
        const uint32_t n = name ? ov->GetOverlayName(h, buf, sizeof buf, &e) : ov->GetOverlayKey(h, buf, sizeof buf, &e);
        if (n <= 1 || n > sizeof buf || e != vr::VROverlayError_None) return {};
        buf[sizeof buf - 1] = 0;
        return buf;
    }
    std::string key_of(vr::VROverlayHandle_t h) { return text_of(h, false); }

    // Returns true when this handle is new to us (a new overlay, or a known key with a new handle).
    bool add(vr::VROverlayHandle_t h, const char* via) {
        if (!h || own.count(h) || skip.count(h)) return false;
        auto it = index.find(h);
        if (it != index.end()) {
            list[it->second].alive = true;
            return false;
        }
        const std::string key = key_of(h);
        if (key.empty()) return false;  // not an overlay (or gone): not remembered, a scan will ask again
        if (cfg.exclude.count(key) || key.rfind("fht.touchd.", 0) == 0) {
            skip.insert(h);
            return false;
        }
        auto k = by_key.find(key);
        size_t i;
        if (k != by_key.end()) {
            i = k->second;
        } else {
            i = list.size();
            Ov o;
            o.key = key; o.via = via;
            list.push_back(o);
            by_key[key] = i;
        }
        list[i].h = h;
        list[i].alive = true;
        list[i].name = text_of(h, true);
        index[h] = i;
        return true;
    }
    bool by_key_lists() {
        std::set<std::string> keys = cfg.extra_keys;
        if (cfg.use_candidates) keys.insert(std::begin(kCandidateKeys), std::end(kCandidateKeys));
        bool found = false;
        for (const auto& k : keys) {
            auto it = by_key.find(k);
            if (it != by_key.end() && list[it->second].alive) continue;  // known and alive: no IPC
            vr::VROverlayHandle_t h = 0;
            if (ov->FindOverlay(k.c_str(), &h) == vr::VROverlayError_None && h)
                found |= add(h, cfg.extra_keys.count(k) ? "config" : "candidate");
        }
        return found;
    }
    // Handle scan. Device probe (2026-12-14): handles are (owner << 32) | index, e.g. system.systemui = 0x1c00000013,
    // where the high half is per owning process (ours differs) and the low half a small index. So the scan walks a
    // grid: every high half from 1 up to a bit past the largest seen (ours included), and low halves 0..lo_max.
    std::vector<vr::VROverlayHandle_t> scan_grid(uint64_t hi_max, uint64_t lo_max) const {
        std::vector<vr::VROverlayHandle_t> v;
        for (uint64_t hi = 1; hi <= hi_max; ++hi)
            for (uint64_t lo = 0; lo <= lo_max; ++lo) v.push_back((hi << 32) | lo);
        return v;
    }
    uint64_t max_hi() const {
        uint64_t m = anchor >> 32;
        for (const auto& e : list)
            if (e.alive) m = std::max<uint64_t>(m, e.h >> 32);
        return m;
    }
    uint64_t max_lo() const {
        uint64_t m = anchor & 0xffffffffull;
        for (const auto& e : list)
            if (e.alive) m = std::max<uint64_t>(m, e.h & 0xffffffffull);
        return m;
    }
    std::vector<vr::VROverlayHandle_t> scan_full() const {
        return scan_grid(std::max<uint64_t>(max_hi() + 64, 0x100), std::max<uint64_t>(max_lo() + 32, 0x60));
    }
    // Once stable: new apps get the next high halves, new overlays of known apps small low halves.
    std::vector<vr::VROverlayHandle_t> scan_near() const {
        return scan_grid(max_hi() + 16, std::max<uint64_t>(max_lo() + 8, 0x30));
    }
    // Liveness: one IPC per overlay (a destroyed overlay's key is gone).
    void refresh_alive() {
        for (auto& o : list) {
            if (!o.h) continue;
            if (key_of(o.h).empty()) { o.alive = false; o.visible = false; }
            else o.alive = true;
        }
    }
    // Visibility: one IPC per alive overlay.
    void refresh_visible() {
        for (auto& o : list) o.visible = o.alive && ov->IsOverlayVisible(o.h);
    }
    size_t alive_count() const {
        size_t n = 0;
        for (auto& o : list) n += o.alive;
        return n;
    }
};

// Progressive discovery for the run loop. A cycle every 2 s: key lists, liveness, then a scan in slices of 64 handles.
// Full scans (+-1024) repeat every cycle until one finds nothing new; after that a full scan only every 30 s and
// the other cycles scan a small window above the highest known handle.
struct Discovery {
    Overlays& o;
    std::vector<vr::VROverlayHandle_t> pending;
    size_t cursor = 0;
    double next_cycle = 0, next_full = 0;
    bool scanning = false, full_running = false;
    int found_in_scan = 0;
    explicit Discovery(Overlays& ov) : o(ov) {}
    // Returns true when a new overlay appeared.
    bool tick(double now) {
        bool changed = false;
        if (!scanning && now >= next_cycle) {
            next_cycle = now + 2.0;
            changed |= o.by_key_lists();
            o.refresh_alive();
            full_running = now >= next_full;
            pending = full_running ? o.scan_full() : o.scan_near();
            cursor = 0;
            found_in_scan = 0;
            scanning = true;
        }
        for (int i = 0; i < 64 && cursor < pending.size(); ++i)
            if (o.add(pending[cursor++], "scan")) { ++found_in_scan; changed = true; }
        if (scanning && cursor >= pending.size()) {
            scanning = false;
            if (full_running) next_full = found_in_scan ? 0 : now + 30.0;
        }
        return changed;
    }
};

// ---------------------------------------------------------------- tracking spaces
// The driver's fingertips are in SteamVR's raw space; ComputeOverlayIntersection and SetOverlayTransformAbsolute
// work in Standing (device test 2026-12-14: with RawAndUncalibrated every intersection missed, the panel sat
// ~1.2 m above the raw fingertip). touchd keeps raw space inside and converts at those two calls.
struct RawToStanding {
    float r[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
    V3 t{0, 0, 0};
    void set(const vr::HmdMatrix34_t& m) {
        for (int i = 0; i < 3; ++i)
            for (int j = 0; j < 3; ++j) r[i][j] = m.m[i][j];
        t = {m.m[0][3], m.m[1][3], m.m[2][3]};
    }
    V3 dir(V3 v) const {
        return {r[0][0] * v.x + r[0][1] * v.y + r[0][2] * v.z, r[1][0] * v.x + r[1][1] * v.y + r[1][2] * v.z,
                r[2][0] * v.x + r[2][1] * v.y + r[2][2] * v.z};
    }
    V3 point(V3 v) const { return dir(v) + t; }
    V3 inv_dir(V3 v) const {  // R^T v
        return {r[0][0] * v.x + r[1][0] * v.y + r[2][0] * v.z, r[0][1] * v.x + r[1][1] * v.y + r[2][1] * v.z,
                r[0][2] * v.x + r[1][2] * v.y + r[2][2] * v.z};
    }
    V3 inv_point(V3 v) const { return inv_dir(v - t); }
};
RawToStanding g_r2s;
void refresh_r2s(vr::IVRSystem* sys) {
    if (sys) g_r2s.set(sys->GetRawZeroPoseToStandingAbsoluteTrackingPose());
}

// ---------------------------------------------------------------- intersection
Hit intersect(vr::IVROverlay* ov, vr::VROverlayHandle_t h, V3 origin, V3 dir) {
    vr::VROverlayIntersectionParams_t p{};
    p.vSource = tv(g_r2s.point(origin));
    p.vDirection = tv(g_r2s.dir(dir));
    p.eOrigin = vr::TrackingUniverseStanding;
    vr::VROverlayIntersectionResults_t r{};
    if (!ov->ComputeOverlayIntersection(h, &p, &r)) return {};
    return geom::make_hit(g_r2s.inv_point(hv(r.vPoint)), g_r2s.inv_dir(hv(r.vNormal)), r.vUVs.v[0], r.vUVs.v[1],
                          r.fDistance, origin);
}

// ---------------------------------------------------------------- the dot
struct Dot {
    vr::VROverlayHandle_t h = 0;
    bool shown = false;
    int color = -1;
    bool has_pose = false;
    geom::DotMatrix last_m{};
    float last_w = 0;
};

bool make_dot(vr::IVROverlay* ov, const char* key, const char* name, const std::string& png, Dot& d) {
    d = Dot{};
    if (ov->CreateOverlay(key, name, &d.h) != vr::VROverlayError_None || !d.h) { d.h = 0; return false; }
    if (!png.empty() && ov->SetOverlayFromFile(d.h, png.c_str()) != vr::VROverlayError_None)
        std::fprintf(stderr, "touchd: can't load %s\n", png.c_str());
    ov->SetOverlayInputMethod(d.h, vr::VROverlayInputMethod_None);  // never a laser target
    ov->SetOverlayWidthInMeters(d.h, 0.01f);
    ov->SetOverlaySortOrder(d.h, 1u << 30);
    return true;
}

// Only talks to SteamVR when something changed by more than a fraction of a millimetre / colour class.
void place_dot(vr::IVROverlay* ov, Dot& d, V3 point, V3 n, V3 up, float depth, uint32_t state) {
    const geom::DotMatrix dm = geom::dot_matrix(point, n, up);
    const float w = geom::dot_width(depth);
    bool moved = !d.has_pose;
    for (int r = 0; r < 3 && !moved; ++r)
        for (int c = 0; c < 4; ++c)
            if (std::fabs(dm.m[r][c] - d.last_m.m[r][c]) > 3e-4f) { moved = true; break; }
    if (moved) {
        vr::HmdMatrix34_t m{};  // raw -> Standing: rotate the axes, move the origin
        for (int c = 0; c < 3; ++c) {
            const V3 a = g_r2s.dir(V3{dm.m[0][c], dm.m[1][c], dm.m[2][c]});
            m.m[0][c] = a.x; m.m[1][c] = a.y; m.m[2][c] = a.z;
        }
        const V3 o = g_r2s.point(V3{dm.m[0][3], dm.m[1][3], dm.m[2][3]});
        m.m[0][3] = o.x; m.m[1][3] = o.y; m.m[2][3] = o.z;
        ov->SetOverlayTransformAbsolute(d.h, vr::TrackingUniverseStanding, &m);
        d.last_m = dm;
        d.has_pose = true;
    }
    if (!d.has_pose || std::fabs(w - d.last_w) > 3e-4f) {
        ov->SetOverlayWidthInMeters(d.h, w);
        d.last_w = w;
    }
    const geom::DotStyle st = geom::dot_style(state);
    if (st.cls != d.color) {
        d.color = st.cls;
        ov->SetOverlayColor(d.h, st.r, st.g, st.b);
        ov->SetOverlayAlpha(d.h, st.a);
    }
    if (!d.shown) { ov->ShowOverlay(d.h); d.shown = true; }
}
void hide_dot(vr::IVROverlay* ov, Dot& d) {
    if (d.shown) { ov->HideOverlay(d.h); d.shown = false; }
    d.has_pose = false;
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
    for (auto h : ovs.scan_full()) ovs.add(h, "scan");
    ovs.refresh_alive();
    ovs.refresh_visible();

    refresh_r2s(sys);
    {
        vr::HmdMatrix34_t m = sys->GetRawZeroPoseToStandingAbsoluteTrackingPose();
        std::printf("raw_to_standing");
        print_matrix(m);
        std::printf("\n");
    }
    // HMD ray: from the head position along its forward (-Z) in raw tracking space.
    vr::TrackedDevicePose_t pose[1];
    sys->GetDeviceToAbsoluteTrackingPose(vr::TrackingUniverseRawAndUncalibrated, 0, pose, 1);
    const bool pose_ok = pose[0].bPoseIsValid;
    V3 origin, dir{0, 0, -1};
    if (pose_ok) {
        const auto& m = pose[0].mDeviceToAbsoluteTracking.m;
        origin = {m[0][3], m[1][3], m[2][3]};
        dir = normalized(V3{-m[0][2], -m[1][2], -m[2][2]});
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

namespace {

enum class SessionEnd { Stop, Quit, Lost, Failed };

// One SteamVR session: create the dots, run the loop until stop / SteamVR quits / the connection is lost, tear down.
SessionEnd run_session(vr::IVRSystem* sys, const geom::Config& cfg, const std::string& png, bool verbose, Overlays& ovs,
                       touch::TipsShm& tips_shm, touch::PlanesShm& planes_shm) {
    vr::IVROverlay* ov = vr::VROverlay();
    if (!ov) return SessionEnd::Failed;
    ovs.begin_session(ov);
    Dot dots[2];  // index = hand: 0 left, 1 right (same as the shm arrays)
    if (!make_dot(ov, "fht.touchd.dot.left", "touchd dot L", png, dots[0]) ||
        !make_dot(ov, "fht.touchd.dot.right", "touchd dot R", png, dots[1])) {
        std::fprintf(stderr, "touchd: CreateOverlay failed\n");
        for (auto& d : dots) if (d.h) ov->DestroyOverlay(d.h);
        return SessionEnd::Failed;
    }
    for (auto& d : dots) ovs.own.insert(d.h);
    ovs.anchor = dots[0].h;
    Discovery disc(ovs);

    struct HandState {
        bool has_n = false;
        V3 last_n, up, up_n;
        bool has_up = false, up_computed = false;
        double up_t = 0;
        uint32_t ov_idx = ~0u;
        bool was_valid = false;
        uint64_t hits = 0, hits_last = 0;
    } hs[2];
    touch::Planes planes{};
    planes.magic = touch::kPlanesMagic;
    const auto period = std::chrono::duration<double>(1.0 / cfg.hz);
    auto next = std::chrono::steady_clock::now();
    double t_status = touch::now_s() + 10, t_last = touch::now_s(), next_vis = 0;
    uint64_t loops = 0;
    bool tips_active = false;
    int dead_checks = 0;
    double next_alive_check = touch::now_s() + 2;
    SessionEnd end = SessionEnd::Stop;

    double next_r2s = 0;
    while (!g_stop) {
        const double now = touch::now_s();
        if (now >= next_r2s) {  // raw -> Standing changes on a recenter / room setup
            refresh_r2s(sys);
            next_r2s = now + 0.5;
        }
        disc.tick(now);
        if (now >= next_alive_check) {  // our own overlay must still answer, else SteamVR is gone without a Quit event
            next_alive_check = now + 2;
            dead_checks = ovs.key_of(dots[0].h).empty() ? dead_checks + 1 : 0;
            if (dead_checks >= 3) { end = SessionEnd::Lost; break; }
        }
        if (now >= next_vis) {  // visibility: faster while a finger could be touching
            ovs.refresh_visible();
            next_vis = now + (tips_active ? 0.25 : 1.0);
        }

        touch::Tips tips{};
        const bool have_tips = tips_shm.read(tips) && tips.magic == touch::kTipsMagic;
        tips_active = false;
        for (int hand = 0; hand < 2; ++hand) {
            touch::PlaneHand& out = planes.hand[hand];
            out = touch::PlaneHand{};  // flags = 0: not valid, unless set below
            out.t = now;
            HandState& s = hs[hand];
            bool valid = false;
            const touch::TipHand& th = tips.hand[hand];
            constexpr uint32_t need = touch::kTipTracked | touch::kTipExtended | touch::kTipEnabled;
            if (have_tips && (th.flags & need) == need && std::fabs(now - th.t) < 0.2) {
                const V3 tip = from3(th.tip), d = normalized(from3(th.dir));
                geom::Best best;
                if (touch::finite(tip) && touch::finite(d) && touch::length(d) > 0.5f) {
                    tips_active = true;
                    for (size_t i = 0; i < ovs.list.size(); ++i) {
                        const Ov& o = ovs.list[i];
                        if (!o.alive || !o.visible) continue;  // invisible overlays cost nothing
                        const V3 org = tip - d * 0.15f;
                        const bool got = geom::consider(best, i, intersect(ov, o.h, org, d), tip, org, d);
                        if (!got && s.has_n && s.ov_idx == i) {  // the tracked panel: retry along its normal
                            const V3 o2 = tip + s.last_n * 0.15f, d2 = s.last_n * -1.f;
                            geom::consider(best, i, intersect(ov, o.h, o2, d2), tip, o2, d2);
                        }
                    }
                }
                if (best.ok) {
                    valid = true;
                    ++s.hits;
                    const V3 n = best.hit.normal;
                    const bool refresh = !s.up_computed || s.ov_idx != best.idx ||
                                         now - s.up_t > (s.has_up ? 0.25 : 1.0) || dot(n, s.up_n) < 0.9998f;
                    if (refresh) {
                        V3 up;
                        auto probe = [&](V3 o, V3 dd) { return intersect(ov, ovs.list[best.idx].h, o, dd); };
                        if (geom::uv_up(probe, best.hit, best.org, best.dir, cfg.v_sign, up)) {
                            s.up = up;
                            s.has_up = true;
                        } else {
                            s.up = geom::world_up_on_plane(n);
                            s.has_up = false;
                        }
                        s.up_computed = true;
                        s.up_n = n;
                        s.up_t = now;
                    }
                    const V3 up = geom::reproject_up(s.up, n);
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
                    if (cfg.dot && geom::dot_visible(th.state, best.depth))
                        place_dot(ov, dots[hand], best.hit.point, n, up, best.depth, th.state);
                    else
                        hide_dot(ov, dots[hand]);
                }
            }
            if (!valid) {
                if (verbose && s.was_valid) std::fprintf(stderr, "touchd: hand %d -> no panel\n", hand);
                s.ov_idx = ~0u;
                s.has_n = false;
                s.up_computed = false;
                hide_dot(ov, dots[hand]);
            }
            s.was_valid = valid;
        }
        planes_shm.write(planes);
        ++loops;

        vr::VREvent_t ev;
        while (sys->PollNextEvent(&ev, sizeof ev)) {
            if (ev.eventType == vr::VREvent_Quit) {
                sys->AcknowledgeQuit_Exiting();  // we're leaving: don't make SteamVR wait for its timeout
                end = SessionEnd::Quit;
            } else if (ev.eventType == vr::VREvent_DriverRequestedQuit) {
                end = SessionEnd::Quit;
            }
        }
        if (end != SessionEnd::Stop) break;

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

    // Close gently: hide, let the compositor drop the layers, then destroy.
    if (end != SessionEnd::Lost) {
        for (auto& d : dots) ov->HideOverlay(d.h);
        std::this_thread::sleep_for(std::chrono::milliseconds(150));
        for (auto& d : dots) ov->DestroyOverlay(d.h);
        std::this_thread::sleep_for(std::chrono::milliseconds(150));
    }
    return end;
}

int run_probe(const geom::Config& cfg, const std::string& png, int watch) {
    vr::EVRInitError err = vr::VRInitError_None;
    vr::IVRSystem* sys = vr::VR_Init(&err, vr::VRApplication_Overlay);
    if (!sys) {
        std::fprintf(stderr, "touchd: VR_Init failed: %s\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
        return 2;
    }
    vr::IVROverlay* ov = vr::VROverlay();
    Overlays ovs(cfg);
    ovs.begin_session(ov);
    Dot probe;
    if (!ov || !make_dot(ov, "fht.touchd.probe", "touchd probe", png, probe)) {
        std::fprintf(stderr, "touchd: CreateOverlay failed\n");
        vr::VR_Shutdown();
        return 3;
    }
    ovs.own.insert(probe.h);
    ovs.anchor = probe.h;
    for (int i = 0; i <= watch && !g_stop; ++i) {
        if (watch) std::printf("--- t=%d\n", i);
        list_once(sys, ovs);
        if (i < watch) interruptible_sleep(1.0);
    }
    ov->HideOverlay(probe.h);
    std::this_thread::sleep_for(std::chrono::milliseconds(150));
    ov->DestroyOverlay(probe.h);
    std::this_thread::sleep_for(std::chrono::milliseconds(150));
    vr::VR_Shutdown();
    return 0;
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
    const geom::Config cfg = load_config();
    struct sigaction sa {};
    sa.sa_handler = on_signal;  // no SA_RESTART: a signal interrupts sleeps
    sigaction(SIGINT, &sa, nullptr);
    sigaction(SIGTERM, &sa, nullptr);
    const std::string png = write_dot_png();
    if (png.empty()) std::fprintf(stderr, "touchd: can't write the dot picture, dots will be blank\n");

    if (list) return run_probe(cfg, png, watch);

    touch::TipsShm tips_shm(touch::kTipsPath);
    touch::PlanesShm planes_shm(touch::kPlanesPath);
    if (!planes_shm.open_writer()) std::fprintf(stderr, "touchd: can't open %s for writing\n", touch::kPlanesPath);
    touch::Planes none{};
    none.magic = touch::kPlanesMagic;
    Overlays ovs(cfg);
    vr::EVRInitError last_err = vr::VRInitError_None;
    double last_log = 0;
    while (!g_stop) {
        planes_shm.write(none);  // while SteamVR isn't up the driver sees no panel (and a fresh file after a restart)
        vr::EVRInitError err = vr::VRInitError_None;
        vr::IVRSystem* sys = vr::VR_Init(&err, vr::VRApplication_Overlay);
        if (!sys) {
            const double now = touch::now_s();
            if (err != last_err || now - last_log > 30) {
                std::fprintf(stderr, "touchd: waiting for SteamVR (VR_Init: %s)\n", vr::VR_GetVRInitErrorAsEnglishDescription(err));
                last_err = err;
                last_log = now;
            }
            interruptible_sleep(3.0);
            continue;
        }
        last_err = vr::VRInitError_None;
        std::fprintf(stderr, "touchd: connected to SteamVR\n");
        const SessionEnd end = run_session(sys, cfg, png, verbose, ovs, tips_shm, planes_shm);
        vr::VR_Shutdown();
        if (end == SessionEnd::Stop) break;
        std::fprintf(stderr, "touchd: SteamVR %s, reconnecting\n",
                     end == SessionEnd::Quit ? "is quitting" : end == SessionEnd::Lost ? "connection lost" : "session failed");
        interruptible_sleep(3.0);
    }
    planes_shm.write(none);
    return 0;
}
