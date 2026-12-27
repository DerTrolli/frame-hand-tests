// Native test of ghost_core.h (no OpenVR). Built and run by build.sh. If UmeFrame's debug_view.h is at hand
// (-DHAVE_DEBUG_VIEW, set by build.sh) the packet layout is compared with the real one, field by field.
#include "ghost_core.h"

#include <cstddef>
#include <cstdio>
#include <cstring>
#include <limits>
#include <string>
#include <vector>
#ifdef HAVE_DEBUG_VIEW
#include <fht/debug_view.h>
#endif

using namespace ghost;

static int g_fail = 0, g_checks = 0;
#define CHECK(c)                                                          \
    do {                                                                  \
        ++g_checks;                                                       \
        if (!(c)) {                                                       \
            ++g_fail;                                                     \
            std::printf("FAIL line %d: %s\n", __LINE__, #c);              \
        }                                                                 \
    } while (0)
static bool near(double a, double b, double e = 1e-6) { return std::fabs(a - b) < e; }
static bool near(Vec3 a, Vec3 b, double e = 1e-6) { return length(a - b) < e; }

// A fake shape: joint i at (0.01 i, 0.002 i, -0.01 i), asymmetric in x so a mirror is visible. `k` scales it.
static std::string shape_line(const std::string& name, double k) {
    std::string s = "shape " + name;
    char b[64];
    for (int i = 0; i < kJoints; ++i) {
        std::snprintf(b, sizeof b, " %.6f %.6f %.6f", 0.01 * i * k, 0.002 * i, -0.01 * i);
        s += b;
    }
    return s;
}
static HandPose pose(Vec3 p, Quat q, double k = 1.0) {
    HandPose h;
    h.pos = p;
    h.rot = q;
    for (int i = 0; i < kJoints; ++i) h.joints[size_t(i)] = {0.01 * i * k, 0.002 * i, -0.01 * i};
    return h;
}
static Quat yawq(double deg) { return q_yaw(deg * kDeg); }

static void test_math() {
    CHECK(near(rotate(yawq(90), {0, 0, -1}), {-1, 0, 0}));            // turning left: forward goes to -X
    CHECK(near(rotate(q_pitch(30 * kDeg), {0, 0, -1}), {0, 0.5, -std::sqrt(0.75)}));   // pitch up raises the gaze
    CHECK(near(rotate(yawq(90) * q_pitch(30 * kDeg), {0, 0, -1}), {-std::sqrt(0.75), 0.5, 0}));
    CHECK(near(smoothstep(0), 0) && near(smoothstep(1), 1) && near(smoothstep(0.5), 0.5) && near(smoothstep(0.25), 0.15625));
    CHECK(near(smoothstep(-3), 0) && near(smoothstep(4), 1));
    // slerp: 90 degrees about y, middle = 45 degrees
    Quat m = slerp({}, yawq(90), 0.5);
    CHECK(near(m.w, std::cos(22.5 * kDeg)) && near(m.y, std::sin(22.5 * kDeg)));
    // the short way: -q is the same turn as q; from identity to -(10 deg) the middle must be 5 degrees, not 175
    Quat t10 = yawq(10);
    Quat neg{-t10.w, -t10.x, -t10.y, -t10.z};
    Quat s = slerp({}, neg, 0.5);
    CHECK(near(2 * std::acos(std::fabs(s.w)) / kDeg, 5.0, 1e-4));
    // 350 degrees about y is the same as -10: halfway from identity is -5, never 175
    Quat far = yawq(350);
    Quat sf = slerp({}, far, 0.5);
    CHECK(near(rotate(sf, {0, 0, -1}), rotate(yawq(-5), {0, 0, -1})));
    for (double u = 0; u <= 1.0001; u += 0.1) {   // a rotation of < 180 degrees is monotonic: never turns past the goal
        Quat q = slerp({}, yawq(170), u);
        CHECK(near(2 * std::acos(std::min(1.0, std::fabs(q.w))) / kDeg, 170 * u, 1e-3));
    }
    CHECK(near(qdot(normalized({2, 0, 0, 0}), {1, 0, 0, 0}), 1));
    CHECK(near(rotate(Quat{1, 0, 0, 0}, {1, 2, 3}), {1, 2, 3}));
}

static void test_shapes() {
    ShapeLib lib;
    std::vector<std::string> er;
    std::string text = "# a library\n\n" + shape_line("open", 1) + "   # trailing comment\n" + shape_line("fist", 0.5) + "\n";
    parse_shapes(text, lib, er);
    CHECK(er.empty() && lib.size() == 2);
    const Shape* o = lib.find("open");
    CHECK(o && near(o->right[3], {0.03, 0.006, -0.03}));
    CHECK(o && near(o->left[3], {-0.03, 0.006, -0.03}));    // mirrored: x -> -x, nothing else
    CHECK(!lib.find("nope"));
    // bad lines are reported with their numbers and do not stop the good ones
    ShapeLib l2;
    er.clear();
    std::string bad = shape_line("a", 1) + "\n" +                                  // 1 ok
                      "shape short 1 2 3\n" +                                     // 2 too few numbers
                      "bogus line\n" +                                            // 3 unknown verb
                      "shape\n" +                                                 // 4 no name
                      shape_line("a", 2) + "\n" +                                 // 5 duplicate
                      shape_line("b c", 1).replace(0, 0, "") + "\n" +             // 6 a name 'b' with 79 numbers? see below
                      shape_line("ok2", 1) + "\n";                                // 7 ok
    parse_shapes(bad, l2, er);
    CHECK(l2.find("a") && l2.find("ok2"));
    CHECK(near(l2.find("a")->right[1].x, 0.01));                                  // the first 'a' is kept
    CHECK(er.size() == 5);
    auto has = [&](const std::string& s) {
        for (auto& e : er)
            if (e.rfind(s, 0) == 0) return true;
        return false;
    };
    CHECK(has("line 2:") && has("line 3:") && has("line 4:") && has("line 5:") && has("line 6:"));
    CHECK(!has("line 1:") && !has("line 7:"));
    // nan / inf / junk numbers
    ShapeLib l3;
    er.clear();
    std::string n = shape_line("n", 1);
    std::string nan = n;
    nan.replace(nan.find(" 0.010000"), 9, " nan");
    std::string junk = n;
    junk.replace(junk.find(" 0.010000"), 9, " 0.01x");
    parse_shapes(nan + "\n" + junk + "\n" + "shape bad/name " + n.substr(n.find(" 0.0")) + "\n", l3, er);
    CHECK(l3.size() == 0 && er.size() == 3 && has("line 1:") && has("line 2:") && has("line 3:"));
    CHECK(er[0].find("not a finite number") != std::string::npos);
    // a file
    const char* path = "/tmp/test_ghost_core_shapes.txt";
    FILE* f = std::fopen(path, "w");
    std::fputs(text.c_str(), f);
    std::fclose(f);
    ShapeLib l4;
    er.clear();
    std::string why;
    CHECK(load_shape_file(path, l4, er, why) && l4.size() == 2);
    CHECK(!load_shape_file("/tmp/does/not/exist.txt", l4, er, why) && !why.empty());
    std::remove(path);
}

static void test_hand() {
    Hand h;
    CHECK(!h.visible);
    HandPose a = pose({0, 0, -0.4}, {}), b = pose({0.2, -0.1, -0.2}, yawq(90), 2.0);
    h.set(a, 'v', 1.2, 0);                       // appear: at once, whatever the glide says
    CHECK(h.visible && !h.gliding && near(h.cur.pos, a.pos));
    h.set(b, 'v', 1.2, 0);                       // change: smoothstep over 1.2 s
    CHECK(h.gliding && near(h.cur.pos, a.pos));
    h.advance(0.3);                              // u = 0.25 -> 0.15625
    CHECK(near(h.cur.pos, lerp(a.pos, b.pos, 0.15625)));
    CHECK(near(h.cur.joints[5], lerp(a.joints[5], b.joints[5], 0.15625)));
    h.advance(0.3);                              // midpoint
    CHECK(near(h.cur.pos, {0.1, -0.05, -0.3}));
    CHECK(near(h.cur.joints[10].x, (0.1 + 0.2) / 2));
    Quat mid = slerp(a.rot, b.rot, 0.5);
    CHECK(near(h.cur.rot.w, mid.w) && near(h.cur.rot.y, mid.y));
    CHECK(near(2 * std::acos(h.cur.rot.w) / kDeg, 45, 1e-4));
    h.advance(0.3);
    CHECK(h.gliding);
    h.advance(0.3);                              // 1.2 s: done, exactly at the goal
    CHECK(!h.gliding && near(h.cur.pos, b.pos) && near(h.cur.rot.y, b.rot.y));
    // a change in mid-glide starts from where the hand is, not from the old goal
    h.set(a, 'v', 1.0, 0);
    h.advance(0.5);
    HandPose here = h.cur;
    h.set(b, 'v', 2.0, 0);
    CHECK(near(h.cur.pos, here.pos));
    h.advance(1.0);
    CHECK(near(h.cur.pos, lerp(here.pos, b.pos, 0.5)));
    // hide is at once; the next appear is at once and does not glide from the old place
    h.hide();
    CHECK(!h.visible && !h.gliding);
    HandPose c = pose({-0.3, 0.2, -0.5}, yawq(-30));
    h.set(c, 'v', 1.2, 0);
    CHECK(h.visible && !h.gliding && near(h.cur.pos, c.pos));
    h.advance(0.6);
    CHECK(near(h.cur.pos, c.pos));
    // glide 0 = instant
    h.set(b, 'v', 0, 0);
    CHECK(!h.gliding && near(h.cur.pos, b.pos));
    // slerp never takes the long way: goal given as -q (the same turn) leaves the hand where it is
    HandPose p1 = pose({}, yawq(20));
    HandPose p2 = p1;
    p2.rot = {-p1.rot.w, -p1.rot.x, -p1.rot.y, -p1.rot.z};
    h.set(p1, 'v', 0, 0);
    h.set(p2, 'v', 1.0, 0);
    h.advance(0.5);
    CHECK(near(rotate(h.cur.rot, {0, 0, -1}), rotate(yawq(20), {0, 0, -1})));
    // 20 -> 350 degrees: goes through 5 (a 30 degree way), not through 185
    h.set(pose({}, yawq(20)), 'v', 0, 0);
    h.set(pose({}, yawq(350)), 'v', 1.0, 0);
    h.advance(0.5);
    CHECK(near(rotate(h.cur.rot, {0, 0, -1}), rotate(yawq(5), {0, 0, -1}), 1e-5));
    // frame change in mid-flight: the hand does not jump (pitch 30 up)
    Hand f;
    const double pitch = 30 * kDeg;
    f.set(pose({0, 0, -0.5}, {}), 'v', 0, pitch);
    Anchor an;
    an.placed = true;
    an.pitch = pitch;
    Vec3 w0[kJoints], w1[kJoints];
    f.world(an, w0);
    f.set(pose({0, 0, -0.5}, {}), 'b', 1.0, pitch);       // same numbers, other frame: it will move...
    f.world(an, w1);
    CHECK(near(w0[1], w1[1]));                             // ...but starts exactly where it was
    f.advance(1.0);
    f.world(an, w1);
    CHECK(near(f.cur.pos, {0, 0, -0.5}) && f.frame == 'b');
    // world joints: anchor offset, yaw 90 (looking at -X), v frame
    Hand g;
    g.set(pose({0, 0, -0.5}, {}), 'v', 0, 0);
    Anchor a2;
    a2.placed = true;
    a2.pos = {1, 1.6, 2};
    a2.yaw = 90 * kDeg;
    Vec3 w[kJoints];
    g.world(a2, w);
    CHECK(near(w[0], {1 - 0.5, 1.6, 2}));
    CHECK(near(w[3], a2.pos + rotate(yawq(90), {0.03, 0.006, -0.53})));
}

static void test_anchor() {
    const Vec3 eyes{0.3, 1.6, -0.2};
    Anchor a;
    HeadPose h0 = head_from_angles(eyes, 0, 0);
    a.update(h0, 0.01);
    CHECK(a.placed && !a.gliding && near(a.pos, eyes) && near(a.yaw, 0) && near(a.pitch, 0));
    // small motions are ignored: 10 degrees of turn, 5 cm, however long it lasts
    for (int i = 0; i < 200; ++i) a.update(head_from_angles(eyes + Vec3{0.05, 0, 0}, 10 * kDeg, 5 * kDeg), 0.02);
    CHECK(!a.gliding && near(a.yaw, 0) && near(a.pitch, 0) && near(a.pos, eyes));
    for (int i = 0; i < 200; ++i) a.update(head_from_angles(eyes + Vec3{0, 0.30, 0}, 0, 0), 0.02);
    CHECK(!a.gliding && near(a.pos, eyes));                // 0.30 m: under the 0.35 m
    // Trolli's live check (Dec 18): looking down at the hands, turning and tilting the head, moves nothing
    for (int i = 0; i < 200; ++i) a.update(head_from_angles(eyes, 40 * kDeg, 0), 0.02);         // 40 degrees of yaw
    CHECK(!a.gliding && near(a.yaw, 0));
    for (int i = 0; i < 200; ++i) a.update(head_from_angles(eyes, ((i * 37) % 120 - 60) * kDeg, -60 * kDeg), 0.02);
    CHECK(!a.gliding && near(a.yaw, 0) && near(a.pitch, 0));   // steep: its yaw swings 60 each way, ignored; no pitch
    for (int i = 0; i < 200; ++i) a.update(head_from_angles(eyes, 0, 40 * kDeg), 0.02);        // looking up: nothing
    CHECK(!a.gliding && near(a.pitch, 0));
    // a big turn is followed: starts at once, time constant 0.15 s, ends at the head
    a.update(head_from_angles(eyes, 60 * kDeg, 0), 0.0);
    CHECK(a.gliding);
    a.update(head_from_angles(eyes, 60 * kDeg, 0), 0.15);
    CHECK(near(a.yaw / kDeg, 60 * (1 - std::exp(-1.0)), 1e-6));      // 63 % after one time constant
    for (int i = 0; i < 200; ++i) a.update(head_from_angles(eyes, 60 * kDeg, 0), 0.02);
    CHECK(!a.gliding && near(a.yaw, 60 * kDeg) && near(a.pos, eyes));
    // it stays still afterwards; 44 degrees away does nothing, 46 does
    Anchor b = a;
    for (int i = 0; i < 20; ++i) b.update(head_from_angles(eyes, 104 * kDeg, 0), 0.02);
    CHECK(!b.gliding && near(b.yaw, 60 * kDeg));
    b.update(head_from_angles(eyes, 106.5 * kDeg, 0), 0.02);
    CHECK(b.gliding);
    // walking 0.4 m also starts it, and the position glides
    Anchor w;
    w.update(head_from_angles({}, 0, 0), 0.01);
    w.update(head_from_angles({0.4, 0, 0}, 0, 0), 0.0);
    CHECK(w.gliding);
    w.update(head_from_angles({0.4, 0, 0}, 0, 0), 0.15);
    CHECK(near(w.pos.x, 0.4 * (1 - std::exp(-1.0)), 1e-6));
    // a walk while looking down steeply glides the position, keeps the yaw, and clamps the pitch
    Anchor wd;
    wd.update(head_from_angles({}, 0, 0), 0.01);
    for (int i = 0; i < 300; ++i) wd.update(head_from_angles({0.5, 0, 0}, 70 * kDeg, -70 * kDeg), 0.02);
    CHECK(!wd.gliding && near(wd.pos, {0.5, 0, 0}) && near(wd.yaw, 0) && near(wd.pitch, 0, 1e-12));
    // tick rate does not change the speed: 0.5 s in 5 ms steps or in 100 ms steps
    Anchor f1, f2;
    f1.update(head_from_angles({}, 0, 0), 0);
    f2 = f1;
    const HeadPose turned = head_from_angles({0, 0, 0}, 80 * kDeg, -20 * kDeg);   // within the pitch range
    f1.update(turned, 0);
    f2.update(turned, 0);
    for (int i = 0; i < 100; ++i) f1.update(turned, 0.005);
    for (int i = 0; i < 5; ++i) f2.update(turned, 0.1);
    CHECK(near(f1.yaw, f2.yaw, 1e-9) && near(f1.pitch, f2.pitch, 1e-9));
    // yaw takes the short way across +-180
    Anchor s;
    s.update(head_from_angles({}, 160 * kDeg, 0), 0);
    s.update(head_from_angles({}, -150 * kDeg, 0), 0);   // 50 degrees away through 180
    CHECK(s.gliding);
    s.update(head_from_angles({}, -150 * kDeg, 0), 0.15);
    CHECK(std::fabs(wrap_pi(s.yaw - 160 * kDeg)) < 50 * kDeg && std::fabs(wrap_pi(s.yaw - 160 * kDeg)) > 20 * kDeg);
    // recenter (a new take): 29 degrees of yaw off does nothing, 31 starts a glide; pitch alone never does
    Anchor r;
    r.update(head_from_angles({}, 0, 0), 0);
    r.recenter(head_from_angles({}, 29 * kDeg, 0));
    CHECK(!r.gliding);
    r.recenter(head_from_angles({}, 0, -40 * kDeg));
    CHECK(!r.gliding);
    r.recenter(head_from_angles({}, 31 * kDeg, 0));
    CHECK(r.gliding);
    r.update(head_from_angles({}, 31 * kDeg, 0), 1.0);
    CHECK(!r.gliding && near(r.yaw, 31 * kDeg));
    // placed while looking down at the lap or up: the anchor is level (Trolli, Dec 18), the yaw is the head's
    Anchor pd, pu;
    pd.update(head_from_angles({}, 30 * kDeg, -55 * kDeg), 0);
    CHECK(near(pd.pitch, 0, 1e-12) && near(pd.yaw, 30 * kDeg, 1e-9));
    pu.update(head_from_angles({}, -20 * kDeg, 25 * kDeg), 0);
    CHECK(near(pu.pitch, 0, 1e-12) && near(pu.yaw, -20 * kDeg, 1e-9));
    CHECK(near(rotate(pu.rot_v(), {0, 0, -1}).y, 0, 1e-12));             // the view frame's forward is level
    Anchor un;
    un.recenter(head_from_angles({}, 90 * kDeg, 0));       // not placed: nothing
    CHECK(!un.gliding);
    // frames: head turned 90 left and up 30. v = yaw+pitch, b = yaw only, no roll
    Anchor fr;
    fr.pitch_min_deg = -30;                                              // the general case: a v frame with pitch
    fr.pitch_max_deg = 30;
    fr.update(head_from_angles({1, 1.5, 1}, 90 * kDeg, 20 * kDeg), 0);
    const Vec3 ahead{0, 0, -1};
    const double c20 = std::cos(20 * kDeg), s20 = std::sin(20 * kDeg);
    CHECK(near(rotate(fr.rot_v(), ahead), {-c20, s20, 0}));
    CHECK(near(rotate(fr.rot_b(), ahead), {-1, 0, 0}));
    CHECK(near(rotate(fr.rot_b(), {0, 1, 0}), {0, 1, 0}));               // level: up stays up
    CHECK(near(rotate(fr.rot_b(), {1, 0, 0}).y, 0) && near(rotate(fr.rot_v(), {1, 0, 0}).y, 0));   // no roll: x stays level
    // the same through a hand's world joints
    Hand hv, hb;
    hv.set(pose({0, 0, -0.5}, {}), 'v', 0, 0);
    hb.set(pose({0, 0, -0.5}, {}), 'b', 0, 0);
    Vec3 wv[kJoints], wb[kJoints];
    hv.world(fr, wv);
    hb.world(fr, wb);
    CHECK(near(wv[0], Vec3{1, 1.5, 1} + Vec3{-c20, s20, 0} * 0.5));
    CHECK(near(wb[0], Vec3{1 - 0.5, 1.5, 1}));
    // a head from OpenVR's matrix: looking along world -X (yaw 90)
    const float m[3][4] = {{0, 0, 1, 0.5f}, {0, 1, 0, 1.5f}, {-1, 0, 0, 0.25f}};
    HeadPose hm = head_from_matrix(m);
    Anchor am;
    am.update(hm, 0);
    CHECK(near(am.yaw, 90 * kDeg, 1e-6) && near(am.pitch, 0) && near(am.pos, {0.5, 1.5, 0.25}));
    // looking straight up: there is no yaw in that, the anchor keeps its own and does not start a glide
    Anchor up;
    up.update(head_from_angles({}, 40 * kDeg, 0), 0);
    up.update(HeadPose{{}, {0, 1, 0}}, 0.1);
    CHECK(!up.gliding && near(up.yaw, 40 * kDeg) && near(up.pitch, 0));
    // a head with a bad pose does nothing
    Anchor bad;
    bad.update(HeadPose{{}, {0, 0, 0}}, 0.1);
    CHECK(!bad.placed);
}

static void test_packet() {
    CHECK(sizeof(HandPacket) == 1912);
    CHECK(offsetof(HandPacket, magic) == 0 && offsetof(HandPacket, version) == 4 && offsetof(HandPacket, side) == 8);
    CHECK(offsetof(HandPacket, valid) == 9 && offsetof(HandPacket, held) == 10 && offsetof(HandPacket, flags) == 11 && offsetof(HandPacket, steady_ns) == 12);
    CHECK(offsetof(HandPacket, joints) == 20 && offsetof(HandPacket, bones) == 332 && offsetof(HandPacket, device) == 704);
    CHECK(offsetof(HandPacket, bone_up) == 732 && offsetof(HandPacket, joint_up) == 1104 && offsetof(HandPacket, bone_rot) == 1416);
    CHECK(kMagic == 0x44544846 && kVersion == 3 && kPort == 27873 && kJoints == 26 && kBones == 31);
#ifdef HAVE_DEBUG_VIEW
    using P = fht::debugview::HandPacket;
    CHECK(sizeof(HandPacket) == sizeof(P));
    CHECK(offsetof(HandPacket, magic) == offsetof(P, magic) && offsetof(HandPacket, version) == offsetof(P, version));
    CHECK(offsetof(HandPacket, side) == offsetof(P, side) && offsetof(HandPacket, valid) == offsetof(P, valid));
    CHECK(offsetof(HandPacket, held) == offsetof(P, held) && offsetof(HandPacket, flags) == offsetof(P, flags));   // integrated UmeFrame (Dec 18)
    CHECK(offsetof(HandPacket, steady_ns) == offsetof(P, steady_ns));
    CHECK(offsetof(HandPacket, joints) == offsetof(P, joints) && offsetof(HandPacket, bones) == offsetof(P, bones));
    CHECK(offsetof(HandPacket, device) == offsetof(P, device) && offsetof(HandPacket, bone_up) == offsetof(P, bone_up));
    CHECK(offsetof(HandPacket, joint_up) == offsetof(P, joint_up) && offsetof(HandPacket, bone_rot) == offsetof(P, bone_rot));
    CHECK(kMagic == fht::debugview::kMagic && kVersion == fht::debugview::kVersion && kPort == fht::debugview::kPort);
    CHECK(kJoints == fht::debugview::kJoints && kBones == fht::debugview::kBones);
    std::printf("  (packet layout compared with debug_view.h)\n");
#else
    std::printf("  (debug_view.h not found: packet layout checked against its numbers only)\n");
#endif
    Vec3 j[kJoints];
    for (int i = 0; i < kJoints; ++i) j[i] = {i + 0.5, -double(i), 2.0 * i};
    HandPacket p = make_packet(1, true, j, 123456789);
    CHECK(p.magic == 0x44544846 && p.version == 3 && p.side == 1 && p.valid == 1 && p.flags == 1 && p.held == 0);
    CHECK(p.steady_ns == 123456789 && p.joints[25][0] == 25.5f && p.joints[25][1] == -25.f && p.joints[25][2] == 50.f);
    bool zero = true;
    for (auto& b : p.bones) zero = zero && b[0] == 0 && b[1] == 0 && b[2] == 0;
    CHECK(zero);
    HandPacket q = make_packet(0, false, nullptr, 5);
    CHECK(q.valid == 0 && q.side == 0 && q.flags == 1 && q.joints[3][0] == 0.f);
    unsigned char raw[sizeof p];
    std::memcpy(raw, &p, sizeof p);
    uint32_t magic;
    std::memcpy(&magic, raw, 4);
    CHECK(magic == 0x44544846 && raw[8] == 1 && raw[9] == 1 && raw[10] == 0 && raw[11] == 1);
}

static void test_parse() {
    CHECK(parse_command("quit").verb == Verb::None && parse_command("").verb == Verb::None && parse_command("card x").verb == Verb::None);
    CHECK(parse_command("ghost on").verb == Verb::On && parse_command("  ghost off \r\n").verb == Verb::Off);
    CHECK(parse_command("ghost-recenter").verb == Verb::Recenter);
    Cmd c = parse_command("ghost-shapes /tmp/my shapes/a b.txt  ");
    CHECK(c.verb == Verb::Shapes && c.text == "/tmp/my shapes/a b.txt");
    CHECK(parse_command("ghost-shapes").verb == Verb::Error);
    c = parse_command("ghost L hide");
    CHECK(c.verb == Verb::Hide && c.side == 0);
    c = parse_command("ghost R hide");
    CHECK(c.verb == Verb::Hide && c.side == 1);
    c = parse_command("ghost R 1.2 open v 0.1 -0.2 -0.4 2 0 0 0");
    CHECK(c.verb == Verb::Set && c.side == 1 && near(c.glide_s, 1.2) && c.shape == "open" && c.frame == 'v');
    CHECK(near(c.pos, {0.1, -0.2, -0.4}) && near(c.rot.w, 1) && near(c.rot.x, 0));     // quaternion normalized
    c = parse_command("ghost L ok 1");
    CHECK(c.verb == Verb::Ok && c.side == 0 && c.ok);
    c = parse_command("ghost R ok 0");
    CHECK(c.verb == Verb::Ok && c.side == 1 && !c.ok);
    c = parse_command("ghost L 0 fist b 0 0 0 0 0 1 0");
    CHECK(c.verb == Verb::Set && c.side == 0 && c.frame == 'b' && near(c.rot.y, 1));
    const char* bad[] = {
        "ghost",                                        // nothing
        "ghost maybe",                                  // not on/off/L/R
        "ghost on now",                                 // junk after on
        "ghost-recenter now",                           // junk after
        "ghost L",                                      // no goal
        "ghost L open v 0 0 0 1 0 0 0",                 // glide missing (10 args)
        "ghost L 1 open v 0 0 0 1 0 0 0 7",             // one too many
        "ghost L x open v 0 0 0 1 0 0 0",               // glide not a number
        "ghost L -1 open v 0 0 0 1 0 0 0",              // negative glide
        "ghost L 99 open v 0 0 0 1 0 0 0",              // absurd glide
        "ghost L nan open v 0 0 0 1 0 0 0",             // nan
        "ghost L 1 open w 0 0 0 1 0 0 0",               // frame
        "ghost L 1 open v 0 0 inf 1 0 0 0",             // inf
        "ghost L 1 open v 0 0 0 0 0 0 0",               // zero quaternion
        "ghost L 1 op/en v 0 0 0 1 0 0 0",              // bad shape name
        "ghost L 1 open v 0 0 0 1 0 0 0x",              // trailing junk in a number
        "ghost L hide now",                             // hide with arguments
        "ghost X hide",                                 // not a side
        "ghost L 1 open v 0 0 0 1 0 0 0 via 0 0 0 1 0 0",      // via one short
        "ghost L 1 open v 0 0 0 1 0 0 0 via 0 0 9 1 0 0 0",    // via too far
        "ghost L 1 open v 0 0 0 1 0 0 0 via 0 0 0 0 0 0 0",    // via zero quaternion
        "ghost L 1 open v 0 0 0 1 0 0 0 vía 0 0 0 1 0 0 0",    // not "via"
        "ghost L ok",                                   // ok without 1|0
        "ghost L ok 2",                                 // ok not 1|0
        "ghost L ok yes",                               // ok not 1|0
        "ghost L ok 1 0",                               // ok with junk
    };
    for (const char* b : bad) {
        Cmd e = parse_command(b);
        if (e.verb != Verb::Error || e.text.empty()) std::printf("  not rejected: %s\n", b);
        CHECK(e.verb == Verb::Error && !e.text.empty());
    }
    Timed t;
    bool skip = false;
    std::string why;
    CHECK(parse_timed("1.5 ghost on", t, skip, why) && !skip && near(t.t, 1.5) && !t.dump && t.line == "ghost on");
    CHECK(parse_timed("@2 dump", t, skip, why) && t.dump && near(t.t, 2));
    CHECK(parse_timed("  # only a comment", t, skip, why) && skip);
    CHECK(parse_timed("", t, skip, why) && skip);
    CHECK(parse_timed("3 ghost L hide # why", t, skip, why) && t.line == "ghost L hide");
    CHECK(!parse_timed("ghost on", t, skip, why) && !why.empty());
    CHECK(!parse_timed("-1 ghost on", t, skip, why));
    CHECK(!parse_timed("1", t, skip, why));
    CHECK(!parse_timed("@1 dance", t, skip, why));
}

// ------------------------------------------------------------------------------------- the whole ghost on a clock
struct Rig {
    Ghost g;
    HeadPose head = head_from_angles({0, 1.6, 0}, 0, 0);
    std::vector<std::pair<double, HandPacket>> sent;
    double t = 0;
    Rig() {
        std::vector<std::string> er;
        parse_shapes(shape_line("open", 1) + "\n" + shape_line("fist", 0.5) + "\n", g.lib, er);
    }
    // Runs the clock `secs` forward in `step` seconds, collecting what would be sent.
    void run(double secs, double step = 0.004) {
        const double end = t + secs;
        while (t < end - 1e-9) {
            t += step;
            std::vector<HandPacket> out;
            g.tick(t, &head, out);
            for (auto& p : out) sent.push_back({t, p});
        }
    }
    int count(int side, int valid, double from, double to) const {
        int n = 0;
        for (auto& s : sent)
            if (s.first > from && s.first <= to && s.second.side == side && s.second.valid == valid) ++n;
        return n;
    }
    void cmd(const std::string& l) {
        auto say = g.command(l);
        for (auto& s : say) std::printf("  rig said: %s\n", s.c_str());
    }
};

static void test_ghost() {
    {   // nothing is sent before "ghost on" and a head; a hand line while off is ignored (no error), not queued
        Rig r;
        CHECK(r.g.command("ghost L 1 open v -0.1 0 -0.4 1 0 0 0").empty());
        r.run(0.5);
        CHECK(r.sent.empty() && !r.g.hand[0].visible);
        r.cmd("ghost on");
        r.cmd("ghost L 1 open v -0.1 0 -0.4 1 0 0 0");
        r.run(0.1);
        CHECK(!r.sent.empty());                                  // the anchor is placed, the hand goes out
        CHECK(r.sent[0].second.side == 0 && r.sent[0].second.valid == 1 && r.sent[0].second.flags == 1);
        CHECK(near(r.sent[0].second.joints[0][0], -0.1, 1e-5) && near(r.sent[0].second.joints[1][0], -0.1 - 0.01, 1e-5));   // the palm at the hand's pos; joint 1 mirrored (x -> -x) for the left hand
    }
    {   // rates: 15 Hz when nothing glides, 60 Hz while a glide runs, one packet per visible hand each time
        Rig r;
        r.cmd("ghost on");
        r.cmd("ghost L 1.2 open v -0.1 0 -0.4 1 0 0 0");
        r.cmd("ghost R 1.2 open v 0.1 0 -0.4 1 0 0 0");
        r.run(0.2);
        r.cmd("ghost R 1.0 fist v 0.2 0 -0.3 1 0 0 0");         // R glides for 1 s
        r.run(1.0, 0.001);                                       // a 1 ms clock: the sender sleeps to the exact time
        const int fast = r.count(1, 1, 0.2, 1.2);
        std::printf("  60 Hz window: %d packets\n", fast);
        CHECK(fast >= 57 && fast <= 62);
        CHECK(r.count(0, 1, 0.2, 1.2) == fast);                  // L is sent at the same rate: the viewer wants both
        r.run(2.0);
        const int slow = r.count(1, 1, 1.4, 3.2);                // after the glide
        CHECK(slow >= 26 && slow <= 29);                         // 15 Hz over 1.8 s
        double maxgap = 0;
        double last = -1;
        for (auto& s : r.sent)
            if (s.second.side == 1 && s.first > 1.5) {
                if (last > 0) maxgap = std::max(maxgap, s.first - last);
                last = s.first;
            }
        CHECK(maxgap < 0.075);                                   // under the viewer's 300 ms, with room (4 packets)
    }
    {   // a command is sent at once; the last step of a glide too (not up to 100 ms late)
        Rig r;
        r.cmd("ghost on");
        r.cmd("ghost R 0.5 open v 0.1 0 -0.4 1 0 0 0");
        r.run(1.0);
        const size_t n = r.sent.size();
        r.cmd("ghost R 0.3 fist v 0.2 0 -0.3 1 0 0 0");
        r.run(0.004);
        CHECK(r.sent.size() == n + 1);
        r.run(0.5);
        // the glide ends 0.3 s after the command; its last pose goes out within a tick, not at the next 10 Hz slot
        double first_there = -1;
        for (auto& p : r.sent)
            if (p.first > 1.0 && first_there < 0 && std::fabs(p.second.joints[0][0] - 0.2) < 1e-6) first_there = p.first;
        CHECK(first_there > 0 && first_there <= 1.0 + 0.3 + 0.0081);
    }
    {   // hide: exactly one valid = 0 for that hand, and then nothing for it
        Rig r;
        r.cmd("ghost on");
        r.cmd("ghost L 1 open v -0.1 0 -0.4 1 0 0 0");
        r.cmd("ghost R 1 open v 0.1 0 -0.4 1 0 0 0");
        r.run(0.5);
        r.cmd("ghost L hide");
        const double t0 = r.t;
        r.run(1.0);
        CHECK(r.count(0, 0, t0, t0 + 1.0) == 1);
        CHECK(r.count(0, 1, t0 + 0.005, t0 + 1.0) == 0);
        CHECK(r.count(1, 1, t0, t0 + 1.0) >= 9);
        CHECK(r.count(1, 0, 0, 10) == 0);
        // the zero went out at the next tick, not at the next 10 Hz slot
        for (auto& s : r.sent)
            if (s.second.side == 0 && s.second.valid == 0) CHECK(s.first - t0 < 0.0081);
        // hiding a hand that is not shown sends nothing
        const size_t n = r.sent.size();
        r.cmd("ghost L hide");
        r.run(0.2);
        int zeros = 0;
        for (size_t i = n; i < r.sent.size(); ++i) zeros += r.sent[i].second.side == 0;
        CHECK(zeros == 0);
        // appear after a hide: placed at once at the new spot, no glide from the old one
        r.cmd("ghost L 5 fist v -0.3 0.1 -0.6 1 0 0 0");
        r.run(0.004);
        HandPacket p;
        for (auto& s : r.sent)
            if (s.second.side == 0) p = s.second;       // the last one for the left hand
        CHECK(p.side == 0 && p.valid == 1 && near(p.joints[0][0], -0.3, 1e-5) && near(p.joints[0][2], -0.6, 1e-5));
        CHECK(!r.g.hand[0].gliding);
    }
    {   // hide and appear before a tick: no zero is owed, the hand just moves
        Rig r;
        r.cmd("ghost on");
        r.cmd("ghost L 1 open v -0.1 0 -0.4 1 0 0 0");
        r.run(0.3);
        r.cmd("ghost L hide");
        r.cmd("ghost L 1 open v -0.2 0 -0.4 1 0 0 0");
        const double t0 = r.t;
        r.run(0.1);
        CHECK(r.count(0, 0, t0, t0 + 0.1) == 0);
    }
    {   // off: valid = 0 at once for each hand shown, then nothing, also with ghost off sent twice
        Rig r;
        r.cmd("ghost on");
        r.cmd("ghost L 1 open v -0.1 0 -0.4 1 0 0 0");
        r.cmd("ghost R 1 open v 0.1 0 -0.4 1 0 0 0");
        r.run(0.5);
        r.cmd("ghost off");
        const double t0 = r.t;
        r.run(1.0);
        CHECK(r.count(0, 0, t0, 99) == 1 && r.count(1, 0, t0, 99) == 1);
        CHECK(r.count(0, 1, t0 + 0.005, 99) == 0 && r.count(1, 1, t0 + 0.005, 99) == 0);
        r.cmd("ghost off");
        const size_t n = r.sent.size();
        r.run(0.3);
        CHECK(r.sent.size() == n);
        // on again: the old hands are gone until commanded
        r.cmd("ghost on");
        r.run(0.3);
        CHECK(r.sent.size() == n);
        r.cmd("ghost R 1 open v 0.1 0 -0.4 1 0 0 0");
        r.run(0.1);
        CHECK(r.sent.size() > n);
    }
    {   // shutdown (quit, EOF, signal): valid = 0 for what is lit; never for a hand that was not
        Rig r;
        std::vector<HandPacket> out;
        r.g.shutdown(out);
        CHECK(out.empty());                                      // ghost was never on: do not stomp the real hands
        r.cmd("ghost on");
        r.cmd("ghost R 1 open v 0.1 0 -0.4 1 0 0 0");
        r.run(0.1);
        r.g.shutdown(out);
        CHECK(out.size() == 1 && out[0].side == 1 && out[0].valid == 0 && out[0].flags == 1);
        out.clear();
        r.run(0.3);
        r.g.shutdown(out);
        CHECK(out.empty());
        const size_t n = r.sent.size();
        r.run(0.3);
        CHECK(r.sent.size() == n);
    }
    {   // the anchor follows a big head turn and carries the hands; a small one it ignores
        Rig r;
        r.cmd("ghost on");
        r.cmd("ghost R 1 open v 0 0 -0.5 1 0 0 0");
        r.run(0.1);
        Vec3 w0[kJoints], w1[kJoints];
        CHECK(r.g.world(1, w0));
        r.head = head_from_angles({0, 1.6, 0}, 10 * kDeg, 0);
        r.run(1.0);
        CHECK(r.g.world(1, w1) && near(w0[1], w1[1]));          // 10 degrees: the ghost stands still
        r.head = head_from_angles({0, 1.6, 0}, 90 * kDeg, 0);
        r.run(2.0);
        CHECK(r.g.world(1, w1) && near(w1[0], Vec3{-0.5, 1.6, 0}, 1e-9));      // 0.5 m ahead of a head looking along -X
        CHECK(!r.g.glides());
        // packets while the anchor glides go at 60 Hz
        r.head = head_from_angles({0, 1.6, 0}, -90 * kDeg, 0);
        const double t0 = r.t;
        r.run(0.5, 0.001);
        std::printf("  anchor glide: %d packets in 0.5 s\n", r.count(1, 1, t0, t0 + 0.5));
        CHECK(r.count(1, 1, t0, t0 + 0.5) >= 28);
    }
    {   // ghost-recenter glides back only when the yaw is more than 30 degrees off
        Rig r;
        r.cmd("ghost on");
        r.cmd("ghost R 1 open v 0 0 -0.5 1 0 0 0");
        r.run(0.1);
        r.head = head_from_angles({0, 1.6, 0}, 25 * kDeg, 0);
        r.run(0.1);
        r.cmd("ghost-recenter");
        CHECK(!r.g.anchor.gliding);
        r.head = head_from_angles({0, 1.6, 0}, 40 * kDeg, 0);
        r.run(0.1);
        CHECK(!r.g.anchor.gliding);                              // the lazy follow ignores 40 degrees
        r.cmd("ghost-recenter");
        CHECK(r.g.anchor.gliding);
        r.run(2.0);
        CHECK(near(r.g.anchor.yaw, 40 * kDeg, 1e-3));
    }
    {   // a long stall (the process was stopped) does not jump the glide: dt is capped
        Ghost g;
        std::vector<std::string> er;
        parse_shapes(shape_line("open", 1) + "\n", g.lib, er);
        std::vector<HandPacket> out;
        HeadPose h = head_from_angles({}, 0, 0);
        g.command("ghost on");
        g.tick(0.0, &h, out);
        g.command("ghost R 1 open v 0 0 -0.5 1 0 0 0");
        g.command("ghost R 4 open v 0.4 0 -0.5 1 0 0 0");
        g.tick(0.1, &h, out);
        g.tick(30.0, &h, out);                                   // 30 s stall
        CHECK(g.hand[1].gliding && g.hand[1].t < 0.5);
    }
    {   // bad commands say so and change nothing
        Rig r;
        r.g.command("ghost on");
        auto say = r.g.command("ghost R 1 nosuch v 0 0 -0.5 1 0 0 0");
        CHECK(say.size() == 1 && say[0].rfind("error ghost", 0) == 0 && !r.g.hand[1].visible);
        say = r.g.command("ghost R 1 open q 0 0 -0.5 1 0 0 0");
        CHECK(say.size() == 1 && say[0].rfind("error ghost", 0) == 0);
        say = r.g.command("ghost-shapes /nonexistent/file");
        CHECK(say.size() == 1 && say[0].rfind("error ghost", 0) == 0 && r.g.lib.size() == 2);
        say = r.g.command("card /tmp/x.png");
        CHECK(say.empty());
        // loading a file answers "ghost <n> shapes", and a bad line is an error line with its number
        const char* path = "/tmp/test_ghost_core_cmd.txt";
        FILE* f = std::fopen(path, "w");
        std::fprintf(f, "%s\nshape bad 1 2\n%s\n", shape_line("a", 1).c_str(), shape_line("b", 1).c_str());
        std::fclose(f);
        say = r.g.command(std::string("ghost-shapes ") + path);
        CHECK(say.size() == 2 && say[0] == "ghost 2 shapes" && say[1].find("line 2:") != std::string::npos);
        CHECK(r.g.lib.find("a") && !r.g.lib.find("open"));
        std::remove(path);
    }
    {   // Dec 19: the head relative to the anchor for the app's camera window ("head" line): yaw, pitch, body-frame pos
        Rig r;
        double y = 1, p = 1;
        Vec3 pos;
        CHECK(!r.g.head_rel(y, p, pos));                                   // off: nothing
        r.cmd("ghost on");
        r.cmd("ghost L 0 open v 0 -0.05 -0.38 1 0 0 0");
        r.run(0.05);
        CHECK(r.g.head_rel(y, p, pos) && near(y, 0, 1e-9) && near(p, 0, 1e-9) && near(pos, Vec3{0, 0, 0}, 1e-9));
        r.head = head_from_angles({0.1, 1.5, 0}, 30 * kDeg, -20 * kDeg);   // small turn: the anchor stays
        r.run(0.05);
        CHECK(r.g.head_rel(y, p, pos) && near(y, 30 * kDeg, 1e-6) && near(p, -20 * kDeg, 1e-6));
        CHECK(near(pos, Vec3{0.1, -0.1, 0}, 1e-6));
    }
    {   // Trolli (Dec 18 demo): looking up at "ghost on" must not raise the hands; the level eye line is the reference
        Rig r;
        r.head = head_from_angles({0, 1.6, 0}, 0, 25 * kDeg);
        r.cmd("ghost on");
        r.cmd("ghost L 0 open v 0 -0.05 -0.38 1 0 0 0");
        r.run(0.05);
        Vec3 l[kJoints];
        CHECK(r.g.world(0, l) && near(l[0], Vec3{0, 1.6 - 0.05, -0.38}, 1e-9));
    }
    {   // frames through the whole path: head pitched down 30 (allowed down to 25 here), hand at (0,0,-0.5) in v vs b
        Rig r;
        r.g.anchor.pitch_min_deg = -25;
        r.head = head_from_angles({0, 1.6, 0}, 0, -30 * kDeg);
        r.cmd("ghost on");
        r.cmd("ghost L 0 open v 0 0 -0.5 1 0 0 0");
        r.cmd("ghost R 0 open b 0 0 -0.5 1 0 0 0");
        r.run(0.05);
        Vec3 l[kJoints], rr[kJoints];
        CHECK(r.g.world(0, l) && r.g.world(1, rr));
        const double c25 = std::cos(25 * kDeg), s25 = std::sin(25 * kDeg);
        CHECK(near(l[0], Vec3{0, 1.6 - 0.5 * s25, -0.5 * c25}, 1e-9) && near(rr[0], Vec3{0, 1.6, -0.5}, 1e-9));
        CHECK(near(l[0].y, 1.6 - 0.5 * s25, 1e-9) && near(rr[0].y, 1.6, 1e-9));   // 0.5 m ahead: down in v, level in b
    }
}


// ------------------------------------------------------------------------------------- the outside review's findings
static void write_file(const char* path, const std::string& text) {
    FILE* f = std::fopen(path, "w");
    std::fputs(text.c_str(), f);
    std::fclose(f);
}

static void test_review() {
    const double inf = std::numeric_limits<double>::infinity();
    {   // 1. a later "ghost on" never uses the head of the earlier session
        Rig r;
        r.head = head_from_angles({0, 1.6, 0}, 0, 0);
        r.cmd("ghost on");
        r.cmd("ghost R 0 open v 0.1 0 -0.4 1 0 0 0");
        r.run(0.1);
        CHECK(r.g.anchor.placed && near(r.g.anchor.yaw, 0));
        r.cmd("ghost off");
        CHECK(!r.g.have_head && !r.g.anchor.placed);
        r.head = head_from_angles({1, 1.0, 1}, 90 * kDeg, 0);
        std::vector<HandPacket> out;
        r.g.tick(r.t += 0.1, &r.head, out);                       // a pose while off: not kept
        CHECK(!r.g.have_head);
        r.cmd("ghost on");
        r.cmd("ghost R 0 open v 0.1 0 -0.4 1 0 0 0");
        r.g.tick(r.t += 0.1, nullptr, out);                        // no pose since "on": nothing is placed from the old one
        CHECK(!r.g.anchor.placed);
        for (auto& p : out) CHECK(!p.valid);                       // (only the owed valid = 0 of the off)
        r.head = head_from_angles({2, 1.5, 0}, -45 * kDeg, 0);
        r.g.tick(r.t += 0.1, &r.head, out);
        CHECK(r.g.anchor.placed && near(r.g.anchor.pos, Vec3{2, 1.5, 0}) && near(r.g.anchor.yaw, -45 * kDeg));
        CHECK(!out.empty());                                       // and the hand goes out at once
        // a second "on" while on starts over too
        r.cmd("ghost on");
        CHECK(!r.g.have_head && !r.g.anchor.placed);
    }
    {   // 2. no busy loop: count the wake-ups of a sender that sleeps for wait() (and for ever when it is infinite)
        auto wakeups = [inf](Ghost& g, double secs, const HeadPose* h) {
            int ticks = 0;
            double t = 0;
            std::vector<HandPacket> out;
            while (t < secs && ticks < 100000) {
                g.tick(t, h, out);
                ++ticks;
                const double w = g.wait();
                if (!(w < inf)) break;                  // sleeps until a command or a head pose wakes it
                t += std::max(w, 0.0005);
            }
            return ticks;
        };
        Rig r;
        CHECK(wakeups(r.g, 10, nullptr) == 1);          // off: one look, then it sleeps
        CHECK(r.g.command("ghost L 0 open v 0 0 -0.4 1 0 0 0").empty() && !r.g.dirty);   // a Set while off: ignored
        CHECK(r.g.wait() == inf && wakeups(r.g, 10, nullptr) == 1);
        CHECK(r.g.command("ghost L hide").empty() && r.g.wait() == inf);
        r.cmd("ghost on");                              // on, but no head and no hand yet
        CHECK(wakeups(r.g, 10, nullptr) == 1 && !r.g.dirty && r.g.wait() == inf);
        r.cmd("ghost L 0 open v 0 0 -0.4 1 0 0 0");     // a hand, still no head: the Set must not leave dirty set
        CHECK(wakeups(r.g, 10, nullptr) == 1 && r.g.wait() == inf);
        CHECK(r.g.set_head(r.head));                    // the head arrives: wake the sender (the anchor is placed), 15 Hz after
        CHECK(!r.g.set_head(r.head));                   // later poses: read at the next tick, no wake-up (review G3)
        const int n = wakeups(r.g, 10, nullptr);
        std::printf("  %d wake-ups in 10 s with a still hand\n", n);
        CHECK(n >= 145 && n <= 155);                    // 15 Hz
        r.cmd("ghost off");
        CHECK(wakeups(r.g, 10, nullptr) <= 2 && r.g.wait() == inf);
    }
    {   // 3. bounds
        auto bad = [](const char* l) { return parse_command(l).verb == Verb::Error; };
        CHECK(!bad("ghost R 1 open v 5 -5 5 1 0 0 0"));
        CHECK(bad("ghost R 1 open v 5.01 0 0 1 0 0 0") && bad("ghost R 1 open v 0 -6 0 1 0 0 0") && bad("ghost R 1 open v 0 0 1e9 1 0 0 0"));
        CHECK(!bad("ghost R 1 open v 0 0 0 2 0 0 0") && bad("ghost R 1 open v 0 0 0 2.1 0 0 0") && bad("ghost R 1 open v 0 0 0 1 0 0 -3"));
        CHECK(bad("ghost R 1 open v 0 0 0 0.1 0.1 0.1 0.1"));   // norm 0.2 < 0.5
        CHECK(!bad("ghost R 1 open v 0 0 0 0.5 0 0 0") && bad("ghost R 1 open v 0 0 0 0.49 0 0 0"));
        Rig r;
        r.cmd("ghost on");
        auto say = r.g.command("ghost R 1 open v 6 0 0 1 0 0 0");
        CHECK(say.size() == 1 && say[0].rfind("error ghost", 0) == 0 && !r.g.hand[1].visible);
        // a head that is not a pose is no pose
        const double nan = std::nan("");
        for (HeadPose bp : {HeadPose{{nan, 1, 0}, {0, 0, -1}}, HeadPose{{0, 1, 0}, {nan, 0, -1}}, HeadPose{{0, 1, 0}, {0, 0, 0}},
                            HeadPose{{inf, 1, 0}, {0, 0, -1}}, HeadPose{{0, 1, 0}, {0, inf, 0}}}) {
            Rig q;
            q.cmd("ghost on");
            q.cmd("ghost R 0 open v 0 0 -0.4 1 0 0 0");
            std::vector<HandPacket> out;
            q.g.tick(0.1, &bp, out);
            CHECK(!q.g.have_head && !q.g.anchor.placed && out.empty());
        }
        {   // a head that turns bad later is ignored: the anchor stays, nothing non-finite goes out
            Rig q;
            q.cmd("ghost on");
            q.cmd("ghost R 0 open v 0 0 -0.4 1 0 0 0");
            q.run(0.2);
            HeadPose bp{{nan, nan, nan}, {nan, nan, nan}};
            q.head = bp;
            q.run(0.5);
            for (auto& s : q.sent)
                for (int i = 0; i < kJoints; ++i)
                    for (int k = 0; k < 3; ++k) CHECK(std::isfinite(s.second.joints[i][k]));
            CHECK(near(q.g.anchor.pos, Vec3{0, 1.6, 0}));
        }
        {   // a joint that went non-finite: no packet for that hand (the other still goes)
            Rig q;
            q.cmd("ghost on");
            q.cmd("ghost L 0 open v -0.1 0 -0.4 1 0 0 0");
            q.cmd("ghost R 0 open v 0.1 0 -0.4 1 0 0 0");
            q.run(0.05);
            q.g.hand[0].cur.joints[7].y = nan;
            q.sent.clear();
            q.run(0.5);
            CHECK(q.count(0, 1, 0, 1) == 0 && q.count(1, 1, 0, 1) >= 4);
            for (auto& s : q.sent)
                for (int i = 0; i < kJoints; ++i)
                    for (int k = 0; k < 3; ++k) CHECK(std::isfinite(s.second.joints[i][k]));
        }
    }
    {   // 4. a reload with no usable shape keeps the old library
        Rig r;
        const char* path = "/tmp/test_ghost_core_reload.txt";
        write_file(path, "");
        auto say = r.g.command(std::string("ghost-shapes ") + path);
        CHECK(r.g.lib.size() == 2 && !say.empty() && say[0] == "ghost 2 shapes" && say.back().rfind("error ghost", 0) == 0);
        write_file(path, "shape bad 1 2\nnonsense\n");
        say = r.g.command(std::string("ghost-shapes ") + path);
        CHECK(r.g.lib.size() == 2 && r.g.lib.find("open") && say.size() >= 3);
        say = r.g.command("ghost-shapes /tmp");                  // a directory
        CHECK(r.g.lib.size() == 2 && r.g.lib.find("fist"));
        CHECK(!say.empty() && say.back().rfind("error ghost", 0) == 0);
        write_file(path, shape_line("only", 1) + "\n");          // a real one replaces it
        say = r.g.command(std::string("ghost-shapes ") + path);
        CHECK(r.g.lib.size() == 1 && r.g.lib.find("only") && say[0] == "ghost 1 shapes");
        std::remove(path);
    }
    {   // 5. a head near vertical: jitter in the yaw does not move the anchor
        Anchor a;
        a.update(head_from_angles({0, 1.6, 0}, 40 * kDeg, 0), 0);
        const double y0 = a.yaw;
        for (double pitch : {50.0, 80.0, 85.0, 88.0, -50.0, -80.0, -87.0}) {   // steep: past 45 degrees
            Anchor b = a;
            for (int i = 0; i < 100; ++i) b.update(head_from_angles({0, 1.6, 0}, (i * 37 % 360) * kDeg, pitch * kDeg), 0.02);
            CHECK(near(b.yaw, y0));
            CHECK(near(b.target_yaw(head_from_angles({0, 1.6, 0}, 123 * kDeg, pitch * kDeg)), y0));
        }
        CHECK(near(a.target_yaw(head_from_angles({}, 123 * kDeg, 40 * kDeg)), 123 * kDeg, 1e-9));   // still follows below 45 deg
        Anchor c;   // placed while looking straight up: yaw 0, not noise
        c.update(head_from_angles({0, 1.6, 0}, 100 * kDeg, 85 * kDeg), 0);
        CHECK(c.placed && near(c.yaw, 0));
    }
    {   // 7. bad lines still say so
        Rig r;
        for (const char* l : {"ghost", "ghost x", "ghost on now", "ghost R", "ghost R 1 open v 1 2", "ghost-recenter 1", "ghost-shapes",
                              "ghost R 1 open v 0 0 nan 1 0 0 0", "ghost R 1 open v 9 0 0 1 0 0 0"}) {
            auto say = r.g.command(l);
            CHECK(say.size() == 1 && say[0].rfind("error ghost", 0) == 0);
        }
        r.cmd("ghost on");
        auto say = r.g.command("ghost R 1 nosuch v 0 0 -0.4 1 0 0 0");
        CHECK(say.size() == 1 && say[0] == "error ghost unknown shape 'nosuch'");
    }
}

// "ghost L ok 1|0" (in place): flags bit 2 on that hand's packets, sent at once; cleared by a new goal, hide, off.
static void test_ok() {
    Rig r;
    CHECK(r.g.command("ghost L ok 1").empty());              // off: ignored, no error
    r.cmd("ghost on");
    r.cmd("ghost L ok 1");                                    // hidden: ignored
    CHECK(!r.g.hand[0].ok);
    r.cmd("ghost L 0 open v -0.1 0 -0.4 1 0 0 0");
    r.cmd("ghost R 0 open v 0.1 0 -0.4 1 0 0 0");
    r.run(0.3);
    for (auto& s : r.sent) CHECK(s.second.flags == 1);
    const size_t n0 = r.sent.size();
    r.cmd("ghost L ok 1");
    CHECK(r.g.wait() == 0.0);                                  // a change goes out at once
    r.run(0.004);
    CHECK(r.sent.size() > n0);
    bool l3 = false, r1 = true;
    for (size_t i = n0; i < r.sent.size(); ++i) {
        if (r.sent[i].second.side == 0) l3 = r.sent[i].second.flags == 3;
        else r1 = r1 && r.sent[i].second.flags == 1;          // only the hand named
    }
    CHECK(l3 && r1);
    r.run(0.5);
    CHECK(r.sent.back().second.flags == 3 || r.sent.back().second.side == 1);
    int l_ok = 0;
    for (auto& s : r.sent) if (s.first > 0.4 && s.second.side == 0) { CHECK(s.second.flags == 3); ++l_ok; }
    CHECK(l_ok >= 5);                                          // keep-alives carry it too
    r.run(0.1);
    r.cmd("ghost L ok 1");                                    // a repeat: nothing to wake for
    CHECK(r.g.wait() > 0.0);
    r.cmd("ghost L ok 0");
    CHECK(!r.g.hand[0].ok && r.g.wait() == 0.0);
    r.cmd("ghost L ok 1");
    r.cmd("ghost L 0.5 fist v -0.1 0 -0.3 1 0 0 0");          // a new goal clears it
    CHECK(!r.g.hand[0].ok);
    r.cmd("ghost L ok 1");
    r.cmd("ghost L hide");                                    // hide clears it
    CHECK(!r.g.hand[0].ok);
    r.cmd("ghost R ok 1");
    r.cmd("ghost off");                                       // off clears it; the off packet is plain (valid 0, pad 1)
    CHECK(!r.g.hand[1].ok);
    r.run(0.05);
    CHECK(r.sent.back().second.valid == 0 && r.sent.back().second.flags == 1);
    HandPacket p = make_packet(0, false, nullptr, 0, true);   // never "ok" on a hide packet
    CHECK(p.flags == 1);
}

// "... via <pose>": the glide passes through the via pose at its middle, on one curve, and ends at the goal.
static void test_via() {
    Cmd c = parse_command("ghost R 1 open v 0.1 0 -0.4 1 0 0 0 via 0.0 0.05 -0.55 0.7071 0 0.7071 0");
    CHECK(c.verb == Verb::Set && c.has_via && near(c.via_pos, {0.0, 0.05, -0.55}) && near(c.via_rot.y, std::sqrt(0.5), 1e-4));
    CHECK(!parse_command("ghost R 1 open v 0.1 0 -0.4 1 0 0 0").has_via);
    Rig r;
    r.cmd("ghost on");
    r.cmd("ghost R 0 open v -0.1 0 -0.4 1 0 0 0");
    r.run(0.1);
    r.cmd("ghost R 1 open v 0.1 0 -0.4 1 0 0 0 via 0 0.05 -0.55 0.7071068 0 0.7071068 0");
    const Hand& h = r.g.hand[1];
    CHECK(h.has_via);
    r.run(0.5, 0.001);                                           // halfway (smoothstep(0.5) = 0.5)
    CHECK(near(h.cur.pos, {0, 0.05, -0.55}, 1e-6));
    CHECK(std::fabs(std::fabs(qdot(h.cur.rot, normalized({0.7071068, 0, 0.7071068, 0}))) - 1) < 1e-6);
    double far = 0;                                               // the path bows out towards the via (depth), smoothly
    Hand probe = h;
    for (int i = 0; i < 10; ++i) {
        probe.advance(0.02);
        far = std::min(far, probe.cur.pos.z);
    }
    CHECK(far < -0.5 && far > -0.56);
    r.run(1.0);
    CHECK(!h.gliding && near(h.cur.pos, {0.1, 0, -0.4}, 1e-9) && near(h.cur.rot.w, 1, 1e-9));
    r.cmd("ghost R 0.5 open v 0.2 0 -0.4 1 0 0 0");               // the next plain line is a straight glide again
    CHECK(!h.has_via);
}

static std::string path_line(const char* side, double period, const std::vector<Vec3>& pts) {
    std::string l = std::string("ghost ") + side + " path " + std::to_string(period) + " open v " + std::to_string(pts.size());
    for (auto& p : pts) l += " " + std::to_string(p.x) + " " + std::to_string(p.y) + " " + std::to_string(p.z) + " 1 0 0 0";
    return l;
}

static void test_path() {
    // parsing
    Cmd c = parse_command(path_line("R", 1.0, {{0, 0, -0.4}, {0.2, 0, -0.4}}));
    CHECK(c.verb == Verb::Path && c.side == 1 && c.path_pos.size() == 2 && near(c.period_s, 1.0, 1e-9));
    CHECK(parse_command("ghost R path 1 open v 1 0 0 -0.4 1 0 0 0").verb == Verb::Error);          // one pose: no loop
    CHECK(parse_command("ghost R path 0.1 open v 2 0 0 -0.4 1 0 0 0 0.1 0 -0.4 1 0 0 0").verb == Verb::Error);   // too fast
    CHECK(parse_command("ghost R path 1 open v 2 0 0 -0.4 1 0 0 0 0.1 0 -0.4 1 0 0").verb == Verb::Error);       // short
    CHECK(parse_command("ghost R path 1 open v 2 0 0 -0.4 1 0 0 0 0.1 0 -0.4 0 0 0 0").verb == Verb::Error);     // zero quat
    CHECK(parse_command("ghost R path 1 open v 2.5 0 0 -0.4 1 0 0 0 0.1 0 -0.4 1 0 0 0").verb == Verb::Error);   // n not whole
    CHECK(parse_command("ghost R path 1 open x 2 0 0 -0.4 1 0 0 0 0.1 0 -0.4 1 0 0 0").verb == Verb::Error);
    // a square, 0.2 m a side, 2 s a loop: steady speed (0.4 m/s), back where it started after each loop, keeps going
    Rig r;
    r.cmd("ghost on");
    r.run(0.05);
    r.cmd(path_line("R", 2.0, {{0, 0, -0.4}, {0.2, 0, -0.4}, {0.2, 0.2, -0.4}, {0, 0.2, -0.4}}));
    const Hand& h = r.g.hand[1];
    CHECK(h.visible && h.has_path);
    CHECK(near(h.cur.pos, {0, 0, -0.4}, 1e-9));                     // appears at the start (nothing to glide from)
    r.run(0.25, 0.001);
    CHECK(near(h.cur.pos, {0.1, 0, -0.4}, 1e-6));                   // 0.25 s at 0.4 m/s along the first side
    r.run(0.5, 0.001);
    CHECK(near(h.cur.pos, {0.2, 0.1, -0.4}, 1e-6));                // round the corner at the same speed
    r.run(1.25, 0.001);
    CHECK(near(h.cur.pos, {0, 0, -0.4}, 1e-6));                     // one loop: back at the start
    const size_t before = r.sent.size();
    r.run(1.0, 0.001);
    CHECK(r.sent.size() - before > 55);                             // sent at 60 Hz while it loops
    // the other hand joins with the same period: in step with the first
    r.cmd(path_line("L", 2.0, {{0, 0, -0.4}, {-0.2, 0, -0.4}, {-0.2, 0.2, -0.4}, {0, 0.2, -0.4}}));
    const Hand& l = r.g.hand[0];
    CHECK(std::fabs(l.pt - h.pt) < 1e-9);
    r.run(0.6);
    CHECK(near(l.cur.pos, {-h.cur.pos.x, h.cur.pos.y, h.cur.pos.z}, 1e-6));   // mirror images all along
    // a plain goal ends the loop and glides from where the hand is
    const Vec3 at = h.cur.pos;
    r.cmd("ghost R 0.5 open v 0.1 0.1 -0.3 1 0 0 0");
    CHECK(!h.has_path && h.gliding && near(h.from.pos, at, 1e-9));
    r.run(1.0);
    CHECK(!h.gliding && near(h.cur.pos, {0.1, 0.1, -0.3}, 1e-9));
    // a path started on a shown hand glides in (no jump), then follows the loop
    r.cmd(path_line("R", 1.0, {{0.3, 0, -0.4}, {0.4, 0, -0.4}}));
    CHECK(near(h.cur.pos, {0.1, 0.1, -0.3}, 1e-9));
    r.run(0.02, 0.001);
    CHECK(length(h.cur.pos - Vec3{0.1, 0.1, -0.3}) < 0.02);
    r.run(0.5);
    CHECK(h.cur.pos.x > 0.29 && h.cur.pos.x < 0.41);
    // hide and off end it
    r.cmd("ghost R hide");
    CHECK(!h.has_path && !h.visible);
    r.cmd(path_line("R", 1.0, {{0.3, 0, -0.4}, {0.4, 0, -0.4}}));
    r.cmd("ghost off");
    CHECK(!h.has_path);
    r.run(0.1);
    CHECK(r.g.wait() == std::numeric_limits<double>::infinity());
    r.cmd(path_line("R", 1.0, {{0.3, 0, -0.4}, {0.4, 0, -0.4}}));   // ignored while off
    CHECK(!h.visible);
}

int main() {
    test_math();
    test_shapes();
    test_hand();
    test_anchor();
    test_packet();
    test_parse();
    test_ghost();
    test_ok();
    test_via();
    test_path();
    test_review();
    if (g_fail) {
        std::printf("ghost_core: %d of %d checks FAILED\n", g_fail, g_checks);
        return 1;
    }
    std::printf("ghost_core: all %d checks passed\n", g_checks);
    return 0;
}
