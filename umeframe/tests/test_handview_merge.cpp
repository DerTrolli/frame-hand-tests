// Offline check of the two-hand merge geometry in fht_handview (hand_gap, fit_quad).
#define main handview_main
#include "tools/fht_handview.cpp"
#undef main
#include <cassert>
using namespace fht;
// A flat open hand: wrist at w, fingers along f (unit), palm spread along s, 26 OpenXR joints roughly placed.
static debugview::HandPacket hand(Vec3 w, Vec3 f, Vec3 s) {
    debugview::HandPacket hp; hp.valid = 1;
    auto set = [&](int j, Vec3 p) { hp.joints[j][0] = p.x; hp.joints[j][1] = p.y; hp.joints[j][2] = p.z; };
    set(0, w + f * 0.04f); set(1, w);
    for (int d = 0; d < 5; ++d) {           // thumb 2-5, index 6-10, middle 11-15, ring 16-20, little 21-25
        float off = (d - 2) * 0.02f;
        int first = d == 0 ? 2 : 6 + (d - 1) * 5, n = d == 0 ? 4 : 5;
        for (int k = 0; k < n; ++k) set(first + k, w + s * off + f * (0.03f + 0.09f * (k + 1) / n));
    }
    return hp;
}
int main() {
    Vec3 eyes[2] = {{-0.032f, 1.6f, 0}, {0.032f, 1.6f, 0}};
    Vec3 mid = (eyes[0] + eyes[1]) * 0.5f;
    auto quad = [&](std::initializer_list<const debugview::HandPacket*> hs) {
        Vec3 c{}; int n = 0;
        for (auto h : hs) { for (int j = 0; j < 26; ++j) c = c + v3(h->joints[j]); ++n; }
        c = c * (1.0f / (26 * n));
        Quad q; q.c = c; q.z = normalize(mid - c, {0, 0, 1});
        Vec3 up{0, 1, 0}; q.y = normalize(up - q.z * dot(up, q.z), {0, 1, 0}); q.x = cross(q.y, q.z);
        std::vector<const debugview::HandPacket*> v(hs);
        fit_quad(v.data(), (int)v.size(), eyes, q, 0.022f, 0.03f);
        return q;
    };
    Vec3 up{0, 1, 0}, fwd{0, 0, -1};
    // Apart: hands 40 cm apart side by side, 40 cm in front.
    auto L = hand({-0.20f, 1.3f, -0.4f}, up, {1, 0, 0}), R = hand({0.20f, 1.3f, -0.4f}, up, {1, 0, 0});
    Quad qb = quad({&L, &R});
    float g_apart = hand_gap(L, R, eyes, qb, 0.022f, 0.03f);
    // Palm to palm: both hands at the middle, 2 cm apart in depth... (pray pose: palms face each other along x)
    auto L2 = hand({-0.01f, 1.3f, -0.4f}, up, fwd), R2 = hand({0.01f, 1.3f, -0.4f}, up, fwd);
    Quad qp = quad({&L2, &R2});
    float g_pray = hand_gap(L2, R2, eyes, qp, 0.022f, 0.03f);
    // Folded: one hand 3 cm behind the other, same place.
    auto L3 = hand({0.0f, 1.3f, -0.40f}, up, {1, 0, 0}), R3 = hand({0.01f, 1.31f, -0.43f}, up, {1, 0, 0});
    Quad qf = quad({&L3, &R3});
    float g_fold = hand_gap(L3, R3, eyes, qf, 0.022f, 0.03f);
    // Close but not touching: 12 cm apart edge to edge.
    auto L4 = hand({-0.08f, 1.3f, -0.4f}, up, {1, 0, 0}), R4 = hand({0.08f, 1.3f, -0.4f}, up, {1, 0, 0});
    Quad qn = quad({&L4, &R4});
    float g_near = hand_gap(L4, R4, eyes, qn, 0.022f, 0.03f);
    Quad q1 = quad({&L});
    std::printf("one hand width %.3f m; apart gap %.3f (both %.3f m); near gap %.3f (both %.3f m); pray gap %.3f "
                "(both %.3f m); folded gap %.3f (both %.3f m); max picture 0.300 m\n",
                q1.width, g_apart, qb.width, g_near, qn.width, g_pray, qp.width, g_fold, qf.width);
    int fails = 0;
    auto check = [&](bool ok, const char* what) { std::printf("%s %s\n", ok ? "ok  " : "FAIL", what); fails += !ok; };
    check(g_apart > 0.02f, "hands 40 cm apart stay in their own pictures");
    check(g_pray < 0 && qp.width <= 0.30f, "palm to palm merges and fits the largest picture");
    check(g_fold < 0 && qf.width <= 0.30f, "one hand behind the other merges and fits");
    check(q1.width < 0.30f && q1.width > 0.12f, "a single hand's picture is a sensible size");
    return fails;
}
