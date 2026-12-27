// Pure helpers of handrec-panel (no OpenVR), tested by test_panel_core.cpp on any machine.
#pragma once
#include <cmath>
#include <csignal>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>

#include <algorithm>
#include <cmath>

namespace handrec {

// A card placed `dist` metres ahead of the head, turned to face it, level (yaw only), `up` metres above eye height.
// `head` is a row-major 3x4 head-to-world matrix (OpenVR HmdMatrix34_t layout). Writes a 3x4 matrix to `out`.
inline void place_card(const float head[3][4], float dist, float up, float out[3][4]) {
    float fx = -head[0][2], fz = -head[2][2];          // the head looks along its -Z
    float n = std::sqrt(fx * fx + fz * fz);
    if (n < 1e-4f) { fx = 0.f; fz = -1.f; n = 1.f; }   // looking straight up or down: fall back to world -Z
    fx /= n;
    fz /= n;
    // The overlay is seen from its +Z side, so its +Z must point back at the head: (sin a, 0, cos a) = (-fx, 0, -fz).
    const float s = -fx, c = -fz;
    const float rot[3][3] = {{c, 0.f, s}, {0.f, 1.f, 0.f}, {-s, 0.f, c}};
    for (int r = 0; r < 3; ++r)
        for (int k = 0; k < 3; ++k) out[r][k] = rot[r][k];
    out[0][3] = head[0][3] + fx * dist;
    out[1][3] = head[1][3] + up;
    out[2][3] = head[2][3] + fz * dist;
}

// Degrees between where the head looks (its -Z) and the direction to a point: the dry run checks with this that the
// card is in front of the head (under ~35 degrees = in view).
inline float view_angle(const float head[3][4], const float point[3]) {
    const float fx = -head[0][2], fy = -head[1][2], fz = -head[2][2];
    float dx = point[0] - head[0][3], dy = point[1] - head[1][3], dz = point[2] - head[2][3];
    const float nf = std::sqrt(fx * fx + fy * fy + fz * fz), nd = std::sqrt(dx * dx + dy * dy + dz * dz);
    if (nf < 1e-6f || nd < 1e-6f) return 180.f;
    float c = (fx * dx + fy * dy + fz * dz) / (nf * nd);
    c = c > 1.f ? 1.f : c < -1.f ? -1.f : c;
    return std::acos(c) * 57.29578f;
}

// Where the floating card stands, kept steady (Dec 15 B2: re-placing it in front of the head every second looked like
// flicker). It is placed once; it moves only when the head turns more than `turn_deg` away from it (yaw only, never while
// looking steeply up or down) or walks more than
// `walk_m` from where it was placed, and then glides there (a fraction of the way each tick) instead of jumping.
struct CardPlacer {
    float dist = 1.3f, up = 0.08f, turn_deg = 45.f, walk_m = 0.5f, ease = 0.12f, steep_deg = 40.f;
    bool placed = false, gliding = false;
    float yaw = 0.f, pos[3] = {0.f, 0.f, 0.f}, anchor[3] = {0.f, 0.f, 0.f};

    static float head_yaw(const float head[3][4]) {
        const float fx = -head[0][2], fz = -head[2][2];
        if (fx * fx + fz * fz < 1e-8f) return 0.f;
        return std::atan2(-fx, -fz);          // the card's yaw: its +Z = (sin, 0, cos) points back at the head
    }
    void goal(const float head[3][4], float& gy, float g[3]) const {
        float m[3][4];
        place_card(head, dist, up, m);
        gy = head_yaw(head);
        for (int k = 0; k < 3; ++k) g[k] = m[k][3];
    }
    void matrix(float out[3][4]) const {
        const float s = std::sin(yaw), c = std::cos(yaw);
        const float rot[3][3] = {{c, 0.f, s}, {0.f, 1.f, 0.f}, {-s, 0.f, c}};
        for (int r = 0; r < 3; ++r) {
            for (int k = 0; k < 3; ++k) out[r][k] = rot[r][k];
            out[r][3] = pos[r];
        }
    }
    // Degrees the head looks up (+) or down (-). Looking steeply down at the hands, its yaw swings with every small
    // tilt (Trolli, Dec 18: "the hands started to rotate around my hips"), so the card ignores turns then.
    static float head_pitch(const float head[3][4]) {
        const float fy = -head[1][2];
        return std::asin(fy > 1.f ? 1.f : fy < -1.f ? -1.f : fy) * 57.29578f;
    }
    // Degrees between where the head faces (level) and where the card stands: turns only, never looking up or down.
    float yaw_off(const float head[3][4]) const {
        float d = head_yaw(head) - yaw;
        while (d > 3.14159265f) d -= 6.28318531f;
        while (d < -3.14159265f) d += 6.28318531f;
        return std::fabs(d) * 57.29578f;
    }
    bool steep(const float head[3][4]) const { return std::fabs(head_pitch(head)) > steep_deg; }
    // Ask for a gentle re-centre (a new take): glides only if the card is off to the side by more than `deg`.
    void recenter(const float head[3][4], float deg = 30.f) {
        if (placed && !steep(head) && yaw_off(head) > deg) gliding = true;
    }
    // One tick (~30 ms). Returns true when `out` holds a new transform to apply.
    bool step(const float head[3][4], float out[3][4]) {
        float gy, g[3];
        goal(head, gy, g);
        if (!placed) {
            yaw = gy;
            for (int k = 0; k < 3; ++k) pos[k] = g[k], anchor[k] = head[k][3];
            placed = true;
            gliding = false;
            matrix(out);
            return true;
        }
        if (steep(head)) return false;                       // looking down at the hands (or up): stay put
        if (!gliding) {
            float dx = head[0][3] - anchor[0], dz = head[2][3] - anchor[2];
            if (yaw_off(head) > turn_deg || std::sqrt(dx * dx + dz * dz) > walk_m) gliding = true;
            else return false;
        }
        float dy = gy - yaw;                                   // the short way round
        while (dy > 3.14159265f) dy -= 6.28318531f;
        while (dy < -3.14159265f) dy += 6.28318531f;
        yaw += dy * ease;
        float left = 0.f;
        for (int k = 0; k < 3; ++k) {
            pos[k] += (g[k] - pos[k]) * ease;
            left += (g[k] - pos[k]) * (g[k] - pos[k]);
        }
        if (std::sqrt(left) < 0.01f && std::fabs(dy) < 0.01f) {   // there: settle
            yaw = gy;
            for (int k = 0; k < 3; ++k) pos[k] = g[k], anchor[k] = head[k][3];
            gliding = false;
        }
        matrix(out);
        return true;
    }
};

// OpenVR counts mouse y from the bottom of the overlay; the app's layouts count from the top.
inline int top_y(float mouse_y, int height) { return int(std::lround(float(height) - mouse_y)); }

// A click's row from the top of the app's picture. SteamVR reports mouse y through the overlay's texture bounds:
// with files (bounds 0..1) y counts from the bottom; with GL textures shown through flipped bounds (v 1..0, so the
// picture is the right way up) y already counts from the top (Dec 16: clicks landed mirrored, bottom <-> top).
inline int click_y(float mouse_y, int height, bool bounds_flipped) {
    return bounds_flipped ? int(std::lround(mouse_y)) : top_y(mouse_y, height);
}

// GL textures start at the bottom row; the app's pictures start at the top. The rows are turned over in memory
// before the upload, so every overlay keeps the normal texture bounds (0..1) like the file path. Dec 20: with
// flipped bounds instead, the tab once showed upside down on its first open after a restart while the clicks
// still counted as flipped (the bounds had not taken effect yet); nothing depends on the bounds any more.
inline void flip_rows(unsigned char* px, int w, int h, int bytes_per_px = 4) {
    const size_t row = size_t(w) * size_t(bytes_per_px);
    std::vector<unsigned char> tmp(row);
    for (int a = 0, b = h - 1; a < b; ++a, --b) {
        unsigned char* ra = px + size_t(a) * row;
        unsigned char* rb = px + size_t(b) * row;
        std::memcpy(tmp.data(), ra, row);
        std::memcpy(ra, rb, row);
        std::memcpy(rb, tmp.data(), row);
    }
}

// One command line from the app: "<verb> [argument]".
struct Command {
    std::string verb, arg;
};
inline Command parse(const std::string& line) {
    Command c;
    size_t b = line.find_first_not_of(" \t\r\n");
    if (b == std::string::npos) return c;
    size_t e = line.find_last_not_of(" \t\r\n");
    std::string t = line.substr(b, e - b + 1);
    size_t sp = t.find(' ');
    c.verb = t.substr(0, sp);
    if (sp != std::string::npos) c.arg = t.substr(t.find_first_not_of(' ', sp));
    return c;
}

// SteamVR's keyboard text comes in a fixed buffer, so a long name can end in half a UTF-8 character. Drop an
// unfinished last sequence so the app always gets valid text (overnight review H3).
inline std::string utf8_trim(std::string s) {
    size_t n = s.size(), k = 0;
    while (k < n && k < 4 && (static_cast<unsigned char>(s[n - 1 - k]) & 0xC0) == 0x80) ++k;   // continuation bytes
    if (k == n) return std::string();
    const unsigned char lead = static_cast<unsigned char>(s[n - 1 - k]);
    const size_t need = lead >= 0xF0 ? 3 : lead >= 0xE0 ? 2 : lead >= 0xC0 ? 1 : 0;
    if (lead < 0x80 && k == 0) return s;
    if (need != k) s.resize(n - 1 - k + (lead >= 0xC0 ? 0 : 1));    // unfinished or stray: cut it
    return s;
}

// The screen overlay for the eye screen test (docs/EYES-RECORDING.md, Dec 25): a head-fixed plain overlay whose grey
// level (0 black .. 1 white) and opacity only ever glide. The limits live here, in the panel, not only in Python:
//   - any glide takes at least kFullS per full step (black -> white, or scene -> opaque), in proportion for less;
//   - no command or "screen-alive" for kAliveS (the recorder died): it fades out over kFullS, then hides (Dec 27, the
//     grey surround of the eye runs: a hard cut from grey to a bright game was the old behaviour);
//   - after kMaxShownS shown in one go it hides at once (30 min since Dec 27; it was 8 min for the screen test alone).
//     "screen-renew" starts that time again (the grey surround of a set of eye runs, which can pass 30 min with
//     repeats and a long pause, renews it every 10 min; the recorder caps that itself). It never shows a hidden or
//     fading screen again.
// step() returns what the panel must do now. Times are seconds on one monotonic clock.
struct ScreenGlide {
    static constexpr double kFullS = 3.0, kAliveS = 2.0, kMaxShownS = 1800.0;
    // Quick changes (eye run "pupils", Dec 26): only by their own command, 0.3 s each, at least 4 s after the last
    // one and 6 at most while the screen is shown; every other glide keeps its 3 s per full step.
    static constexpr double kQuickS = 0.3, kQuickGapS = 4.0;
    static constexpr int kQuickMax = 6;
    enum Step { Same = 0, Changed = 1, Hide = 2, HideAlive = 3, HideLimit = 4, FadeAlive = 5 };
    enum Quick { QuickOk = 0, QuickGap = 1, QuickCount = 2, QuickNotShown = 3 };
    bool shown = false, hide_at_end = false, orphan = false;    // orphan: fading out after the alive timeout
    int quick_n = 0;
    double quick_last = -1e9;
    float level = 0.f, alpha = 0.f, l_from = 0.f, l_to = 0.f, a_from = 0.f, a_to = 0.f;
    double t0 = 0.0, dur = 0.0, alive = 0.0, since = 0.0;

    static float clamp01(float v) { return v != v ? 0.f : v < 0.f ? 0.f : v > 1.f ? 1.f : v; }   // NaN -> 0
    void glide(float to_level, float to_alpha, double secs, double now) {
        l_from = level, a_from = alpha, l_to = clamp01(to_level), a_to = clamp01(to_alpha), t0 = now;
        const double need = std::max(std::fabs(l_to - l_from), std::fabs(a_to - a_from)) * kFullS;
        dur = std::max(secs > 0.0 && secs < 3600.0 ? secs : 0.0, need);
    }
    // "screen <level> <seconds>": shown from the scene (opacity 0) at that level, or a level glide if already shown
    void screen(float to_level, double secs, double now) {
        if (!shown) {
            shown = true, alpha = 0.f, level = clamp01(to_level), since = now;
        }
        alive = now, hide_at_end = false, orphan = false;
        glide(to_level, 1.f, secs, now);
    }
    // "screen-off <seconds>": the opacity glides to 0 (the scene comes back slowly), then it hides
    void off(double secs, double now) {
        if (!shown) return;
        alive = now, hide_at_end = true;
        glide(level, 0.f, secs, now);
    }
    // "screen-quick <level>": to that level in kQuickS, if the limits allow it (refused: nothing changes)
    Quick quick(float to_level, double now) {
        if (!shown || hide_at_end) return QuickNotShown;
        if (quick_n >= kQuickMax) return QuickCount;
        if (now - quick_last < kQuickGapS) return QuickGap;
        ++quick_n, quick_last = now, alive = now;
        l_from = level, a_from = alpha, l_to = clamp01(to_level), a_to = 1.f, t0 = now, dur = kQuickS;
        return QuickOk;
    }
    // The panel ends (quit, stdin EOF when the recorder was killed, a signal) while the screen shows (Dec 27, the
    // crash fade): the opacity glides to 0 over kFullS from where it is, then it hides; an off glide already going
    // on just ends. orphan: no alive timeout and no restart while it fades.
    void end_fade(double now) {
        if (!shown) return;
        const bool going_off = hide_at_end && dur > 0.0 && a_to == 0.f;
        hide_at_end = true, orphan = true, alive = now, since = now;
        if (!going_off) glide(level, 0.f, kFullS, now);
    }
    void ping(double now) { alive = now; }
    bool renew(double now) {
        if (!shown || orphan || hide_at_end) return false;
        since = now, alive = now;
        return true;
    }
    void drop() {
        shown = false, hide_at_end = false, orphan = false, alpha = 0.f, dur = 0.0, quick_n = 0, quick_last = -1e9;
    }
    Step step(double now) {
        if (!shown) return Same;
        if (!orphan && now - alive > kAliveS) {         // the recorder is gone: fade to the scene, then hide
            orphan = true, hide_at_end = true;
            glide(level, 0.f, kFullS, now);
            return FadeAlive;
        }
        if (now - since > kMaxShownS) return drop(), HideLimit;
        if (dur <= 0.0) return Same;
        const double f = std::min(1.0, std::max(0.0, (now - t0) / dur));
        level = l_from + float(f) * (l_to - l_from);
        alpha = a_from + float(f) * (a_to - a_from);
        if (f >= 1.0) {
            dur = 0.0, level = l_to, alpha = a_to;
            if (hide_at_end) {
                const bool was_orphan = orphan;
                drop();
                return was_orphan ? HideAlive : Hide;
            }
        }
        return Changed;
    }
};

// The gaze dot (eye run, Dec 25, GAZE-DOTS-SPEC): a small ring fixed to the head at (yaw, pitch) degrees and dist
// metres, yaw + = right, pitch + = up, seen from the head centre. dot_transform gives the head-relative pose: the
// point is dist along that direction and the overlay faces back at the head (its +Z points to the eye), kept level
// (its +X has no up component).
// The grey surround is the farthest thing the panel shows (Dec 27: at 0.5 m it hid the eye card at 1.3 m and the dots
// at 2 m in a worn run although its sort order was lower). It sits at kScreenDistM, as wide as it needs to cover the
// same angle as the old 4 m at 0.5 m (about 152 degrees); the eye card and the dot are refused at kFarthestShownM or
// farther. Sort orders agree with the distances: the nearer, the higher.
constexpr float kScreenDistM = 6.0f, kScreenWidthM = 4.0f / 0.5f * kScreenDistM, kFarthestShownM = 5.0f;
constexpr int kScreenOrder = 30, kEyeCardOrder = 35, kDotOrder = 36;
inline bool shown_dist_ok(float dist) { return dist > 0.3f && dist < kFarthestShownM; }

inline void dot_transform(float yaw_deg, float pitch_deg, float dist, float out[3][4]) {
    const float d2r = 3.14159265f / 180.f, y = yaw_deg * d2r, p = pitch_deg * d2r;
    const float dir[3] = {std::sin(y) * std::cos(p), std::sin(p), -std::cos(y) * std::cos(p)};   // -Z is forward
    const float z[3] = {-dir[0], -dir[1], -dir[2]};                  // back at the head
    float x[3] = {z[2], 0.f, -z[0]};                                 // up x z, level
    const float xn = std::sqrt(x[0] * x[0] + x[2] * x[2]);
    if (xn < 1e-6f) x[0] = 1.f, x[2] = 0.f;
    else x[0] /= xn, x[2] /= xn;
    const float yv[3] = {z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]};   // z x x
    for (int r = 0; r < 3; ++r) {
        out[r][0] = x[r], out[r][1] = yv[r], out[r][2] = z[r], out[r][3] = dir[r] * dist;
    }
}

// The eye card (eye run V2, Dec 25): the hand card fixed to the head, placed so that one point of it (the middle of
// the eye drawing, dx metres right and dy metres up of the card's centre, in the card's plane) lies at (yaw, pitch)
// degrees and dist metres, the card facing that point's direction back at the head. Then the eyes look at the
// asked angle when they look at the drawing, not at the card's centre.
inline void eyecard_transform(float yaw_deg, float pitch_deg, float dist, float dx, float dy, float out[3][4]) {
    dot_transform(yaw_deg, pitch_deg, dist, out);
    for (int r = 0; r < 3; ++r) out[r][3] -= out[r][0] * dx + out[r][1] * dy;
}

// The dot's lifetime rules, the same as the screen's: hidden at once after kAliveS without a line, or kMaxShownS in
// one go; it grows from 0 to full width over grow_s when shown.
struct DotState {
    static constexpr double kAliveS = 2.0, kMaxShownS = 1800.0;   // 30 min (Dec 27): repeats make runs longer than 8
    enum Step { Same = 0, Grow = 1, HideAlive = 3, HideLimit = 4 };
    bool shown = false, growing = false;
    double since = 0.0, alive = 0.0, t_show = 0.0, grow = 0.0;
    float width = 0.f, full = 0.f;
    void show(float full_width, double grow_s, double now) {
        if (!shown) since = now;
        shown = true, growing = true, full = full_width, t_show = now, alive = now;
        grow = grow_s > 0.0 && grow_s < 10.0 ? grow_s : 0.0;
        width = grow > 0.0 ? 0.001f : full;
    }
    void ping(double now) { alive = now; }
    void hide() { shown = false, growing = false; }
    Step step(double now) {
        if (!shown) return Same;
        if (now - alive > kAliveS) return hide(), HideAlive;
        if (now - since > kMaxShownS) return hide(), HideLimit;
        if (!growing) return Same;
        const double f = grow > 0.0 ? std::min(1.0, (now - t_show) / grow) : 1.0;
        width = std::max(0.001f, float(f) * full);
        if (f >= 1.0) growing = false;
        return Grow;
    }
};

// The panel's output (Dec 27 night, a1cda08 on the headset): stdout is a pipe to the recorder. When the recorder is
// killed the pipe has no reader; the first write then raised SIGPIPE and killed the panel before its 3 s fade, a hard
// cut to the bright room. ignore_sigpipe() makes such a write fail with EPIPE instead; emit_line() then marks the
// output gone and writes this and every later line to the fallback (stderr: the recorder unit's journal, which
// stays open), prefixed "handrec-panel: ".
inline void ignore_sigpipe() { std::signal(SIGPIPE, SIG_IGN); }

inline bool emit_line(std::FILE* out, std::FILE* fallback, bool& gone, const char* text) {
    if (!gone) {
        if (std::fputs(text, out) < 0 || std::fputc('\n', out) == EOF || std::fflush(out) == EOF) {
            gone = true;
            std::clearerr(out);
        }
    }
    if (gone && fallback) {
        std::fprintf(fallback, "handrec-panel: %s\n", text);
        std::fflush(fallback);
    }
    return !gone;
}

}  // namespace handrec
