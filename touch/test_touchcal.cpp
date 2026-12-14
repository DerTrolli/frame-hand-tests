// Unit tests for touchcal/touchcal_geom.h. Run from the repo root:
//   g++ -std=c++20 -Wall -Wextra -Werror -I touch touch/test_touchcal.cpp -o /tmp/test_touchcal && /tmp/test_touchcal
#include "touchcal/touchcal_geom.h"

#include <cstdio>

using namespace touchcal;

static int g_fail = 0, g_checks = 0;
#define CHECK(c) do { ++g_checks; if (!(c)) { ++g_fail; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
#define NEAR(a, b, tol) do { ++g_checks; const double aa = (a), bb = (b); if (!(std::fabs(aa - bb) <= (tol))) { ++g_fail; \
    std::printf("FAIL %s:%d  %s = %g, want %s = %g\n", __FILE__, __LINE__, #a, aa, #b, bb); } } while (0)

// Head pose in Standing: yaw about +y, pitch about the head's x (positive = looking up), at position p.
static Mat34 head_pose(float yaw_deg, float pitch_deg, Vec3 p) {
    const float y = yaw_deg * kPi / 180, q = pitch_deg * kPi / 180;
    const float cy = std::cos(y), sy = std::sin(y), cq = std::cos(q), sq = std::sin(q);
    // R = Ry * Rx
    const float Ry[3][3] = {{cy, 0, sy}, {0, 1, 0}, {-sy, 0, cy}};
    const float Rx[3][3] = {{1, 0, 0}, {0, cq, -sq}, {0, sq, cq}};
    Mat34 m;
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) {
            m.r[i][j] = 0;
            for (int k = 0; k < 3; ++k) m.r[i][j] += Ry[i][k] * Rx[k][j];
        }
    m.t = p;
    return m;
}
static Mat34 some_r2s() {  // a yawed, shifted raw -> standing
    Mat34 m = head_pose(37.f, 0.f, {0.3f, -0.8f, 1.1f});
    return m;
}

static void test_panel_placement() {
    const float yaws[] = {0, 30, 90, 135, 180, -75};
    const float pitches[] = {0, 20, -30, 45, -60, 80, -85};
    for (float yaw : yaws)
        for (float pitch : pitches) {
            const Vec3 eye{0.2f, 1.6f, -0.4f};
            const Mat34 h = head_pose(yaw, pitch, eye);
            const Panel p = place_panel(h);
            // orthonormal, right-handed
            NEAR(length(p.right), 1, 1e-5); NEAR(length(p.up), 1, 1e-5); NEAR(length(p.n), 1, 1e-5);
            NEAR(dot(p.right, p.up), 0, 1e-5); NEAR(dot(p.right, p.n), 0, 1e-5); NEAR(dot(p.up, p.n), 0, 1e-5);
            const Vec3 rxu = cross(p.right, p.up);
            NEAR(rxu.x, p.n.x, 1e-5); NEAR(rxu.y, p.n.y, 1e-5); NEAR(rxu.z, p.n.z, 1e-5);
            // upright: right is horizontal, up leans back 15 deg from vertical
            NEAR(p.right.y, 0, 1e-5);
            NEAR(p.up.y, std::cos(15 * kPi / 180), 1e-5);
            NEAR(p.n.y, std::sin(15 * kPi / 180), 1e-5);
            // 0.45 m out horizontally, 0.15 m below the eye
            const Vec3 d = p.c - eye;
            NEAR(std::hypot(d.x, d.z), 0.45, 1e-5);
            NEAR(d.y, -0.15, 1e-5);
            // in front of where the head looks (horizontally), faces the head: the head is on the + side of the plane
            const Vec3 f = horizontal_forward(h);
            NEAR(dot(Vec3{d.x, 0, d.z}, f), 0.45, 1e-5);
            CHECK(depth_of(p, eye) > 0.3f);
            // the normal points back to the viewer and up: n . (eye - c) is ~ the distance to the head
            NEAR(dot(p.n, normalized(eye - p.c)), std::cos(std::atan2(0.15, 0.45) - 15 * kPi / 180), 1e-4);
            // size
            NEAR(p.w, 0.35, 1e-6); NEAR(p.h / p.w, 0.75, 1e-6);
        }
    // known case: head at origin looking along -z, level
    const Panel p = place_panel(head_pose(0, 0, {0, 1.5f, 0}));
    NEAR(p.c.x, 0, 1e-6); NEAR(p.c.y, 1.35, 1e-6); NEAR(p.c.z, -0.45, 1e-6);
    NEAR(p.right.x, 1, 1e-6);
    NEAR(p.n.z, std::cos(15 * kPi / 180), 1e-6);
    // yaw 90 deg (turned to -x): the panel is at -x
    const Panel q = place_panel(head_pose(90, 0, {0, 1.5f, 0}));
    NEAR(q.c.x, -0.45, 1e-5); NEAR(q.c.z, 0, 1e-5);
}

static void test_dots() {
    const Panel p = place_panel(head_pose(20, 10, {0, 1.6f, 0}));
    // centre dot at the centre; corners at 30/70 %
    const Vec3 c0 = dot_position(p, 0);
    NEAR(length(c0 - p.c), 0, 1e-6);
    for (int i = 0; i < kNumDots; ++i) {
        NEAR(depth_of(p, dot_position(p, i)), 0, 1e-6);  // all in the plane
        float u, v;
        dot_uv(p, i, u, v);
        NEAR(u, (kDotFrac[i].fx - 0.5) * 0.35, 1e-6);
        NEAR(v, (0.5 - kDotFrac[i].fy) * 0.2625, 1e-6);
    }
    float u, v;
    dot_uv(p, 1, u, v);  // top-left
    NEAR(u, -0.2 * 0.35, 1e-6); NEAR(v, 0.2 * 0.2625, 1e-6);
    dot_uv(p, 3, u, v);  // bottom-right
    NEAR(u, 0.2 * 0.35, 1e-6); NEAR(v, -0.2 * 0.2625, 1e-6);
    dot_uv(p, 5, u, v);
    CHECK(u < -0.05f); NEAR(v, 0, 1e-6);
    dot_uv(p, 6, u, v);
    CHECK(u > 0.05f); NEAR(v, 0, 1e-6);
    // 7 distinct dots, all inside the panel with 3 cm dots fully visible
    for (int i = 0; i < kNumDots; ++i) {
        dot_uv(p, i, u, v);
        CHECK(std::fabs(u) + 0.015f < p.w / 2 && std::fabs(v) + 0.015f < p.h / 2);
        for (int j = 0; j < i; ++j) CHECK(length(dot_position(p, i) - dot_position(p, j)) > 0.05f);
    }
}

static void test_raw_roundtrip() {
    const Mat34 r2s = some_r2s();
    const Panel st = place_panel(head_pose(-50, 15, {1.f, 1.7f, 2.f}));
    const Panel raw = raw_panel(st, r2s);
    // lengths and orthogonality preserved
    NEAR(length(raw.n), 1, 1e-5); NEAR(dot(raw.right, raw.up), 0, 1e-5);
    for (int i = 0; i < kNumDots; ++i) {
        const Vec3 s = dot_position(st, i);
        const Vec3 r = dot_position(raw, i);       // computed in raw space
        const Vec3 r2 = r2s.inv_point(s);          // standing -> raw
        NEAR(length(r - r2), 0, 1e-5);
        const Vec3 s2 = r2s.point(r);              // raw -> standing -> matches
        NEAR(length(s2 - s), 0, 1e-5);
        const Vec3 back = r2s.inv_point(r2s.point(r));  // raw -> standing -> raw
        NEAR(length(back - r), 0, 1e-5);
    }
    // depth and offsets are invariant under the change of space
    const Vec3 tip_s = dot_position(st, 2) + st.n * 0.02f + st.right * 0.004f;
    const Vec3 tip_r = r2s.inv_point(tip_s);
    NEAR(depth_of(raw, tip_r), depth_of(st, tip_s), 1e-5);
    NEAR(offset_of(raw, 2, tip_r).dx, offset_of(st, 2, tip_s).dx, 1e-5);
    NEAR(offset_of(raw, 2, tip_r).dy, offset_of(st, 2, tip_s).dy, 1e-5);
    // directions: R^T R = I
    const Vec3 v{0.3f, -0.5f, 0.8f};
    const Vec3 w = r2s.inv_dir(r2s.dir(v));
    NEAR(length(w - v), 0, 1e-5);
}

static void test_depth_offset() {
    const Panel p = place_panel(head_pose(33, -12, {0.1f, 1.55f, 0.2f}));
    for (int i = 0; i < kNumDots; ++i) {
        const Vec3 on = dot_position(p, i);
        NEAR(depth_of(p, on), 0, 1e-6);
        NEAR(offset_of(p, i, on).dx, 0, 1e-6);
        NEAR(offset_of(p, i, on).dy, 0, 1e-6);
        const Vec3 front = on + p.n * 0.02f;
        NEAR(depth_of(p, front), 0.02, 1e-6);
        NEAR(offset_of(p, i, front).dx, 0, 1e-6);
        NEAR(offset_of(p, i, front).dy, 0, 1e-6);
        NEAR(depth_of(p, on - p.n * 0.01f), -0.01, 1e-6);
        // right and up signs
        const Offset r = offset_of(p, i, on + p.right * 0.012f);
        NEAR(r.dx, 0.012, 1e-6); NEAR(r.dy, 0, 1e-6);
        const Offset u = offset_of(p, i, on + p.up * 0.007f);
        NEAR(u.dx, 0, 1e-6); NEAR(u.dy, 0.007, 1e-6);
        const Offset l = offset_of(p, i, on - p.right * 0.01f - p.up * 0.02f);
        NEAR(l.dx, -0.01, 1e-6); NEAR(l.dy, -0.02, 1e-6);
    }
    // "right" really is to the user's right: facing -z, panel right is +x; up is +y-ish
    const Panel q = place_panel(head_pose(0, 0, {0, 1.5f, 0}));
    CHECK(q.right.x > 0.99f); CHECK(q.up.y > 0.9f); CHECK(q.n.z > 0.9f);
}

static void test_timeline() {
    CHECK(phase_at(0).kind == Kind::Ready);
    CHECK(phase_at(2.99).kind == Kind::Ready);
    CHECK(phase_at(3.0).kind == Kind::Dot && phase_at(3.0).dot == 0 && !phase_at(3.0).in_window);
    CHECK(phase_at(5.9).dot == 0 && phase_at(5.9).in_window);
    CHECK(phase_at(8.0).dot == 1);
    CHECK(phase_at(37.99).dot == 6 && phase_at(37.99).in_window);
    CHECK(phase_at(38.0).kind == Kind::Done);
    CHECK(phase_at(39.99).kind == Kind::Done);
    CHECK(phase_at(40.0).kind == Kind::Finished);
    NEAR(kTotalDotsS, 38, 1e-9); NEAR(kTotalS, 40, 1e-9);
    CHECK(frame_of(phase_at(1)) == 0 && frame_of(phase_at(3.1)) == 1 && frame_of(phase_at(36)) == 7 &&
          frame_of(phase_at(39)) == 8 && frame_of(phase_at(41)) == -1);
    NEAR(clamp_duration(100), 60, 0); NEAR(clamp_duration(10), 10, 0);
    NEAR(clamp_duration(-1), 45, 0); NEAR(clamp_duration(NAN), 45, 0);
}

static void test_stats() {
    CHECK(std::isnan(percentile({}, 0.5)));
    NEAR(percentile({5}, 0.9), 5, 0);
    NEAR(percentile({1, 2, 3, 4, 5}, 0.5), 3, 1e-12);
    NEAR(percentile({4, 1, 3, 2}, 0.5), 2.5, 1e-12);
    NEAR(percentile({0, 10}, 0.1), 1, 1e-12);
    std::vector<double> v;
    for (int i = 0; i <= 100; ++i) v.push_back(i);
    NEAR(percentile(v, 0.1), 10, 1e-9); NEAR(percentile(v, 0.9), 90, 1e-9);

    // synthetic: 100 samples; depth 0.005 .. in front, lateral (3,4) mm = 5 mm, plus 20 bad ones, 10 untracked
    std::vector<Sample> s;
    for (int i = 0; i < 70; ++i) s.push_back({true, 0.005f, 0.003f, 0.004f});   // hits
    for (int i = 0; i < 10; ++i) s.push_back({true, 0.03f, 0.003f, 0.004f});    // too far in front
    for (int i = 0; i < 10; ++i) s.push_back({true, 0.0f, 0.02f, 0.0f});        // lateral 2 cm
    for (int i = 0; i < 10; ++i) s.push_back({false, NAN, NAN, NAN});           // not tracked
    HandStats h = summarize(s);
    CHECK(h.n == 100 && h.n_tracked == 90);
    NEAR(h.tracked_frac, 0.9, 1e-12);
    NEAR(h.depth_med, 0.005, 1e-6);
    NEAR(h.err_med_mm, 5.0, 1e-4);
    NEAR(h.frac_touch, 70.0 / 90, 1e-12);
    NEAR(h.frac_touch_all, 0.7, 1e-12);
    CHECK(h.depth_p10 <= h.depth_med && h.depth_med <= h.depth_p90);
    NEAR(h.depth_p10, 0.0, 1e-6);   // 10 of 90 are 0.0 -> p10 at index 8.9 -> 0
    NEAR(h.depth_p90, 0.03, 1e-6);  // top 10 are 0.03 -> p90 at index 80.1 -> 0.03
    // boundaries are strict
    std::vector<Sample> b = {{true, 0.01f, 0, 0}, {true, 0.0f, 0.015f, 0}, {true, 0.0099f, 0.0149f, 0}};
    NEAR(summarize(b).frac_touch, 1.0 / 3, 1e-12);
    // empty / all untracked
    HandStats e = summarize({});
    CHECK(e.n == 0 && std::isnan(e.depth_med) && std::isnan(e.tracked_frac));
    HandStats u = summarize({{false, NAN, NAN, NAN}, {false, NAN, NAN, NAN}});
    CHECK(u.n == 2 && u.n_tracked == 0 && std::isnan(u.frac_touch));
    NEAR(u.tracked_frac, 0, 0);
    // NaN with tracked flag is ignored, not propagated
    HandStats n = summarize({{true, NAN, 0, 0}, {true, 0.0f, 0, 0}});
    CHECK(n.n_tracked == 1);
    NEAR(n.depth_med, 0, 1e-9);
}

static void test_picture() {
    const auto grey = render_frame(0), lit = render_frame(1), done = render_frame(kNumDots + 1);
    CHECK(grey.size() == size_t(kImgW) * kImgH * 4 && lit.size() == grey.size());
    auto at = [&](const std::vector<uint8_t>& im, int i) {
        const int x = int(kDotFrac[i].fx * kImgW), y = int(kDotFrac[i].fy * kImgH);
        return &im[(size_t(y) * kImgW + x) * 4];
    };
    CHECK(at(lit, 0)[1] > 200 && at(lit, 0)[0] < 80);      // lit dot is green
    CHECK(at(grey, 0)[1] < 160 && at(grey, 0)[0] > 100);   // grey otherwise
    CHECK(at(lit, 1)[1] < 160);                             // others stay grey
    CHECK(at(done, 3)[1] > at(done, 3)[0] + 50);            // done: green-ish
    CHECK(lit != grey);
    // the PNG encoder accepts it
    const auto png = touch::geom::png_encode_rgba(kImgW, kImgH, lit);
    CHECK(png.size() > 1000 && png[1] == 'P');
}

int main() {
    test_panel_placement();
    test_dots();
    test_raw_roundtrip();
    test_depth_offset();
    test_timeline();
    test_stats();
    test_picture();
    std::printf("%s: %d checks, %d failed\n", g_fail ? "FAILED" : "ok", g_checks, g_fail);
    return g_fail ? 1 : 0;
}
