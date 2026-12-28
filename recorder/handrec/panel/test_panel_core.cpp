#include <vector>
#include "panel_core.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>
#include <sys/wait.h>
#include <unistd.h>

static bool near(float a, float b) { return std::fabs(a - b) < 1e-4f; }

// The recorder was killed (Dec 27 night): the panel's stdout pipe has no reader. In a child process (a SIGPIPE
// would kill it), with the panel's own ignore_sigpipe(): the write fails, the child goes on, the line and the next
// ones reach the fallback, and it exits normally.
static void dead_reader_check() {
    int fds[2], err[2];
    assert(pipe(fds) == 0 && pipe(err) == 0);
    close(fds[0]);                                   // the reader is gone
    const pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        close(err[0]);
        handrec::ignore_sigpipe();
        std::FILE* out = fdopen(fds[1], "w");
        std::FILE* fb = fdopen(err[1], "w");
        bool gone = false;
        const bool ok1 = handrec::emit_line(out, fb, gone, "dot off quit");
        const bool ok2 = handrec::emit_line(out, fb, gone, "screen fading quit 1");
        _exit(!ok1 && !ok2 && gone ? 0 : 3);
    }
    close(fds[1]);
    close(err[1]);
    std::string got;
    char b[256];
    ssize_t k;
    while ((k = read(err[0], b, sizeof b)) > 0) got.append(b, size_t(k));
    int st = 0;
    assert(waitpid(pid, &st, 0) == pid);
    assert(WIFEXITED(st) && WEXITSTATUS(st) == 0);   // not killed by SIGPIPE
    assert(got == "handrec-panel: dot off quit\nhandrec-panel: screen fading quit 1\n");
    // a live reader: the line goes to it, nothing to the fallback
    assert(pipe(fds) == 0);
    std::FILE* out = fdopen(fds[1], "w");
    bool gone = false;
    assert(handrec::emit_line(out, nullptr, gone, "ready") && !gone);
    std::fclose(out);
    k = read(fds[0], b, sizeof b);
    assert(k == 6 && std::memcmp(b, "ready\n", 6) == 0);
    close(fds[0]);
}

int main() {
    using namespace handrec;
    dead_reader_check();
    // Head at (1, 1.6, 2) looking along world -Z (identity rotation).
    float head[3][4] = {{1, 0, 0, 1}, {0, 1, 0, 1.6f}, {0, 0, 1, 2}};
    float m[3][4];
    place_card(head, 1.3f, 0.1f, m);
    assert(near(m[0][3], 1) && near(m[1][3], 1.7f) && near(m[2][3], 0.7f));
    assert(near(m[0][0], 1) && near(m[2][2], 1));                 // faces +Z, back at the head
    // Head turned 90 degrees left (looking along world -X): the card is at -X and its +Z points to +X.
    float left[3][4] = {{0, 0, 1, 0}, {0, 1, 0, 1.5f}, {-1, 0, 0, 0}};
    place_card(left, 1.0f, 0.f, m);
    assert(near(m[0][3], -1) && near(m[2][3], 0));
    assert(near(m[0][2], 1) && near(m[2][2], 0));                  // local +Z -> world +X
    // Looking straight down still gives a level card in front.
    float down[3][4] = {{1, 0, 0, 0}, {0, 0, 1, 1.5f}, {0, -1, 0, 0}};
    place_card(down, 1.0f, 0.f, m);
    assert(near(m[1][0], 0) && near(m[1][1], 1) && near(m[1][2], 0));
    assert(top_y(790.f, 800) == 10 && top_y(0.f, 800) == 800);
    // a click on the bottom-left button (picture row 700) must stay row 700 under both pictures paths
    assert(click_y(100.f, 800, false) == 700);      // files: SteamVR y from the bottom
    assert(click_y(700.f, 800, true) == 700);       // GL, flipped bounds: SteamVR y from the top
    assert(click_y(200.f, 800, true) == 200 && click_y(600.f, 800, false) == 200);
    {   // rows turned over for the GL upload (Dec 20: no flipped texture bounds any more)
        std::vector<unsigned char> px = {1, 1, 1, 1, 2, 2, 2, 2,   3, 3, 3, 3, 4, 4, 4, 4,   5, 5, 5, 5, 6, 6, 6, 6};
        flip_rows(px.data(), 2, 3);
        assert(px[0] == 5 && px[4] == 6 && px[8] == 3 && px[12] == 4 && px[16] == 1 && px[20] == 2);
        flip_rows(px.data(), 2, 3);
        assert(px[0] == 1 && px[20] == 6);
        std::vector<unsigned char> one = {7, 7, 7, 7};
        flip_rows(one.data(), 1, 1);
        assert(one[0] == 7);
    }
    Command c = parse("  card /dev/shm/a b.png \n");
    assert(c.verb == "card" && c.arg == "/dev/shm/a b.png");
    assert(parse("quit").verb == "quit" && parse("quit").arg.empty());
    assert(parse("   ").verb.empty());
    {   // a card placed in front is at 0-5 degrees; turned away 90; behind 180
        float head[3][4] = {{1, 0, 0, 0}, {0, 1, 0, 1.6f}, {0, 0, 1, 0}};
        float card[3][4];
        place_card(head, 1.3f, 0.08f, card);
        const float p[3] = {card[0][3], card[1][3], card[2][3]};
        assert(view_angle(head, p) < 5.f);
        const float side[3] = {1.f, 1.6f, 0.f}, back[3] = {0.f, 1.6f, 1.f};
        assert(std::fabs(view_angle(head, side) - 90.f) < 0.1f && view_angle(head, back) > 179.f);
    }
    {   // utf8_trim: a name cut inside a character loses only that character
        using handrec::utf8_trim;
        assert(utf8_trim("Trolli") == "Trolli");
        assert(utf8_trim("J\xC3\xBCrgen") == "J\xC3\xBCrgen");             // whole umlaut kept
        assert(utf8_trim("J\xC3") == "J");                                    // half an umlaut cut
        assert(utf8_trim("a\xE2\x82") == "a");                               // 2 of 3 bytes
        assert(utf8_trim("a\xE2\x82\xAC") == "a\xE2\x82\xAC");             // euro sign kept
        assert(utf8_trim("a\xF0\x9F\x98") == "a");                           // 3 of 4 bytes
        assert(utf8_trim("\x80\x80") == "");
        assert(utf8_trim("") == "");
    }
    // The grey surround is behind everything the runs show (Dec 27 worn run: it hid the card and the dot at 0.5 m)
    // and still covers about 152 degrees; nearer things have the higher sort order.
    static_assert(kScreenDistM > kFarthestShownM, "the grey must be farther than any card or dot");
    static_assert(kScreenOrder < kEyeCardOrder && kEyeCardOrder < kDotOrder, "nearer = higher sort order");
    assert(std::fabs(2.0 * std::atan(kScreenWidthM / 2.0 / kScreenDistM) - 2.0 * std::atan(2.0 / 0.5)) < 1e-4);
    assert(shown_dist_ok(1.3f) && shown_dist_ok(2.0f) && !shown_dist_ok(kFarthestShownM) && !shown_dist_ok(9.f));
    std::puts("panel_core: all checks passed");
    {   // CardPlacer: placed once, still for small turns, glides (no jump) after a big turn, settles in front.
        CardPlacer cp;
        float h0[3][4] = {{1, 0, 0, 0}, {0, 1, 0, 1.6f}, {0, 0, 1, 0}};
        float o[3][4];
        assert(cp.step(h0, o) && near(o[2][3], -1.3f));
        assert(!cp.step(h0, o));                                       // nothing changed: no new transform
        const float a = 0.35f;                                         // ~20 degrees left: stays put
        float h1[3][4] = {{std::cos(a), 0, std::sin(a), 0}, {0, 1, 0, 1.6f}, {-std::sin(a), 0, std::cos(a), 0}};
        assert(!cp.step(h1, o));
        float h2[3][4] = {{0, 0, 1, 0}, {0, 1, 0, 1.6f}, {-1, 0, 0, 0}};   // 90 degrees left: glide
        assert(cp.step(h2, o));
        float prev = o[0][3];
        assert(prev > -0.5f);                                          // first tick moves only a little
        int n = 1;
        while (cp.gliding && n < 200) {
            cp.step(h2, o);
            assert(o[0][3] <= prev + 1e-5f);                           // always toward the goal, no overshoot
            prev = o[0][3];
            ++n;
        }
        assert(!cp.gliding && n > 10 && n < 120 && near(o[0][3], -1.3f) && std::fabs(o[2][3]) < 1e-3f);
        assert(!cp.step(h2, o));
        cp.recenter(h2);                                               // already in front: no move
        assert(!cp.gliding);
        float h3[3][4] = {{1, 0, 0, 0.8f}, {0, 1, 0, 1.6f}, {0, 0, 1, 0}};  // walked 0.8 m: glide along
        assert(cp.step(h3, o) && cp.gliding);
    }
    {   // Looking down at the hands (Trolli, Dec 18): small tilts and turns there never move the card.
        CardPlacer cp;
        float h0[3][4] = {{1, 0, 0, 0}, {0, 1, 0, 1.6f}, {0, 0, 1, 0}};
        float o[3][4];
        cp.step(h0, o);
        const float p = -1.2f;                                         // ~69 degrees down, turned 60 deg left
        const float cy = std::cos(1.05f), sy = std::sin(1.05f), cp_ = std::cos(p), sp = std::sin(p);
        // head = yaw(60) * pitch(-69): columns x, y, z
        float hd[3][4] = {{cy, sy * -sp * -1.f, sy * cp_, 0}, {0, cp_, -sp, 1.6f}, {-sy, cy * sp, cy * cp_, 0}};
        assert(CardPlacer::head_pitch(hd) < -60.f);
        for (int i = 0; i < 50; ++i) assert(!cp.step(hd, o));           // stays put while looking down
        cp.recenter(hd);
        assert(!cp.gliding);
        const float a = 0.6f;                                          // 34 degrees left, level: below 45, stays
        float h1[3][4] = {{std::cos(a), 0, std::sin(a), 0}, {0, 1, 0, 1.6f}, {-std::sin(a), 0, std::cos(a), 0}};
        assert(!cp.step(h1, o));
        cp.recenter(h1);                                               // a new take past 30 degrees: glides back
        assert(cp.gliding);
    }
    {   // the screen overlay only glides; it clears itself (eye screen test, Dec 25)
        ScreenGlide g;
        assert(g.step(0.0) == ScreenGlide::Same && !g.shown);
        g.screen(1.f, 0.0, 0.0);                       // asked for an instant white from the scene: 3 s at least
        float prev_a = 0.f, max_da = 0.f;
        for (int k = 1; k <= 400; ++k) {
            const double t = k * 0.01;
            g.ping(t);
            g.step(t);
            max_da = std::max(max_da, g.alpha - prev_a);
            prev_a = g.alpha;
        }
        assert(near(g.alpha, 1.f) && near(g.level, 1.f));
        assert(max_da <= 0.01f / 3.f + 1e-4f);         // never faster than full in 3 s
        g.screen(0.f, 1.0, 4.0);                        // white -> black asked in 1 s: still 3 s
        g.ping(5.0);
        g.step(5.0);
        assert(g.level > 0.6f && g.level < 0.7f);       // 1 s of 3 s
        g.ping(7.0);
        g.step(7.0);
        assert(near(g.level, 0.f));
        g.screen(0.5f, 5.0, 7.0);                        // slower than the limit is kept
        g.ping(9.5);
        g.step(9.5);
        assert(near(g.level, 0.25f));
        g.screen(1.f, 0.0, 9.5);                         // a new glide starts where the old one is
        g.ping(9.6);
        g.step(9.6);
        assert(g.level > 0.25f && g.level < 0.3f);
        g.off(0.0, 10.0);                                // glide out: opacity to 0 in 3 s, then hide
        g.ping(11.0);
        assert(g.step(11.0) == ScreenGlide::Changed && g.alpha < 0.7f && g.alpha > 0.6f);
        g.ping(13.1);
        assert(g.step(13.1) == ScreenGlide::Hide && !g.shown);
        // no alive line for 2 s (the recorder died): fades out over 3 s, then hidden; a late line doesn't stop it
        ScreenGlide a;
        a.screen(0.5f, 3.0, 0.0);
        a.ping(3.0);
        a.step(3.0);
        assert(a.alpha == 1.f);
        assert(a.step(4.9) == ScreenGlide::Same);
        assert(a.step(5.1) == ScreenGlide::FadeAlive && a.shown);
        assert(a.step(6.6) == ScreenGlide::Changed && a.alpha > 0.4f && a.alpha < 0.6f && a.level == 0.5f);
        a.ping(6.7);
        assert(a.step(8.2) == ScreenGlide::HideAlive && !a.shown);
        // the panel ends while the screen shows (crash fade): 3 s to the scene, no alive restart, then hidden
        ScreenGlide e;
        e.screen(0.5f, 3.0, 0.0);
        e.ping(3.0);
        e.step(3.0);
        e.ping(9.5);
        assert(e.step(9.5) == ScreenGlide::Same);
        e.end_fade(10.0);
        assert(e.step(11.5) == ScreenGlide::Changed && e.alpha > 0.4f && e.alpha < 0.6f && e.level == 0.5f);
        assert(e.step(12.9) == ScreenGlide::Changed && e.shown);       // no FadeAlive although nothing pinged
        assert(e.step(13.1) == ScreenGlide::HideAlive && !e.shown);
        ScreenGlide e2;                                  // an off glide already going on just ends, not restarted
        e2.screen(0.5f, 3.0, 0.0);
        e2.ping(3.0);
        e2.step(3.0);
        e2.off(3.0, 4.0);
        e2.step(5.5);
        e2.end_fade(5.5);
        assert(e2.step(7.1) != ScreenGlide::Changed && !e2.shown);
        ScreenGlide e3;                                  // not shown: nothing
        e3.end_fade(1.0);
        assert(!e3.shown && e3.step(2.0) == ScreenGlide::Same);
        // "screen-renew" starts the shown time again: up past kMaxShownS with renews, never once fading
        ScreenGlide r;
        r.screen(0.5f, 3.0, 0.0);
        for (double tr = 0.0; tr < 3 * ScreenGlide::kMaxShownS; tr += 1.0) {
            r.ping(tr);
            if (std::fmod(tr, 600.0) == 0.0) assert(r.renew(tr));
            assert(r.step(tr) != ScreenGlide::HideLimit);
        }
        assert(r.shown && r.alpha == 1.f);
        ScreenGlide r2;                                  // without renews: hidden at the limit
        r2.screen(0.5f, 3.0, 0.0);
        bool hid = false;
        for (double u = 0.0; u < ScreenGlide::kMaxShownS + 5.0; u += 1.0) {
            r2.ping(u);
            hid = hid || r2.step(u) == ScreenGlide::HideLimit;
        }
        assert(hid && !r2.shown);
        assert(!r2.renew(10000.0));                       // a hidden screen is not brought back
        ScreenGlide r3;                                  // nor one fading after the alive timeout
        r3.screen(0.5f, 3.0, 0.0);
        r3.ping(3.0);
        r3.step(3.0);
        assert(r3.step(5.5) == ScreenGlide::FadeAlive);
        assert(!r3.renew(5.6));
        // a new "screen" while fading takes it back
        ScreenGlide b;
        b.screen(0.5f, 3.0, 0.0);
        b.ping(3.0);
        b.step(3.0);
        assert(b.step(5.1) == ScreenGlide::FadeAlive);
        b.screen(0.5f, 3.0, 5.5);
        assert(!b.orphan && !b.hide_at_end);
        b.ping(9.0);
        assert(b.step(9.0) == ScreenGlide::Changed && b.alpha == 1.f);
        // 30 minutes shown in one go: hidden at once
        ScreenGlide m;
        m.screen(0.f, 3.0, 0.0);
        for (double t = 1.0; t < 1800.0; t += 1.0) {
            m.ping(t);
            assert(m.step(t) != ScreenGlide::HideLimit);
        }
        m.ping(1800.5);
        assert(m.step(1800.5) == ScreenGlide::HideLimit && !m.shown);
        // quick changes (pupils run): 0.3 s, at least 4 s apart, 6 per showing, never while hidden or going off
        ScreenGlide q;
        assert(q.quick(1.f, 0.0) == ScreenGlide::QuickNotShown);
        q.screen(0.f, 3.0, 0.0);
        q.ping(3.0), q.step(3.0);
        assert(q.quick(1.f, 3.0) == ScreenGlide::QuickOk);
        assert(q.step(3.15) == ScreenGlide::Changed && q.level > 0.4f && q.level < 0.6f);
        assert(q.step(3.31) == ScreenGlide::Changed && near(q.level, 1.f));
        assert(q.quick(0.f, 6.9) == ScreenGlide::QuickGap && near(q.l_to, 1.f));    // refused: nothing changes
        double t = 7.0;
        for (int k = 1; k < ScreenGlide::kQuickMax; ++k, t += 4.0) {
            q.ping(t);
            assert(q.quick(k % 2 ? 0.f : 1.f, t) == ScreenGlide::QuickOk);
            q.step(t + 0.31);
        }
        q.ping(t);
        assert(q.quick(1.f, t + 10.0) == ScreenGlide::QuickCount);               // the 7th
        q.screen(0.5f, 3.0, t);                                                  // the slow glide keeps 3 s
        assert(q.dur >= 1.5 - 1e-9);
        q.off(3.0, t);
        assert(q.quick(1.f, t + 20.0) == ScreenGlide::QuickNotShown);            // going off
        q.ping(t + 3.0);
        while (q.shown) q.step(t += 0.5);
        q.screen(0.f, 3.0, t);                                                   // shown again: a new count
        q.ping(t + 3.0), q.step(t + 3.0);
        assert(q.quick(1.f, t + 3.0) == ScreenGlide::QuickOk && q.quick_n == 1);
        // levels outside 0..1 and NaN are clamped
        ScreenGlide c;
        c.screen(7.f, 100.0, 0.0);
        assert(near(c.l_to, 1.f));
        c.screen(0.f / 0.f, 3.0, 0.0);
        assert(near(c.l_to, 0.f));
        c.off(0.0, 0.0);
        ScreenGlide h;
        h.off(1.0, 0.0);                                  // off while hidden: nothing
        assert(!h.shown && h.step(1.0) == ScreenGlide::Same);
    }
    {   // gaze dot geometry, checked by turning the matrix back into angles (an independent route)
        const float cases[][2] = {{0, 0}, {-12, 0}, {12, 0}, {0, 9}, {0, -9}, {-30, -5}, {30, -5}, {0, 15}, {0, -29},
                                  {-24, 13}, {24, 13}, {-24, -23}, {24, -23}};
        for (const auto& c : cases) {
            float m[3][4];
            dot_transform(c[0], c[1], 2.f, m);
            const float px = m[0][3], py = m[1][3], pz = m[2][3];
            const float r = std::sqrt(px * px + py * py + pz * pz);
            assert(std::fabs(r - 2.f) < 1e-4f);
            const float yaw = std::atan2(px, -pz) * 180.f / 3.14159265f;
            const float pitch = std::asin(py / r) * 180.f / 3.14159265f;
            assert(std::fabs(yaw - c[0]) < 0.01f && std::fabs(pitch - c[1]) < 0.01f);
            // faces the head: +Z column points from the dot back to the origin; +X is level; columns orthonormal
            assert(std::fabs(m[0][2] + px / r) < 1e-4f && std::fabs(m[1][2] + py / r) < 1e-4f && std::fabs(m[2][2] + pz / r) < 1e-4f);
            assert(std::fabs(m[1][0]) < 1e-5f);
            for (int a = 0; a < 3; ++a)
                for (int b = 0; b < 3; ++b) {
                    float d = 0.f;
                    for (int k = 0; k < 3; ++k) d += m[k][a] * m[k][b];
                    assert(std::fabs(d - (a == b ? 1.f : 0.f)) < 1e-4f);
                }
            assert(m[1][1] > 0.f);                                     // upright
        }
        // the eye card: the drawing's point (dx, dy in the card plane) is at the asked angle and distance
        const float ecases[][2] = {{0, -5}, {0, 15}, {0, -25}, {10, 3}};
        for (const auto& c : ecases) {
            float m[3][4];
            const float dx = -0.29f, dy = 0.04f;
            eyecard_transform(c[0], c[1], 1.3f, dx, dy, m);
            const float px = m[0][3] + m[0][0] * dx + m[0][1] * dy, py = m[1][3] + m[1][0] * dx + m[1][1] * dy,
                        pz = m[2][3] + m[2][0] * dx + m[2][1] * dy;
            const float r = std::sqrt(px * px + py * py + pz * pz);
            assert(std::fabs(r - 1.3f) < 1e-4f);
            assert(std::fabs(std::atan2(px, -pz) * 180.f / 3.14159265f - c[0]) < 0.01f);
            assert(std::fabs(std::asin(py / r) * 180.f / 3.14159265f - c[1]) < 0.01f);
            // and the card's centre is to the right of that (the drawing sits on the card's left)
            const float cyaw = std::atan2(m[0][3], -m[2][3]) * 180.f / 3.14159265f;
            assert(cyaw > c[0] + 10.f);
        }
        DotState d;
        d.show(0.05f, 0.25, 0.0);
        assert(d.step(0.125) == DotState::Grow && std::fabs(d.width - 0.025f) < 1e-4f);
        assert(d.step(0.3) == DotState::Grow && std::fabs(d.width - 0.05f) < 1e-6f);
        assert(d.step(0.4) == DotState::Same);
        assert(d.step(2.1) == DotState::HideAlive && !d.shown);
        DotState l;
        l.show(0.05f, 0.0, 0.0);
        for (double t = 1.0; t < 1800.0; t += 1.0) l.ping(t), l.step(t);
        l.ping(1800.5);
        assert(l.step(1800.5) == DotState::HideLimit);
    }
    return 0;
}
