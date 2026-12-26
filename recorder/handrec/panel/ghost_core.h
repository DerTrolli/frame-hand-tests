// Pure helpers of the ghost hands (docs/GHOST-HAND.md): no OpenVR, no sockets; tested by test_ghost_core.cpp on any
// machine and driven by handrec-panel.cpp (and ghost_cli.cpp on the host). Everything is deterministic and works on a
// clock the caller passes in, so a test can replay a take without waiting.
#pragma once
#include <algorithm>
#include <array>
#include <cctype>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <limits>
#include <map>
#include <sstream>
#include <string>
#include <vector>

namespace ghost {

constexpr int kJoints = 26;
constexpr double kPi = 3.14159265358979323846;
constexpr double kDeg = kPi / 180.0;

// ---------------------------------------------------------------------------------------------------- math
struct Vec3 {
    double x = 0, y = 0, z = 0;
};
inline Vec3 operator+(Vec3 a, Vec3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline Vec3 operator-(Vec3 a, Vec3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline Vec3 operator*(Vec3 a, double s) { return {a.x * s, a.y * s, a.z * s}; }
inline double dot(Vec3 a, Vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline double length(Vec3 a) { return std::sqrt(dot(a, a)); }
inline Vec3 lerp(Vec3 a, Vec3 b, double s) { return a + (b - a) * s; }
inline bool finite(Vec3 a) { return std::isfinite(a.x) && std::isfinite(a.y) && std::isfinite(a.z); }

struct Quat {   // w x y z, the order of the protocol and of OpenVR's HmdQuaternion_t
    double w = 1, x = 0, y = 0, z = 0;
};
inline Quat operator*(Quat a, Quat b) {
    return {a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z, a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
            a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x, a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w};
}
inline Quat conj(Quat q) { return {q.w, -q.x, -q.y, -q.z}; }
inline double qdot(Quat a, Quat b) { return a.w * b.w + a.x * b.x + a.y * b.y + a.z * b.z; }
inline Quat normalized(Quat q) {
    const double n = std::sqrt(qdot(q, q));
    if (!(n > 1e-12)) return {};
    return {q.w / n, q.x / n, q.y / n, q.z / n};
}
inline Vec3 rotate(Quat q, Vec3 v) {   // q v q*, expanded
    const Vec3 u{q.x, q.y, q.z};
    const Vec3 t = Vec3{u.y * v.z - u.z * v.y, u.z * v.x - u.x * v.z, u.x * v.y - u.y * v.x} * 2.0;
    const Vec3 c{u.y * t.z - u.z * t.y, u.z * t.x - u.x * t.z, u.x * t.y - u.y * t.x};
    return v + t * q.w + c;
}
inline Quat axis_angle(Vec3 axis, double a) {
    const double s = std::sin(a / 2);
    return {std::cos(a / 2), axis.x * s, axis.y * s, axis.z * s};
}
// Spherical interpolation the short way: q and -q are the same turn, so flip b when the dot is negative.
inline Quat slerp(Quat a, Quat b, double s) {
    double d = qdot(a, b);
    if (d < 0) {
        b = {-b.w, -b.x, -b.y, -b.z};
        d = -d;
    }
    if (d > 0.9995) {   // nearly equal: the sine form divides by ~0
        return normalized({a.w + (b.w - a.w) * s, a.x + (b.x - a.x) * s, a.y + (b.y - a.y) * s, a.z + (b.z - a.z) * s});
    }
    const double th = std::acos(d), sn = std::sin(th);
    const double ka = std::sin((1 - s) * th) / sn, kb = std::sin(s * th) / sn;
    return {a.w * ka + b.w * kb, a.x * ka + b.x * kb, a.y * ka + b.y * kb, a.z * ka + b.z * kb};
}
inline double smoothstep(double u) {
    u = u < 0 ? 0 : u > 1 ? 1 : u;
    return u * u * (3 - 2 * u);
}
inline double wrap_pi(double a) {
    while (a > kPi) a -= 2 * kPi;
    while (a < -kPi) a += 2 * kPi;
    return a;
}
// Rotation by `yaw` about +Y (positive = turn left, looking along -Z towards -X), and by `pitch` about +X (positive = up).
inline Quat q_yaw(double yaw) { return axis_angle({0, 1, 0}, yaw); }
inline Quat q_pitch(double pitch) { return axis_angle({1, 0, 0}, pitch); }

// ---------------------------------------------------------------------------------------------------- shapes
using Joints = std::array<Vec3, kJoints>;

struct Shape {
    Joints right, left;   // left = right mirrored, x -> -x
};
inline Joints mirrored(const Joints& j) {
    Joints m = j;
    for (auto& p : m) p.x = -p.x;
    return m;
}

struct ShapeLib {
    std::map<std::string, Shape> shapes;
    size_t size() const { return shapes.size(); }
    const Shape* find(const std::string& name) const {
        auto it = shapes.find(name);
        return it == shapes.end() ? nullptr : &it->second;
    }
};

inline std::vector<std::string> split_ws(const std::string& s) {
    std::vector<std::string> out;
    std::istringstream is(s);
    std::string w;
    while (is >> w) out.push_back(w);
    return out;
}
// A whole token as a finite number (strtod accepts "nan", "inf" and trailing junk; we don't).
inline bool to_number(const std::string& t, double& v) {
    if (t.empty()) return false;
    char* end = nullptr;
    v = std::strtod(t.c_str(), &end);
    return end && *end == '\0' && std::isfinite(v);
}
inline bool valid_name(const std::string& n) {
    if (n.empty() || n.size() > 40) return false;
    for (char c : n)
        if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '_' || c == '-' || c == '.')) return false;
    return true;
}

// Shape library text: "shape <name> <78 floats>" (26 joints x xyz, a right hand: wrist at the origin, fingers along
// -Z, back of the hand +Y, thumb -X), '#' starts a comment, blank lines are fine. Good lines are kept whatever the bad
// ones do; every bad line adds "line N: why" to `errors`. A name seen twice keeps the first.
inline void parse_shapes(const std::string& text, ShapeLib& lib, std::vector<std::string>& errors) {
    std::istringstream in(text);
    std::string line;
    int n = 0;
    while (std::getline(in, line)) {
        ++n;
        const size_t hash = line.find('#');
        if (hash != std::string::npos) line.erase(hash);
        const std::vector<std::string> t = split_ws(line);
        if (t.empty()) continue;
        auto bad = [&](const std::string& why) { errors.push_back("line " + std::to_string(n) + ": " + why); };
        if (t[0] != "shape") {
            bad("expected 'shape <name> <78 floats>', got '" + t[0] + "'");
            continue;
        }
        if (t.size() < 2 || !valid_name(t[1])) {
            bad("missing or invalid shape name (letters, digits, _ - . only)");
            continue;
        }
        if (t.size() - 2 != size_t(kJoints) * 3) {
            bad("shape " + t[1] + " has " + std::to_string(t.size() - 2) + " numbers, need 78");
            continue;
        }
        Shape s;
        bool ok = true;
        for (int i = 0; i < kJoints * 3 && ok; ++i) {
            double v = 0;
            if (!to_number(t[2 + size_t(i)], v)) {
                bad("shape " + t[1] + ": '" + t[2 + size_t(i)] + "' is not a finite number");
                ok = false;
                break;
            }
            double* c = i % 3 == 0 ? &s.right[size_t(i / 3)].x : i % 3 == 1 ? &s.right[size_t(i / 3)].y : &s.right[size_t(i / 3)].z;
            *c = v;
        }
        if (!ok) continue;
        if (lib.shapes.count(t[1])) {
            bad("shape " + t[1] + " is defined twice (the first one is kept)");
            continue;
        }
        s.left = mirrored(s.right);
        lib.shapes[t[1]] = s;
    }
}
// Reads a file; false (with a reason) if it cannot be opened.
inline bool load_shape_file(const std::string& path, ShapeLib& lib, std::vector<std::string>& errors, std::string& why) {
    std::ifstream f(path);
    if (!f) {
        why = "cannot read " + path;
        return false;
    }
    std::ostringstream ss;
    ss << f.rdbuf();
    parse_shapes(ss.str(), lib, errors);
    return true;
}

// ---------------------------------------------------------------------------------------------------- head, anchor
// The head as the anchor needs it: where the eyes are and which way they look (unit vector).
struct HeadPose {
    Vec3 pos;
    Vec3 fwd{0, 0, -1};
};
// From OpenVR's row-major 3x4 head-to-world matrix (the head looks along its -Z).
// A head pose we can use: finite position and a forward that has a direction.
inline bool usable(const HeadPose& h) {
    const double n = length(h.fwd);
    return finite(h.pos) && finite(h.fwd) && n > 1e-9;
}
inline HeadPose head_from_matrix(const float m[3][4]) {
    return {{m[0][3], m[1][3], m[2][3]}, {-double(m[0][2]), -double(m[1][2]), -double(m[2][2])}};
}
// A head at `pos` turned `yaw`, `pitch` radians (used by the CLI and the tests).
inline HeadPose head_from_angles(Vec3 pos, double yaw, double pitch) {
    return {pos, {-std::sin(yaw) * std::cos(pitch), std::sin(pitch), -std::cos(yaw) * std::cos(pitch)}};
}

// Where the ghost's frame is: at the eyes, turned like the head by yaw (and pitch for the v frame), never rolled. A still
// head sees a world-steady ghost; it glides (time constant `tau`) only until it has caught up.
// Where the guide hands hang in the world. Trolli's live check (Dec 18): following every 15 degrees of head motion made
// the hands swing along when he looked down at them, and a tilted head looking down has an unstable yaw, so the hands
// swung around his hips. Now the anchor stays at the pose it was placed at (ghost on; a new take, if far off): only a
// turn of the head's YAW by more than `turn_deg`, or a walk of more than `walk_m`, moves it. While the head pitches
// more than `steep_deg` up or down its yaw is ignored (kept). The anchor is LEVEL (pitch 0): Trolli, Dec 18 22:21 CET,
// after the demo: "If I look up to start with, that doesn't mean that my eye line starts up there. It should find the
// neutral spot when it is level." Looking up or down at placement no longer raises or lowers the hands; the clamp
// range stays a parameter (0..0) should a little pitch ever be wanted again.
struct Anchor {
    double turn_deg = 45, walk_m = 0.35, tau = 0.15, recenter_deg = 30, steep_deg = 45;
    double pitch_min_deg = 0, pitch_max_deg = 0;
    bool placed = false, gliding = false;
    Vec3 pos;
    double yaw = 0, pitch = 0;

    Quat rot_b() const { return q_yaw(yaw); }                    // body frame: yaw only, level
    Quat rot_v() const { return q_yaw(yaw) * q_pitch(pitch); }   // view frame: yaw and pitch
    Vec3 fwd() const { return rotate(rot_v(), {0, 0, -1}); }

    static double yaw_of(Vec3 f) { return std::atan2(-f.x, -f.z); }
    static double pitch_of(Vec3 f) { return std::asin(std::max(-1.0, std::min(1.0, f.y))); }
    // The horizontal part of the head's forward (1 level, 0 straight up/down); -1 for an unusable pose.
    static double level(const HeadPose& h) {
        const double n = length(h.fwd);
        if (!(n > 1e-9) || !finite(h.fwd)) return -1;
        return std::hypot(h.fwd.x, h.fwd.z) / n;
    }
    bool steep(const HeadPose& h) const { return level(h) < std::cos(steep_deg * kDeg); }
    // Degrees the head's yaw is away from the anchor's; 0 while the head is steep (its yaw means nothing then).
    double yaw_off_deg(const HeadPose& h) const {
        if (steep(h)) return 0;
        return std::fabs(wrap_pi(yaw_of(h.fwd) - yaw)) / kDeg;
    }
    void unplace() { placed = gliding = false; }
    // A new take: glide back in front of the head if its yaw is more than `recenter_deg` off.
    void recenter(const HeadPose& h) {
        if (placed && yaw_off_deg(h) > recenter_deg) gliding = true;
    }
    // The yaw to glide to: the head's, or the one we have while the head is steep.
    double target_yaw(const HeadPose& h) const { return steep(h) ? yaw : yaw_of(h.fwd); }
    double target_pitch(const HeadPose& h) const {
        const double p = pitch_of(h.fwd * (1 / length(h.fwd)));
        return std::max(pitch_min_deg * kDeg, std::min(pitch_max_deg * kDeg, p));
    }
    // `dt` seconds passed; the head is where `h` says. The speed depends on dt only (exp), not on how often we are called.
    void update(const HeadPose& h, double dt) {
        if (!usable(h)) return;
        const double tp = target_pitch(h);
        if (!placed) {
            pos = h.pos;
            yaw = level(h) >= 0.3 ? yaw_of(h.fwd) : 0.0;   // placed while looking nearly straight up/down: no yaw in that
            pitch = tp;
            placed = true;
            gliding = false;
            return;
        }
        if (!gliding && (yaw_off_deg(h) > turn_deg || length(h.pos - pos) > walk_m)) gliding = true;
        if (!gliding) return;
        const double ty = target_yaw(h);
        const double a = dt <= 0 ? 0 : 1 - std::exp(-dt / tau);
        yaw += wrap_pi(ty - yaw) * a;
        pitch += (tp - pitch) * a;
        pos = lerp(pos, h.pos, a);
        if (length(h.pos - pos) < 0.005 && std::fabs(wrap_pi(ty - yaw)) < 0.5 * kDeg && std::fabs(tp - pitch) < 0.5 * kDeg) {
            pos = h.pos;   // there: settle, and stay still until the head turns or walks a lot again
            yaw = ty;
            pitch = tp;
            gliding = false;
        }
    }
};

// ---------------------------------------------------------------------------------------------------- hands
struct HandPose {
    Vec3 pos;           // in the goal's frame (v or b), the left hand's already mirrored by whoever sends it
    Quat rot;
    Joints joints;      // the shape, in the hand frame, mirrored for the left hand
};
inline HandPose blend(const HandPose& a, const HandPose& b, double s) {
    HandPose r;
    r.pos = lerp(a.pos, b.pos, s);
    r.rot = slerp(a.rot, b.rot, s);
    for (int i = 0; i < kJoints; ++i) r.joints[size_t(i)] = lerp(a.joints[size_t(i)], b.joints[size_t(i)], s);
    return r;
}

// One ghost hand: hidden, or shown at `cur` and maybe gliding to `to`. Appear and hide are instant; a change glides
// over its own duration with smoothstep, starting from wherever the hand is right now (also in mid-glide).
struct Hand {
    bool visible = false, gliding = false;
    bool has_via = false;   // the glide curves through `via` at its middle (anatomy pass, Dec 19: crossings sweep out)
    HandPose via;
    bool ok = false;   // "in place": the user's hand is where this one is (the viewer tints it green)
    char frame = 'v';
    HandPose from, to, cur;
    double t = 0, dur = 0;
    // A looping path (fast movements, Dec 19): keyframes visited at a steady speed (time per segment in proportion to
    // its length), round and round with `period` seconds per loop, until the next set, path or hide. `pt` is the path
    // clock (seconds into the loops); the first kPathEnterS glide in from wherever the hand was.
    bool has_path = false;
    std::vector<HandPose> keys;
    std::vector<double> cum;   // cum[i]: the share of the loop at which keys[i] is reached (cum[0] = 0, cum[n] = 1)
    double period = 1, pt = 0, enter = 0;
    static constexpr double kPathEnterS = 0.4;

    // pitch: the anchor's, to carry a hand over when its frame changes (b = v turned down by the pitch).
    void set(const HandPose& goal, char new_frame, double glide_s, double pitch, const HandPose* through = nullptr) {
        has_via = false;
        has_path = false;
        if (!visible || !(glide_s > 0)) {
            cur = from = to = goal;
            gliding = false;
            visible = true;
            ok = false;
            frame = new_frame;
            return;
        }
        if (new_frame != frame) {   // express where it is now in the new frame, so the glide has no jump
            const Quat q = frame == 'v' ? q_pitch(pitch) : conj(q_pitch(pitch));   // v -> b is Rx(p), b -> v is Rx(-p)
            cur.pos = rotate(q, cur.pos);
            cur.rot = q * cur.rot;
            frame = new_frame;
        }
        from = cur;
        to = goal;
        if (through) {
            via = *through;
            has_via = true;
        }
        ok = false;   // a new goal: the app checks again and says ok again
        t = 0;
        dur = glide_s;
        gliding = true;
    }
    void hide() { visible = gliding = ok = has_path = false; }
    // Start a loop. `clock`: the path clock to start from (the other hand's, so both hands keep step), or 0.
    void set_path(const std::vector<HandPose>& k, char new_frame, double period_s, double pitch, double clock) {
        if (visible && new_frame != frame) {
            const Quat q = frame == 'v' ? q_pitch(pitch) : conj(q_pitch(pitch));
            cur.pos = rotate(q, cur.pos);
            cur.rot = q * cur.rot;
        }
        frame = new_frame;
        keys = k;
        const size_t n = keys.size();
        cum.assign(n + 1, 0.0);
        double total = 0;
        for (size_t i = 0; i < n; ++i) {   // a closed loop: the last key leads back to the first
            const HandPose& a = keys[i];
            const HandPose& b = keys[(i + 1) % n];
            const double d = std::fabs(qdot(a.rot, b.rot));
            total += length(b.pos - a.pos) + 0.05 * 2.0 * std::acos(std::min(1.0, d));   // 0.05 m per radian turned
            cum[i + 1] = total;
        }
        for (auto& c : cum) c = total > 1e-9 ? c / total : 0.0;
        if (!(total > 1e-9))
            for (size_t i = 0; i <= n; ++i) cum[i] = double(i) / double(n);
        period = period_s;
        pt = clock;
        from = visible ? cur : path_pose(pt);
        enter = visible ? 0.0 : kPathEnterS;
        if (!visible) cur = from;
        has_path = true;
        has_via = false;
        gliding = true;
        visible = true;
        ok = false;
    }
    HandPose path_pose(double clock) const {
        const size_t n = keys.size();
        double u = std::fmod(clock / period, 1.0);
        if (u < 0) u += 1.0;
        size_t i = 0;
        while (i + 1 < n && cum[i + 1] <= u) ++i;
        const double span = cum[i + 1] - cum[i];
        return blend(keys[i], keys[(i + 1) % n], span > 1e-12 ? (u - cum[i]) / span : 0.0);
    }
    void advance(double dt) {
        if (visible && has_path) {
            pt += dt;
            enter += dt;
            const HandPose p = path_pose(pt);
            cur = enter >= kPathEnterS ? p : blend(from, p, smoothstep(enter / kPathEnterS));
            return;
        }
        if (!visible || !gliding) return;
        t += dt;
        if (t >= dur) {
            cur = to;
            gliding = false;
            return;
        }
        const double s = smoothstep(t / dur);
        if (!has_via) {
            cur = blend(from, to, s);
            return;
        }
        // position: the quadratic Bezier that passes through via at s = 0.5 (one sweep, no corner); rotation and shape:
        // from -> via over the first half, via -> to over the second
        const Vec3 c = via.pos * 2.0 - (from.pos + to.pos) * 0.5;
        cur = s < 0.5 ? blend(from, via, 2 * s) : blend(via, to, 2 * s - 1);
        cur.pos = from.pos * ((1 - s) * (1 - s)) + c * (2 * s * (1 - s)) + to.pos * (s * s);
    }
    // The 26 joints in the world: the anchor's frame is where the hand's frame is.
    void world(const Anchor& a, Vec3 out[kJoints]) const {
        const Quat f = frame == 'v' ? a.rot_v() : a.rot_b();
        for (int i = 0; i < kJoints; ++i) out[i] = a.pos + rotate(f, cur.pos + rotate(cur.rot, cur.joints[size_t(i)]));
    }
};

// ---------------------------------------------------------------------------------------------------- packet
// A local copy of fht::debugview::HandPacket (UmeFrame include/fht/debug_view.h, version 3). The test compares it with
// the real header when that is at hand.
constexpr uint32_t kMagic = 0x44544846;   // "FHTD"
constexpr uint32_t kVersion = 3;
constexpr int kBones = 31;
constexpr uint16_t kPort = 27873;
#pragma pack(push, 1)
struct HandPacket {
    uint32_t magic = kMagic;
    uint32_t version = kVersion;
    uint8_t side = 0;   // 0 left, 1 right
    uint8_t valid = 0;  // 0: hand not tracked (hide it)
    uint8_t held = 0;   // upstream's byte 10 (a held object): never set for a guide hand
    uint8_t flags = 0;  // byte 11, bit 1: a guide hand, bit 2: in place (trolli/integrated viewer; patch 0006 read byte 10)
    int64_t steady_ns = 0;
    float joints[kJoints][3] = {};
    float bones[kBones][3] = {};
    float device[7] = {};
    float bone_up[kBones][3] = {};
    float joint_up[kJoints][3] = {};
    float bone_rot[kBones][4] = {};
};
#pragma pack(pop)
static_assert(sizeof(HandPacket) == 4 + 4 + 4 + 8 + 2 * (kJoints * 12 + kBones * 12) + 28 + kBones * 16, "packet layout");
static_assert(sizeof(HandPacket) == 1912, "packet layout");

inline HandPacket make_packet(int side, bool valid, const Vec3* joints, int64_t steady_ns, bool ok = false) {
    HandPacket p;
    p.side = uint8_t(side);
    p.valid = valid ? 1 : 0;
    p.flags = uint8_t(valid && ok ? 3 : 1);
    p.steady_ns = steady_ns;
    p.device[3] = 1.f;   // an identity device rotation: nothing divides by a zero quaternion; bones stay zero
    if (valid && joints)
        for (int i = 0; i < kJoints; ++i) {
            p.joints[i][0] = float(joints[i].x);
            p.joints[i][1] = float(joints[i].y);
            p.joints[i][2] = float(joints[i].z);
        }
    return p;
}

// ---------------------------------------------------------------------------------------------------- commands
enum class Verb { None, Shapes, On, Off, Recenter, Hide, Set, Ok, Path, Error };
constexpr int kPathMaxKeys = 24;
struct Cmd {
    Verb verb = Verb::None;   // None: not a ghost line at all (the panel handles it)
    std::string text;         // Shapes: the file; Error: why
    int side = 0;             // 0 = L, 1 = R
    double glide_s = 0;
    bool ok = false;          // Ok: in place or not
    std::string shape;
    char frame = 'v';
    Vec3 pos;
    Quat rot;
    bool has_via = false;     // Set: "... via <px> <py> <pz> <qw> <qx> <qy> <qz>"
    Vec3 via_pos;
    Quat via_rot;
    double period_s = 0;      // Path: seconds per loop
    std::vector<Vec3> path_pos;
    std::vector<Quat> path_rot;
};
// 7 numbers of a pose (px py pz qw qx qy qz) from t[at..], checked like a goal's; "" when fine, else why not.
inline std::string read_pose(const std::vector<std::string>& t, size_t at, Vec3& pos, Quat& rot) {
    double v[7];
    for (int i = 0; i < 7; ++i)
        if (!to_number(t[at + size_t(i)], v[i])) return "'" + t[at + size_t(i)] + "' is not a finite number";
    for (int i = 0; i < 3; ++i)
        if (!(std::fabs(v[i]) <= 5.0)) return "positions must be within 5 m, got '" + t[at + size_t(i)] + "'";
    for (int i = 3; i < 7; ++i)
        if (!(std::fabs(v[i]) <= 2.0)) return "quaternion components must be within 2, got '" + t[at + size_t(i)] + "'";
    if (!(std::sqrt(v[3] * v[3] + v[4] * v[4] + v[5] * v[5] + v[6] * v[6]) >= 0.5)) return "a quaternion is (nearly) zero";
    pos = {v[0], v[1], v[2]};
    rot = normalized({v[3], v[4], v[5], v[6]});
    return "";
}
inline Cmd err(const std::string& why) {
    Cmd c;
    c.verb = Verb::Error;
    c.text = why;
    return c;
}
// One stdin line of the panel protocol; see docs/GHOST-HAND.md.
inline Cmd parse_command(const std::string& line) {
    const std::vector<std::string> t = split_ws(line);
    Cmd c;
    if (t.empty() || (t[0] != "ghost" && t[0] != "ghost-shapes" && t[0] != "ghost-recenter")) return c;
    if (t[0] == "ghost-shapes") {
        const size_t b = line.find("ghost-shapes") + 12;
        const size_t s = line.find_first_not_of(" \t", b), e = line.find_last_not_of(" \t\r\n");
        if (s == std::string::npos) return err("ghost-shapes needs a file");
        c.verb = Verb::Shapes;
        c.text = line.substr(s, e - s + 1);
        return c;
    }
    if (t[0] == "ghost-recenter") {
        if (t.size() != 1) return err("ghost-recenter takes no arguments");
        c.verb = Verb::Recenter;
        return c;
    }
    if (t.size() < 2) return err("ghost needs on, off, or <L|R> ...");
    if (t[1] == "on" || t[1] == "off") {
        if (t.size() != 2) return err("ghost " + t[1] + " takes no arguments");
        c.verb = t[1] == "on" ? Verb::On : Verb::Off;
        return c;
    }
    if (t[1] != "L" && t[1] != "R") return err("expected on, off, L or R after ghost, got '" + t[1] + "'");
    c.side = t[1] == "R" ? 1 : 0;
    if (t.size() == 3 && t[2] == "hide") {
        c.verb = Verb::Hide;
        return c;
    }
    if (t.size() >= 3 && t[2] == "ok") {
        if (t.size() != 4 || (t[3] != "1" && t[3] != "0")) return err("ghost " + t[1] + " ok needs 1 or 0");
        c.verb = Verb::Ok;
        c.ok = t[3] == "1";
        return c;
    }
    if (t.size() >= 3 && t[2] == "path") {   // ghost L|R path <period_s> <shape> <v|b> <n> n x (px py pz qw qx qy qz)
        if (t.size() < 7) return err("ghost " + t[1] + " path needs <period_s> <shape> <v|b> <n> and n poses");
        if (!to_number(t[3], c.period_s) || !(c.period_s >= 0.2) || c.period_s > 60) return err("path period must be 0.2..60 s, got '" + t[3] + "'");
        if (!valid_name(t[4])) return err("bad shape name '" + t[4] + "'");
        c.shape = t[4];
        if (t[5] != "v" && t[5] != "b") return err("frame must be v or b, got '" + t[5] + "'");
        c.frame = t[5][0];
        double n = 0;
        if (!to_number(t[6], n) || n != std::floor(n) || n < 2 || n > kPathMaxKeys)
            return err("path needs 2.." + std::to_string(kPathMaxKeys) + " poses, got '" + t[6] + "'");
        if (t.size() != 7 + size_t(n) * 7) return err("path of " + t[6] + " poses needs " + std::to_string(size_t(n) * 7) + " numbers");
        for (size_t k = 0; k < size_t(n); ++k) {
            Vec3 p;
            Quat q;
            const std::string why = read_pose(t, 7 + k * 7, p, q);
            if (!why.empty()) return err("path pose " + std::to_string(k + 1) + ": " + why);
            c.path_pos.push_back(p);
            c.path_rot.push_back(q);
        }
        c.verb = Verb::Path;
        return c;
    }
    if (t.size() != 12 && !(t.size() == 20 && t[12] == "via")) {
        return err("ghost " + t[1] + " needs 'hide', 'ok 1|0' or '<glide_s> <shape> <v|b> <px> <py> <pz> <qw> <qx> <qy> <qz>' (" +
                   std::to_string(t.size() - 2) + " arguments given)");
    }
    if (!to_number(t[2], c.glide_s) || c.glide_s < 0 || c.glide_s > 60) return err("glide_s must be 0..60, got '" + t[2] + "'");
    if (!valid_name(t[3])) return err("bad shape name '" + t[3] + "'");
    c.shape = t[3];
    if (t[4] != "v" && t[4] != "b") return err("frame must be v or b, got '" + t[4] + "'");
    c.frame = t[4][0];
    double v[7];   // px py pz qw qx qy qz
    for (int i = 0; i < 7; ++i)
        if (!to_number(t[5 + size_t(i)], v[i])) return err("'" + t[5 + size_t(i)] + "' is not a finite number");
    for (int i = 0; i < 3; ++i)
        if (!(std::fabs(v[i]) <= 5.0)) return err("goal positions must be within 5 m, got '" + t[5 + size_t(i)] + "'");
    for (int i = 3; i < 7; ++i)
        if (!(std::fabs(v[i]) <= 2.0)) return err("quaternion components must be within 2, got '" + t[5 + size_t(i)] + "'");
    c.pos = {v[0], v[1], v[2]};
    if (!(std::sqrt(v[3] * v[3] + v[4] * v[4] + v[5] * v[5] + v[6] * v[6]) >= 0.5)) return err("the rotation quaternion is (nearly) zero");
    c.rot = normalized({v[3], v[4], v[5], v[6]});
    if (t.size() == 20) {   // a via pose: the glide curves through it (same frame, same checks)
        double w[7];
        for (int i = 0; i < 7; ++i)
            if (!to_number(t[13 + size_t(i)], w[i])) return err("via: '" + t[13 + size_t(i)] + "' is not a finite number");
        for (int i = 0; i < 3; ++i)
            if (!(std::fabs(w[i]) <= 5.0)) return err("via positions must be within 5 m, got '" + t[13 + size_t(i)] + "'");
        for (int i = 3; i < 7; ++i)
            if (!(std::fabs(w[i]) <= 2.0)) return err("via quaternion components must be within 2, got '" + t[13 + size_t(i)] + "'");
        if (!(std::sqrt(w[3] * w[3] + w[4] * w[4] + w[5] * w[5] + w[6] * w[6]) >= 0.5)) return err("the via quaternion is (nearly) zero");
        c.has_via = true;
        c.via_pos = {w[0], w[1], w[2]};
        c.via_rot = normalized({w[3], w[4], w[5], w[6]});
    }
    c.verb = Verb::Set;
    return c;
}

// "<t> <panel line>" (and in the CLI "@<t> dump"): one timed step of a script. Blank lines and '#' comments are skipped.
struct Timed {
    double t = 0;
    bool dump = false;
    std::string line;
};
inline bool parse_timed(const std::string& raw, Timed& out, bool& skip, std::string& why) {
    std::string s = raw;
    const size_t hash = s.find('#');
    if (hash != std::string::npos) s.erase(hash);
    skip = false;
    const size_t b = s.find_first_not_of(" \t\r\n");
    if (b == std::string::npos) {
        skip = true;
        return true;
    }
    const size_t e = s.find_last_not_of(" \t\r\n");
    s = s.substr(b, e - b + 1);
    const bool at = s[0] == '@';
    const size_t sp = s.find_first_of(" \t");
    const std::string tok = s.substr(at ? 1 : 0, (sp == std::string::npos ? s.size() : sp) - (at ? 1 : 0));
    double t = 0;
    if (!to_number(tok, t) || t < 0) {
        why = "expected '<seconds> <command>', got '" + tok + "'";
        return false;
    }
    const std::string rest = sp == std::string::npos ? "" : s.substr(s.find_first_not_of(" \t", sp));
    if (at) {
        if (rest != "dump") {
            why = "only '@<t> dump' is known after '@'";
            return false;
        }
        out = {t, true, ""};
        return true;
    }
    if (rest.empty()) {
        why = "no command after the time";
        return false;
    }
    out = {t, false, rest};
    return true;
}

// ---------------------------------------------------------------------------------------------------- scheduler
// When to send: 60 Hz while anything glides, 15 Hz otherwise (the viewer drops a hand 300 ms after its last packet),
// and at once after any change (`force`).
struct Scheduler {
    double fast_hz = 60, slow_hz = 15, last = -1e9;   // 15: 4.5 packets of margin under 300 ms (review G4)
    bool due(double now, bool active, bool force) const {
        if (force) return true;
        return now - last >= 1.0 / (active ? fast_hz : slow_hz) - 0.0005;   // half a ms of slack for sleep jitter
    }
    // Seconds until the next regular packet.
    double wait(double now, bool active) const { return std::max(0.0, last + 1.0 / (active ? fast_hz : slow_hz) - now); }
    void sent(double now) { last = now; }
};

// ---------------------------------------------------------------------------------------------------- the whole ghost
// Everything the panel keeps for the ghost. Not thread safe: the panel guards it with one mutex.
struct Ghost {
    ShapeLib lib;
    Anchor anchor;
    Hand hand[2];
    Scheduler sched;
    bool on = false;
    bool lit[2] = {false, false};    // a valid = 1 went out and no valid = 0 yet: the viewer is showing this hand
    bool zero[2] = {false, false};   // a valid = 0 is owed
    bool dirty = false;              // something changed: send at the next tick whatever the rate
    bool have_head = false;
    HeadPose head;
    double now = 0;
    bool have_now = false;
    double max_dt = 0.25;            // a stall (the process was stopped) must not make a glide jump; the CLI lifts it

    // Swaps in a freshly read library (the cheap part of "ghost-shapes"; read and parse the file without any lock, call this
    // under it). A file with no usable shape (empty, a directory, all lines bad) keeps the old library.
    std::vector<std::string> install_shapes(const std::string& path, bool read_ok, const std::string& why, ShapeLib& fresh,
                                            const std::vector<std::string>& errors) {
        std::vector<std::string> say;
        if (!read_ok) {
            say.push_back("error ghost " + why);
            return say;
        }
        const bool empty = fresh.size() == 0;
        if (!empty) lib = std::move(fresh);
        say.push_back("ghost " + std::to_string(lib.size()) + " shapes");
        if (empty) say.push_back("error ghost shapes " + path + " no usable shape in it (the old library is kept)");
        for (const auto& e : errors) say.push_back("error ghost shapes " + path + " " + e);
        return say;
    }
    // The head relative to the anchor's level (body) frame, for the app's camera window and hand check (Trolli, Dec 19:
    // "if I move my head, the dots have to move too"): yaw and pitch in radians (no roll: HeadPose has none), position
    // in the body frame. False while off, unplaced or without a head pose.
    bool head_rel(double& yaw, double& pitch, Vec3& pos) const {
        if (!on || !anchor.placed || !have_head || !usable(head)) return false;
        const double n = length(head.fwd);
        yaw = wrap_pi(Anchor::yaw_of(head.fwd) - anchor.yaw);
        pitch = std::asin(std::max(-1.0, std::min(1.0, head.fwd.y / n)));
        pos = rotate(conj(anchor.rot_b()), head.pos - anchor.pos);
        return true;
    }
    // The head from the main loop (the sender thread's way in). Not a pose (non-finite, no direction) is no pose; while
    // the ghost is off nothing is kept, so the anchor is only ever placed from a pose given after "ghost on".
    // True when the sender should wake now: the first usable pose since "ghost on" (it places the anchor). Later poses
    // are read at the next regular tick, so a still head no longer wakes the sender 33 times a second (review G3).
    bool set_head(const HeadPose& h) {
        if (!on || !usable(h)) return false;
        const bool first = !have_head;
        head = h;
        have_head = true;
        return first;
    }

    // The lines to print on stdout ("ghost <n> shapes", "error ghost ...").
    std::vector<std::string> command(const std::string& line) {
        std::vector<std::string> say;
        const Cmd c = parse_command(line);
        switch (c.verb) {
            case Verb::None: break;
            case Verb::Error: say.push_back("error ghost " + c.text); break;
            case Verb::Shapes: {
                ShapeLib fresh;
                std::vector<std::string> errors;
                std::string why;
                const bool ok = load_shape_file(c.text, fresh, errors, why);   // a threaded caller does this outside its lock
                say = install_shapes(c.text, ok, why, fresh, errors);
                break;
            }
            case Verb::On:
                on = true;
                anchor.unplace();   // placed at the head at the next tick that has one given after this line
                have_head = false;
                dirty = true;
                break;
            case Verb::Off:
                for (int s = 0; s < 2; ++s) {
                    if (lit[s]) zero[s] = true;
                    hand[s].hide();
                }
                on = false;
                anchor.unplace();
                have_head = false;
                dirty = false;
                break;
            case Verb::Recenter:
                if (have_head) anchor.recenter(head);
                break;
            case Verb::Hide:
                if (!on) break;   // ignored while off: no error, nothing to wake for
                hand[c.side].hide();
                if (lit[c.side]) zero[c.side] = true;
                break;
            case Verb::Set: {
                if (!on) break;
                const Shape* sh = lib.find(c.shape);
                if (!sh) {
                    say.push_back("error ghost unknown shape '" + c.shape + "'");
                    break;
                }
                HandPose goal;
                goal.pos = c.pos;
                goal.rot = c.rot;
                goal.joints = c.side == 0 ? sh->left : sh->right;
                HandPose through;
                if (c.has_via) {   // halfway the shape is halfway too
                    const Hand& h = hand[c.side];
                    through.pos = c.via_pos;
                    through.rot = c.via_rot;
                    for (int i = 0; i < kJoints; ++i)
                        through.joints[size_t(i)] = lerp(h.visible ? h.cur.joints[size_t(i)] : goal.joints[size_t(i)], goal.joints[size_t(i)], 0.5);
                }
                hand[c.side].set(goal, c.frame, c.glide_s, anchor.placed ? anchor.pitch : 0.0, c.has_via ? &through : nullptr);
                zero[c.side] = false;   // it is back: the packet that follows says so
                dirty = true;
                break;
            }
            case Verb::Path: {
                if (!on) break;
                const Shape* sh = lib.find(c.shape);
                if (!sh) {
                    say.push_back("error ghost unknown shape '" + c.shape + "'");
                    break;
                }
                std::vector<HandPose> keys(c.path_pos.size());
                for (size_t k = 0; k < keys.size(); ++k) {
                    keys[k].pos = c.path_pos[k];
                    keys[k].rot = c.path_rot[k];
                    keys[k].joints = c.side == 0 ? sh->left : sh->right;
                }
                const Hand& other = hand[1 - c.side];   // the same period as the other hand's loop: keep step with it
                const double clock = other.visible && other.has_path && std::fabs(other.period - c.period_s) < 1e-9 ? other.pt : 0.0;
                hand[c.side].set_path(keys, c.frame, c.period_s, anchor.placed ? anchor.pitch : 0.0, clock);
                zero[c.side] = false;
                dirty = true;
                break;
            }
            case Verb::Ok:
                // Ignored while off or while that hand is hidden; a change goes out at once, a repeat wakes nothing.
                if (!on || !hand[c.side].visible || hand[c.side].ok == c.ok) break;
                hand[c.side].ok = c.ok;
                dirty = true;
                break;
        }
        return say;
    }

    // `t` seconds on the caller's clock; `h` the head now (null: not known this time). Fills `out` with what to send.
    void tick(double t, const HeadPose* h, std::vector<HandPacket>& out) {
        const double dt = have_now ? std::max(0.0, std::min(t - now, max_dt)) : 0.0;
        now = t;
        have_now = true;
        if (h && on) set_head(*h);
        const bool was_placed = anchor.placed;
        const bool was_active = glides();
        if (on && have_head) anchor.update(head, dt);
        for (auto& hd : hand) hd.advance(dt);
        const bool active = glides();
        const int64_t ns = int64_t(t * 1e9);
        for (int s = 0; s < 2; ++s)
            if (zero[s]) {
                out.push_back(make_packet(s, false, nullptr, ns));
                lit[s] = zero[s] = false;
            }
        if (!on || !anchor.placed || !(hand[0].visible || hand[1].visible)) {
            dirty = false;   // nothing to send now: a stale flag would make wait() 0 and spin the thread
            return;
        }
        const bool force = dirty || (was_active && !active) || !was_placed;   // the last step of a glide goes out at once
        if (!sched.due(t, active, force)) return;
        dirty = false;
        for (int s = 0; s < 2; ++s) {
            if (!hand[s].visible) continue;
            Vec3 w[kJoints];
            hand[s].world(anchor, w);
            bool ok = true;
            for (int i = 0; i < kJoints; ++i) ok = ok && finite(w[i]);
            if (!ok) continue;   // never a NaN to the viewer
            out.push_back(make_packet(s, true, w, ns, hand[s].ok));
            lit[s] = true;
        }
        sched.sent(t);   // also when every packet was skipped: the next try is a period away, not a spin
    }
    // Seconds the sender may sleep before the next tick is due; infinity when only a command or a head pose can make
    // something due (off, no anchor yet, no hand shown): the thread then sleeps until woken, it does not poll.
    double wait() const {
        if (zero[0] || zero[1] || dirty) return 0.0;
        if (!on || !anchor.placed || !(hand[0].visible || hand[1].visible)) return std::numeric_limits<double>::infinity();
        return sched.wait(now, glides());
    }
    bool glides() const {
        return anchor.gliding || hand[0].gliding || hand[1].gliding || (hand[0].visible && hand[0].has_path) ||
               (hand[1].visible && hand[1].has_path);
    }
    // The world joints of a hand, false if it is not shown now.
    bool world(int side, Vec3 out[kJoints]) const {
        if (!on || !anchor.placed || !hand[side].visible) return false;
        hand[side].world(anchor, out);
        return true;
    }
    // Quit, stdin closed, a signal: both hands off whatever happened.
    void shutdown(std::vector<HandPacket>& out) {
        for (int s = 0; s < 2; ++s)
            if (lit[s]) out.push_back(make_packet(s, false, nullptr, int64_t(now * 1e9)));
        for (int s = 0; s < 2; ++s) {
            lit[s] = zero[s] = false;
            hand[s].hide();
        }
        on = false;
    }
};

}  // namespace ghost
