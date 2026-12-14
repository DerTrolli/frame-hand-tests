// Tests for touch_logic.h and touch_shm.h. Build and run from the repo root:
//   g++ -std=c++20 -Wall -Wextra -Werror -I touch touch/test_touch_logic.cpp -o /tmp/test_touch_logic && /tmp/test_touch_logic
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <random>
#include <string>
#include <vector>

#include "touch_logic.h"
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

// The panel: point (0,1.2,-1), normal +z (toward the user), up +y, so right = +x and depth = z + 1.
static constexpr Vec3 kPoint{0, 1.2f, -1.0f};
static constexpr float kHz = 90.0f;

struct Frame {
    double t;
    Output o;
    Vec3 tip;
};
struct Run {
    std::vector<Frame> f;
    int clicks() const {  // rising edges of click
        int n = 0;
        bool prev = false;
        for (auto& x : f) {
            if (x.o.click && !prev) ++n;
            prev = x.o.click;
        }
        return n;
    }
    bool saw(State s) const {
        for (auto& x : f)
            if (x.o.state == s) return true;
        return false;
    }
};

// A scripted finger: tip(t) with depth d (m, in front of the panel) and in-plane x, y.
struct Pose3 {
    float x, y, d;
};
struct Sim {
    Toucher tc;
    std::mt19937 rng{12345};
    float jitter_sigma = 0;  // metres, on depth only
    std::function<bool(double)> tracked = [](double) { return true; };
    std::function<bool(double)> extended = [](double) { return true; };
    std::function<bool(double)> plane_fresh = [](double) { return true; };  // does touchd refresh the plane now
    double plane_t = -1e9;

    Run run(double dur, const std::function<Pose3(double)>& path) {
        Run r;
        std::normal_distribution<float> g(0.0f, 1.0f);
        const int n = int(dur * kHz);
        for (int i = 0; i <= n; ++i) {
            const double t = 10.0 + i / double(kHz);  // not 0: stale plane_t must work
            const double s = t - 10.0;
            Pose3 p = path(s);
            if (jitter_sigma > 0) p.d += g(rng) * jitter_sigma;
            Input in;
            in.t = t;
            in.tracked = tracked(s);
            in.extended = extended(s);
            in.tip = {p.x, kPoint.y + p.y, kPoint.z + p.d};
            if (plane_fresh(s)) plane_t = t;
            in.plane_valid = true;
            in.plane_point = kPoint;
            in.plane_normal = {0, 0, 1};
            in.plane_up = {0, 1, 0};
            in.plane_t = plane_t;
            r.f.push_back({s, tc.update(in), in.tip});
        }
        return r;
    }
};

static float smooth(float a, float b, double t, double t0, double t1) {
    if (t <= t0) return a;
    if (t >= t1) return b;
    const float k = float((t - t0) / (t1 - t0));
    return a + (b - a) * k * k * (3 - 2 * k);
}

// Approach from 8 cm to depth `d_press`, 0.3 s in, then the caller's remainder.
static float approach(double t, float d_press) { return smooth(0.08f, d_press, t, 0.0, 0.3); }

static void test_tap() {
    std::puts("tap");
    Sim s;
    // Down to -12 mm by 0.3 s, dwell to 0.4, back up to +50 mm by 0.6 s.
    auto r = s.run(1.0, [](double t) {
        float d = t < 0.4 ? approach(t, -0.012f) : smooth(-0.012f, 0.05f, t, 0.4, 0.6);
        return Pose3{0.10f, 0.05f, d};
    });
    CHECK(r.clicks() == 1);
    CHECK(!r.saw(State::Scroll));
    int frames = 0;
    Vec3 first{};
    bool have = false;
    for (auto& x : r.f)
        if (x.o.click) {
            ++frames;
            Vec3 tgt = x.o.laser_origin + x.o.laser_dir * s.tc.p.laser_back_m;
            if (!have) { first = tgt; have = true; }
            CHECK(length(tgt - first) < 1e-5f);                       // frozen at p0
            CHECK(std::fabs(tgt.z - kPoint.z) < 1e-4f);               // on the plane
            CHECK(std::fabs(tgt.x - 0.10f) < 1e-4f && std::fabs(tgt.y - (kPoint.y + 0.05f)) < 1e-4f);  // under the finger
            CHECK(x.o.engaged && std::fabs(x.o.laser_dir.z + 1.0f) < 1e-6f);
        }
    CHECK(frames >= 5 && frames <= 6);  // click_s 60 ms at 90 Hz
    CHECK(r.f.back().o.state == State::Hover);  // 50 mm is inside the hover zone
    CHECK(r.f.back().o.engaged);
    // The click only starts after the release, not on the way in.
    for (auto& x : r.f)
        if (x.o.click) CHECK(x.tip.z - kPoint.z > s.tc.p.release_m - 0.0001f);
}

static void test_hover_jitter() {
    std::puts("hover with 3 mm depth jitter at 15 mm");
    Sim s;
    s.jitter_sigma = 0.0015f;  // 2 sigma = 3 mm
    auto r = s.run(2.0, [](double t) { return Pose3{0.0f, 0.0f, t < 0.2 ? smooth(0.08f, 0.015f, t, 0, 0.2) : 0.015f}; });
    CHECK(r.clicks() == 0);
    CHECK(!r.saw(State::Contact) && !r.saw(State::Hold));
    CHECK(r.f.back().o.state == State::Hover);
}

static void test_surface_jitter() {
    std::puts("jitter +-4 mm (sigma 2 mm) around the surface");
    // A fingertip resting on the surface is touching it. With press -4 mm the first excursion below -4 mm is a Contact,
    // and since release needs +10 mm (5 sigma) it stays one: after hold_s that is ONE press-and-hold (one click edge),
    // never a stream of taps. The hysteresis (14 mm band) is what guarantees at most one click here.
    for (unsigned seed : {1u, 2u, 3u, 4u, 5u}) {
        Sim s;
        s.rng.seed(seed);
        s.jitter_sigma = 0.002f;
        auto r = s.run(3.0, [](double t) { return Pose3{0, 0, t < 0.3 ? smooth(0.05f, 0.0f, t, 0, 0.3) : 0.0f}; });
        CHECK(r.clicks() <= 1);
        // And it can't be a tap: no click may end and then start again.
        bool prev = false;
        int falls = 0;
        for (auto& x : r.f) {
            if (prev && !x.o.click) ++falls;
            prev = x.o.click;
        }
        CHECK(falls == 0);
    }
}

static void test_swipe() {
    std::puts("swipe down 8 cm in 0.25 s, then lift: scroll + fling");
    Sim s;
    auto r = s.run(3.0, [](double t) {
        const float y = smooth(0.0f, -0.08f, t, 0.5, 0.75);
        const float d = t < 0.4 ? approach(t, -0.010f) : (t < 0.8 ? -0.010f : smooth(-0.010f, 0.03f, t, 0.8, 0.85));
        return Pose3{0.0f, y, d};
    });
    CHECK(r.clicks() == 0);
    CHECK(r.saw(State::Scroll));
    CHECK(r.saw(State::Fling));
    float max_y = -2, max_ax = 0;
    Vec3 first{};
    bool have = false;
    for (auto& x : r.f) {
        if (x.o.state == State::Scroll) {
            max_y = std::max(max_y, x.o.stick_y);
            max_ax = std::max(max_ax, std::fabs(x.o.stick_x));
            CHECK(x.o.stick_active && x.o.engaged);
            CHECK(!x.o.click);
            Vec3 tgt = x.o.laser_origin + x.o.laser_dir * s.tc.p.laser_back_m;
            if (!have) { first = tgt; have = true; }
            CHECK(length(tgt - first) < 1e-5f);  // laser frozen at p0 while scrolling
        }
    }
    CHECK(max_y > 0.5f && max_y <= 1.0f);  // natural: finger down -> stick y > 0
    CHECK(max_ax < 0.05f);
    // Fling: stick_active, decaying monotonically, ends at 0 / inactive.
    float prev = 2;
    bool fl_ok = true;
    int fl = 0;
    for (auto& x : r.f)
        if (x.o.state == State::Fling) {
            ++fl;
            if (x.o.stick_y > prev + 1e-6f) fl_ok = false;
            prev = x.o.stick_y;
            CHECK(x.o.stick_active);
        }
    CHECK(fl_ok && fl > 20);
    CHECK(!r.f.back().o.stick_active && r.f.back().o.stick_y == 0.0f);
    // Fling does not override the laser when the finger is away (here it is at 30 mm = hovering, so it does).
    // A lift beyond the hover zone ends the override:
    Sim s2;
    auto r2 = s2.run(2.0, [](double t) {
        const float y = smooth(0.0f, -0.08f, t, 0.5, 0.75);
        const float d = t < 0.4 ? approach(t, -0.010f) : (t < 0.8 ? -0.010f : smooth(-0.010f, 0.12f, t, 0.8, 0.85));
        return Pose3{0.0f, y, d};
    });
    bool saw_fling_free = false;
    for (auto& x : r2.f)
        if (x.o.state == State::Fling && !x.o.engaged && x.o.stick_active) saw_fling_free = true;
    CHECK(saw_fling_free);
    CHECK(r2.clicks() == 0);
    // Un-natural sign flips y.
    Sim s3;
    s3.tc.p.scroll_natural = false;
    auto r3 = s3.run(1.0, [](double t) {
        const float y = smooth(0.0f, -0.08f, t, 0.5, 0.75);
        return Pose3{0.0f, y, t < 0.4 ? approach(t, -0.010f) : -0.010f};
    });
    float min_y = 2;
    for (auto& x : r3.f)
        if (x.o.state == State::Scroll) min_y = std::min(min_y, x.o.stick_y);
    CHECK(min_y < -0.5f);
    // Right swipe (finger right): natural -> stick x < 0.
    Sim s4;
    auto r4 = s4.run(1.0, [](double t) {
        return Pose3{smooth(0.0f, 0.08f, t, 0.5, 0.75), 0.0f, t < 0.4 ? approach(t, -0.010f) : -0.010f};
    });
    float min_x = 2;
    for (auto& x : r4.f)
        if (x.o.state == State::Scroll) min_x = std::min(min_x, x.o.stick_x);
    CHECK(min_x < -0.5f);
}

static void test_hold_drag() {
    std::puts("press and hold 0.8 s, then drag, then lift");
    Sim s;
    auto r = s.run(2.0, [](double t) {
        const float x = smooth(0.0f, 0.06f, t, 1.2, 1.5);
        const float d = t < 0.4 ? approach(t, -0.008f) : (t < 1.7 ? -0.008f : smooth(-0.008f, 0.04f, t, 1.7, 1.8));
        return Pose3{x, 0.0f, d};
    });
    CHECK(r.clicks() == 1);
    CHECK(r.saw(State::Hold));
    CHECK(!r.saw(State::Scroll));
    double click_t = -1, rel_t = -1;
    bool prev = false;
    for (auto& x : r.f) {
        if (x.o.click && !prev) click_t = x.t;
        if (!x.o.click && prev) rel_t = x.t;
        prev = x.o.click;
    }
    CHECK(click_t > 0.7 && click_t < 0.85);  // contact at ~0.25 s + 0.5 s hold
    CHECK(rel_t > 1.7 && rel_t < 1.8);       // released on lift (depth > +10 mm)
    // The laser follows the finger during the drag.
    for (auto& x : r.f)
        if (x.o.state == State::Hold && x.t > 1.55) {
            Vec3 tgt = x.o.laser_origin + x.o.laser_dir * s.tc.p.laser_back_m;
            CHECK(std::fabs(tgt.x - x.tip.x) < 1e-4f);
        }
    CHECK(!r.f.back().o.click);
}

static void test_stale_plane() {
    std::puts("stale plane mid-contact");
    Sim s;
    s.plane_fresh = [](double t) { return t < 0.5; };  // touchd stops refreshing at 0.5 s
    auto r = s.run(1.5, [](double t) { return Pose3{0, 0, t < 0.3 ? approach(t, -0.010f) : -0.010f}; });
    CHECK(r.clicks() == 0);
    CHECK(r.saw(State::Contact));
    CHECK(r.f.back().o.state == State::Idle && !r.f.back().o.engaged);
    // Released shortly after the plane went stale (0.5 s + 0.2 s max age).
    for (auto& x : r.f)
        if (x.t > 0.72) CHECK(x.o.state == State::Idle);
    // The same through a tap: plane goes stale just as the finger lifts -> no click.
    Sim s2;
    s2.plane_fresh = [](double t) { return t < 0.45; };
    auto r2 = s2.run(1.5, [](double t) { return Pose3{0, 0, t < 0.4 ? approach(t, -0.012f) : smooth(-0.012f, 0.05f, t, 0.9, 1.0)}; });
    CHECK(r2.clicks() == 0);
    // Plane comes back while the finger is still behind the surface: no re-contact, no click.
    Sim s3;
    s3.plane_fresh = [](double t) { return t < 0.5 || t > 1.0; };
    auto r3 = s3.run(1.5, [](double t) { return Pose3{0, 0, t < 0.3 ? approach(t, -0.010f) : -0.010f}; });
    CHECK(r3.clicks() == 0);
    CHECK(r3.f.back().o.state == State::Idle);
}

static void test_tracking_lost() {
    std::puts("tracking lost");
    Sim s;  // lost at 0.5 s during Contact (finger down since ~0.3 s), back at 0.6 s with the finger lifting
    s.tracked = [](double t) { return !(t >= 0.45 && t < 0.6); };
    auto r = s.run(1.2, [](double t) { return Pose3{0, 0, t < 0.3 ? approach(t, -0.010f) : (t < 0.6 ? -0.010f : smooth(-0.010f, 0.05f, t, 0.6, 0.7))}; });
    CHECK(r.clicks() == 0);
    // Lost during Hold: the click must be released at once.
    Sim s2;
    s2.tracked = [](double t) { return !(t >= 1.2 && t < 1.4); };
    auto r2 = s2.run(1.6, [](double t) { return Pose3{0, 0, t < 0.3 ? approach(t, -0.010f) : -0.010f}; });
    CHECK(r2.clicks() == 1);
    for (auto& x : r2.f)
        if (x.t >= 1.2 && x.t < 1.4) CHECK(!x.o.click && !x.o.engaged && x.o.state == State::Idle);
    // Lost during a tap's click: the click ends, no second one.
    Sim s3;
    s3.tracked = [](double t) { return !(t >= 0.52 && t < 0.7); };
    auto r3 = s3.run(1.2, [](double t) { return Pose3{0, 0, t < 0.4 ? approach(t, -0.012f) : smooth(-0.012f, 0.05f, t, 0.5, 0.52)}; });
    CHECK(r3.clicks() <= 1);
    // Disabled: Off.
    Toucher tc;
    Input in;
    in.enabled = false;
    CHECK(tc.update(in).state == State::Off);
}

static void test_drift() {
    std::puts("slow drift under the slop during contact: still a tap");
    Sim s;
    auto r = s.run(1.2, [](double t) {
        const float x = smooth(0.0f, 0.008f, t, 0.3, 0.55);  // 8 mm drift over 0.25 s
        const float d = t < 0.3 ? approach(t, -0.010f) : (t < 0.6 ? -0.010f : smooth(-0.010f, 0.05f, t, 0.6, 0.7));
        return Pose3{x, 0, d};
    });
    CHECK(r.clicks() == 1);
    CHECK(!r.saw(State::Scroll));
}

static void test_extended() {
    std::puts("extended handling");
    // Bending while pressing must not abort.
    Sim s;
    s.extended = [](double t) { return t < 0.4; };
    auto r = s.run(1.0, [](double t) { return Pose3{0, 0, t < 0.3 ? approach(t, -0.010f) : (t < 0.6 ? -0.010f : smooth(-0.010f, 0.05f, t, 0.6, 0.7))}; });
    CHECK(r.saw(State::Contact));
    CHECK(r.clicks() == 1);
    // A fist near the panel never hovers or clicks.
    Sim s2;
    s2.extended = [](double) { return false; };
    auto r2 = s2.run(1.0, [](double t) { return Pose3{0, 0, t < 0.3 ? approach(t, -0.020f) : -0.020f}; });
    CHECK(r2.clicks() == 0 && !r2.saw(State::Hover) && !r2.saw(State::Contact));
    // Extended lost in Hover -> Idle.
    Sim s3;
    s3.extended = [](double t) { return t < 0.5; };
    auto r3 = s3.run(1.0, [](double) { return Pose3{0, 0, 0.03f}; });
    CHECK(r3.f.back().o.state == State::Idle);
    // index_extended: straight vs curled.
    Vec3 wrist{0, 0, 0}, prox{0, 0, -0.10f}, inter{0, 0, -0.14f}, dist{0, 0, -0.17f}, tip{0, 0, -0.19f};
    CHECK(index_extended(tip, dist, inter, prox, wrist));
    CHECK(!index_extended(Vec3{0, -0.03f, -0.12f}, Vec3{0, -0.035f, -0.14f}, Vec3{0, -0.02f, -0.15f}, prox, wrist));
}

static void test_shm() {
    std::puts("touch_shm round trip");
    const std::string path = "/dev/shm/fht-touch-test-" + std::to_string(::getpid());
    {
        TipsShm w(path.c_str());
        CHECK(w.open_writer());
        Tips t{};
        t.magic = kTipsMagic;
        t.hand[1].t = 12.5;
        t.hand[1].flags = kTipTracked | kTipEnabled;
        t.hand[1].state = uint32_t(State::Hover);
        t.hand[1].tip[0] = 0.25f; t.hand[1].tip[1] = 1.5f; t.hand[1].tip[2] = -0.75f;
        t.hand[1].depth = 0.031f;
        w.write(t);
        TipsShm r(path.c_str());
        Tips o{};
        CHECK(r.read(o));
        CHECK(o.magic == kTipsMagic && (o.seq & 1u) == 0 && o.seq != 0);
        CHECK(o.hand[1].t == 12.5 && o.hand[1].flags == (kTipTracked | kTipEnabled));
        CHECK(o.hand[1].state == uint32_t(State::Hover) && o.hand[1].tip[2] == -0.75f && o.hand[1].depth == 0.031f);
        CHECK(o.hand[0].t == 0.0);
        t.hand[0].t = 99.0;
        w.write(t);
        CHECK(r.read(o) && o.hand[0].t == 99.0);
    }
    {
        PlanesShm w(path.c_str());  // reuse the name for the planes layout (different magic)
        ::unlink(path.c_str());
        CHECK(w.open_writer());
        Planes p{};
        p.hand[0].t = 3.0;
        p.hand[0].flags = kPlaneValid;
        p.hand[0].overlay = 7;
        p.hand[0].normal[2] = 1.0f;
        w.write(p);
        PlanesShm r(path.c_str());
        Planes o{};
        CHECK(r.read(o));
        CHECK(o.magic == kPlanesMagic && o.hand[0].overlay == 7 && o.hand[0].normal[2] == 1.0f);
        TipsShm wrong(path.c_str());
        Tips tt{};
        CHECK(!wrong.read(tt));  // wrong magic / size is refused
    }
    ::unlink(path.c_str());
}


// ---- bug-hunt regressions: direct frame stepping with binary-exact numbers (thresholds are compared exactly)
struct Step {
    Toucher tc;
    double t = 100.0;
    uint32_t panel = 1;
    Vec3 normal{0, 0, 1};
    bool extended = true;
    Step() {
        tc.p.press_m = -0.25f;
        tc.p.release_m = 0.5f;
        tc.p.hover_m = 2.0f;
        tc.p.hover_exit_m = 2.5f;
        tc.p.behind_max_m = 4.0f;
        tc.p.slop_m = 1.0f;
        tc.p.hold_s = 0.5f;
        tc.p.tap_max_s = 0.25f;
        tc.p.click_s = 0.0625f;
        tc.p.plane_max_age_s = 1.0f;
    }
    // depth d in front of the panel (point (0,0,0), normal = `normal`), in-plane x, y; advance the clock by dt.
    Output at(double dt, float d, float x = 0, float y = 0) {
        t += dt;
        Input in;
        in.t = t;
        in.tracked = true;
        in.extended = extended;
        in.tip = {x, y, d};
        in.plane_valid = true;
        in.plane_point = {0, 0, 0};
        in.plane_normal = normal;
        in.plane_up = {0, 1, 0};
        in.plane_t = t;
        in.panel_id = panel;
        return tc.update(in);
    }
};

static void test_thresholds_exact() {
    std::puts("exact thresholds");
    {   // depth == press_m is not a press; just below is
        Step s;
        s.at(0.01, 1.0f);
        CHECK(s.at(0.01, -0.25f).state == State::Hover);
        CHECK(s.at(0.01, -0.2500305f).state == State::Contact);
    }
    {   // depth == release_m stays in contact; above releases
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        CHECK(s.at(0.01, 0.5f).state == State::Contact);
        CHECK(s.at(0.01, 0.5001f).state == State::Contact);  // a tap's click is under way (released within tap_max_s)
    }
    {   // a release exactly tap_max_s after contact is still a tap; the next frame later is not
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);               // contact at t0
        const Output tap = s.at(0.25, 1.0f);  // exactly tap_max_s
        CHECK(tap.click);
        Step s2;
        s2.at(0.01, 1.0f);
        s2.at(0.01, -1.0f);
        const Output no = s2.at(0.2501, 1.0f);
        CHECK(!no.click && no.state == State::Hover);
    }
    {   // the tap's click lasts exactly click_s (< click_s is down)
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        CHECK(s.at(0.125, 1.0f).click);           // click starts, tap_t0
        CHECK(s.at(0.03125, 1.0f).click);         // 31 ms in
        CHECK(!s.at(0.03125, 1.0f).click);        // exactly click_s: up
    }
    {   // hold starts exactly at hold_s
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        CHECK(s.at(0.25, -1.0f).state == State::Contact);
        CHECK(s.at(0.125, -1.0f).state == State::Contact);
        CHECK(s.at(0.125, -1.0f).state == State::Hold);  // 0.5 s
    }
    {   // slop: exactly slop_m is still Contact, beyond is Scroll
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        CHECK(s.at(0.01, -1.0f, 1.0f).state == State::Contact);
        CHECK(s.at(0.01, -1.0f, 1.0001f).state == State::Scroll);
    }
}

static void test_bad_clock() {
    std::puts("NaN/inf/backwards time");
    {   // NaN time while flinging must not freeze the stick (NaN decay never ended)
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        for (int i = 1; i <= 20; ++i) s.at(1.0 / 90, -1.0f, 0.1f * i);  // swipe
        Output o = s.at(1.0 / 90, 1.0f, 2.1f);  // release: fling
        CHECK(o.state == State::Fling);
        Input bad;
        bad.t = std::numeric_limits<double>::quiet_NaN();
        bad.tracked = true;
        bad.tip = {0, 0, 1};
        o = s.tc.update(bad);
        CHECK(!o.stick_active && !o.engaged && !o.click);
        CHECK(s.tc.state() == State::Idle);
        o = s.at(0.01, 1.0f);
        CHECK(std::isfinite(o.stick_x) && std::isfinite(o.stick_y) && !o.stick_active);
    }
    {   // inf time
        Step s;
        s.at(0.01, 1.0f);
        Input bad;
        bad.t = std::numeric_limits<double>::infinity();
        bad.tracked = true;
        bad.tip = {0, 0, -1};
        bad.plane_valid = true;
        bad.plane_normal = {0, 0, 1};
        bad.plane_up = {0, 1, 0};
        bad.plane_t = bad.t;
        CHECK(s.tc.update(bad).state == State::Idle);
    }
    {   // time going backwards during a tap's click: no click held until the clock catches up
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        CHECK(s.at(0.125, 1.0f).click);
        Output o = s.at(-50.0, 1.0f);  // clock jumps back 50 s
        CHECK(!o.click && !o.engaged);
        for (int i = 0; i < 20; ++i) CHECK(!s.at(0.01, 1.0f).click);
    }
    {   // time going backwards in Hold: released, no click, not an instant tap/hold later
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        s.at(0.6, -1.0f);
        CHECK(s.tc.state() == State::Hold);
        Output o = s.at(-5.0, -1.0f);
        CHECK(!o.click && o.state == State::Idle);
    }
    {   // NaN / inf inputs: tip, plane
        Step s;
        const float nan = std::numeric_limits<float>::quiet_NaN();
        s.at(0.01, 1.0f);
        Output o = s.at(0.01, nan);
        CHECK(o.state == State::Idle && !o.engaged);
        s.normal = {nan, 0, 1};
        o = s.at(0.01, 1.0f);
        CHECK(!o.engaged && o.state == State::Idle);
        s.normal = {0, 0, std::numeric_limits<float>::infinity()};
        o = s.at(0.01, 1.0f);
        CHECK(!o.engaged);
    }
}

static void test_dt_jump() {
    std::puts("dt jump (stall) does not fake a fast swipe");
    Step s;
    s.at(0.01, 1.0f);
    s.at(0.01, -1.0f);
    s.at(0.01, -1.0f, 0.0f);
    // 2 s stall (plane stays fresh), finger 1.5 units away: velocity over the gap is meaningless
    s.tc.p.plane_max_age_s = 10.0f;
    Output o = s.at(2.0, -1.0f, 1.5f);
    CHECK(std::fabs(o.stick_x) < 0.5f);
}

static void test_plane_flip() {
    std::puts("plane normal flips / panel change");
    {   // hovering 0.5 in front; the normal flips: that is -0.5 'behind', not a press
        Step s;
        s.at(0.01, 1.5f);
        CHECK(s.at(0.01, 1.0f).state == State::Hover);
        s.normal = {0, 0, -1};
        const Output o = s.at(0.01, 1.0f);  // tip z=1 -> depth -1 with the flipped plane
        CHECK(o.state != State::Contact);
        CHECK(s.tc.state() != State::Contact);
        // and it stays idle while the finger stays behind the flipped plane
        for (int i = 0; i < 10; ++i) CHECK(s.at(0.01, 1.0f).state != State::Contact);
    }
    {   // normal flips during contact: release without a click (a tap's click, a scroll, a hold)
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        s.normal = {0, 0, -1};
        Output o = s.at(0.01, 1.0f);  // depth would read +... no tap click
        CHECK(!o.click && o.state != State::Contact);
    }
    {   // panel change while hovering: a finger that is already behind the new panel does not press it
        Step s;
        s.at(0.01, 1.5f);
        CHECK(s.at(0.01, 1.0f).state == State::Hover);
        s.panel = 2;
        const Output o = s.at(0.01, -1.0f);
        CHECK(o.state != State::Contact);
    }
    {   // a gentle tilt (curved panel) does not count as a change
        Step s;
        s.at(0.01, 1.5f);
        s.at(0.01, 1.0f);
        s.normal = normalized({0.1f, 0, 1});
        CHECK(s.at(0.01, 1.0f).state == State::Hover);
        s.normal = normalized({0.2f, 0, 1});
        CHECK(s.at(0.01, -1.0f).state == State::Contact);
    }
}

static void test_reentry_and_interrupts() {
    std::puts("re-press after a tap, fling interrupted, hold then motion, side entry");
    {   // finger goes down again inside the tap's click window: Contact right after the click, not stuck idle
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        CHECK(s.at(0.1, 1.0f).click);   // release -> click
        s.at(0.01, -1.0f);              // pressing again while the click runs
        Output o;
        bool contact = false;
        for (int i = 0; i < 12; ++i) {
            o = s.at(0.01, -1.0f);
            contact = contact || (o.state == State::Contact && !o.click);
        }
        CHECK(contact);
    }
    {   // a fling is interrupted by a new touch: the stick stops and a Contact starts
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        for (int i = 1; i <= 20; ++i) s.at(1.0 / 90, -1.0f, 0.1f * i);
        Output o = s.at(1.0 / 90, 1.0f, 2.1f);
        CHECK(o.state == State::Fling && o.stick_active);
        o = s.at(1.0 / 90, 0.5f, 2.1f);
        CHECK(o.state == State::Fling);
        o = s.at(1.0 / 90, -1.0f, 2.1f);
        CHECK(o.state == State::Contact && !o.stick_active && o.stick_x == 0 && o.stick_y == 0);
    }
    {   // hold, then lots of motion: stays a drag (click down, no stick, no Scroll)
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        s.at(0.6, -1.0f);
        CHECK(s.tc.state() == State::Hold);
        for (int i = 1; i <= 30; ++i) {
            const Output o = s.at(1.0 / 90, -1.0f, 0.05f * i);
            CHECK(o.state == State::Hold && o.click && !o.stick_active);
        }
        const Output up = s.at(0.01, 1.0f, 1.5f);
        CHECK(!up.click && !up.stick_active);
    }
    {   // the hold's click goes down where the finger touched
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f, 0.3f);
        const Output o = s.at(0.6, -1.0f, 0.3f);
        CHECK(o.state == State::Hold && o.click);
        const Vec3 tgt = o.laser_origin + o.laser_dir * s.tc.p.laser_back_m;
        CHECK(std::fabs(tgt.x - 0.3f) < 1e-5f);
    }
    {   // a finger entering from the side while already behind the panel never presses
        Step s;
        for (int i = 0; i < 20; ++i) {
            const Output o = s.at(0.01, -1.0f, 0.1f * i);
            CHECK(o.state == State::Idle && !o.engaged && !o.click);
        }
        // and a finger behind by more than behind_max doesn't either
        CHECK(s.at(0.01, -5.0f).state == State::Idle);
    }
    {   // a tap's click after the plane vanishes during the click: released, nothing stuck
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        CHECK(s.at(0.1, 1.0f).click);
        Input in;
        in.t = s.t + 0.01;
        in.tracked = true;
        in.extended = true;
        in.tip = {0, 0, 1};
        in.plane_valid = false;
        const Output o = s.tc.update(in);
        CHECK(!o.click && !o.engaged);
    }
    {   // enabled turned off mid-hold: released at once, no click, no stick
        Step s;
        s.at(0.01, 1.0f);
        s.at(0.01, -1.0f);
        s.at(0.6, -1.0f);
        Input in;
        in.t = s.t + 0.01;
        in.enabled = false;
        const Output o = s.tc.update(in);
        CHECK(o.state == State::Off && !o.click && !o.engaged && !o.stick_active);
        CHECK(s.at(0.01, 1.0f).state == State::Hover);  // back on: starts fresh
    }
}

int main() {
    test_tap();
    test_hover_jitter();
    test_surface_jitter();
    test_swipe();
    test_hold_drag();
    test_stale_plane();
    test_tracking_lost();
    test_drift();
    test_extended();
    test_shm();
    test_thresholds_exact();
    test_bad_clock();
    test_dt_jump();
    test_plane_flip();
    test_reentry_and_interrupts();
    std::printf("%d checks, %d failed\n", g_checks, g_fail);
    return g_fail ? 1 : 0;
}
