// touchcal_geom.h: the pure maths of touchcal (no OpenVR), header-only and unit-tested (test_touchcal.cpp).
//
//   - Mat34: a rigid 3x4 (OpenVR's matrix layout) with point/direction transforms and their inverses
//   - Panel: the calibration panel (centre, right/up/normal axes, size) and its placement from a head pose
//   - the 7 dots, signed depth and in-plane offset of a fingertip, the timeline (get ready / dots / done)
//   - summary statistics (median, percentiles, hit fraction)
//   - the panel picture (RGBA) with the lit dot and the step number
//
// Spaces: "standing" = SteamVR Standing (y up, metres); "raw" = raw tracking space (where the fingertips live).
// The panel lives in Standing; raw_panel() converts it with the raw->standing matrix.
#pragma once

#include "touch_geom.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>

namespace touchcal {

using touch::Vec3;
using touch::cross;
using touch::dot;
using touch::length;
using touch::normalized;

constexpr float kPi = 3.14159265358979f;

// ---------------------------------------------------------------- rigid transform
struct Mat34 {
    float r[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
    Vec3 t{0, 0, 0};
    Vec3 dir(Vec3 v) const {
        return {r[0][0] * v.x + r[0][1] * v.y + r[0][2] * v.z, r[1][0] * v.x + r[1][1] * v.y + r[1][2] * v.z,
                r[2][0] * v.x + r[2][1] * v.y + r[2][2] * v.z};
    }
    Vec3 point(Vec3 v) const { return dir(v) + t; }
    Vec3 inv_dir(Vec3 v) const {  // R^T v (the rotation is orthonormal)
        return {r[0][0] * v.x + r[1][0] * v.y + r[2][0] * v.z, r[0][1] * v.x + r[1][1] * v.y + r[2][1] * v.z,
                r[0][2] * v.x + r[1][2] * v.y + r[2][2] * v.z};
    }
    Vec3 inv_point(Vec3 v) const { return inv_dir(v - t); }
    bool finite() const {
        for (auto& row : r)
            for (float f : row)
                if (!std::isfinite(f)) return false;
        return touch::finite(t);
    }
    // Column c of the rotation.
    Vec3 col(int c) const { return {r[0][c], r[1][c], r[2][c]}; }
};

// ---------------------------------------------------------------- panel
constexpr float kPanelWidth = 0.35f;       // m
constexpr float kPanelAspect = 0.75f;      // height / width (4:3)
constexpr float kPanelDistance = 0.45f;    // m in front of the head (horizontal)
constexpr float kPanelBelowEye = 0.15f;    // centre this far below the head
constexpr float kPanelTiltDeg = 15.f;      // tilted back
constexpr float kDotDiameter = 0.03f;      // m

struct Panel {
    Vec3 c;      // centre
    Vec3 right;  // unit, panel +x (image right)
    Vec3 up;     // unit, panel +y (image up, in the plane)
    Vec3 n;      // unit normal, toward the user (right x up = n)
    float w = kPanelWidth, h = kPanelWidth * kPanelAspect;
};

// Horizontal forward of a head pose (the head looks along its -z). When looking (nearly) straight up or down the
// head's up axis gives the direction instead (looking down: up points forward; looking up: it points back).
inline Vec3 horizontal_forward(const Mat34& head) {
    const Vec3 f = head.col(2) * -1.f;
    Vec3 h{f.x, 0, f.z};
    if (length(h) >= 0.2f) return normalized(h);
    const Vec3 u = head.col(1);
    Vec3 g{u.x, 0, u.z};
    if (f.y > 0) g = g * -1.f;
    if (length(g) >= 0.05f) return normalized(g);
    return {0, 0, -1};
}

// The panel in Standing from the head pose in Standing: dist m ahead horizontally, `below` m under the head, yaw-only
// orientation (right is horizontal), tilted back by tilt_deg so that it faces up toward the eyes.
inline Panel place_panel(const Mat34& head, float dist = kPanelDistance, float below = kPanelBelowEye,
                         float tilt_deg = kPanelTiltDeg, float width = kPanelWidth) {
    const Vec3 world_up{0, 1, 0};
    const Vec3 f = horizontal_forward(head);
    const float a = tilt_deg * kPi / 180.f, ca = std::cos(a), sa = std::sin(a);
    Panel p;
    p.right = normalized(cross(f, world_up));
    p.n = normalized(f * -ca + world_up * sa);
    p.up = normalized(f * sa + world_up * ca);
    p.c = head.t + f * dist - world_up * below;
    p.w = width;
    p.h = width * kPanelAspect;
    return p;
}

// The same panel expressed in raw space; `r2s` is the raw -> standing matrix.
inline Panel raw_panel(const Panel& p, const Mat34& r2s) {
    Panel q = p;
    q.c = r2s.inv_point(p.c);
    q.right = r2s.inv_dir(p.right);
    q.up = r2s.inv_dir(p.up);
    q.n = r2s.inv_dir(p.n);
    return q;
}

// ---------------------------------------------------------------- dots
constexpr int kNumDots = 7;
struct DotFrac { float fx, fy; };  // fraction of the width from the left, of the height from the top
constexpr DotFrac kDotFrac[kNumDots] = {
    {0.50f, 0.50f},                   // centre
    {0.30f, 0.30f}, {0.70f, 0.30f},   // top left, top right
    {0.70f, 0.70f}, {0.30f, 0.70f},   // bottom right, bottom left
    {0.15f, 0.50f}, {0.85f, 0.50f},   // left middle, right middle
};
inline const char* dot_name(int i) {
    static const char* const n[kNumDots] = {"centre", "top-left", "top-right", "bottom-right", "bottom-left",
                                            "left-middle", "right-middle"};
    return (i >= 0 && i < kNumDots) ? n[i] : "?";
}

// Position of dot i in the panel's own coordinates (metres right / up of the centre).
inline void dot_uv(const Panel& p, int i, float& u, float& v) {
    u = (kDotFrac[i].fx - 0.5f) * p.w;
    v = (0.5f - kDotFrac[i].fy) * p.h;
}
inline Vec3 dot_position(const Panel& p, int i) {
    float u, v;
    dot_uv(p, i, u, v);
    return p.c + p.right * u + p.up * v;
}

// Signed distance of a point from the panel plane (+ in front, toward the user).
inline float depth_of(const Panel& p, Vec3 pt) { return dot(pt - p.c, p.n); }
// In-plane offset of a point from dot i: dx to the right, dy up, metres.
struct Offset { float dx, dy; };
inline Offset offset_of(const Panel& p, int i, Vec3 pt) {
    const Vec3 d = pt - dot_position(p, i);
    return {dot(d, p.right), dot(d, p.up)};
}

// ---------------------------------------------------------------- timeline
constexpr double kReadyS = 3.0, kPerDotS = 5.0, kDoneS = 2.0, kWindowS = 3.0;  // window: the last 3 s of a dot
constexpr double kTotalDotsS = kReadyS + kPerDotS * kNumDots;                 // 38
constexpr double kTotalS = kTotalDotsS + kDoneS;                              // 40
constexpr double kMaxDurationS = 60.0, kDefaultDurationS = 45.0;

inline double clamp_duration(double d) {
    if (!std::isfinite(d) || d <= 0) return kDefaultDurationS;
    return std::min(d, kMaxDurationS);
}

enum class Kind { Ready, Dot, Done, Finished };
struct Phase {
    Kind kind;
    int dot;         // -1 outside the dot phase
    double in_phase; // seconds since the phase (or dot) began
    bool in_window;  // Dot only: in the last kWindowS seconds
};
inline Phase phase_at(double t) {
    if (!(t >= 0)) return {Kind::Ready, -1, 0, false};
    if (t < kReadyS) return {Kind::Ready, -1, t, false};
    if (t < kTotalDotsS) {
        const double s = t - kReadyS;
        int i = int(s / kPerDotS);
        if (i >= kNumDots) i = kNumDots - 1;
        const double in = s - i * kPerDotS;
        return {Kind::Dot, i, in, in >= kPerDotS - kWindowS};
    }
    if (t < kTotalS) return {Kind::Done, -1, t - kTotalDotsS, false};
    return {Kind::Finished, -1, t - kTotalS, false};
}
inline const char* kind_name(Kind k) {
    switch (k) {
        case Kind::Ready: return "ready";
        case Kind::Dot: return "dot";
        case Kind::Done: return "done";
        default: return "end";
    }
}
// Which picture to show: 0 get ready, 1..7 the lit dot (index + 1), 8 done. -1 once finished.
inline int frame_of(const Phase& p) {
    switch (p.kind) {
        case Kind::Ready: return 0;
        case Kind::Dot: return p.dot + 1;
        case Kind::Done: return kNumDots + 1;
        default: return -1;
    }
}

// ---------------------------------------------------------------- statistics
struct Sample {
    bool tracked = false;
    float depth = NAN, dx = NAN, dy = NAN;
};
// Linear-interpolated percentile (q in [0,1]) of a copy of v; NaN when empty.
inline double percentile(std::vector<double> v, double q) {
    if (v.empty()) return NAN;
    std::sort(v.begin(), v.end());
    const double pos = std::clamp(q, 0.0, 1.0) * double(v.size() - 1);
    const size_t lo = size_t(std::floor(pos)), hi = size_t(std::ceil(pos));
    return v[lo] + (v[hi] - v[lo]) * (pos - double(lo));
}
constexpr float kTouchDepthM = 0.01f, kTouchLateralM = 0.015f;
struct HandStats {
    int n = 0;          // samples in the window
    int n_tracked = 0;  // of those, with a valid fingertip
    double depth_med = NAN, depth_p10 = NAN, depth_p90 = NAN;  // m (+ in front)
    double err_med_mm = NAN;                                    // in-plane distance from the dot
    double frac_touch = NAN;      // |depth| < 1 cm and lateral error < 1.5 cm, of the tracked samples
    double frac_touch_all = NAN;  // the same, of all samples in the window
    double tracked_frac = NAN;    // n_tracked / n
};
inline HandStats summarize(const std::vector<Sample>& s) {
    HandStats r;
    r.n = int(s.size());
    std::vector<double> depth, err;
    int touch = 0;
    for (const Sample& x : s) {
        if (!x.tracked || !std::isfinite(x.depth) || !std::isfinite(x.dx) || !std::isfinite(x.dy)) continue;
        ++r.n_tracked;
        depth.push_back(x.depth);
        const double lat = std::hypot(double(x.dx), double(x.dy));
        err.push_back(lat * 1000.0);
        if (std::fabs(x.depth) < kTouchDepthM && lat < kTouchLateralM) ++touch;
    }
    if (r.n > 0) r.tracked_frac = double(r.n_tracked) / r.n;
    if (r.n_tracked > 0) {
        r.depth_med = percentile(depth, 0.5);
        r.depth_p10 = percentile(depth, 0.1);
        r.depth_p90 = percentile(depth, 0.9);
        r.err_med_mm = percentile(err, 0.5);
        r.frac_touch = double(touch) / r.n_tracked;
        r.frac_touch_all = double(touch) / r.n;
    }
    return r;
}

// ---------------------------------------------------------------- the picture
constexpr int kImgW = 480, kImgH = 360;  // 4:3

namespace detail {
// 3x5 block glyphs, one row per entry, bit 2 = left column.
inline const uint8_t* glyph(char c) {
    static const uint8_t g[][5] = {
        {7, 5, 5, 5, 7}, {2, 6, 2, 2, 7}, {7, 1, 7, 4, 7}, {7, 1, 7, 1, 7}, {5, 5, 7, 1, 1},
        {7, 4, 7, 1, 7}, {7, 4, 7, 5, 7}, {7, 1, 1, 1, 1}, {7, 5, 7, 5, 7}, {7, 5, 7, 1, 7},
        {1, 1, 2, 4, 4},  // '/'
        {0, 0, 7, 0, 0},  // '-'
    };
    if (c >= '0' && c <= '9') return g[c - '0'];
    if (c == '/') return g[10];
    return g[11];
}
struct Img {
    std::vector<uint8_t> px;
    int w, h;
    // Source-over blend of colour (r,g,b) with coverage a in [0,1].
    void blend(int x, int y, float r, float g, float b, float a) {
        if (x < 0 || y < 0 || x >= w || y >= h || !(a > 0)) return;
        uint8_t* p = &px[(size_t(y) * w + x) * 4];
        const float pa = p[3] / 255.f, oa = a + pa * (1 - a);
        if (oa <= 0) return;
        const float k = pa * (1 - a);
        p[0] = uint8_t(std::clamp((r * a + p[0] * k) / oa, 0.f, 255.f) + 0.5f);
        p[1] = uint8_t(std::clamp((g * a + p[1] * k) / oa, 0.f, 255.f) + 0.5f);
        p[2] = uint8_t(std::clamp((b * a + p[2] * k) / oa, 0.f, 255.f) + 0.5f);
        p[3] = uint8_t(std::clamp(oa * 255.f, 0.f, 255.f) + 0.5f);
    }
    // Filled disc (r_in = 0) or ring between r_in and r_out, anti-aliased.
    void disc(float cx, float cy, float r_out, float r_in, float r, float g, float b) {
        const int x0 = int(cx - r_out - 2), x1 = int(cx + r_out + 2), y0 = int(cy - r_out - 2), y1 = int(cy + r_out + 2);
        for (int y = y0; y <= y1; ++y)
            for (int x = x0; x <= x1; ++x) {
                const float d = std::hypot(x + 0.5f - cx, y + 0.5f - cy);
                float a = std::clamp(r_out + 0.5f - d, 0.f, 1.f);
                if (r_in > 0) a *= std::clamp(d - r_in + 0.5f, 0.f, 1.f);
                blend(x, y, r, g, b, a);
            }
    }
    void rect(int x0, int y0, int x1, int y1, float r, float g, float b, float a = 1.f) {
        for (int y = y0; y < y1; ++y)
            for (int x = x0; x < x1; ++x) blend(x, y, r, g, b, a);
    }
};
}  // namespace detail

// frame: 0 get ready (all grey), 1..7 lit dot index frame-1, 8 done (all dim green). RGBA, kImgW x kImgH.
inline std::vector<uint8_t> render_frame(int frame) {
    using detail::Img;
    Img im;
    im.w = kImgW;
    im.h = kImgH;
    const bool done = frame == kNumDots + 1;
    im.px.assign(size_t(kImgW) * kImgH * 4, 0);
    // background (nearly opaque so the room doesn't distract) and a frame line
    im.rect(0, 0, kImgW, kImgH, done ? 14.f : 22.f, done ? 40.f : 22.f, done ? 22.f : 28.f, 0.94f);
    im.rect(0, 0, kImgW, 3, 90, 90, 100);
    im.rect(0, kImgH - 3, kImgW, kImgH, 90, 90, 100);
    im.rect(0, 0, 3, kImgH, 90, 90, 100);
    im.rect(kImgW - 3, 0, kImgW, kImgH, 90, 90, 100);
    const float px_per_m = kImgW / kPanelWidth, rad = 0.5f * kDotDiameter * px_per_m;
    for (int i = 0; i < kNumDots; ++i) {
        const float cx = kDotFrac[i].fx * kImgW, cy = kDotFrac[i].fy * kImgH;
        const bool lit = frame == i + 1;
        if (lit) {
            im.disc(cx, cy, rad * 1.75f, rad * 1.75f - 4.f, 120, 255, 140);  // ring
            im.disc(cx, cy, rad, 0, 40, 255, 70);
        } else if (done) {
            im.disc(cx, cy, rad, 0, 60, 150, 80);
        } else {
            im.disc(cx, cy, rad, 0, 125, 125, 132);
        }
    }
    // step number "k/7" (0/7 while getting ready), block digits, top left
    char txt[8];
    const int step = frame <= 0 ? 0 : std::min(frame, kNumDots);
    std::snprintf(txt, sizeof txt, "%d/%d", step, kNumDots);
    const int cell = 9, gap = cell;
    int x = 18;
    for (const char* c = txt; *c; ++c) {
        const uint8_t* g = detail::glyph(*c);
        for (int row = 0; row < 5; ++row)
            for (int col = 0; col < 3; ++col)
                if (g[row] & (4 >> col))
                    im.rect(x + col * cell, 16 + row * cell, x + (col + 1) * cell, 16 + (row + 1) * cell, 225, 225, 230);
        x += 3 * cell + gap;
    }
    return im.px;
}

}  // namespace touchcal
