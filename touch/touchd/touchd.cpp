// touchd: the OpenVR overlay helper of hand touch (see touch/DESIGN.md).
//
// Reads the index fingertips the UmeFrame driver publishes (/dev/shm/fht-touch-tips), finds the SteamVR
// panel (any overlay: dashboard, browser window, keyboard, ...) under each fingertip with
// IVROverlay::ComputeOverlayIntersection, and publishes that panel's plane (/dev/shm/fht-touch-planes).
// It also shows a small dot on the panel while hovering (the approach cue, shrinking as the finger closes in); once pressing, SteamVR's own cursor marks the spot.
// The maths lives in touch_geom.h (unit-tested); this file is the OpenVR glue.
//
//   touchd                         run (60 Hz); status on stderr every 10 s
//   touchd --verbose               ... and print every plane change
//   touchd --duration S            exit cleanly (dots hidden and destroyed, planes zeroed) after S seconds
//   touchd --record FILE           write one CSV line per tick (header row first, flushed every second)
//   touchd --list [--watch N]      probe: list the overlays found by key and whether intersection works, then exit
//                                  (--watch N repeats every second for N seconds; exit 2 if SteamVR isn't running)
//
// Config ~/.config/fht-touch/touchd.conf, "key = value" lines, '#' comments:
//   overlays = key1,key2   extra overlay keys to track
//   exclude  = key3,key4   overlay keys never to touch
//   candidates = 0|1       use the built-in guess list of keys (default 1)
//   dot = 0|1              show the fingertip dot (default 1)
//   v_sign = 1|-1          1: vUVs.v grows toward the top of the panel; -1 if "up" is flipped
//   hz = 60
//   ipc_budget = 300       IVROverlay/IVRSystem calls per second; used up -> no intersections / dot updates until the
//                          next second (logged once a minute)
//   pinch_only = key[@u0/v0/u1/v1],...   (beta 6) spots where a pinch may grab but a finger may not press (window
//                          handles); key may end in '*'; the uv box is OpenVR's (v from the bottom)
//   margin_m = 0.12        (beta 6) the plane reaches this far past a panel's edge, pinch-only there; 0 = off
//   hold_max_s = 60        (beta 6) a press / scroll / hold / grab keeps its plane until it ends, at most this long
//   log = PATH|off         (beta 6) compositor log to learn new overlay keys from (default
//                          ~/.local/share/Steam/logs/vrcompositor.txt)
//
// Lifecycle (run mode): touchd never exits because SteamVR is missing. It retries VR_Init every 3 s (quietly,
// one log line per distinct error and one per 30 s), and when SteamVR quits (VREvent_Quit /
// DriverRequestedQuit, or our own overlay handle stops answering) it tears down, publishes "no panel" and goes
// back to retrying. Exit codes: 0 after SIGINT/SIGTERM; 1 usage; 2 --list without SteamVR. So systemd's
// Restart=on-failure never has to cycle it. While SteamVR isn't up, planes are published invalid.
//
// Overlays are found by KEY only (FindOverlay on the key list, every 2 s; system.systemui first). Never scan
// handles: on the device a scan of ~30k handles (7,000 IPC calls/s) starved the headset's head tracking.
// Steam's popups get a new key on every open (valve.steam.gamepadui.barpopup.<id>, .frame.menu.<id>): touchd reads
// those keys from the compositor log as it grows (a local file, no IPC) and looks each new one up once.
// Trolli Tools mode (/dev/shm/trolli-mode): Hand or Gaze -> touchd idles (dots hidden, invalid planes at 10 Hz);
// Touch or no mode file -> it runs.
//
// Safety, learned on the device: never SetOverlayRaw (crashed vrcompositor). The dot picture is written to a
// file (atomically, absolute path) and loaded with SetOverlayFromFile. Teardown: hide, destroy, VR_Shutdown.
#include <openvr.h>

#include "../../gaze/umeframe/trolli_mode.h"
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
#include <memory>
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

geom::IpcBudget g_ipc;       // every IVROverlay / IVRSystem call is counted here
double g_deadline = 0;       // --duration: touch::now_s() at which to stop (0: never)
FILE* g_record = nullptr;    // --record
bool should_stop() { return g_stop || (g_deadline > 0 && touch::now_s() >= g_deadline); }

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
    for (int i = 0; i < int(s * 10) && !should_stop(); ++i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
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

// Overlay keys seen on the user's Frame (device list 2026-12-14): system.systemui (Steam menu), valve.steam.gamepadui.bar
// (the Steam bar: Room View, Steam button), and desktop windows from gamescope as gamescope.gamescope-0.window.<N>
// (DashboardTab; their .layerK subviews are skipped). No handle scanning: it starved head tracking (beta 2).
// Test 7 log grep (2026-12-14) added Steam's gamepadui overlays: main (library, store ...), floatingfooter (the bar under a
// window: Show Keyboard, Float in World, View in Theater, More Options, Close), keyboard, notifications, volumelevel; and
// Full Keyboard for Steam Frame (TaiKeid, src/vr.cpp: org.framekeyboard.panel, .resizer.0/1, .curve-bar.0/1).
const char* const kCandidateKeys[] = {
    "system.systemui", "valve.steam.gamepadui.bar", "valve.steam.gamepadui.floatingfooter",
    "valve.steam.gamepadui.main", "valve.steam.gamepadui.keyboard", "system.keyboard", "valve.steam.keyboard",
    "org.framekeyboard.panel", "org.framekeyboard.resizer.0", "org.framekeyboard.resizer.1",
    "org.framekeyboard.curve-bar.0", "org.framekeyboard.curve-bar.1",
    "valve.steam.gamepadui.notifications", "valve.steam.gamepadui.volumelevel",
    "system.vrwebhelper.controllerbinding",
};
constexpr int kGamescopeWindows = 128;  // gamescope.gamescope-0.window.0 .. 127, looked up every 5th cycle (10 s)

// Never touch targets: our own overlays and UmeFrame's hand view (it sits on the hand, so the finger always "hit" it:
// beta 2's touches far from any panel), the laser cursor, and overlays that follow a device or another overlay.
bool excluded_key(const std::string& k) {
    return k.rfind("fht.", 0) == 0 || k == "system.pointer" || k.find(".layer") != std::string::npos;
}
// Subviews are no longer excluded by type (beta 6: Steam's menus might be subviews); gamescope's window layers are
// still skipped by key (".layer").
bool excluded_type(vr::VROverlayTransformType t) {
    return t == vr::VROverlayTransform_Cursor || t == vr::VROverlayTransform_TrackedDeviceRelative ||
           t == vr::VROverlayTransform_TrackedComponent;
}
FILE* g_keys_file = nullptr;  // --record FILE: FILE.keys gets "index,key,name,via,transform" for every overlay found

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

    explicit Overlays(const geom::Config& c) : cfg(c) {}

    // New SteamVR session: handles from the old one are void, the indices are kept.
    void begin_session(vr::IVROverlay* o) {
        ov = o;
        index.clear(); own.clear(); skip.clear();
        for (auto& e : list) { e.h = 0; e.alive = false; e.visible = false; }
    }

    std::string text_of(vr::VROverlayHandle_t h, bool name) {
        char buf[256] = {};  // > k_unVROverlayMaxKeyLength / MaxNameLength (128)
        vr::EVROverlayError e = vr::VROverlayError_None;
        g_ipc.count();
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
        if (key.empty()) return false;  // not an overlay (or gone): not remembered
        vr::VROverlayTransformType tt = vr::VROverlayTransform_Invalid;
        g_ipc.count();
        ov->GetOverlayTransformType(h, &tt);
        if (cfg.exclude.count(key) || excluded_key(key) || excluded_type(tt)) {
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
        // Always logged (test 7 had no way to tell which overlay an index was).
        std::fprintf(stderr, "touchd: overlay %zu = %s \"%s\" (%s, transform %d)\n", i, key.c_str(), list[i].name.c_str(),
                     via, int(tt));
        if (g_keys_file) {
            std::fprintf(g_keys_file, "%zu,%s,\"%s\",%s,%d\n", i, key.c_str(), list[i].name.c_str(), via, int(tt));
            std::fflush(g_keys_file);
        }
        return true;
    }
    // The keys to look for: the built-in candidates (system.systemui first) if enabled, then the configured ones.
    std::vector<std::string> key_list() const {
        std::vector<std::string> keys;
        auto push = [&](const std::string& k) {
            if (std::find(keys.begin(), keys.end(), k) == keys.end()) keys.push_back(k);
        };
        if (cfg.use_candidates)
            for (const char* k : kCandidateKeys) push(k);
        for (const auto& k : cfg.extra_keys) push(k);
        return keys;
    }
    // Discovery: FindOverlay per key (one IPC each, skipped for keys known to be alive). Returns true when something new appeared.
    int key_cycle = 0;
    bool by_key_lists() {
        bool found = false;
        std::vector<std::string> keys = key_list();
        if (key_cycle++ % 5 == 0)  // desktop windows: every 5th cycle
            for (int n = 0; n < kGamescopeWindows; ++n) keys.push_back("gamescope.gamescope-0.window." + std::to_string(n));
        for (const auto& k : keys) {
            auto it = by_key.find(k);
            if (it != by_key.end() && list[it->second].alive) continue;  // known and alive: no IPC
            vr::VROverlayHandle_t h = 0;
            g_ipc.count();
            if (ov->FindOverlay(k.c_str(), &h) == vr::VROverlayError_None && h)
                found |= add(h, cfg.extra_keys.count(k) ? "config" : "candidate");
        }
        return found;
    }
    // Keys learned from the compositor log (beta 6): each looked up once when first seen (and again if seen again in a
    // later line, e.g. reopened), at most kLogLookups per cycle; the rest wait for the next cycle.
    std::vector<std::string> log_queue;
    static constexpr size_t kLogLookups = 24;
    void queue_log_key(const std::string& k) {
        if (excluded_key(k) || cfg.exclude.count(k)) return;
        auto it = by_key.find(k);
        if (it != by_key.end() && list[it->second].alive) return;
        if (std::find(log_queue.begin(), log_queue.end(), k) == log_queue.end()) log_queue.push_back(k);
        if (log_queue.size() > 256) log_queue.erase(log_queue.begin());  // oldest first: they are likely gone
    }
    bool by_log_queue() {
        bool found = false;
        size_t n = 0;
        // Newest first: a popup that was just opened is the one the finger is going for.
        while (!log_queue.empty() && n < kLogLookups && !g_ipc.exhausted()) {
            const std::string k = log_queue.back();
            log_queue.pop_back();
            ++n;
            vr::VROverlayHandle_t h = 0;
            g_ipc.count();
            if (ov->FindOverlay(k.c_str(), &h) == vr::VROverlayError_None && h) found |= add(h, "log");
        }
        return found;
    }
    // Liveness: one IPC per overlay (a destroyed overlay's key is gone).
    void refresh_alive() {
        for (auto& o : list) {
            if (!o.h || !o.alive) continue;  // a dead overlay costs nothing until FindOverlay finds its key again
            if (key_of(o.h).empty()) {
                o.alive = false;
                o.visible = false;
                index.erase(o.h);
                o.h = 0;
            }
        }
    }
    // Visibility: one IPC per alive overlay.
    void refresh_visible() {
        for (auto& o : list) {
            if (o.alive) g_ipc.count();
            o.visible = o.alive && ov->IsOverlayVisible(o.h);
        }
    }
    size_t alive_count() const {
        size_t n = 0;
        for (auto& o : list) n += o.alive;
        return n;
    }
};

// Discovery for the run loop: every 2 s, FindOverlay on the key list, then liveness (one GetOverlayKey per known
// overlay). No handle scanning.
std::string default_log_path() {
    const char* home = std::getenv("HOME");
    return std::string(home ? home : "") + "/.local/share/Steam/logs/vrcompositor.txt";
}
struct Discovery {
    Overlays& o;
    double next_cycle = 0, next_log = 0;
    std::unique_ptr<geom::LogTail> tail;
    explicit Discovery(Overlays& ov) : o(ov) {
        const std::string path = o.cfg.log_path.empty() ? default_log_path() : o.cfg.log_path;
        if (path != "off") tail.reset(new geom::LogTail(path, 256 * 1024));
    }
    // Returns true when a new overlay appeared.
    bool tick(double now) {
        bool changed = false;
        if (tail && now >= next_log) {  // the log: 4 Hz (a popup is found within ~0.3 s of opening)
            next_log = now + 0.25;
            for (const auto& line : tail->poll())
                for (const auto& k : geom::keys_in_line(line, geom::log_key_prefixes())) o.queue_log_key(k);
            changed |= o.by_log_queue();
        }
        if (now < next_cycle) return changed;
        next_cycle = now + 2.0;
        changed |= o.by_key_lists();
        o.refresh_alive();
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
    if (!sys) return;
    g_ipc.count();
    g_r2s.set(sys->GetRawZeroPoseToStandingAbsoluteTrackingPose());
}

// ---------------------------------------------------------------- intersection
Hit intersect(vr::IVROverlay* ov, vr::VROverlayHandle_t h, V3 origin, V3 dir) {
    vr::VROverlayIntersectionParams_t p{};
    p.vSource = tv(g_r2s.point(origin));
    p.vDirection = tv(g_r2s.dir(dir));
    p.eOrigin = vr::TrackingUniverseStanding;
    vr::VROverlayIntersectionResults_t r{};
    g_ipc.count();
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
    g_ipc.count(5);  // create, from file, input method, width, sort order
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
        g_ipc.count();
        ov->SetOverlayTransformAbsolute(d.h, vr::TrackingUniverseStanding, &m);
        d.last_m = dm;
        d.has_pose = true;
    }
    if (!d.has_pose || std::fabs(w - d.last_w) > 3e-4f) {
        g_ipc.count();
        ov->SetOverlayWidthInMeters(d.h, w);
        d.last_w = w;
    }
    const geom::DotStyle st = geom::dot_style(state);
    if (st.cls != d.color) {
        d.color = st.cls;
        g_ipc.count(2);
        ov->SetOverlayColor(d.h, st.r, st.g, st.b);
        ov->SetOverlayAlpha(d.h, st.a);
    }
    if (!d.shown) { g_ipc.count(); ov->ShowOverlay(d.h); d.shown = true; }
}
void hide_dot(vr::IVROverlay* ov, Dot& d) {
    if (d.shown) { g_ipc.count(); ov->HideOverlay(d.h); d.shown = false; }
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
    // Keys from the compositor log too (beta 6): Steam's popups, menus and anything else it logged.
    static std::unique_ptr<geom::LogTail> tail;
    if (!tail) {
        const std::string path = ovs.cfg.log_path.empty() ? default_log_path() : ovs.cfg.log_path;
        if (path != "off") tail.reset(new geom::LogTail(path, 512 * 1024));
    }
    if (tail)
        for (const auto& line : tail->poll())
            for (const auto& k : geom::keys_in_line(line, geom::log_key_prefixes())) ovs.queue_log_key(k);
    for (int i = 0; i < 3 && !ovs.log_queue.empty(); ++i) ovs.by_log_queue();  // newest 72 keys per call at most
    ovs.by_key_lists();
    ovs.refresh_alive();
    ovs.refresh_visible();

    refresh_r2s(sys);
    {
        g_ipc.count();
        vr::HmdMatrix34_t m = sys->GetRawZeroPoseToStandingAbsoluteTrackingPose();
        std::printf("raw_to_standing");
        print_matrix(m);
        std::printf("\n");
    }
    // HMD ray: from the head position along its forward (-Z) in raw tracking space.
    vr::TrackedDevicePose_t pose[1];
    g_ipc.count();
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
        g_ipc.count(5);  // transform type, width, texture size, transform (approx.)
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

const char* mode_name(trolli::Mode m) {
    switch (m) {
        case trolli::Mode::Hand: return "hand";
        case trolli::Mode::Gaze: return "gaze";
        case trolli::Mode::Touch: return "touch";
        case trolli::Mode::GazeTouch: return "gaze+touch";
        default: return "unknown";
    }
}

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
    Discovery disc(ovs);

    struct HandState {
        bool has_n = false;
        V3 last_n, up, up_n;
        bool has_up = false, up_computed = false;
        double up_t = 0, dot_t = 0;
        uint32_t ov_idx = ~0u;
        bool was_valid = false;
        // (beta 6) Held plane: while the driver is in a press / scroll / hold / grab, the plane it started on is
        // published unchanged (no panel switch, no loss past an edge or behind a panel).
        bool held = false;
        double held_t0 = 0;
        uint32_t held_idx = 0;
        V3 held_point, held_n, held_up;
        // (beta 6) Edge margin: the last point the finger was over the tracked panel.
        bool has_anchor = false;
        V3 anchor;
        // What was published last tick (the hold starts from it).
        bool pub_valid = false;
        uint32_t pub_idx = 0;
        V3 pub_point, pub_n, pub_up;
        uint64_t hits = 0, hits_last = 0;
    } hs[2];
    touch::Planes planes{};
    planes.magic = touch::kPlanesMagic;
    trolli::ModeReader mode_reader;
    const auto period = std::chrono::duration<double>(1.0 / cfg.hz);
    const auto idle_period = std::chrono::duration<double>(0.1);
    auto next = std::chrono::steady_clock::now();
    double t_status = touch::now_s() + 10, t_last = touch::now_s(), next_vis = 0, next_events = 0, next_flush = 0;
    uint64_t loops = 0, skipped = 0;
    bool was_idle = false;
    int dead_checks = 0;
    double next_alive_check = touch::now_s() + 2;
    SessionEnd end = SessionEnd::Stop;

    double next_r2s = 0;
    while (!should_stop()) {
        const double now = touch::now_s();
        g_ipc.tick(now);
        const trolli::Mode mode = mode_reader.mode();
        const bool idle = mode != trolli::Mode::Unknown && !trolli::touch_on(mode);  // runs in Touch and GazeTouch
        if (!idle) {
            if (now >= next_r2s) {  // raw -> Standing changes on a recenter / room setup
                refresh_r2s(sys);
                next_r2s = now + 0.5;
            }
            disc.tick(now);
        }
        if (now >= next_alive_check) {  // our own overlay must still answer, else SteamVR is gone without a Quit event
            next_alive_check = now + 2;
            dead_checks = ovs.key_of(dots[0].h).empty() ? dead_checks + 1 : 0;
            if (dead_checks >= 3) { end = SessionEnd::Lost; break; }
        }
        if (!idle && now >= next_vis) {  // visibility, 2 Hz at most
            ovs.refresh_visible();
            next_vis = now + 0.5;
        }
        if (idle != was_idle) {
            std::fprintf(stderr, "touchd: mode %s, %s\n", mode_name(mode), idle ? "idle" : "running");
            was_idle = idle;
        }

        geom::RecordHand rec[2];
        const bool over_budget = !idle && g_ipc.exhausted();
        if (over_budget) {
            ++skipped;
            if (g_ipc.should_log(now))
                std::fprintf(stderr, "touchd: IPC budget (%d calls/s) used up, skipping intersections for the rest of the second (%llu ticks skipped so far)\n",
                             g_ipc.limit(), (unsigned long long)skipped);
        }
        touch::Tips tips{};
        const bool have_tips = !idle && tips_shm.read(tips) && tips.magic == touch::kTipsMagic;
        for (int hand = 0; hand < 2; ++hand) {
            touch::PlaneHand& out = planes.hand[hand];
            out = touch::PlaneHand{};  // flags = 0: not valid, unless set below
            out.t = now;
            HandState& s = hs[hand];
            bool valid = false;
            const touch::TipHand& th = tips.hand[hand];
            geom::RecordHand& rh = rec[hand];
            if (have_tips) {
                rh.flags = th.flags;
                rh.state = th.state;
                rh.tip = from3(th.tip);
                rh.dir = from3(th.dir);
                rh.driver_depth = th.depth;
            }
            if (idle) {
                hide_dot(ov, dots[hand]);
                s.has_n = false;
                s.up_computed = false;
                s.ov_idx = ~0u;
                s.was_valid = false;
                s.held = false;
                s.has_anchor = false;
                s.pub_valid = false;
                continue;
            }
            // (beta 6) Held plane: needs no IPC, so it goes before the budget check.
            {
                const bool want_hold = have_tips && geom::held_state(th.state) && (th.flags & touch::kTipTracked) &&
                                       std::fabs(now - th.t) < 0.5;
                if (want_hold && !s.held && s.pub_valid) {
                    s.held = true;
                    s.held_t0 = now;
                    s.held_idx = s.pub_idx;
                    s.held_point = s.pub_point;
                    s.held_n = s.pub_n;
                    s.held_up = s.pub_up;
                    if (verbose) std::fprintf(stderr, "touchd: hand %d holds overlay %u\n", hand, s.held_idx);
                }
                if (s.held && (!want_hold || now - s.held_t0 > cfg.hold_max_s)) {
                    if (verbose) std::fprintf(stderr, "touchd: hand %d lets go of overlay %u\n", hand, s.held_idx);
                    s.held = false;
                }
                if (s.held) {
                    const V3 tip = from3(th.tip);
                    const V3 proj = touch::finite(tip) ? tip - s.held_n * touch::dot(tip - s.held_point, s.held_n) : s.held_point;
                    out.flags = touch::kPlaneValid | touch::kPlaneHeld;
                    out.overlay = s.held_idx;
                    to3(out.point, proj);
                    to3(out.normal, s.held_n);
                    to3(out.up, s.held_up);
                    rh.hit = true;
                    rh.plane_flags = out.flags;
                    rh.overlay = int(s.held_idx);
                    rh.point = proj;
                    rh.normal = s.held_n;
                    rh.depth = touch::finite(tip) ? touch::dot(tip - s.held_point, s.held_n) : NAN;
                    hide_dot(ov, dots[hand]);
                    s.was_valid = true;
                    continue;  // pub_* stays the plane the hold started from
                }
            }
            if (over_budget) {  // no intersections, no dot updates: this second's planes are invalid
                s.was_valid = false;
                continue;
            }
            // The panel is looked up for a pointing finger or, for a grab (beta 5), a pinching hand (a pinch is not extended).
            constexpr uint32_t need = touch::kTipTracked | touch::kTipEnabled;
            const bool pointing = (th.flags & touch::kTipExtended) != 0 || (th.flags & touch::kTipPinch) != 0;
            if (have_tips && (th.flags & need) == need && pointing && std::fabs(now - th.t) < 0.2) {
                const V3 tip = from3(th.tip), d = normalized(from3(th.dir));
                geom::Best best;
                if (touch::finite(tip) && touch::finite(d) && touch::length(d) > 0.5f) {
                    for (size_t i = 0; i < ovs.list.size(); ++i) {
                        const Ov& o = ovs.list[i];
                        if (!o.alive || !o.visible) continue;  // only visible overlays are intersected
                        // While a panel is tracked, the others are only checked every 4th tick (15 Hz): a finger
                        // rarely jumps between panels, and it halves the IPC load with several panels open
                        // (test 7: the 300/s budget was hit 34 times in 2 min with the keyboard up).
                        if (s.has_n && s.ov_idx != i && loops % 4 != 0) continue;
                        if (g_ipc.exhausted()) break;
                        // Push-through (tip up to 12 cm behind the panel, geom::kDepthMin): from there this ray can start behind
                        // the plane (it misses, or its normal is flipped by make_hit); the retry along the tracked panel's
                        // normal below starts 15 cm in FRONT of the tip and is what keeps the plane through a push-through.
                        const V3 org = tip - d * 0.15f;
                        const geom::Hit h1 = intersect(ov, o.h, org, d);
                        // For the tracked panel a hit whose normal came out opposite to the tracked one was flipped by an
                        // origin behind the plane (a pushed-through finger): its depth would have the wrong sign. Retry.
                        const bool flipped = h1.ok && s.has_n && s.ov_idx == i && touch::dot(h1.normal, s.last_n) < 0.f;
                        const bool got = !flipped && geom::consider(best, i, h1, tip, org, d);
                        if (!got && s.has_n && s.ov_idx == i && !g_ipc.exhausted()) {  // the tracked panel: retry along its normal
                            const V3 o2 = tip + s.last_n * 0.15f, d2 = s.last_n * -1.f;
                            geom::consider(best, i, intersect(ov, o.h, o2, d2), tip, o2, d2);
                        }
                    }
                }
                // (beta 6) Past the edge of the tracked panel: aim at the anchor (the last point the finger was over it)
                // to get the panel's current plane, and keep it while the tip is within margin_m of it. Pinch-only.
                bool margin = false;
                if (!best.ok && s.has_n && s.has_anchor && s.ov_idx < ovs.list.size() && cfg.margin_m > 0 &&
                    ovs.list[s.ov_idx].alive && ovs.list[s.ov_idx].visible && !g_ipc.exhausted()) {
                    const V3 o2 = tip + s.last_n * 0.15f;
                    const V3 d2 = normalized(s.anchor - o2);
                    const geom::Hit ha = intersect(ov, ovs.list[s.ov_idx].h, o2, d2);
                    V3 proj;
                    float depth = 0;
                    if (ha.ok && touch::dot(ha.normal, s.last_n) > 0.9f && geom::in_margin(ha, tip, cfg.margin_m, proj, depth)) {
                        best.ok = true;
                        best.idx = s.ov_idx;
                        best.hit = ha;
                        best.hit.point = proj;
                        best.hit.u = NAN;
                        best.hit.v = NAN;
                        best.depth = depth;
                        best.org = o2;
                        best.dir = d2;
                        margin = true;
                    }
                }
                if (best.ok) {
                    valid = true;
                    ++s.hits;
                    if (!margin) {
                        s.anchor = best.hit.point;
                        s.has_anchor = true;
                    }
                    const bool pinch_only = margin || geom::is_pinch_only(cfg.pinch_only, ovs.list[best.idx].key,
                                                                          best.hit.u, best.hit.v);
                    const V3 n = best.hit.normal;
                    const bool refresh = !margin && (!s.up_computed || s.ov_idx != best.idx ||
                                         now - s.up_t > (s.has_up ? 0.25 : 1.0) || dot(n, s.up_n) < 0.9998f);
                    if (refresh && !g_ipc.exhausted()) {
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
                    } else if (!s.up_computed) {
                        s.up = geom::world_up_on_plane(n);
                    }
                    const V3 up = geom::reproject_up(s.up, n);
                    s.last_n = n;
                    s.has_n = true;
                    out.flags = touch::kPlaneValid | (pinch_only ? touch::kPlanePinchOnly : 0u) |
                                (margin ? touch::kPlaneMargin : 0u);
                    out.overlay = uint32_t(best.idx);
                    to3(out.point, best.hit.point);
                    to3(out.normal, n);
                    to3(out.up, up);
                    s.pub_valid = true;
                    s.pub_idx = uint32_t(best.idx);
                    s.pub_point = best.hit.point;
                    s.pub_n = n;
                    s.pub_up = up;
                    rh.hit = true;
                    rh.plane_flags = out.flags;
                    rh.overlay = int(best.idx);
                    rh.point = best.hit.point;
                    rh.normal = n;
                    rh.depth = best.depth;
                    rh.u = best.hit.u;
                    rh.v = best.hit.v;
                    if (verbose && s.ov_idx != best.idx)
                        std::fprintf(stderr, "touchd: hand %d -> overlay %zu %s depth=%.3f\n", hand, best.idx,
                                     ovs.list[best.idx].key.c_str(), best.depth);
                    s.ov_idx = uint32_t(best.idx);
                    // One pointer (beta 5): the dot is only the Hover approach cue, at the driver's touch target (its touch
                    // point projected on the plane, where the driver's laser hits in Hover), sized by that point's depth.
                    // In every other state SteamVR's own cursor marks the spot and the dot is hidden.
                    const geom::DotTarget dt = geom::dot_target(tip, best.hit.point, n);
                    if (cfg.dot && geom::dot_visible(th.state, dt.depth)) {
                        // Dot updates at 30 Hz at most, and only while the budget lasts.
                        if (now - s.dot_t >= 1.0 / 30 && !g_ipc.exhausted()) {
                            place_dot(ov, dots[hand], dt.point, n, up, dt.depth, th.state);
                            s.dot_t = now;
                        }
                    } else {
                        hide_dot(ov, dots[hand]);
                    }
                }
            }
            if (!valid) {
                if (verbose && s.was_valid) std::fprintf(stderr, "touchd: hand %d -> no panel\n", hand);
                s.ov_idx = ~0u;
                s.has_n = false;
                s.has_anchor = false;
                s.pub_valid = false;
                s.up_computed = false;
                hide_dot(ov, dots[hand]);
            }
            s.was_valid = valid;
        }
        planes_shm.write(planes);
        ++loops;
        if (g_record) {
            const std::string line = geom::record_line(now, mode_name(mode), g_ipc.last_second(), rec[0], rec[1]);
            std::fwrite(line.data(), 1, line.size(), g_record);
            if (now >= next_flush) {
                std::fflush(g_record);
                next_flush = now + 1.0;
            }
        }

        if (now >= next_events) {  // quit events: 10 Hz is plenty
            next_events = now + 0.1;
            vr::VREvent_t ev;
            g_ipc.count();
            while (sys->PollNextEvent(&ev, sizeof ev)) {
                g_ipc.count();
                if (ev.eventType == vr::VREvent_Quit) {
                    g_ipc.count();
                    sys->AcknowledgeQuit_Exiting();  // we're leaving: don't make SteamVR wait for its timeout
                    end = SessionEnd::Quit;
                } else if (ev.eventType == vr::VREvent_DriverRequestedQuit) {
                    end = SessionEnd::Quit;
                }
            }
        }
        if (end != SessionEnd::Stop) break;

        if (now >= t_status) {
            const double dt = now - t_last;
            std::fprintf(stderr, "touchd: %.1f Hz overlays=%zu hits/s L=%.1f R=%.1f ipc=%d/s mode=%s\n", loops / dt,
                         ovs.alive_count(), (hs[0].hits - hs[0].hits_last) / dt, (hs[1].hits - hs[1].hits_last) / dt,
                         g_ipc.last_second(), mode_name(mode));
            for (auto& s : hs) s.hits_last = s.hits;
            loops = 0;
            t_last = now;
            t_status = now + 10;
        }
        next += std::chrono::duration_cast<std::chrono::steady_clock::duration>(idle ? idle_period : period);
        const auto nowc = std::chrono::steady_clock::now();
        if (next < nowc) next = nowc;
        // Sleep in slices of at most 100 ms so a signal or --duration ends it promptly.
        while (!should_stop() && std::chrono::steady_clock::now() < next)
            std::this_thread::sleep_until(std::min(next, std::chrono::steady_clock::now() + std::chrono::milliseconds(100)));
    }
    // Planes off for the driver before we go.
    planes = touch::Planes{};
    planes.magic = touch::kPlanesMagic;
    planes_shm.write(planes);
    if (g_record) std::fflush(g_record);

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
    for (int i = 0; i <= watch && !should_stop(); ++i) {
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
    double duration = 0;
    std::string record_path;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if (a == "--list") list = true;
        else if (a == "--verbose") verbose = true;
        else if (a == "--watch" && i + 1 < argc) watch = std::max(0, std::atoi(argv[++i]));
        else if (a == "--duration" && i + 1 < argc) {
            double d = 0;
            if (!geom::parse_double(argv[++i], d) || d <= 0) { std::fprintf(stderr, "touchd: bad --duration\n"); return 1; }
            duration = d;
        } else if (a == "--record" && i + 1 < argc) record_path = argv[++i];
        else {
            std::fprintf(stderr, "usage: touchd [--verbose] [--duration S] [--record FILE] | touchd --list [--watch N]\n");
            return 1;
        }
    }
    const geom::Config cfg = load_config();
    g_ipc.set_limit(cfg.ipc_budget);
    if (duration > 0) g_deadline = touch::now_s() + duration;
    struct sigaction sa {};
    sa.sa_handler = on_signal;  // no SA_RESTART: a signal interrupts sleeps
    sigaction(SIGINT, &sa, nullptr);
    sigaction(SIGTERM, &sa, nullptr);
    const std::string png = write_dot_png();
    if (png.empty()) std::fprintf(stderr, "touchd: can't write the dot picture, dots will be blank\n");

    if (list) return run_probe(cfg, png, watch);
    if (!record_path.empty()) {
        g_record = std::fopen(record_path.c_str(), "w");
        if (!g_record) { std::fprintf(stderr, "touchd: can't write %s\n", record_path.c_str()); return 1; }
        const std::string h = geom::record_header() + "\n";
        std::fwrite(h.data(), 1, h.size(), g_record);
        std::fflush(g_record);
        g_keys_file = std::fopen((record_path + ".keys").c_str(), "w");
        if (g_keys_file) std::fputs("index,key,name,via,transform\n", g_keys_file);
    }

    touch::TipsShm tips_shm(touch::kTipsPath);
    touch::PlanesShm planes_shm(touch::kPlanesPath);
    if (!planes_shm.open_writer()) std::fprintf(stderr, "touchd: can't open %s for writing\n", touch::kPlanesPath);
    touch::Planes none{};
    none.magic = touch::kPlanesMagic;
    Overlays ovs(cfg);
    vr::EVRInitError last_err = vr::VRInitError_None;
    double last_log = 0;
    while (!should_stop()) {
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
    if (g_record) std::fclose(g_record);
    if (g_keys_file) std::fclose(g_keys_file);
    return 0;
}
