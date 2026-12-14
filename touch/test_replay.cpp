// Replay of recorded fingertip data through touch::Toucher. Build and run from the repo root:
//   g++ -std=c++20 -Wall -Wextra -Werror -I touch touch/test_replay.cpp -o /tmp/test_replay && /tmp/test_replay [data_dir]
// Data: touch/tests_data (raw-space right fingertip, 50 ms gest-*, 200 ms tiprec*), all on valve.steam.gamepadui.bar:
// plane point (-0.655, 0.673-1.083, 0.962), normal normalize(0.118, 0.237, -0.257) facing the user, up = world up
// projected onto the plane. gest-swipes was recorded on ANOTHER (unknown) panel: only used as a motion sanity check.
// try-observe-*.csv / try-live-*.csv are touchd --record files (touch_geom.h record_header): the R_ columns give the
// tip, flags and touchd's plane (point, normal, overlay) per tick; up = world up projected. The user tapped about 36
// times in "observe"; "live" is a mix of taps and drags (the driver then ran the state machine of the day).
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

#include "touch_geom.h"
#include "touch_shm.h"

using namespace touch;

static int g_fail = 0, g_checks = 0;
#define CHECK(cond)                                                                 \
    do {                                                                            \
        ++g_checks;                                                                 \
        if (!(cond)) {                                                              \
            ++g_fail;                                                               \
            std::printf("  FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);           \
        }                                                                           \
    } while (0)

struct Sample {
    double t;
    Vec3 tip;
};

static bool load(const std::string& path, std::vector<Sample>& out) {
    FILE* f = std::fopen(path.c_str(), "r");
    if (!f) return false;
    char line[1024];
    while (std::fgets(line, sizeof line, f)) {
        // "  0.050 0x7 -0.3724,-0.3022,1.0069 0.199,..."  or  "  0.20 flags=0x7 tip=-0.724,-0.412,0.938 dir=..."
        double t;
        float x, y, z;
        const char* tipc = std::strstr(line, "tip=");
        if (std::sscanf(line, " %lf", &t) != 1) continue;
        if (tipc) {
            if (std::sscanf(tipc, "tip=%f,%f,%f", &x, &y, &z) != 3) continue;
        } else {
            const char* c = std::strstr(line, "0x");
            if (!c || std::sscanf(c, "%*s %f,%f,%f", &x, &y, &z) != 3) continue;
        }
        out.push_back({t, {x, y, z}});
    }
    std::fclose(f);
    return !out.empty();
}

// ---- touchd --record CSVs
struct Row {
    double t;
    uint32_t flags;
    Vec3 tip;
    bool hit;
    uint32_t plane_flags;  // (beta 6 records) the hit column holds the plane flags; older records: 1
    int overlay;
    Vec3 point, normal;
    float u = NAN, v = NAN, pinch_point_dummy = 0;
};
static std::vector<std::string> split(const std::string& l) {
    std::vector<std::string> v;
    size_t a = 0;
    for (;;) {
        const size_t b = l.find(',', a);
        v.push_back(l.substr(a, b == std::string::npos ? std::string::npos : b - a));
        if (b == std::string::npos) break;
        a = b + 1;
    }
    return v;
}
static bool load_csv(const std::string& path, std::vector<Row>& out) {
    FILE* f = std::fopen(path.c_str(), "r");
    if (!f) return false;
    char line[4096];
    std::vector<std::string> head;
    if (std::fgets(line, sizeof line, f)) {
        std::string h(line);
        while (!h.empty() && (h.back() == '\n' || h.back() == '\r')) h.pop_back();
        head = split(h);
    }
    auto col = [&](const char* name) {
        for (size_t i = 0; i < head.size(); ++i)
            if (head[i] == name) return int(i);
        return -1;
    };
    const char* names[] = {"t", "R_flags", "R_tip_x", "R_tip_y", "R_tip_z", "R_hit", "R_overlay", "R_point_x", "R_point_y",
                           "R_point_z", "R_normal_x", "R_normal_y", "R_normal_z"};
    const int cu = col("R_u"), cv = col("R_v");
    int c[13];
    for (int i = 0; i < 13; ++i)
        if ((c[i] = col(names[i])) < 0) { std::fclose(f); return false; }
    while (std::fgets(line, sizeof line, f)) {
        std::string l(line);
        while (!l.empty() && (l.back() == '\n' || l.back() == '\r')) l.pop_back();
        const auto v = split(l);
        if (v.size() != head.size()) continue;
        auto num = [&](int i) { return std::atof(v[c[i]].c_str()); };
        Row r;
        r.t = num(0);
        r.flags = uint32_t(num(1));
        r.tip = {float(num(2)), float(num(3)), float(num(4))};
        r.hit = num(5) > 0.5;
        r.plane_flags = r.hit ? uint32_t(num(5)) : 0u;
        r.overlay = int(num(6));
        r.point = {float(num(7)), float(num(8)), float(num(9))};
        r.normal = {float(num(10)), float(num(11)), float(num(12))};
        if (cu >= 0 && cv >= 0 && !v[cu].empty() && !v[cv].empty()) {
            r.u = float(std::atof(v[cu].c_str()));
            r.v = float(std::atof(v[cv].c_str()));
        }
        out.push_back(r);
    }
    std::fclose(f);
    return !out.empty();
}

struct CsvResult {
    int taps = 0, drags = 0, holds = 0, flings = 0, frames = 0, rec_presses = 0;
    int stick_frames = 0;
    std::vector<double> tap_t;
    std::vector<Vec3> tap_xy;
    int aborts = 0;  // a press / scroll / hold / grab that ended on a frame without a plane (tracked finger): test 7's bug
};
// hold = true replays touchd beta 6: while the state machine is in a press / scroll / hold / grab, the plane it started
// on is fed again (geom::held_state), whatever the recorded hit was.
// (beta 6c) touchd's flags for a recorded hit, from the overlay keys (FILE.keys) and the built-in config.
static std::vector<std::string> load_keys(const std::string& path) {
    std::vector<std::string> keys;
    FILE* f = std::fopen(path.c_str(), "r");
    if (!f) return keys;
    char line[512];
    while (std::fgets(line, sizeof line, f)) {
        const auto v = split(line);
        if (v.size() < 2 || v[0] == "index") continue;
        const size_t i = size_t(std::atoi(v[0].c_str()));
        if (keys.size() <= i) keys.resize(i + 1);
        keys[i] = v[1];
    }
    std::fclose(f);
    return keys;
}
static void apply_rules(std::vector<Row>& rows, const std::vector<std::string>& keys) {
    const geom::Config cfg;
    uint32_t last = 0;  // a held row (touchd held the plane once the driver pressed) keeps the flags of the plane before it:
                        // live, the driver's press started on that plane
    for (Row& r : rows) {
        if (r.hit && (r.plane_flags & touch::kPlaneHeld)) {
            r.plane_flags |= last;
            continue;
        }
        if (!r.hit || r.overlay < 0 || size_t(r.overlay) >= keys.size()) continue;
        const std::string& k = keys[size_t(r.overlay)];
        const bool margin = (r.plane_flags & touch::kPlaneMargin) != 0;
        const bool po = margin ? geom::is_tap_only(cfg.margin_pinch_only, k) : geom::is_pinch_only(cfg.pinch_only, k, r.u, r.v);
        r.plane_flags = (r.plane_flags & ~uint32_t(touch::kPlanePinchOnly | touch::kPlaneTapOnly)) |
                        (po ? uint32_t(touch::kPlanePinchOnly) : 0u) |
                        (geom::is_tap_only(cfg.tap_only, k) ? uint32_t(touch::kPlaneTapOnly) : 0u);
        last = r.plane_flags & uint32_t(touch::kPlanePinchOnly | touch::kPlaneTapOnly | touch::kPlaneMargin);
    }
}

static CsvResult replay_csv(const std::vector<Row>& rows, Toucher& tc, bool hold = false, bool all_tap_only = false) {
    CsvResult r;
    bool held = false;
    Vec3 held_point, held_normal;
    uint32_t held_panel = 0, last_panel = 0;
    bool have_last = false;
    Vec3 last_point, last_normal;
    State prev = State::Idle;
    bool prev_click = false;
    uint32_t prev_rec = 0;
    for (const Row& x : rows) {
        Input in;
        in.t = x.t;
        in.tracked = (x.flags & 1u) != 0;
        in.extended = (x.flags & 2u) != 0;
        in.enabled = (x.flags & 4u) != 0;
        in.tip = x.tip;
        in.plane_valid = x.hit;
        in.plane_point = x.point;
        in.plane_normal = x.normal;
        in.plane_up = {0, 1, 0};
        in.plane_t = x.t;
        in.panel_id = uint32_t(std::max(x.overlay, 0));
        in.pinch_only = (x.plane_flags & touch::kPlanePinchOnly) != 0;
        in.tap_only = (x.plane_flags & (touch::kPlaneMargin | touch::kPlaneTapOnly)) != 0 || all_tap_only;
        const bool want = hold && geom::held_state(uint32_t(prev));
        if (want && !held && have_last) {  // touchd starts the hold from the plane it published last
            held = true;
            held_point = last_point;
            held_normal = last_normal;
            held_panel = last_panel;
        }
        if (x.hit) {
            have_last = true;
            last_point = x.point;
            last_normal = x.normal;
            last_panel = in.panel_id;
        }
        if (!want) held = false;
        if (held) {
            in.plane_valid = true;
            in.plane_point = held_point;
            in.plane_normal = held_normal;
            in.panel_id = held_panel;
            in.pinch_only = false;
            in.tap_only = false;
        }
        const Output o = tc.update(in);
        if (std::getenv("DBG") && o.state == State::Contact && prev != State::Contact) std::printf("  press %.2f ov %d uv %.3f %.3f po %d to %d hit %d\n", x.t - rows[0].t, x.overlay, x.u, x.v, int(in.pinch_only), int(in.tap_only), int(x.hit));
        if (geom::held_state(uint32_t(prev)) && !geom::held_state(uint32_t(o.state)) && !in.plane_valid && in.tracked &&
            !o.click)
            ++r.aborts;
        ++r.frames;
        if (o.stick_active) ++r.stick_frames;
        if (o.state == State::Scroll && prev != State::Scroll) ++r.drags;
        if (o.state == State::Hold && prev != State::Hold) ++r.holds;
        if (o.state == State::Fling && prev != State::Fling) ++r.flings;
        if (o.click && !prev_click && o.state == State::Contact) { ++r.taps; r.tap_t.push_back(x.t); r.tap_xy.push_back(x.tip); }
        prev = o.state;
        prev_click = o.click;
        (void)prev_rec;
    }
    return r;
}

static const Vec3 kPoint{-0.655f, 0.673f - 1.083f, 0.962f};

struct Result {
    int taps = 0, scrolls = 0, holds = 0, frames = 0;
    std::vector<Vec3> clicks;     // in-plane (right, up, depth) of each tap's click target
    std::vector<float> dmins;     // deepest depth of every press (tap, scroll or hold), metres
    std::vector<double> tap_t;
};

static Result replay(const std::vector<Sample>& s, Toucher& tc) {
    Result r;
    const Vec3 n = normalized({0.118f, 0.237f, -0.257f});
    Vec3 u = Vec3{0, 1, 0} - n * dot(Vec3{0, 1, 0}, n);
    u = normalized(u);
    const Vec3 right = cross(u, n);
    State prev = State::Idle;
    bool prev_click = false, in_press = false;
    float dmin = 1;
    for (const Sample& x : s) {
        Input in;
        in.t = x.t;
        in.tracked = true;
        in.extended = true;
        in.tip = x.tip;
        in.plane_valid = true;
        in.plane_point = kPoint;
        in.plane_normal = n;
        in.plane_up = {0, 1, 0};
        in.plane_t = x.t;
        in.panel_id = 1;
        const Output o = tc.update(in);
        ++r.frames;
        const bool press = o.state == State::Contact || o.state == State::Scroll || o.state == State::Hold;
        if (press && !in_press) dmin = 1;
        if (press || (in_press && o.click)) dmin = std::min(dmin, o.depth);
        if (!press && in_press && !o.click) r.dmins.push_back(dmin);
        in_press = press;
        if (o.state == State::Scroll && prev != State::Scroll) ++r.scrolls;
        if (o.state == State::Hold && prev != State::Hold) ++r.holds;
        if (o.click && !prev_click && o.state == State::Contact) {
            ++r.taps;
            r.tap_t.push_back(x.t);
            const Vec3 tgt = o.laser_origin + o.laser_dir * tc.p.laser_back_m - kPoint;
            r.clicks.push_back({dot(tgt, right), dot(tgt, u), dot(tgt, n)});
        }
        prev = o.state;
        prev_click = o.click;
    }
    if (in_press) r.dmins.push_back(dmin);  // the recording ended mid-press
    return r;
}

static void summary(const char* name, const Result& r) {
    std::printf("%s: %d frames, taps %d, scrolls %d, holds %d\n", name, r.frames, r.taps, r.scrolls, r.holds);
    int bins[16] = {};  // d_min per cm: bin 0 = below 0 cm, bin k = [k-1, k) cm, bin 8+ = 7 cm and more
    for (float d : r.dmins) bins[std::clamp(int(std::floor(d * 100.0f)) + 1, 0, 8)]++;
    std::printf("  d_min histogram of %zu presses (cm): <0:%d", r.dmins.size(), bins[0]);
    for (int k = 1; k < 8; ++k) std::printf("  %d-%d:%d", k - 1, k, bins[k]);
    std::printf("  >=7:%d\n", bins[8]);
}

int main(int argc, char** argv) {
    const std::string dir = argc > 1 ? argv[1] : "touch/tests_data";
    std::vector<Sample> taps, t1, t2, sw;
    CHECK(load(dir + "/gest-taps.txt", taps));
    CHECK(load(dir + "/tiprec1.txt", t1));
    CHECK(load(dir + "/tiprec2.txt", t2));
    CHECK(load(dir + "/gest-swipes.txt", sw));
    if (g_fail) {
        std::printf("data not found in %s\n", dir.c_str());
        return 1;
    }

    {   // 21 taps on the Steam button (the recording ends 50 ms after a 22nd approach, so 19-21 are expected)
        Toucher tc;
        const Result r = replay(taps, tc);
        summary("gest-taps", r);
        CHECK(r.taps >= 19 && r.taps <= 21);
        CHECK(r.scrolls == 0 && r.holds == 0);
        std::vector<float> xs, ys;
        for (const Vec3& c : r.clicks) { xs.push_back(c.x); ys.push_back(c.y); }
        auto med = [](std::vector<float> v) { std::sort(v.begin(), v.end()); return v.empty() ? 0.0f : v[v.size() / 2]; };
        const float mx = med(xs), my = med(ys);
        float worst = 0;
        for (const Vec3& c : r.clicks) worst = std::max(worst, std::hypot(c.x - mx, c.y - my));
        std::printf("  click point median (%.1f, %.1f) cm in the panel plane, worst deviation %.2f cm\n", mx * 100, my * 100, worst * 100);
        CHECK(worst < 0.02f);
        for (const Vec3& c : r.clicks) CHECK(std::fabs(c.z) < 1e-4f);  // the click target is on the plane
        // Taps are about 1 s apart: no double clicks.
        for (size_t i = 1; i < r.tap_t.size(); ++i) CHECK(r.tap_t[i] - r.tap_t[i - 1] > 0.7);
    }
    {   // finger resting ON the Room View button (depth about 0 cm), 36 s
        Toucher tc;
        const Result r = replay(t1, tc);
        summary("tiprec1", r);
        CHECK(r.taps == 0);
        CHECK(r.holds <= 1);
    }
    {   // finger resting on the Steam button (depth about 3.3 cm), 18 s
        Toucher tc;
        const Result r = replay(t2, tc);
        summary("tiprec2", r);
        CHECK(r.taps == 0);
        CHECK(r.holds <= 1);
    }
    {   // swipes: unknown panel, so only the motion statistics (and that nothing breaks)
        std::vector<float> sp;
        for (size_t i = 1; i < sw.size(); ++i)
            sp.push_back(length(sw[i].tip - sw[i - 1].tip) / float(sw[i].t - sw[i - 1].t));
        std::sort(sp.begin(), sp.end());
        std::printf("gest-swipes: %zu samples, tip speed median %.2f m/s, p90 %.2f, max %.2f\n", sw.size(), sp[sp.size() / 2],
                    sp[sp.size() * 9 / 10], sp.back());
        CHECK(sp.back() < 10.0f && sp[sp.size() / 2] > 0.01f);
        Toucher tc;
        const Result r = replay(sw, tc);  // with the WRONG plane: just must not crash or report NaN
        CHECK(r.frames == int(sw.size()));
    }
    {   // touchd --record CSVs of the live test (beta 3 driver): the same plane per tick, the new state machine
        std::vector<Row> ob, lv;
        CHECK(load_csv(dir + "/try-observe-20261214-130631.csv", ob));
        CHECK(load_csv(dir + "/try-live-20261214-130752.csv", lv));
        if (!ob.empty()) {
            Toucher tc;
            const CsvResult r = replay_csv(ob, tc);
            std::printf("try-observe: %d frames, taps %d (the user tapped about 36), drags %d, holds %d, flings %d\n", r.frames,
                        r.taps, r.drags, r.holds, r.flings);
            CHECK(r.taps >= 30);
            CHECK(r.stick_frames == 0);
        }
        if (!lv.empty()) {
            Toucher tc;
            const CsvResult r = replay_csv(lv, tc);
            std::printf("try-live: %d frames, taps %d, drags %d, holds %d, flings %d (drag mode, no stick)\n", r.frames, r.taps,
                        r.drags, r.holds, r.flings);
            CHECK(r.flings == 0 && r.stick_frames == 0);
            Toucher ts;
            ts.p.scroll_mode = ScrollMode::Stick;
            const CsvResult q = replay_csv(lv, ts);
            std::printf("try-live (stick mode, the old behaviour): taps %d, scrolls %d, holds %d, flings %d\n", q.taps, q.drags,
                        q.holds, q.flings);
        }
    }
    {   // (beta 6) test 7 (beta 5 driver, 2 min live): drags past a panel's edge aborted. With touchd's held plane
        // replayed, no press / scroll / hold / grab may end for want of a plane.
        std::vector<Row> t7;
        CHECK(load_csv(dir + "/try-live-20261214-133949.csv", t7));
        if (!t7.empty()) {
            Toucher a, b;
            const CsvResult r0 = replay_csv(t7, a, false), r1 = replay_csv(t7, b, true);
            std::printf("test 7: %d frames; as recorded: taps %d, drags %d, holds %d, aborted %d; with the held plane: taps %d, "
                        "drags %d, holds %d, aborted %d\n",
                        r0.frames, r0.taps, r0.drags, r0.holds, r0.aborts, r1.taps, r1.drags, r1.holds, r1.aborts);
            CHECK(r1.aborts == 0);
            CHECK(r1.taps >= r0.taps - 1);  // holding the plane must not cost taps
            CHECK(r1.stick_frames == 0);
        }
    }
    {   // (beta 6b) run K: typing on Full Keyboard (user: worked, one "a" came out twice). Debounce on vs off.
        std::vector<Row> k;
        CHECK(load_csv(dir + "/try-live-20261214-140749.csv", k));
        if (!k.empty()) {
            Toucher on, off;
            off.p.retap_s = 0;
            Toucher kb;
            const CsvResult a = replay_csv(k, on, true), b = replay_csv(k, off, true), c = replay_csv(k, kb, true, true);
            std::printf("run K as a tap-only keyboard (beta 6b): taps %d, drags %d, holds %d\n", c.taps, c.drags, c.holds);
            CHECK(c.drags == 0 && c.holds == 0 && c.taps >= a.taps - 2);
            std::printf("run K (keyboard): taps %d with the 0.25 s debounce, %d without; drags %d / %d\n", a.taps, b.taps,
                        a.drags, b.drags);
            if (std::getenv("TAPS"))
                for (size_t i = 0; i < b.tap_t.size(); ++i)
                    std::printf("  tap %.2f s  dt %.2f  moved %.1f cm\n", b.tap_t[i] - k[0].t, i ? b.tap_t[i] - b.tap_t[i - 1] : 0.0,
                                i ? 100 * length(b.tap_xy[i] - b.tap_xy[i - 1]) : 0.0);
            CHECK(std::abs(a.taps - b.taps) <= 2);
            CHECK(a.aborts == 0);
        }
        std::vector<Row> ra;
        CHECK(load_csv(dir + "/try-live-20261214-140528.csv", ra));
        if (!ra.empty()) {
            Toucher t1;
            const CsvResult a = replay_csv(ra, t1, true);
            std::printf("run A (menus, window bar): taps %d, drags %d, aborted %d\n", a.taps, a.drags, a.aborts);
            CHECK(a.aborts == 0);
        }
    }
    {   // (beta 6c) round B (beta 6): finger drags on the resize corner and the Steam bar's grab handle resized / moved
        // things. With the built-in pinch-only boxes no press may start there.
        std::vector<Row> rb;
        CHECK(load_csv(dir + "/try-live-20261214-141032.csv", rb));
        const auto keys = load_keys(dir + "/try-live-20261214-141032.csv.keys");
        CHECK(keys.size() > 15 && keys[1] == "valve.steam.gamepadui.bar");
        if (!rb.empty()) {
            Toucher a;
            const CsvResult r0 = replay_csv(rb, a, true);
            apply_rules(rb, keys);
            Toucher b;
            const CsvResult r1 = replay_csv(rb, b, true);
            std::printf("round B: as recorded taps %d, drags %d; with the handle boxes taps %d, drags %d\n", r0.taps, r0.drags,
                        r1.taps, r1.drags);
            // the presses that started on handles (5.57 s resize corner; 22.01 s and 24.92 s on the bar's handle) are gone
            CHECK(r1.drags <= r0.drags - 3);
        }
    }
    std::printf("%d checks, %d failed\n", g_checks, g_fail);
    return g_fail ? 1 : 0;
}
