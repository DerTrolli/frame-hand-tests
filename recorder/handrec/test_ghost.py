#!/usr/bin/env python3
"""The ghost hands (docs/GHOST-HAND.md, check 1): shapes, facings, placement, reach, every step of every take, the
words, the sender's lines, and a whole fake run with the ghost on."""
import io, json, math, os, re, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REC = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REC)
import ghost as gh  # noqa: E402
import handrec  # noqa: E402
import record_shots as rs  # noqa: E402
import anatomy  # noqa: E402
import moves  # noqa: E402
import test_handrec as th  # noqa: E402

S = gh.SHAPES
UP, DOWN = (0, 1, 0), (0, -1, 0)


def setUpModule():
    th.setUpModule()          # the fonts for the fake run
    gh.set_arm_scale(1.0)     # the app sets each person's arm scale; another test module may have left one behind


def tearDownModule():
    th.tearDownModule()


def close(a, b, tol=1e-6):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def angle(a, b):
    return math.degrees(math.acos(max(-1.0, min(1.0, gh.dot(gh.unit(a), gh.unit(b))))))


def az_el(p):
    return math.degrees(math.atan2(p[0], -p[2])), math.degrees(math.atan2(p[1], math.hypot(p[0], p[2])))


def normal_of(joints, side):
    """Where the palm faces, from the joints only: index knuckle x little knuckle seen from the wrist (a left hand
    is the mirror image: the other way round)."""
    w = joints[1]
    n = gh.unit(gh.cross(gh.sub(joints[7], w), gh.sub(joints[22], w)))
    return gh.mul(n, -1.0) if side == "left" else n


def fingers_of(goal):
    return gh.fingers_dir(goal.rot)        # the hand's -Z, which the shapes' fingers follow


STAGED = [(g, p, t) for g, _, _ in rs.GROUPS for p in ("sitting", "standing") if rs.group_available(g, p)
          for t in rs.group_takes(g, p)]


def parts_of(tid):
    return [next(s for s in rs.SHOTS if s["id"] == p) for p in rs.PARTS.get(tid, [tid])]


def steps(sh):
    """(say text, targets, state) for every spoken step of one shot, as the card is in the recording phase."""
    says = [x[1] for x in sh.get("script") or () if x[0] == "say"]
    for k, text in enumerate(says):
        st = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"], cues=says, cue=k,
                  targets=sh["targets"][k], staged=True)
        yield text, sh["targets"][k], st


class Shapes(unittest.TestCase):
    def test_every_shape_has_26_joints_and_a_fixed_palm(self):
        self.assertEqual(set(S), set(gh.SHAPE_NAMES))
        for n, p in S.items():
            self.assertEqual(len(p), 26, n)
            self.assertEqual(p[1], (0.0, 0.0, 0.0), n)       # the wrist is the origin
            self.assertEqual(p[0], gh.PALM, n)               # so a goal's wrist never depends on the shape

    def test_proportions_of_an_adult_hand(self):
        o = S["open"]
        self.assertTrue(0.18 <= gh.dist(o[1], o[15]) <= 0.19, gh.dist(o[1], o[15]))    # wrist to the middle fingertip
        self.assertTrue(0.05 <= gh.dist(o[7], o[22]) <= 0.07)       # index to little knuckle: the hand is about 8 cm wide
        bones = {"index": (6, 7, 8, 9, 10), "middle": (11, 12, 13, 14, 15), "ring": (16, 17, 18, 19, 20),
                 "little": (21, 22, 23, 24, 25)}
        want = {"index": (0.036, 0.046), "middle": (0.040, 0.050), "ring": (0.038, 0.048), "little": (0.028, 0.038)}
        for f, ids in bones.items():
            self.assertTrue(want[f][0] <= gh.dist(o[ids[1]], o[ids[2]]) <= want[f][1], f)    # proximal phalanx
            self.assertTrue(0.075 <= gh.dist(o[1], o[ids[1]]) <= 0.105, f)       # wrist to knuckle
        self.assertTrue(0.040 <= gh.dist(o[2], o[3]) <= 0.055)      # thumb metacarpal
        self.assertTrue(0.025 <= gh.dist(o[4], o[5]) <= 0.035)      # distal phalanx

    def test_bone_lengths_do_not_change_between_shapes(self):
        pairs = [(i, i + 1) for i in (2, 3, 4)] + [(a, a + 1) for s in (6, 11, 16, 21) for a in (s + 1, s + 2, s + 3)]
        for n, p in S.items():
            for a, b in pairs:
                self.assertAlmostEqual(gh.dist(p[a], p[b]), gh.dist(S["open"][a], S["open"][b]), places=5, msg=(n, a, b))

    def test_a_right_hand_is_right_handed(self):
        for n, p in S.items():
            self.assertLess(p[3][0], -0.03, n)                               # the thumb is on -X
            self.assertTrue(p[7][0] < p[12][0] < p[17][0] < p[22][0], n)    # index, middle, ring, little: left to right
            nrm = gh.unit(gh.cross(gh.sub(p[7], p[1]), gh.sub(p[22], p[1])))
            self.assertLess(nrm[1], -0.95, n)                                # the palm faces -Y, the back +Y
            for i in range(26):
                self.assertTrue(p[i][2] <= 0.0005, (n, i))                   # nothing behind the wrist

    def test_shapes(self):
        o, f, p, po, tu, m = (S[k] for k in ("open", "fist", "pinch", "point", "thumb_up", "middle"))
        straight = lambda p, ids: all(gh.dist(gh.unit(gh.sub(p[ids[-1]], p[ids[0]])), gh.unit(gh.sub(p[ids[1]], p[ids[0]]))) < 0.02 for _ in (0,))  # noqa: E731
        for ids in ((7, 8, 9, 10), (12, 13, 14, 15), (17, 18, 19, 20), (22, 23, 24, 25)):
            self.assertTrue(straight(o, ids))
        self.assertLess(gh.dist(p[5], p[10]), 0.01)                                   # pinch: the tips touch
        for ids in ((12, 13, 14, 15), (17, 18, 19, 20), (22, 23, 24, 25)):
            self.assertTrue(straight(p, ids) and p[ids[-1]][2] < -0.14)               # and the others stay up
        self.assertTrue(straight(po, (7, 8, 9, 10)) and po[10][2] < -0.16)            # point: the index is out
        for ids in ((12, 13, 14, 15), (17, 18, 19, 20), (22, 23, 24, 25)):
            self.assertGreater(po[ids[-1]][2], -0.09)                                # the others are curled
        for ids in ((7, 8, 9, 10), (12, 13, 14, 15), (17, 18, 19, 20), (22, 23, 24, 25)):
            self.assertGreater(f[ids[-1]][2], -0.09)                                  # fist
            self.assertLess(f[ids[-1]][1], 0.0)
        self.assertLess(tu[5][0], -0.11)                                              # thumb up: out along -X
        self.assertLess(abs(tu[5][1]), 0.03)
        self.assertTrue(straight(m, (12, 13, 14, 15)) and m[15][2] < -0.17)           # middle: only that one
        for ids in ((7, 8, 9, 10), (17, 18, 19, 20), (22, 23, 24, 25)):
            self.assertGreater(m[ids[-1]][2], -0.09)
        for n in ("fist", "point", "middle"):                                          # a tucked thumb lies across the fingers
            self.assertGreater(S[n][5][0], -0.03)

    def test_write_and_read_shapes(self):
        with tempfile.TemporaryDirectory() as td:
            path = gh.write_shapes(os.path.join(td, "s.txt"))
            lines = [x for x in open(path).read().splitlines() if x and not x.startswith("#")]
            self.assertEqual(len(lines), 7)
            for ln in lines:
                t = ln.split()
                self.assertEqual((t[0], len(t)), ("shape", 2 + 78))
            back = gh.read_shapes(path)
            for n in gh.SHAPE_NAMES:
                for a, b in zip(S[n], back[n]):
                    self.assertTrue(close(a, b, 1e-5))

    def test_left_hand_is_the_mirror(self):
        for facing in gh.FACINGS:
            for target in ([0.67, 0.5], [0.94, 0.08], [0.67, 1.06, 1.0], [0.67, -0.08]):
                r = gh.goal_at("right", "fist", facing, target)
                left = gh.goal_at("left", "fist", facing, [1.0 - target[0]] + target[1:])
                jr, jl = gh.world_joints(r, "right"), gh.world_joints(left, "left")
                for a, b in zip(jr, jl):
                    self.assertTrue(close(gh.mirror_pos(a), b, 1e-6), (facing, target))
                self.assertTrue(close(gh.mirror_pos(r.pos), left.pos))
                m = gh.mat_from_quat(left.rot)                  # rot' = M R M
                mr = gh.mat_from_quat(r.rot)
                for i in range(3):
                    for j in range(3):
                        self.assertAlmostEqual(m[i][j], mr[i][j] * (-1 if (i == 0) != (j == 0) else 1), places=6)


class Facings(unittest.TestCase):
    TARGETS = [[0.5, 0.5], [0.67, 0.5], [0.94, 0.08], [0.94, 0.92], [0.06, 0.5], [0.67, 0.72], [0.67, 0.5, 0.6],
               [0.67, 0.5, 2.0], [0.67, 1.06], [0.5, 0.98], [0.67, 1.08], [0.67, -0.08], [1.05, 0.5]]

    def test_each_facing_is_that_facing(self):
        """Each facing looks like what the words say, as far as a real arm allows (anatomy pass, Dec 19): the palm
        within 45 deg of the wish (50 for flat hands), never fingers pointing outwards, never thumb down, and every
        pose inside the comfortable wrist and forearm range (anatomy.check)."""
        for side in gh.SIDES:
            for target in self.TARGETS:
                for facing in gh.FACINGS:
                    g = gh.goal_at(side, "open", facing, target)
                    j = gh.world_joints(g, side)
                    palm = j[0]
                    d = gh.unit(palm)
                    n, f = normal_of(j, side), fingers_of(g)
                    thumb_side = gh.unit(gh.sub(j[5], j[1]))
                    out = (1, 0, 0) if side == "right" else (-1, 0, 0)
                    msg = (side, target, facing)
                    c = anatomy.check(g, side)
                    if facing != "side_up":
                        self.assertTrue(c["comfy"], (msg, c))
                    if facing == "hang" and target[1] < gh.MAP["hang_y"]:
                        facing = "side"             # lifted from hanging: palm in, fingers forward (a judgement call)
                    lvl = gh.unit((d[0], 0, d[2]))
                    if facing == "palm":        # the palm faces the eyes
                        self.assertLess(angle(n, gh.mul(d, -1)), 45.0, msg)
                    elif facing == "back":
                        self.assertLess(angle(n, d), 45.0, msg)
                    elif facing in ("down", "up"):
                        tilt = gh.MAP["flat_tilt"] if g.frame == "v" else 0.0
                        lean = gh.add(gh.mul(UP, math.cos(math.radians(tilt))), gh.mul(lvl, -math.sin(math.radians(tilt))))
                        want = gh.mul(lean, -1) if facing == "down" else lean       # where the palm faces
                        self.assertLess(angle(n, want), 55.0, msg)
                        fl = gh.unit((f[0], 0, f[2]))
                        self.assertLess(gh.dot(fl, out), math.sin(math.radians(20)), msg)   # never fingers outwards
                    elif facing == "side":      # palm in (the back outward), thumb up
                        self.assertGreater(gh.dot(gh.mul(n, -1), out), 0.7, msg)
                        if target[1] < gh.MAP["hang_y"]:                      # a hanging arm: thumb forward
                            self.assertGreater(thumb_side[1], 0.0, msg)
                        self.assertLess(gh.dot(f, (0, 0, 1)), 0.2, msg)            # fingers never back at you
                    elif facing == "side_up":   # palms towards each other, fingers up, thumbs towards you
                        self.assertLess(angle(gh.mul(n, -1), out), 1.0, msg)
                        self.assertLess(angle(f, UP), 1.0, msg)
                    elif facing == "hang":
                        self.assertLess(angle(gh.mul(n, -1), out), 45.0, msg)
                        self.assertGreater(gh.dot(f, DOWN), 0.7, msg)

    def test_quaternions_are_unit_and_proper(self):
        for facing in gh.FACINGS:
            q = gh.orient(facing, (0.1, -0.1, -0.35))
            self.assertAlmostEqual(sum(x * x for x in q), 1.0, places=9)
            self.assertGreaterEqual(q[0], 0.0)
            m = gh.mat_from_quat(q)
            c = [tuple(m[i][k] for i in range(3)) for k in range(3)]
            self.assertTrue(close(gh.cross(c[0], c[1]), c[2], 1e-9))      # a rotation, not a mirror


class Placement(unittest.TestCase):
    def test_the_values_in_the_spec(self):
        def az_el_of(t):
            frame, p = gh.place(t)
            self.assertEqual(frame, "v")
            return az_el(p), gh.norm(p)
        (az, el), d = az_el_of([0.67, 0.5])
        self.assertAlmostEqual(az, 17.0, delta=0.1)
        self.assertAlmostEqual(el, -8.0, delta=0.1)
        self.assertAlmostEqual(d, 0.38, places=3)
        self.assertAlmostEqual(az_el_of([0.33, 0.5])[0][0], -17.0, delta=0.1)
        self.assertAlmostEqual(az_el_of([0.94, 0.5])[0][0], 44.0, delta=0.1)
        self.assertAlmostEqual(az_el_of([0.06, 0.5])[0][0], -44.0, delta=0.1)
        self.assertAlmostEqual(az_el_of([0.5, 0.08])[0][1], 32.0, delta=0.3)       # top edge: near the display's
        self.assertAlmostEqual(az_el_of([0.5, 0.92])[0][1], -48.0, delta=0.3)      # bottom edge (+-50)
        self.assertAlmostEqual(az_el_of([0.5, 0.72])[0][1], -29.0, delta=0.3)
        self.assertAlmostEqual(az_el_of([0.5, 0.5, 2.0])[1], 0.19, places=3)
        self.assertAlmostEqual(az_el_of([0.5, 0.5, 0.75])[1], 0.5067, places=3)
        self.assertAlmostEqual(az_el_of([0.5, 0.5, 0.6])[1], 0.6333, places=3)
        self.assertEqual(gh.place([0.5, -0.04])[0], "v")           # above the top edge is still in view
        self.assertEqual(gh.place([0.5, 0.94])[0], "v")

    def test_body_targets(self):
        def at(t, posture, want):
            frame, p = gh.place(t, posture)
            self.assertEqual(frame, "b")
            self.assertTrue(close(p, want, 1e-9), (t, p, want))
        at([0.67, 1.06], "sitting", (0.17 * 0.7, -0.55, -0.32))
        at([0.33, 1.06], "sitting", (-0.17 * 0.7, -0.55, -0.32))
        at([0.5, 1.06], "standing", (0.0, -0.65, -0.22))
        at([0.67, 0.98], "sitting", (0.17 * 0.7, -0.40, -0.38))      # keyboard: half an arm out (Trolli, Dec 17)
        at([0.67, 1.08], "standing", (0.17 * 1.3, -0.75, -0.03))
        at([0.67, -0.08], "sitting", (0.17 * 0.8, 0.22, -0.12))
        at([0.0, -0.08], "sitting", (-0.5 * 0.8, 0.22, -0.12))

    def test_every_dot_target_of_every_take_is_placed(self):
        seen = set()
        for sh in rs.SHOTS:
            for tg in sh.get("targets") or ():
                for t in tg.values():
                    seen.add(tuple(t))
        self.assertGreater(len(seen), 20)
        for t in seen:
            for posture in ("sitting", "standing"):
                frame, p = gh.place(list(t), posture)
                self.assertIn(frame, ("v", "b"))
                self.assertTrue(all(math.isfinite(v) for v in p))

    def test_a_visible_ghost_stays_inside_50_degrees(self):
        for t in seen_targets():
            if -0.05 <= t[1] < 0.95 and 0.0 <= t[0] <= 1.0:
                az, el = az_el(gh.place(list(t))[1])
                self.assertLessEqual(abs(az), 50.5, t)


def seen_targets():
    return {tuple(t) for sh in rs.SHOTS for tg in (sh.get("targets") or ()) for t in tg.values()}


class EveryStep(unittest.TestCase):
    def test_every_step_of_every_take_has_a_pose_or_a_deliberate_hide(self):
        n = 0
        for g, posture, tid in STAGED:
            for sh in parts_of(tid):
                for text, tg, st in steps(sh):
                    for side in gh.SIDES:
                        goal = gh.goal_for(st, side, posture)
                        if side in tg:
                            self.assertIsNotNone(goal, (tid, text, side))
                            self.assertIn(goal.shape, gh.SHAPE_NAMES)
                            self.assertTrue(all(math.isfinite(v) for v in goal.pos + goal.rot))
                            n += 1
                        else:
                            self.assertIsNone(goal, (tid, text, side))      # behind the back: hidden
        self.assertGreater(n, 500)

    def test_takes_without_targets(self):
        for tid in ("both_pray", "both_clap", "both_cover_left", "both_cover_right"):
            st = dict(shot=tid, phase="recording", hands={"left": "x", "right": "x"}, targets=None)
            self.assertTrue(all(gh.goal_for(st, s, "sitting") for s in gh.SIDES), tid)
            self.assertIsNone(gh.goal_for(dict(st, phase="saving"), "left"), tid)       # not while saving
            self.assertIsNone(gh.goal_for(dict(st, hands={}), "left"), tid)             # stopped / paused / alert
        for tid in ("both_folded", "none_look_1", "ref"):
            st = dict(shot=tid, phase="recording", hands={"left": "x"}, targets=None)
            self.assertIsNone(gh.goal_for(st, "left"), tid)           # both_folded keeps the picture

    def test_palm_projects_back_to_the_dot_and_reach(self):
        for g, posture, tid in STAGED:
            for sh in parts_of(tid):
                for text, tg, st in steps(sh):
                    raw = gh.goal_pair(st, posture, separate=False)
                    moved = raw != gh.goal_pair(st, posture)
                    if moved:       # two hands that would touch are moved apart (Dec 20): they no longer do
                        self.assertGreaterEqual(gh.hands_gap(gh.goal_pair(st, posture)), gh.HAND_CLEAR_M - 1e-6, (tid, text))
                        self.assertLess(gh.hands_gap(raw), gh.HAND_CLEAR_M, (tid, text))
                    for side, t in tg.items():
                        goal = raw[side]
                        palm = gh.world_joints(goal, side)[0]
                        msg = (tid, posture, text, side, t)
                        # the palm is where MAP puts it (the left hand mirrored)
                        fr, want = gh.place([1.0 - t[0] if side == "left" else t[0]] + list(t[1:]), posture)
                        want = gh.mirror_pos(want) if side == "left" else want
                        spread = gh.palm_places(tg, posture)[side][1] != gh.palm_place(side, t, posture)[1]
                        if spread:      # pushed apart sideways (MAP min_gap): only x changes, and only outwards
                            got = gh.palm_places(tg, posture)[side][1]
                            self.assertAlmostEqual(got[1], gh.palm_place(side, t, posture)[1][1], places=9)
                            self.assertGreater(abs(got[0]), abs(gh.palm_place(side, t, posture)[1][0]), msg)
                            continue
                        self.assertEqual(goal.frame, fr, msg)
                        top = gh.crossed(tg)
                        if top:             # crossed: the top hand further out, the other closer (the same direction)
                            tgc = gh.cross_targets(tg)                # stretched: the wrists cross near the middle
                            base = gh.palm_places(tgc, posture)[side][1]
                            want = gh.add(base, gh.mul(gh.unit(base), gh.cross_push(tgc, posture, top)[side]))
                            if tgc is not tg:
                                self.assertTrue(close(palm, want, 1e-6), msg)
                                continue
                        if fr == "b" and gh.lap_depth(gh.said_of(st)):
                            continue        # slid forward/back on the thighs (LowAndLapLines checks it)
                        # the same direction; only pulled in when the arm could not reach (the stretched top edge)
                        self.assertTrue(close(gh.unit(palm), gh.unit(want), 1e-6), msg)
                        self.assertLessEqual(gh.norm(palm), gh.norm(want) + 1e-9, msg)
                        if gh.dist(want, (0.18 if side == "right" else -0.18, -0.22, 0.08)) <= gh.REACH_M:
                            self.assertTrue(close(palm, want, 1e-6), msg)
                        y = t[1]
                        if -0.05 <= y < 0.95:           # in the view: back to the dot's azimuth, elevation and size
                            az, el = az_el(palm)
                            self.assertAlmostEqual(az, (t[0] - 0.5) * gh.MAP["az_per_x"], places=4, msg=msg)
                            self.assertAlmostEqual(el, gh.elevation(y, posture), places=4, msg=msg)
                            k = t[2] if len(t) > 2 else 1.0
                            out = max(0.0, gh.cross_push(tg, posture, top)[side]) if top else 0.0   # crossed: further
                            if posture == "standing":   # standing: front_m in front of the shoulders (Dec 19)
                                f = gh.MAP["standing"]["front_m"] / k - 0.08
                                self.assertLessEqual(-palm[2], f + out + 1e-9, msg)
                            else:
                                self.assertLessEqual(gh.norm(palm), 0.38 / k + out + 1e-9, msg)
                        shoulder = (0.18 if side == "right" else -0.18, -0.22, 0.08)
                        self.assertLessEqual(gh.dist(palm, shoulder), gh.REACH_M + 1e-9, msg)

    def test_the_palm_faces_what_the_words_say(self):
        """At each step the badge's words and the ghost agree: palm/back/down/up as spoken."""
        for g, posture, tid in STAGED:
            for sh in parts_of(tid):
                for text, tg, st in steps(sh):
                    said = handrec.App.said(st)
                    badge = handrec.App.badge(st["hands"], said)
                    for side, t in tg.items():
                        goal = gh.goal_for(st, side, posture, said)
                        j = gh.world_joints(goal, side)
                        n, d = normal_of(j, side), gh.unit(j[0])
                        if badge in ("PALM", "PALMS") and "palm" in " ".join(said).lower():
                            if all("up" not in s.lower() and "down" not in s.lower() for s in said[-1:]):
                                self.assertLess(gh.dot(n, d), -0.5, (tid, text, said[-1]))
                        if badge in ("BACK", "BACKS") and "backs up" not in said[-1].lower() \
                                and "palms up" not in said[-1].lower() \
                                and gh.words_to_hands(said, st["hands"])[side][1] != "hang":     # arms hanging: palms in
                            self.assertGreater(gh.dot(n, d), 0.5, (tid, text, said[-1], badge))

    def test_goal_lines_have_the_panel_format(self):
        g = gh.goal_at("right", "fist", "palm", [0.67, 0.5])
        t = g.line("right", 1.2).split()
        self.assertEqual(t[:6], ["ghost", "R", "1.2", "fist", "v", t[5]])
        self.assertEqual(len(t), 12)
        self.assertEqual(g.line("left", 0).split()[:3], ["ghost", "L", "0"])


class Words(unittest.TestCase):
    W = staticmethod(gh.words_to_hands)

    def test_the_last_named_shape_and_facing_win(self):
        w = self.W(["Hand shapes. Start with palms facing you. Right hand first, then left.",
                    "Right hand in. Elbow bent, about a forearm away. Hold still.",
                    "Make a fist. Backs facing you."], {"left": "cameras", "right": "cameras"})
        self.assertEqual(w["right"], ("fist", "back"))
        self.assertEqual(w["left"], ("fist", "back"))
        w = self.W(["x. Palms facing you.", "Open your hands. Tap thumb and index finger together.", "Point up with both index fingers."])
        self.assertEqual(w["right"], ("point", "palm"))
        self.assertEqual(self.W(["", "Thumbs up."])["right"], ("thumb_up", "side"))
        self.assertEqual(self.W(["", "Show both middle fingers."])["left"][0], "middle")
        self.assertEqual(self.W(["", "Make a fist.", "Open your hands. Palms facing you."])["left"], ("open", "palm"))
        # "Pinch ... Let go." in one step: the ghost shows the pinch, the next step is open again (Dec 20, group 14)
        self.assertEqual(self.W(["", "Pinch thumb and index finger. Let go."])["left"][0], "pinch")
        self.assertEqual(self.W(["", "Pinch thumb and index finger. Let go.", "Hold still."])["left"][0], "open")
        self.assertEqual(self.W(["", "Make fists.", "Let go."])["left"][0], "open")

    def test_a_named_hand_changes_only_that_hand(self):
        base = ["Finger taps. Palms down. Left hand first, then right.", "Left hand on your left thigh. Hold still."]
        w = self.W(base + ["Right hand. Tap thumb and index finger."], {"left": "down", "right": "down"})
        self.assertEqual((w["right"][0], w["left"][0]), ("pinch", "open"))
        w = self.W(base + ["Right hand. Tap thumb and index finger.", "Left hand. Tap thumb and index finger."])
        self.assertEqual((w["right"][0], w["left"][0]), ("open", "pinch"))     # a tap ends when the step moves on
        w = self.W(base + ["Left hand. Make fists.", "Both hands. Tap your fingers together."])
        self.assertEqual((w["right"][0], w["left"][0]), ("pinch", "pinch"))
        self.assertEqual(self.W(["Right hand in. Make a fist."])["left"][0], "fist")      # "Right hand in" is not a scope

    def test_hands_value_when_no_words(self):
        for hands, facing in (("cameras", "palm"), ("away", "back"), ("sideways", "side"), ("down", "down"), ("in", "hang")):
            self.assertEqual(self.W([""], {"left": hands})["left"], ("open", facing))
        self.assertEqual(self.W([""], {"left": "practice"})["left"], ("open", "palm"))

    def test_lap_facings_come_back_to_the_takes_own(self):
        said = ["Palms facing you. Right hand first.", "Both hands up. Top edge.",
                "Down onto your thighs. Palms up. Out of view is fine.", "Straight up. Back to the center."]
        self.assertEqual(self.W(said[:3])["right"][1], "up")
        self.assertEqual(self.W(said)["right"][1], "palm")
        said = ["Backs of your hands facing you.", "Down onto your thighs. Backs up. Out of view is fine."]
        self.assertEqual(self.W(said)["left"][1], "down")
        self.assertEqual(self.W(said + ["Straight up. Back to the center."])["left"][1], "back")

    def test_hang_lifted_to_belly_is_palm_in(self):
        g = gh.goal_at("right", "open", "hang", [0.67, 0.98])
        self.assertTrue(close(g.rot, gh.orient("side", gh.place([0.67, 0.98])[1])))
        g = gh.goal_at("right", "open", "hang", [0.67, 1.08])
        self.assertTrue(close(g.rot, gh.orient("hang", gh.place([0.67, 1.08])[1])))

    def test_the_words_of_the_standing_twin(self):
        sh = next(s for s in rs.SHOTS if s["id"] == "stand_palms_1")
        says = [x[1] for x in sh["script"] if x[0] == "say"]
        hips = next(t for t in says if "hips" in t)
        w = self.W([sh["text"]] + says[:says.index(hips) + 1], sh["hands"])
        self.assertEqual(w["right"][1], "palm", hips)


class GhostSender(unittest.TestCase):
    def setUp(self):
        self.sent, self.posture = [], ["sitting"]
        self.g = gh.Ghost(self.sent.append, lambda: self.posture[0])
        self.hands = {"left": "cameras", "right": "cameras"}

    def st(self, targets, **kw):
        return dict(shot="x", phase="recording", hands=self.hands, instruction="Palms facing you.", cues=[], cue=None,
                    targets=targets, **kw)

    def test_nothing_before_on_and_after_off(self):
        self.g.update(self.st({"right": [0.67, 0.5]}))
        self.assertEqual(self.sent, [])
        self.g.on()
        self.assertEqual(self.sent, ["ghost on"])
        self.g.off()
        self.g.off()
        self.g.update(self.st({"right": [0.67, 0.5]}))
        self.assertEqual(self.sent, ["ghost on", "ghost off"])

    def test_appear_glide_hide_and_only_on_change(self):
        self.g.on()
        self.g.update(self.st({}))
        self.assertEqual(self.sent, ["ghost on"])                    # hidden stays hidden: no line
        self.g.update(self.st({"right": [0.67, 0.5]}), 1.0)
        self.assertEqual(len(self.sent), 2)
        t = self.sent[1].split()
        self.assertEqual((t[:3], t[3:5]), (["ghost", "R", "0"], ["open", "v"]))      # appears at once
        self.g.update(self.st({"right": [0.67, 0.5]}), 1.1)
        self.g.update(self.st({"right": [0.67, 0.5]}), 5.0)
        self.assertEqual(len(self.sent), 2)                            # the same goal: nothing
        self.g.update(self.st({"right": [0.94, 0.08], "left": [0.06, 0.08]}), 6.0)
        self.assertEqual([s.split()[:3] for s in self.sent[2:]], [["ghost", "L", "0"], ["ghost", "R", "1.2"]])
        self.g.update(self.st({"left": [0.06, 0.08]}), 7.0)
        self.assertEqual(self.sent[-1], "ghost R hide")
        self.g.update(self.st({}), 8.0)
        self.assertEqual(self.sent[-1], "ghost L hide")
        n = len(self.sent)
        self.g.update(self.st({}), 9.0)
        self.assertEqual(len(self.sent), n)
        self.g.update(self.st({"right": [0.67, 0.5]}), 10.0)
        self.assertEqual(self.sent[-1].split()[2], "0")              # after hiding it appears at once again

    def test_shape_and_words_change_the_goal(self):
        self.g.on()
        tg = {"right": [0.67, 0.5]}
        self.g.update(self.st(tg), said=["Palms facing you."])
        self.g.update(self.st(tg), said=["Palms facing you.", "Make a fist. Backs facing you."])
        self.assertEqual([s.split()[3] for s in self.sent[1:]], ["open", "fist"])

    def test_posture_changes_the_lap_goal(self):
        sit = gh.goal_for(self.st({"right": [0.5, 1.06]}), "right", "sitting")
        stand = gh.goal_for(self.st({"right": [0.5, 1.06]}), "right", "standing")
        self.assertNotEqual(sit.pos, stand.pos)

    def test_holds(self):
        self.g.on()
        self.g.update(dict(shot="both_pray", phase="ready", hands={"left": "sideways", "right": "sideways"}, targets=None))
        self.assertEqual(len(self.sent), 3)
        self.g.update(dict(shot="both_pray", phase="saving", hands={"left": "sideways", "right": "sideways"}, targets=None))
        self.assertEqual(self.sent[-2:], ["ghost L hide", "ghost R hide"])

    def test_hold_geometry(self):
        mk = lambda shot, side: gh.world_joints(gh.hold_goals(shot)[side], side)  # noqa: E731
        fingers_of = lambda shot, side: gh.fingers_dir(gh.hold_goals(shot)[side].rot)  # noqa: E731
        # pray: palms touching (3 cm centre to centre), fingers up (leaning away), centre
        l, r = mk("both_pray", "left"), mk("both_pray", "right")
        self.assertAlmostEqual(gh.dist(l[0], r[0]), 0.031, delta=0.004)
        for side in gh.SIDES:
            f = fingers_of("both_pray", side)
            self.assertGreater(gh.dot(f, UP), 0.9)
            self.assertLess(f[2], -0.2)                              # forearm away: the fingers lean forward
        self.assertLess(angle(normal_of(r, "right"), gh.sub(l[0], r[0])), 5.0)    # the palms face each other
        self.assertLess(angle(normal_of(l, "left"), gh.sub(r[0], l[0])), 5.0)
        # clap: 12 cm apart
        l, r = mk("both_clap", "left"), mk("both_clap", "right")
        self.assertAlmostEqual(gh.dist(l[0], r[0]), 0.12, delta=0.002)
        self.assertLess(angle(normal_of(r, "right"), gh.sub(l[0], r[0])), 5.0)
        # cover: the left palm to you (as far as the arm allows), the right hand 3 cm nearer you, palm on palm
        for shot, under, over in (("both_cover_left", "left", "right"), ("both_cover_right", "right", "left")):
            u, o = mk(shot, under), mk(shot, over)
            d = gh.unit(u[0])
            self.assertLess(angle(normal_of(u, under), gh.mul(d, -1)), 30.0)
            self.assertLess(angle(normal_of(o, over), gh.mul(normal_of(u, under), -1)), 35.0)  # palm onto palm
            self.assertAlmostEqual(gh.dist(u[0], o[0]), gh.COVER_M, places=4)
            self.assertLess(gh.norm(o[0]), gh.norm(u[0]))
            for side in gh.SIDES:
                self.assertTrue(anatomy.check(gh.hold_goals(shot)[side], side)["ok"], (shot, side))


class ReviewFixes(unittest.TestCase):
    """The outside review of the app code (Dec 17): pieces carry their hand shape, a broken guide never ends a run."""

    def test_a_later_piece_keeps_the_shape_of_the_earlier_one(self):
        both = {"left": "cameras", "right": "cameras"}
        for shot, shape in (("both_sweep_fists_2", "fist"), ("both_shapes_2", "point")):
            hands = gh.words_to_hands(gh.earlier_words(shot) + ["Next part."], both)
            self.assertEqual({hands[s][0] for s in gh.SIDES}, {shape}, shot)
        self.assertEqual(gh.earlier_words("both_sweep_fists"), [])             # a first piece has nothing before it
        self.assertEqual(gh.earlier_words("no_such_take"), [])

    def test_an_exception_in_update_turns_the_guide_off(self):
        sent = []
        g = gh.Ghost(sent.append)
        g.on()

        def boom(st, side, posture, said):
            raise ValueError("bad")
        with mock.patch.object(gh, "goal_for", boom), mock.patch("sys.stderr", io.StringIO()):
            g.update({"targets": {"right": [0.5, 0.5]}})
        self.assertEqual(sent, ["ghost on", "ghost off"])
        self.assertFalse(g.active)
        g.update({"targets": {"right": [0.5, 0.5]}, "phase": "recording", "instruction": "Palms facing you."})
        self.assertEqual(sent, ["ghost on", "ghost off"])                        # and stays off for the run

    def test_a_driver_txt_that_is_not_utf8(self):
        with tempfile.TemporaryDirectory() as td:
            drv = os.path.join(td, "driver.txt")
            with open(drv, "wb") as f:
                f.write(b"# \xff\xfe look\nhand_model = solid\n")
            with mock.patch.dict(os.environ, {"FHT_HANDVIEW": os.path.join(td, "none"), "FHT_DRIVER_TXT": drv}):
                self.assertTrue(gh.viewer_ok())


class LowAndLapLines(unittest.TestCase):
    """The Dec 17 rewrite of the low and lap lines (Trolli: palm, height and distance were unclear): the ghost shows
    exactly what each step says (app thread d3cd3ac, script/LOW-LINES-DEC17.md)."""

    def steps(self, tid, posture="sitting"):
        sh = next(s for s in rs.SHOTS if s["id"] == tid)
        says = [x[1] for x in sh["script"] if x[0] == "say"]
        out = []
        for k, t in enumerate(says):
            st = dict(shot=tid, phase="recording", hands=sh["hands"], instruction=sh["text"], cues=says, cue=k,
                      targets=sh["targets"][k], staged=True)
            wh = gh.words_to_hands(gh.said_of(st), sh["hands"])
            out.append((t, {s: (gh.goal_for(st, s, posture), wh[s]) for s in gh.SIDES if s in sh["targets"][k]}))
        return out

    def test_a_tap_is_a_movement_not_a_held_shape(self):
        both = {"left": "down", "right": "down"}
        w = gh.words_to_hands(["Palms down.", "Both hands tap thumb and index finger.", "Hold still."], both)
        self.assertEqual(w["right"], ("open", "down"))
        w = gh.words_to_hands(["Palms down.", "Both hands tap thumb and index finger.", "Palms up. Keep tapping."], both)
        self.assertEqual(w["right"], ("pinch", "up"))
        w = gh.words_to_hands(["Palms down.", "Right hand, tap thumb and index finger."], both)
        self.assertEqual((w["right"][0], w["left"][0]), ("pinch", "open"))           # only the named hand
        w = gh.words_to_hands(["Make fists.", "Hold still."], both)
        self.assertEqual(w["right"][0], "fist")                                       # a named shape is kept

    def test_keyboard_height(self):
        for t, hands in self.steps("both_low_use_1"):
            for side, (g, (shape, facing)) in hands.items():
                self.assertEqual((g.frame, facing), ("b", "down"), t)
                palm = gh.palm_place(side, [0.67 if side == "right" else 0.33, 0.98])[1]
                self.assertAlmostEqual(palm[1], -0.40, 2, t)                            # a little below chest height
                self.assertAlmostEqual(-palm[2], 0.38, 2, t)                            # half an arm out
        shapes = [hands["right"][1][0] for _, hands in self.steps("both_low_use_1")]
        self.assertEqual(shapes, ["open", "open", "open", "point", "pinch", "open"])
        self.assertEqual([hands["right"][1] for _, hands in self.steps("both_low_use_2")],
                         [("open", "down")] * 4)                                       # flat hands after the taps

    def test_sliding_on_the_thighs(self):
        z = [hands["right"][0].pos[2] for _, hands in self.steps("both_lap_rest_1")]
        self.assertLess(z[2], z[1] - 0.04)                       # forward, away from the body (as far as the arm
        self.assertGreater(z[2], z[1] - 0.07)                    # goes without locking the elbow: anatomy pass)
        self.assertGreater(z[3], z[1] + 0.06)                    # back, close to the body
        self.assertAlmostEqual(z[4], z[3], delta=0.01)                  # turning the palms up keeps the place
        z2 = [hands["right"][0].pos[2] for _, hands in self.steps("both_lap_rest_2")]
        self.assertAlmostEqual(z2[0], z[3], delta=0.01)                  # still close to the body into part 2
        self.assertAlmostEqual(z2[2], z[1], delta=0.01)                  # "back to the outside": the normal place again
        self.assertEqual(gh.lap_depth(["Slide both hands forward on your thighs.", "Hold still."]), 0.10)
        self.assertEqual(gh.lap_depth(["Close to your body.", "Raise both hands."]), 0.0)

    def test_hanging_means_palms_to_the_legs(self):
        for tid in ("both_hang", "both_hands_up_2"):
            for posture in ("sitting", "standing"):
                for t, hands in self.steps(tid, posture):
                    if "hang" in t.lower():
                        for side, (g, (shape, facing)) in hands.items():
                            self.assertEqual(facing, "hang", (tid, t))
        last = self.steps("both_hang")[-2][1]["right"][1]
        self.assertEqual(last, ("open", "hang"))                 # "Let them hang, palms to your legs."

    def test_hands_up_palms_forward_then_hang_beside_the_hips(self):
        self.assertEqual(gh.words_to_hands(["Both hands up above your head, palms forward."])["right"][1], "back")
        steps = self.steps("both_hands_up_2")
        wide = next(h for t, h in steps if "out to the sides" in t)
        self.assertGreater(wide["right"][0].pos[0], 0.25)                   # spread wide at shoulder height
        hang = next(h for t, h in steps if "hang beside your hips" in t)
        self.assertLess(abs(hang["right"][0].pos[0]), 0.3)                  # beside the hips, not out at the sides
        self.assertEqual(hang["right"][1][1], "hang")

    def test_flat_on_the_right_thigh_goes_to_the_right_thigh(self):
        for tid, side in (("r_lap_lift", "right"), ("l_lap_lift", "left")):
            steps = self.steps(tid)
            self.assertIn("thigh", steps[3][0])
            self.assertEqual(steps[3][1][side][0].pos, steps[0][1][side][0].pos, tid)
            self.assertEqual(steps[2][1][side][0].frame, "v")       # eye level: in the view


class HeadsetGroup2(unittest.TestCase):
    """Trolli's first group with the ghost (Dec 18): stretched hands out of reach, fingertips outwards at the bottom."""

    @staticmethod
    def roll(side, target):
        """Degrees the fingers lean from straight up in the picture (+ = to the right)."""
        g = gh.goal_at(side, "open", "palm", target)
        j = gh.world_joints(g, side)
        a, b = j[0], j[15]                                              # palm and the middle fingertip
        pa, pb = (a[0] / -a[2], a[1] / -a[2]), (b[0] / -b[2], b[1] / -b[2])
        return math.degrees(math.atan2(pb[0] - pa[0], pb[1] - pa[1]))

    def test_stretched_hands_are_within_a_usual_arm(self):
        self.assertLessEqual(gh.REACH_M, 0.60)                         # women's 5th percentile shoulder-grip 0.60 m
        for t in ([0.67, 0.5, 0.6], [0.67, 0.08, 0.6], [0.94, 0.08, 0.6], [0.67, 0.5, 0.75]):
            for side in gh.SIDES:
                tt = [1 - t[0]] + t[1:] if side == "left" else t
                palm = gh.palm_place(side, tt)[1]
                sh = gh.SHOULDER if side == "right" else gh.mirror_pos(gh.SHOULDER)
                self.assertLessEqual(gh.dist(palm, sh), gh.REACH_M + 1e-9, (side, t))

    def test_fingers_lean_to_the_middle_at_the_bottom(self):
        self.assertLess(self.roll("right", [0.94, 0.92]), -20)          # bottom right: tips lean left, to the middle
        self.assertGreater(self.roll("left", [0.06, 0.92]), 20)
        self.assertAlmostEqual(self.roll("right", [0.94, 0.92]), -self.roll("left", [0.06, 0.92]), places=3)
        # anywhere on the hand's own side: the tips never lean outwards (anatomy pass, Dec 19: a real forearm can't)
        for x in (0.5, 0.67, 0.94):
            for y in (0.08, 0.3, 0.5, 0.72, 0.92):
                r = self.roll("right", [x, y])
                self.assertLess(r, 2.0, (x, y))
                self.assertGreater(r, -35.0, (x, y))


# UmeFrame's own loader and KB4 model (src/common/frame_calibration.cpp, camera_model.h at 622600e) on
# testdata/fake_frame_calib.json, printed by a 20-line C++ program (Dec 18): camera, head-frame point, pixel.
UMEFRAME_PIXELS = (
    ('slam_left', (0.000, -0.250, -0.400), 604.6459, 336.0040),
    ('slam_left', (0.120, -0.300, -0.350), 693.0349, 269.8160),
    ('slam_left', (-0.150, -0.200, -0.450), 519.2120, 429.9052),
    ('slam_left', (0.200, -0.450, -0.300), 795.5118, 282.4447),
    ('slam_left', (-0.250, -0.500, -0.250), 723.4550, 558.2473),
    ('slam_left', (0.000, -0.050, -0.500), 435.1583, 291.5613),
    ('slam_left', (0.150, 0.050, -0.450), 409.7333, 148.3270),
    ('slam_left', (-0.100, 0.100, -0.600), 321.3271, 350.1118),
    ('slam_right', (0.000, -0.250, -0.400), 674.7540, 336.0040),
    ('slam_right', (0.120, -0.300, -0.350), 654.4357, 443.8166),
    ('slam_right', (-0.150, -0.200, -0.450), 684.2417, 220.9999),
    ('slam_right', (0.200, -0.450, -0.300), 581.8978, 517.5018),
    ('slam_right', (-0.250, -0.500, -0.250), 436.2636, 280.0143),
    ('slam_right', (0.000, -0.050, -0.500), 844.2417, 291.5613),
    ('slam_right', (0.150, 0.050, -0.450), 952.1559, 410.0318),
    ('slam_right', (-0.100, 0.100, -0.600), 919.0049, 215.8498),
    ('upper_left', (0.000, -0.250, -0.400), 376.8156, 401.9628),
    ('upper_left', (0.120, -0.300, -0.350), 443.4505, 434.2167),
    ('upper_left', (-0.150, -0.200, -0.450), 298.7414, 362.1175),
    ('upper_left', (0.200, -0.450, -0.300), 467.5202, 491.2311),
    ('upper_left', (-0.250, -0.500, -0.250), 231.3030, 511.4599),
    ('upper_left', (0.000, -0.050, -0.500), 378.6740, 285.1427),
    ('upper_left', (0.150, 0.050, -0.450), 459.9984, 232.6884),
    ('upper_left', (-0.100, 0.100, -0.600), 333.3252, 217.3093),
    ('upper_right', (0.000, -0.250, -0.400), 262.5844, 401.9628),
    ('upper_right', (0.120, -0.300, -0.350), 335.3273, 435.7551),
    ('upper_right', (-0.150, -0.200, -0.450), 188.1943, 361.3336),
    ('upper_right', (0.200, -0.450, -0.300), 379.4638, 490.7321),
    ('upper_right', (-0.250, -0.500, -0.250), 151.5692, 513.5863),
    ('upper_right', (0.000, -0.050, -0.500), 260.7260, 285.1427),
    ('upper_right', (0.150, 0.050, -0.450), 341.0054, 232.5913),
    ('upper_right', (-0.100, 0.100, -0.600), 225.1487, 217.3061),
)
TEST_CALIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata", "fake_frame_calib.json")


class Projection(unittest.TestCase):
    """ghost.project(): a ghost hand into each camera's picture (live position check v1, Dec 18)."""

    def setUp(self):
        self.calib = gh.load_calibration(TEST_CALIB, device_config="/nonexistent")

    def test_same_pixels_as_umeframe(self):
        for cam, p, u, v in UMEFRAME_PIXELS:
            uv = gh.project_point(p, self.calib, cam, inside=False)
            self.assertAlmostEqual(uv[0], u, delta=0.01, msg=(cam, p))
            self.assertAlmostEqual(uv[1], v, delta=0.01, msg=(cam, p))

    def test_a_camera_looking_straight_ahead(self):
        R = gh.mat_from_cols((1, 0, 0), (0, -1, 0), (0, 0, -1))     # x right, y down, z forward = head -z
        calib = {"c": dict(width=1001, height=1001, kb=(600, 600, 500, 500, 0, 0, 0, 0),
                           head_from_camera=(R, (0.0, 0.0, 0.0)))}
        self.assertEqual(gh.project_point((0, 0, -0.5), calib, "c"), (500.0, 500.0))
        u, v = gh.project_point((0.1, 0.0, -0.5), calib, "c")
        self.assertGreater(u, 500)                                      # right is right
        self.assertAlmostEqual(u, 500 + 600 * math.atan2(0.1, 0.5), places=6)   # equidistant fish-eye: f * theta
        self.assertLess(gh.project_point((0, 0.1, -0.5), calib, "c")[1], 500)    # up is up
        self.assertIsNone(gh.project_point((0, 0, 0.5), calib, "c"))            # behind
        self.assertIsNone(gh.project_point((3.0, 0, -0.1), calib, "c"))         # off the picture
        self.assertIsNone(gh.project_point((0, 0, -0.5), calib, "nope"))

    def test_a_hand_straight_ahead_at_chest_height(self):
        st = dict(shot="x", phase="recording", hands={"right": "cameras"}, instruction="Palm facing you.", cues=[],
                  cue=None, targets={"right": [0.5, 0.72]})
        for cam in ("slam_left", "slam_right", "upper_left", "upper_right"):
            uv = gh.project("right", st, self.calib, cam)
            self.assertIsNotNone(uv, cam)
            if cam.startswith("upper"):
                self.assertGreater(uv[1], self.calib[cam]["height"] / 2, cam)     # below the horizon
        l, r = gh.project("right", st, self.calib, "upper_left"), gh.project("right", st, self.calib, "upper_right")
        self.assertGreater(l[0], r[0])               # seen from the left camera it is further right
        self.assertIsNone(gh.project("left", st, self.calib, "slam_left"))        # no goal for that hand

    def test_the_hand_point_is_the_joint_mean(self):
        g = gh.goal_at("right", "open", "palm", [0.6, 0.5])
        j = gh.world_joints(g, "right")
        mean = tuple(sum(p[i] for p in j) / 26 for i in range(3))
        self.assertEqual(gh.project((g, "right"), {}, self.calib, "upper_right"),
                         gh.project_point(mean, self.calib, "upper_right"))

    def test_head_turned_or_pitched(self):
        p = (0.0, -0.1, -0.4)
        self.assertEqual(gh.head_point(p, "v"), p)
        yaw = (math.cos(math.radians(10)), 0.0, math.sin(math.radians(10)), 0.0)      # head turned 20 deg left
        q = gh.head_point(p, "v", dict(level_from_head=yaw))
        self.assertGreater(q[0], 0.1)                                   # the hand is now to the right of the head
        pitch = (math.cos(math.radians(-10)), math.sin(math.radians(-10)), 0.0, 0.0)   # anchor pitched 20 deg down
        self.assertNotEqual(gh.head_point(p, "v", dict(level_from_v=pitch)), p)
        self.assertEqual(gh.head_point(p, "b", dict(level_from_v=pitch)), p)            # the body frame is level

    def test_the_device_config_wins_over_the_cad_block(self):
        with tempfile.TemporaryDirectory() as td:
            cfg = os.path.join(td, "config.json")
            with open(cfg, "w") as f:
                json.dump({"cv": {"cad_from_cal": {"plus_x": [1, 0, 0], "plus_z": [0, 0, 1], "position": [0, 0.01, 0]}},
                           "head": {"plus_x": [1, 0, 0], "plus_z": [0, 0, 1], "position": [0, 0, 0]}}, f)
            c = gh.load_calibration(TEST_CALIB, device_config=cfg)
            self.assertAlmostEqual(c["slam_left"]["head_from_camera"][1][1], 0.01, places=6)  # camera 0 at the config's place
            self.assertNotEqual(c["slam_left"]["head_from_camera"], self.calib["slam_left"]["head_from_camera"])


class Viewer(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.view, self.drv = os.path.join(self.td, "fht_handview"), os.path.join(self.td, "driver.txt")
        os.environ["FHT_HANDVIEW"], os.environ["FHT_DRIVER_TXT"] = self.view, self.drv

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)
        os.environ.pop("FHT_HANDVIEW", None)
        os.environ.pop("FHT_DRIVER_TXT", None)

    def test_viewer_ok(self):
        self.assertTrue(gh.viewer_ok())                                          # nothing installed: unset
        for model, ok in (("glove", False), ("ghost", True), ("solid", True), ("capsules", True), ("off", False), ("Glove", False)):
            open(self.drv, "w").write(f"# look\nhand_model = {model}\nhand_model_when = always\n")
            self.assertEqual(gh.viewer_ok(), ok, model)
        open(self.drv, "w").write("# hand_model = glove\n")
        self.assertTrue(gh.viewer_ok())                                          # a comment is no setting
        open(self.drv, "w").write("hand_model = glove\n")
        open(self.view, "wb").write(b"\x7fELF....hand_guide_color_left....")
        self.assertTrue(gh.viewer_ok())                                          # the patched viewer draws it whatever
        open(self.view, "wb").write(b"\x7fELF....nothing here")
        self.assertFalse(gh.viewer_ok())
        open(self.view, "wb").write(b"\x7fELF....hand_guide_color_left....")
        open(self.drv, "w").write("hand_model = off\n")
        self.assertFalse(gh.viewer_ok())          # off: the driver doesn't run the viewer at all (review G6)


class Storyboard(unittest.TestCase):
    def test_storyboard_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "sb.json")
            gh.storyboard(path)
            d = json.load(open(path))
        self.assertEqual(d["eyes"], [[-0.032, 0, 0], [0.032, 0, 0]])
        keys = {(t["take"], t["posture"]) for t in d["takes"]}
        self.assertEqual(len(keys), len(d["takes"]))
        self.assertIn(("quick_palms", "sitting"), keys)
        self.assertIn(("stand_palms", "standing"), keys)
        self.assertNotIn(("both_hang", "sitting"), keys)       # a standing group
        self.assertNotIn(("both_lap_rest", "standing"), keys)  # a sitting group
        take = next(t for t in d["takes"] if t["take"] == "quick_palms" and t["posture"] == "sitting")
        says = [x[1] for p in parts_of("quick_palms") for x in p["script"] if x[0] == "say"]
        self.assertEqual([f["text"] for f in take["frames"]], says)
        f = take["frames"][0]
        self.assertTrue({"text", "dots", "hands"} <= set(f))
        self.assertEqual([h["side"] for h in f["hands"]], [1])         # the right hand comes in first
        self.assertEqual(len(f["hands"][0]["joints"]), 26)
        self.assertEqual([x["side"] for x in f["dots"]], ["R"])          # the renderer's crosses: place() points
        self.assertTrue(close(f["dots"][0]["p"], gh.place([0.67, 0.5])[1], 1e-4))
        both = take["frames"][1]
        self.assertEqual(sorted(h["side"] for h in both["hands"]), [0, 1])
        self.assertTrue(all(len(h["joints"]) == 26 for h in both["hands"]))
        for t in d["takes"]:                                    # a hand wherever there is a dot
            for f in t["frames"]:
                if t["take"] not in gh.HOLD_SHOTS:
                    self.assertEqual(sorted(h["side"] for h in f["hands"]), sorted("LR".index(x["side"]) for x in f["dots"]))
        pray = next(t for t in d["takes"] if t["take"] == "both_pray")
        self.assertEqual(len(pray["frames"]), 1)
        self.assertEqual(len(pray["frames"][0]["hands"]), 2)

    def test_demo_script(self):
        script = gh.demo_script()
        self.assertEqual(script[0], (0.0, "ghost on"))
        self.assertEqual(script[-1][1], "ghost off")
        self.assertTrue(22.0 <= script[-1][0] <= 28.0)
        self.assertEqual([t for t, _ in script], sorted(t for t, _ in script))
        shapes = {l.split()[3] for _, l in script if re.match(r"ghost [LR] \d", l)}
        self.assertEqual(shapes, {"open", "fist", "pinch", "point"})
        self.assertTrue(any(l.startswith("ghost L hide") for _, l in script))
        with tempfile.TemporaryDirectory() as td:
            p = gh.write_demo(os.path.join(td, "d.txt"))
            for ln in open(p).read().splitlines():
                float(ln.split(" ", 1)[0])


class FakeRun(unittest.TestCase):
    """A whole recording against the fake camera feed, the ghost on: the lines sent to the panel."""
    record = th.Flow.record

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.environ["HANDREC_RUNTIME"] = os.path.join(self.td, "rt")
        for k in ("FHT_HANDVIEW", "FHT_DRIVER_TXT"):
            os.environ[k] = os.path.join(self.td, "none")
        self.root = os.path.join(self.td, "hand-shots")
        self.tracker, self.panel = [], handrec.FakePanel()
        self.settings = handrec.Settings(os.path.join(self.td, "settings.json"))
        self.settings.set("ghost", True)        # off by default until the first headset check (app thread, Dec 17)
        self.settings.set("practice", False)    # the first-timer practice run: test_workflow.py PracticeRun
        self.app = handrec.App(handrec.Assets(th.ASSETS), self.panel, self.root,
                               recorder_args=["--quiet", "--pause", "0", "--ready-timeout", "0.3"],
                               tracker=self.tracker.append, voice=False, settings=self.settings, mode=handrec.FakeMode(),
                               tracker_on=True, is_installed=lambda t: t == "gaze")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)
        for k in ("HANDREC_RUNTIME", "FHT_HANDVIEW", "FHT_DRIVER_TXT"):
            os.environ.pop(k, None)

    def ghost_lines(self):
        return [x for x in self.panel.sent if x.startswith("ghost")]

    def test_a_run_turns_the_ghost_on_and_off_and_follows_the_dots(self):
        a, seen = self.app, []
        self.assertTrue(a.ghost)
        orig = a.ghost.update

        def spy(st, now=None, said=None):
            orig(st, now, said)
            want = {s for s in gh.SIDES if s in (st.get("targets") or {})}
            have = {s for s in gh.SIDES if a.ghost.last.get(s) is not None}
            seen.append((want, have, st.get("phase"), st.get("shot")))
            if a.ghost.active and not (not want and st.get("shot") in gh.HOLD_SHOTS):
                self.assertEqual(want, have, (st.get("phase"), st.get("shot")))      # hidden whenever the dots are gone
        a.ghost.update = spy
        self.record(["6"], seconds="0.3")
        lines = self.ghost_lines()
        self.assertTrue(lines[0].startswith("ghost-shapes "))
        self.assertEqual(sum(1 for x in lines if x.startswith("ghost-shapes")), 1)
        self.assertTrue(os.path.exists(lines[0].split(" ", 1)[1]))
        self.assertEqual(lines[1], "ghost on")
        self.assertEqual(lines[-1], "ghost off")
        self.assertEqual(lines.count("ghost on"), 1)
        self.assertEqual(lines.count("ghost off"), 1)
        self.assertLess(self.panel.sent.index("ghost off"), len(self.panel.sent) - 1)        # then the menu opens again
        self.assertEqual(self.panel.sent[-1], "open")
        # the hands came in (at once), moved with glide, went away again, and nothing is repeated
        mid = lines[2:-1]
        self.assertTrue(any(re.match(r"ghost [LR] 0 ", x) for x in mid), mid[:3])
        self.assertTrue(any(re.match(r"ghost [LR] 1\.2 ", x) for x in mid))
        self.assertTrue(any(" hide" in x for x in mid))
        self.assertTrue(any(" b " in x for x in mid), "the lap (frame b)")
        self.assertTrue(any(" v " in x for x in mid), "in the view (frame v)")
        last = {}
        for x in mid:
            if x.startswith("ghost-recenter"):
                continue
            t = x.split()
            self.assertIn(t[1], "LR")
            self.assertNotEqual(last.get(t[1]), t[3:] if t[2] != "hide" else x, x)     # sent only on change
            last[t[1]] = t[3:] if t[2] != "hide" else x
        places = self.panel.sent[self.panel.sent.index("ghost on"):].count("place")
        self.assertEqual(mid.count("ghost-recenter"), places)           # a new take: the hands in front of the head
        self.assertTrue(seen)
        for side in "LR":                                      # every hand that came in has gone before the end
            shown = False
            for x in mid:
                t = x.split()
                if x.startswith("ghost-recenter") or t[1] != side:
                    continue
                shown = t[2] != "hide"
            self.assertFalse(shown, side)

    def test_off_by_default_until_the_headset_check(self):
        self.assertFalse(handrec.Settings.DEFAULTS["ghost"])
        app = handrec.App(handrec.Assets(th.ASSETS), handrec.FakePanel(), self.root, voice=False,
                          settings=handrec.Settings(os.path.join(self.td, "fresh.json")), mode=handrec.FakeMode(),
                          tracker_on=True)
        self.assertIsNone(app.ghost)

    def test_setting_off_means_no_ghost(self):
        self.settings.set("ghost", False)
        app = handrec.App(handrec.Assets(th.ASSETS), handrec.FakePanel(), self.root, voice=False, settings=self.settings,
                          mode=handrec.FakeMode(), tracker_on=True)
        self.assertIsNone(app.ghost)
        self.assertEqual([x for x in app.panel.sent if x.startswith("ghost")], [])

    def test_a_viewer_that_would_draw_it_wrong_means_no_ghost(self):
        open(os.environ["FHT_DRIVER_TXT"], "w").write("hand_model = glove\n")
        app = handrec.App(handrec.Assets(th.ASSETS), handrec.FakePanel(), self.root, voice=False, settings=self.settings,
                          mode=handrec.FakeMode(), tracker_on=True)
        self.assertIsNone(app.ghost)


    def test_a_refused_ghost_line_is_logged_not_fatal(self):
        a = self.app
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertTrue(a.handle(["error", "ghost", "bad", "line:", "ghost", "R", "x"]))
            self.assertIsNotNone(a.ghost)
            a.ghost.on()
            self.assertTrue(a.handle(["error", "ghost", "no", "usable", "shape", "in", "file"]))
        self.assertIsNone(a.ghost)                                              # no shapes: every line would fail
        self.assertEqual(self.ghost_lines()[-1], "ghost off")
        self.assertFalse(a.handle(["error", "panel", "died"]))                  # other errors still end the app

    def test_a_broken_guide_never_breaks_the_card(self):
        a = self.app
        a.ghost.on()
        with mock.patch.object(a.ghost, "update", side_effect=KeyError("walk")), mock.patch("sys.stderr", io.StringIO()):
            a.show_card(dict(shot="quick_palms", phase="recording", hands={"right": "cameras"}, instruction="x",
                             cues=[], cue=None, targets={"right": [0.5, 0.5]}))
        self.assertIsNone(a.ghost)                                               # review G1, Dec 18
        self.assertEqual(self.ghost_lines()[-1], "ghost off")

    def test_ghost_demo_without_pgrep(self):
        def no_pgrep(cmd, *a, **k):
            if cmd[0] == "pgrep":
                raise FileNotFoundError("pgrep")
            raise OSError("no panel here")
        exe = os.path.join(self.td, "handrec-panel")
        open(exe, "w").close()
        with mock.patch.object(handrec.subprocess, "run", no_pgrep), mock.patch.object(handrec, "panel_exe", lambda: exe), \
                mock.patch.object(handrec, "tracker_active", lambda: False), mock.patch("sys.stderr", io.StringIO()) as err:
            rc = handrec.cmd_ghost_demo(handrec.argparse.Namespace(seconds=1.0, position="sitting", force=True))
        self.assertEqual(rc, 1)
        self.assertIn("did not start", err.getvalue())                         # got past pgrep (review G5)

    def test_ghost_demo_pauses_hand_tracking_and_restarts_it(self):
        """Trolli, Dec 18: with the tracker on, his tracked right hand and the guide took turns (flicker)."""
        calls, exe = [], os.path.join(self.td, "handrec-panel")
        open(exe, "w").close()

        def run(cmd, *a, **k):
            if cmd[0] == "pgrep":
                return subprocess.CompletedProcess(cmd, 1)
            calls.append("panel")
            return subprocess.CompletedProcess(cmd, 0)
        with mock.patch.object(handrec.subprocess, "run", run), mock.patch.object(handrec, "panel_exe", lambda: exe), \
                mock.patch.object(handrec, "tracker_active", lambda: True), \
                mock.patch.object(handrec.rp, "systemctl", lambda act: calls.append(act)), \
                mock.patch("sys.stderr", io.StringIO()):
            rc = handrec.cmd_ghost_demo(handrec.argparse.Namespace(seconds=1.0, position="sitting", force=True))
            self.assertEqual((rc, calls), (0, ["stop", "panel", "start"]))
            calls.clear()
            handrec.cmd_ghost_demo(handrec.argparse.Namespace(seconds=1.0, position="sitting", force=True,
                                                              keep_tracker=True))
            self.assertEqual(calls, ["panel"])

    def test_shapes_that_cannot_be_written_mean_no_ghost(self):
        with mock.patch.object(gh, "write_shapes", side_effect=OSError("disk full")), \
                mock.patch("sys.stderr", io.StringIO()):
            app = handrec.App(handrec.Assets(th.ASSETS), handrec.FakePanel(), self.root, voice=False,
                              settings=self.settings, mode=handrec.FakeMode(), tracker_on=True)
        self.assertIsNone(app.ghost)
        self.assertEqual([x for x in app.panel.sent if x.startswith("ghost")], [])


class SharedWithTheDots(unittest.TestCase):
    """The card and the ghost use the same effective state."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.environ["HANDREC_RUNTIME"] = os.path.join(self.td, "rt")
        self.app = handrec.App(handrec.Assets(th.ASSETS), handrec.FakePanel(), self.td, voice=False,
                               settings=handrec.Settings(os.path.join(self.td, "s.json")), mode=handrec.FakeMode(), tracker_on=True)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)
        os.environ.pop("HANDREC_RUNTIME", None)

    def test_no_targets_after_a_take_or_with_an_alert(self):
        a = self.app
        st = dict(shot="quick_palms_1", phase="recording", staged=True, hands={"left": "cameras", "right": "cameras"},
                  targets={"right": [0.67, 0.5]}, cues=["a"], cue=0, instruction="Palms facing you.")
        self.assertEqual(a.view_targets(a.guide_state(st)), {"right": [0.67, 0.5]})
        for phase in ("saving", "kept", "stopped", "paused", "ended", "stopask"):
            self.assertEqual(a.view_targets(a.guide_state(dict(st, phase=phase))), {}, phase)
        self.assertEqual(a.view_targets(a.guide_state(dict(st, phase="saving", more=True)), ), {"right": [0.67, 0.5]})
        self.assertEqual(a.view_targets(a.guide_state(dict(st, alert=("x", "y")))), {})
        self.assertEqual(a.view_targets(a.guide_state(dict(st, phase="camera_lost"))), {})

    def test_the_preview_walk_gives_the_ghost_the_route(self):
        a = self.app
        a.gl = True
        sh = next(s for s in rs.SHOTS if s["id"] == "quick_palms_1")
        st = dict(shot="quick_palms_1", phase="asking", staged=True, hands=sh["hands"], targets=None, cues=[], instruction=sh["text"])
        n, S = len(sh["targets"]), a.PREVIEW_STEP_S
        first = a.guide_state(st, 100.1)            # the preview starts empty, wherever the clock is (Trolli, Dec 18)
        self.assertEqual((first["targets"], first["walk"]), ({}, -1))
        got = [a.guide_state(st, 100.15 + (k + 1) * S) for k in range(n)]
        self.assertEqual([g["targets"] for g in got], sh["targets"])
        self.assertEqual([g["walk"] for g in got], list(range(n)))
        self.assertEqual(a.guide_state(st, 100.15 + (n + 1) * S)["walk"], n - 1)      # the last one held longer
        self.assertEqual(a.guide_state(st, 100.15 + (n + 2) * S)["targets"], {})      # then empty: a jump, no glide
        other = dict(st, shot="quick_palms_2")
        self.assertEqual(a.guide_state(other, 100.15 + (n + 3) * S)["walk"], -1)      # the next take starts empty
        a.gl = False
        self.assertFalse(a.guide_state(st, 1.0).get("targets"))


if __name__ == "__main__":
    unittest.main()


class CrossCheck(unittest.TestCase):
    """ghost.py's math against the panel's (panel/ghost_core.h through panel/ghost_cli): the same lines must put the
    same joints in the same places, with the head turned and pitched, mid-glide and after."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.cli = os.path.join(cls.tmp, "ghost_cli")
        src = os.path.join(HERE, "panel", "ghost_cli.cpp")
        cxx = shutil.which(os.environ.get("HOSTCXX", "g++"))
        if not cxx:
            raise unittest.SkipTest("no C++ compiler")
        subprocess.run([cxx, "-std=c++20", "-O1", "-I" + os.path.join(HERE, "panel"), src, "-o", cls.cli], check=True)
        cls.shapes = os.path.join(cls.tmp, "shapes.txt")
        gh.write_shapes(cls.shapes)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_cli(self, lines, head=None):
        args = [self.cli] + (["--head"] + [str(v) for v in head] if head else [])
        r = subprocess.run(args, input="\n".join(lines) + "\n", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return [json.loads(x) for x in r.stdout.splitlines() if x.strip()]

    @staticmethod
    def to_world(p, frame, head):
        """The anchor frame (eyes at the origin) placed at a head: yaw only, for v and b alike (the anchor is level since
        Trolli's Dec 18 demo: a head looking up or down at the start must not raise or lower the hands)."""
        x, y, z, yaw, pitch = head
        yw, pt = math.radians(yaw), 0.0
        px, py, pz = p
        py, pz = py * math.cos(pt) - pz * math.sin(pt), py * math.sin(pt) + pz * math.cos(pt)     # about x
        px, pz = px * math.cos(yw) + pz * math.sin(yw), -px * math.sin(yw) + pz * math.cos(yw)    # about y
        return (px + x, py + y, pz + z)

    def test_every_step_lands_on_the_same_joints(self):
        heads = [None, (0.1, 1.6, -0.2, 30.0, -10.0), (0.0, 1.2, 0.5, -120.0, 15.0)]
        takes = [("quick_palms", "sitting"), ("both_shapes", "sitting"), ("both_hang", "standing"),
                 ("both_lap_pinch", "sitting"), ("both_cross_left_first", "sitting"), ("both_sweep_use", "standing")]
        for head in heads:
            for tid, posture in takes:
                sent = []
                g = gh.Ghost(sent.append, lambda: posture)
                g.on()
                lines, expect, t = ["0 ghost-shapes " + self.shapes] + ["0 " + x for x in sent], [], 0.0
                for sh in parts_of(tid):
                    for text, tg, st in steps(sh):
                        n0 = len(sent)
                        g.update(st, t)
                        lines += [f"{t:.3f} {x}" for x in sent[n0:] if x.startswith("ghost ")]
                        t += 2.0                                   # past the 1.2 s glide
                        lines.append(f"@{t - 0.01:.3f} dump")
                        want = {}
                        for side in gh.SIDES:
                            goal = gh.goal_for(st, side, posture)
                            if goal:
                                j = gh.world_joints(goal, side)
                                want[side] = [self.to_world(p, goal.frame, head) if head else p for p in j]
                        expect.append((text, want))
                got = self.run_cli(lines, head)
                self.assertEqual(len(got), len(expect))
                for row, (text, want) in zip(got, expect):
                    for side, key in (("left", "L"), ("right", "R")):
                        msg = (head, tid, text, side)
                        if side not in want:
                            self.assertIsNone(row[key], msg)
                            continue
                        self.assertIsNotNone(row[key], msg)
                        err = max(gh.dist(a, b) for a, b in zip(row[key], want[side]))
                        self.assertLess(err, 5e-4, msg)      # the line carries 0.1 mm and 1e-5 quaternions

    def test_glide_midpoint(self):
        a = gh.goal_at("right", "open", "palm", [0.67, 0.5])
        b = gh.goal_at("right", "open", "palm", [0.67, 0.5, 0.6])          # the same direction, further out
        lines = ["0 ghost-shapes " + self.shapes, "0 ghost on", "0 " + a.line("R", 0.0), "1 " + b.line("R", 1.2),
                 "@1.6 dump", "@2.3 dump"]
        mid, end = self.run_cli(lines)
        ja, jb = gh.world_joints(a, "right"), gh.world_joints(b, "right")
        self.assertLess(max(gh.dist(p, q) for p, q in zip(end["R"], jb)), 1e-4)
        u = 0.6 / 1.2
        k = u * u * (3 - 2 * u)                                                # smoothstep, as the dots glide
        # the rotations differ only a little (fingers up at another distance): positions blend almost linearly
        want = [gh.add(gh.mul(p, 1 - k), gh.mul(q, k)) for p, q in zip(ja, jb)]
        self.assertLess(max(gh.dist(p, q) for p, q in zip(mid["R"], want)), 0.003)


class StandingLiveCheck(unittest.TestCase):
    """Trolli's live check standing (Dec 18): hands at eye level ~70 % of an arm out felt too far, stretching added
    little, and "chest height" showed at eye height. Standing: the view's middle is in front of the chest and closer."""
    SH = (0.18, -0.22, 0.08)

    def palm(self, target, posture, side="right"):
        return gh.palm_place(side, target, posture)[1]

    def test_middle_is_chest_height_and_closer(self):
        p = self.palm([0.67, 0.5], "standing")
        self.assertLess(p[1], -0.12)                                   # well below the eyes (was -0.05)
        self.assertGreater(p[1], -0.30)                                # not the belly
        self.assertLess(gh.dist(p, self.SH), 0.42)                     # ~58 % of a 0.65 m arm (was 0.48)
        self.assertGreater(gh.dist(p, self.SH), 0.30)                  # not cramped against the chest

    def test_stretching_adds_a_real_distance(self):
        bent, far = self.palm([0.67, 0.5], "standing"), self.palm([0.67, 0.5, 0.6], "standing")
        self.assertGreater(gh.dist(far, self.SH) - gh.dist(bent, self.SH), 0.15)   # was 9 cm
        self.assertLessEqual(gh.dist(far, self.SH), gh.REACH_M + 1e-9)

    def test_edges_stay_and_elevation_is_continuous_and_monotonic(self):
        for y in (-0.05, 0.0, 0.08, 0.92, 0.94):
            self.assertAlmostEqual(gh.elevation(y, "standing"), gh.elevation(y, "sitting"), places=9)
        ys = [i / 200 for i in range(-10, 190)]
        els = [gh.elevation(y, "standing") for y in ys]
        self.assertTrue(all(a > b for a, b in zip(els, els[1:])))              # lower y = higher, always
        self.assertLess(max(abs(a - b) for a, b in zip(els, els[1:])), 1.0)    # no jumps (0.005 steps)

    def test_standing_depth_is_the_same_everywhere(self):
        """Trolli (Dec 19): standing, the ghost was sometimes too close, sometimes too far. Every dot in the view puts
        the palm the same depth in front of the shoulders (only a stretch past reach pulls it in)."""
        depths = []
        for x in (0.08, 0.3, 0.5, 0.7, 0.92):
            for y in (0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 0.92):
                for side in gh.SIDES:
                    p = gh.palm_place(side, [x, y], "standing")[1]
                    sh = (0.18 if side == "right" else -0.18, -0.22, 0.08)
                    if gh.dist(p, sh) < gh.REACH_M - 1e-6:
                        depths.append(0.08 - p[2])
                    self.assertGreater(0.08 - p[2], 0.25, (x, y, side))       # never cramped (reach caps far corners)
        self.assertGreater(len(depths), 50)
        self.assertLess(max(depths) - min(depths), 1e-6)

    def test_sitting_is_unchanged(self):
        p = self.palm([0.67, 0.5], "sitting")
        self.assertAlmostEqual(gh.norm(p), 0.38, places=9)
        self.assertAlmostEqual(math.degrees(math.atan2(p[1], math.hypot(p[0], p[2]))), -8.0, places=6)

    def test_chest_height_line_standing_is_below_the_shoulders_reach_line(self):
        """The practice line "Right hand in, at chest height" (dot y 0.5) and the "chest height" rule (y 0.72)."""
        for y in (0.5, 0.72):
            p = self.palm([0.67, y], "standing")
            self.assertLess(p[1], -0.15, y)                               # chest, not eye level

    def test_fingers_straight_up_at_the_standing_middle(self):
        g = gh.goal_at("right", "open", "palm", [0.67, 0.5], "standing")
        f = gh.fingers_dir(g.rot)
        self.assertGreater(f[1], 0.5)                                   # fingers up (a real forearm decides how far)
        self.assertLess(f[0], 0.05)                                     # and never outwards

    def test_holds_standing_use_the_standing_middle(self):
        g = gh.hold_goals("both_cover_left", "standing")["left"]
        self.assertTrue(close(gh.world_joints(g, "left")[0], gh.hold_center("standing"), 1e-6))


class PreviewWalk(unittest.TestCase):
    """The app's preview walk (Dec 18): empty step, hand 1 in, hand 2 in, ..., pause, jump back to empty. An empty
    targets dict hides both ghosts at once, and they come back without a glide (never from the last step to the first)."""

    def test_empty_hides_at_once_and_comes_back_without_a_glide(self):
        sent = []
        g = gh.Ghost(sent.append)
        g.on()
        sh = next(x for x in rs.SHOTS if x["id"] == "stand_palms_1")
        base = dict(shot=sh["id"], phase="ready", hands=sh["hands"], instruction=sh["text"], cues=[], staged=True)
        g.update(dict(base, targets={"right": [0.67, 0.5]}))
        g.update(dict(base, targets={"left": [0.33, 0.5], "right": [0.67, 0.5]}))
        g.update(dict(base, targets={"left": [0.33, 0.08], "right": [0.67, 0.08]}))
        n = len(sent)
        g.update(dict(base, targets={}))                                     # the jump back to the empty step
        self.assertEqual(sorted(sent[n:]), ["ghost L hide", "ghost R hide"])
        n = len(sent)
        g.update(dict(base, targets={"right": [0.67, 0.5]}))                # hand 1 in again: appears, no glide
        self.assertEqual(len(sent) - n, 1)
        self.assertTrue(sent[-1].startswith("ghost R 0 "), sent[-1])


def staged_moves():
    """Every hand glide of every staged take, as the Ghost sends it: (take, posture, text, side, prev, goal, via)."""
    for g, posture, tid in STAGED:
        prev, top = {}, None
        for sh in parts_of(tid):
            for text, tg, st in steps(sh):
                said = handrec.App.said(st)
                now = gh.crossed(tg)
                goals = {s: gh.goal_for(st, s, posture, said) for s in gh.SIDES}
                far = gh.far_side(goals if now else prev if top else None)
                for side in gh.SIDES:
                    goal = goals[side]
                    if goal and prev.get(side) and prev[side].key() != goal.key():
                        yield (tid, posture, text, side, prev[side], goal,
                               gh.move_via(prev[side], goal, side, top, now, far))
                    prev[side] = goal
                top = now


class Anatomy(unittest.TestCase):
    """Trolli (Dec 19): ghost poses a real arm can't match. Every pose and every glide is checked against a two-bone
    arm with sourced wrist and forearm ranges (anatomy.py; docs/GHOST-HAND.md "Anatomy pass")."""

    def test_angles_read_back_what_the_hand_was_built_from(self):
        e, w = (0.2, -0.45, -0.05), (0.15, -0.30, -0.28)
        a = gh.unit(gh.sub(w, e))
        t0 = gh.perp(gh.sub(anatomy.SHOULDER, e), a, (0.0, 1.0, 0.0))
        for n in ((0, -1, 0), (0, 1, 0), (-1, 0, 0), (0.3, 0.2, 0.9), (-0.5, -0.5, 0.2)):
            r, th, dv, f, p, t = anatomy._hand_for(a, t0, gh.unit(n), (0, 0, -1), 0.3)
            q = anatomy._quat(f, gh.mul(p, -1.0))
            got = anatomy.angles(w, q, e)
            for k, v in (("roll", r), ("flex", th), ("dev", dv)):
                self.assertAlmostEqual(got[k], v, places=6, msg=(n, k))

    def test_every_staged_pose_is_comfortable(self):
        n = 0
        for g, posture, tid in STAGED:
            for sh in parts_of(tid):
                for text, tg, st in steps(sh):
                    for side in tg:
                        goal = gh.goal_for(st, side, posture, handrec.App.said(st))
                        c = anatomy.check(goal, side)
                        self.assertTrue(c["comfy"], (tid, posture, text, side, c))
                        n += 1
        self.assertGreater(n, 500)

    def test_every_glide_stays_possible(self):
        n = 0
        for tid, posture, text, side, prev, goal, via in staged_moves():
            c = anatomy.move_check(prev, goal, side, via)
            self.assertTrue(c["ok"], (tid, posture, text, side, c))
            n += 1
        self.assertGreater(n, 300)

    def test_lap_palms_up_to_down_turns_through_thumb_up(self):
        """Trolli: in the lap, palms up -> palms down -> fists, the right hand turned the impossible way (through
        thumb down). The forearm turns palm up to palm down through thumb-up, never through thumb-down."""
        for side in gh.SIDES:
            t = [0.67, 1.06] if side == "right" else [0.33, 1.06]
            up, down = gh.goal_at(side, "open", "up", t), gh.goal_at(side, "fist", "down", t)
            for a, b in ((up, down), (down, up)):
                rolls = [anatomy.check(anatomy.path_goal(a, b, None, i / 8), side)["roll"] for i in range(9)]
                self.assertTrue(all(abs(r) <= 85 for r in rolls), (side, rolls))
                self.assertLess(abs(rolls[4]), 25, (side, rolls))                      # halfway: about thumb-up
                mid = anatomy.path_goal(a, b, None, 0.5).rot
                thumb = gh.thumb_dir(mid) if side == "right" else gh.mirror_pos(gh.thumb_dir(gh.mirror_rot(mid)))
                self.assertGreater(thumb[1], 0.7, side)                              # the thumb points up

    def test_fingers_never_point_outwards(self):
        """Trolli: fingers pointing outwards at half an arm's length, which no arm can do."""
        for side in gh.SIDES:
            out = 1.0 if side == "right" else -1.0
            for facing in ("palm", "back", "down", "up", "side"):
                for x in (0.5, 0.67, 0.8, 0.94):
                    for y in (0.08, 0.3, 0.5, 0.72, 0.92, 0.98):
                        t = [x if side == "right" else 1 - x, y]
                        f = gh.fingers_dir(gh.goal_at(side, "open", facing, t).rot)
                        h = math.hypot(f[0], f[2])
                        if h > 0.3:                                                  # pointing forward rather than up
                            self.assertLess(out * f[0] / h, math.sin(math.radians(22)), (side, facing, t, f))


class TwoHands(unittest.TestCase):
    """Trolli (Dec 20): crossed with the backs facing him the ghost thumbs clipped; hands brought "in" touched at the
    thumbs; in front of the hips they lay on top of each other. No two ghost hands touch at any staged step."""

    def test_no_staged_step_has_touching_hands(self):
        n = 0
        for g, posture, tid in STAGED:
            for sh in parts_of(tid):
                for text, tg, st in steps(sh):
                    goals = gh.goal_pair(st, posture, handrec.App.said(st))
                    if len(goals) == 2 and goals["left"].frame == goals["right"].frame:
                        self.assertGreaterEqual(gh.hands_gap(goals), gh.HAND_CLEAR_M - 1e-6, (tid, posture, text))
                        n += 1
        self.assertGreater(n, 150)

    def test_crossings_pass_each_other(self):
        """Crossing and uncrossing glides keep the hands apart (the far hand bows out, the near one in)."""
        n = 0
        for g, posture, tid in STAGED:
            prev, ptop = None, None
            for sh in parts_of(tid):
                for text, tg, st in steps(sh):
                    goals = gh.goal_pair(st, posture, handrec.App.said(st))
                    top = gh.crossed(tg)
                    if prev and len(goals) == 2 and len(prev) == 2 and bool(top) != bool(ptop):
                        far = gh.far_side(goals if top else prev)
                        via = {s: gh.move_via(prev[s], goals[s], s, ptop, top, far) for s in gh.SIDES}
                        for i in range(1, 16):
                            mid = {s: anatomy.path_goal(prev[s], goals[s], via[s], i / 16) for s in gh.SIDES}
                            self.assertGreater(gh.hands_gap(mid), 0.03, (tid, posture, text, i))
                        n += 1
                    prev, ptop = (goals if len(goals) == 2 else None), top
        self.assertGreater(n, 10)

    def test_stretched_crossing_has_the_higher_hand_in_front(self):
        sh = next(s for s in rs.SHOTS if s["id"] == "both_cross_right_first_2")
        k = next(i for i, tg in enumerate(sh["targets"]) if gh.crossed(tg))
        says = [x[1] for x in sh["script"] if x[0] == "say"]
        st = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"], cues=says, cue=k,
                  targets=sh["targets"][k], staged=True)
        top = gh.crossed(st["targets"])
        self.assertEqual(top, "right")
        for posture in ("sitting", "standing"):
            g = gh.goal_pair(st, posture)
            self.assertLess(gh.norm(gh.palm_of(g["right"], "right")), gh.norm(gh.palm_of(g["left"], "left")) - 0.04)

    def test_group_14_shows_the_pinch(self):
        sh = next(s for s in rs.SHOTS if s["id"] == "both_sweep_use_1")
        for text, tg, st in steps(sh):
            if "Pinch" in text:
                for side in tg:
                    self.assertEqual(gh.goal_for(st, side, "sitting").shape, "pinch", text)
                return
        self.fail("no pinch step")


class ArmScale(unittest.TestCase):
    """Trolli (Dec 20): crossed with the arms stretched, his hands stayed further out than the ghost's. The generic arm
    is a short one; a person's height scales it (ghost.set_arm_scale)."""

    def tearDown(self):
        gh.set_arm_scale(1.0)

    def test_height_to_scale(self):
        self.assertEqual(gh.arm_scale_for_height(None), 1.0)
        self.assertEqual(gh.arm_scale_for_height("x"), 1.0)
        self.assertEqual(gh.arm_scale_for_height(3.0), 1.0)
        self.assertAlmostEqual(gh.arm_scale_for_height(1.63), 1.0)
        self.assertAlmostEqual(gh.arm_scale_for_height(1.80), 1.80 / 1.63)
        self.assertEqual(gh.arm_scale_for_height(2.1), gh.ARM_SCALE_RANGE[1])
        self.assertEqual(gh.arm_scale_for_height(1.3), gh.ARM_SCALE_RANGE[0])

    def test_scale_moves_every_cap_and_the_arm(self):
        gh.set_arm_scale(1.1)
        self.assertAlmostEqual(gh.REACH_M, 0.57 * 1.1)
        self.assertAlmostEqual(anatomy.UPPER_M + anatomy.FORE_M, 0.56 * 1.1)
        far = gh.within_reach((0.18, -0.1, -1.0))
        self.assertAlmostEqual(gh.dist(far, gh.SHOULDER), 0.57 * 1.1, places=6)
        gh.set_arm_scale(1.0)
        self.assertAlmostEqual(gh.REACH_M, 0.57)
        self.assertAlmostEqual(anatomy.UPPER_M, 0.31)

    def test_every_staged_pose_fits_short_and_long_arms(self):
        for k in (0.88, 1.15):
            gh.set_arm_scale(k)
            n = 0
            for g, posture, tid in STAGED:
                for sh in parts_of(tid):
                    for text, tg, st in steps(sh):
                        for side in tg:
                            goal = gh.goal_for(st, side, posture, handrec.App.said(st))
                            self.assertTrue(anatomy.check(goal, side)["ok"], (k, tid, posture, text, side))
                            n += 1
            self.assertGreater(n, 500)

    def test_stretched_crossing_stays_out(self):
        sh = next(s for s in rs.SHOTS if s["id"] == "both_cross_right_first_2")
        k = next(i for i, tg in enumerate(sh["targets"]) if gh.crossed(tg))
        says = [x[1] for x in sh["script"] if x[0] == "say"]
        st = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"], cues=says, cue=k,
                  targets=sh["targets"][k], staged=True)
        before = dict(st, cue=k - 1, targets=sh["targets"][k - 1])
        self.assertTrue(gh.stretched(st["targets"]))
        gh.set_arm_scale(1.1)
        for posture in ("sitting", "standing"):
            top = gh.crossed(st["targets"])
            other = "left" if top == "right" else "right"
            p = {s: gh.norm(gh.palm_of(gh.goal_for(st, s, posture), s)) for s in gh.SIDES}
            q = gh.norm(gh.palm_of(gh.goal_for(before, top, posture), top))
            self.assertGreater(p[other], q - 0.07, posture)                  # crossing keeps the arms out
            # stretched, the higher hand lies on the lower one: from the eyes it is in front (Trolli, Dec 20)
            self.assertAlmostEqual(p[other] - p[top], gh.CROSS_STRETCH_DEPTH_M, delta=0.02)


class FastMoves(unittest.TestCase):
    """Trolli (Dec 19): a group of fast movements the ghost hands show at a steady pace (moves.py, panel 'path')."""

    def all_paths(self):
        for name in moves.MOVES:
            for posture in ("sitting", "standing"):
                for side, (period, shape, frame, goals) in moves.paths(name, posture).items():
                    yield name, posture, side, period, shape, frame, goals

    def test_every_keyframe_and_segment_is_possible(self):
        n = 0
        for name, posture, side, period, shape, frame, goals in self.all_paths():
            for i, g in enumerate(goals):
                self.assertTrue(anatomy.check(g, side)["comfy"], (name, posture, side, i))
                c = anatomy.move_check(g, goals[(i + 1) % len(goals)], side)        # the loop closes on itself
                self.assertTrue(c["ok"], (name, posture, side, i, c))
                n += 1
        self.assertGreater(n, 100)

    def test_fast_but_followable(self):
        for name, posture, side, period, shape, frame, goals in self.all_paths():
            palms = [gh.palm_of(g, side) for g in goals]
            length = sum(gh.dist(palms[i], palms[(i + 1) % len(palms)]) for i in range(len(palms)))
            self.assertGreater(length / period, 0.25, (name, posture))           # m/s: clearly faster than the takes
            self.assertLess(length / period, 1.0, (name, posture))
            self.assertGreaterEqual(period, 0.5)

    def test_wall_moves_touch_the_wall_with_the_index_pointing_at_it(self):
        wall_z = gh.SHOULDER[2] - moves.WALL_M
        for name, posture, side, period, shape, frame, goals in self.all_paths():
            if not moves.MOVES[name].get("wall"):
                continue
            self.assertEqual((posture, shape), ("standing", "point"))
            for g in goals:
                self.assertAlmostEqual(gh.world_joints(g, side)[moves.INDEX_TIP][2], wall_z, delta=0.005)
                f = gh.fingers_dir(g.rot if side == "right" else gh.mirror_rot(g.rot))
                self.assertLess(f[2], -0.85, name)                                   # fingers towards the wall (< 32 deg off)
            for i, g in enumerate(goals):                                            # never through the wall
                for k in range(1, 8):
                    mid = anatomy.path_goal(g, goals[(i + 1) % len(goals)], None, k / 8)
                    self.assertGreater(gh.world_joints(mid, side)[moves.INDEX_TIP][2], wall_z - 0.01, name)
        self.assertEqual(moves.paths("wall_circle_right", "sitting"), {})           # standing only

    def test_both_hands_keep_step_and_punches_take_turns(self):
        p = moves.paths("punch_both", "sitting")
        self.assertEqual(p["left"][0], p["right"][0])
        r0, l0 = gh.palm_of(p["right"][3][0], "right"), gh.palm_of(p["left"][3][0], "left")
        self.assertGreater(gh.norm(l0) - gh.norm(r0), 0.1)                          # left starts out, right in
        w = moves.paths("wave_up_both", "standing")
        self.assertEqual(w["left"][0], w["right"][0])

    def test_tempo(self):
        base = moves.paths("circles_both", "sitting")["right"][0]
        self.assertAlmostEqual(moves.paths("circles_both", "sitting", 2.0)["right"][0], round(base / 1.5, 3))   # capped
        self.assertAlmostEqual(moves.paths("circles_both", "sitting", 0.5)["right"][0], base * 2)

    def test_panel_lines(self):
        for name, posture, side, period, shape, frame, goals in self.all_paths():
            t = moves.path_line(side, period, shape, frame, goals).split()
            self.assertEqual(t[:3], ["ghost", "L" if side == "left" else "R", "path"])
            n = int(t[6])
            self.assertTrue(2 <= n <= 24)
            self.assertEqual(len(t), 7 + 7 * n)
            self.assertIn(shape, gh.SHAPE_NAMES)

    def test_ghost_sends_a_loop_once_then_goes_back_to_goals(self):
        sent = []
        g = gh.Ghost(sent.append, lambda: "standing")
        g.on()
        g.update(dict(shot="x", phase="recording", move="wave_up_right", targets={}))
        self.assertEqual(len(sent), 2)
        self.assertTrue(sent[1].startswith("ghost R path 0.8 open v 2 "))
        g.update(dict(shot="x", phase="recording", move="wave_up_right", targets={}))
        self.assertEqual(len(sent), 2)                                               # no repeat
        g.update(dict(shot="x", phase="recording", move="wave_up_both", targets={}))
        self.assertEqual([s.split()[:3] for s in sent[2:]], [["ghost", "L", "path"], ["ghost", "R", "path"]])
        g.update(dict(shot="x", phase="recording", move="wall_circle_left", targets={}))
        self.assertEqual(sent[-2].split()[:3], ["ghost", "L", "path"])
        self.assertEqual(sent[-1], "ghost R hide")
        sh = next(s for s in rs.SHOTS if s["id"].startswith("both_cross"))
        g.update(dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction="Palms facing you.",
                      cues=["Palms facing you."], cue=0, targets={"left": [0.33, 0.5], "right": [0.67, 0.5]}, staged=True))
        lines = sent[-2:]
        self.assertTrue(all(re.match(r"ghost [LR] [0-9.]+ open v( -?[0-9.]+){7}$", l) for l in lines), lines)   # a glide, no via


class Crossing(unittest.TestCase):
    """Trolli (Dec 19): crossed, the higher hand is further out and the lower one closer to the body, and a hand
    crosses by sweeping out and across, not through the other hand."""
    TG = {"left": [0.67, 0.42], "right": [0.33, 0.58]}            # left hand higher, crossed over
    UN = {"left": [0.33, 0.5], "right": [0.67, 0.5]}

    def st(self, tg, text="Cross your hands. Palms facing you. Left hand higher."):
        sh = next(s for s in rs.SHOTS if s["id"].startswith("both_cross"))
        return dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=text, cues=[text], cue=0,
                    targets=tg, staged=True)

    def test_higher_hand_is_further_out(self):
        self.assertEqual(gh.crossed(self.TG), "left")
        self.assertIsNone(gh.crossed(self.UN))
        l, r = [gh.palm_of(gh.goal_for(self.st(self.TG), s), s) for s in gh.SIDES]
        self.assertGreater(gh.norm(l) - gh.norm(r), 0.08)
        self.assertGreater(l[1], r[1])                                                # and higher

    def test_crossing_sweeps_out_and_around(self):
        a = {s: gh.goal_for(self.st(self.UN, "Hold still."), s) for s in gh.SIDES}
        b = {s: gh.goal_for(self.st(self.TG), s) for s in gh.SIDES}
        via = {s: gh.move_via(a[s], b[s], s, None, "left") for s in gh.SIDES}
        self.assertIsNotNone(via["left"])
        self.assertIsNotNone(via["right"])
        mid_l = gh.palm_of(via["left"], "left")
        straight = gh.mul(gh.add(gh.palm_of(a["left"], "left"), gh.palm_of(b["left"], "left")), 0.5)
        self.assertGreater(gh.norm(mid_l), gh.norm(straight) + 0.02)                  # bows out (as far as it reaches)
        gap = min(gh.dist(gh.palm_of(anatomy.path_goal(a["left"], b["left"], via["left"], i / 20), "left"),
                          gh.palm_of(anatomy.path_goal(a["right"], b["right"], via["right"], i / 20), "right"))
                  for i in range(21))
        straight = min(gh.dist(gh.palm_of(anatomy.path_goal(a["left"], b["left"], None, i / 20), "left"),
                               gh.palm_of(anatomy.path_goal(a["right"], b["right"], None, i / 20), "right"))
                       for i in range(21))
        self.assertGreater(gap, 0.09)                                                 # they pass each other
        self.assertGreater(gap, straight + 0.03)
        for s in gh.SIDES:                                                            # and the sweep is reachable
            self.assertTrue(anatomy.move_check(a[s], b[s], s, via[s])["ok"], s)

    def test_lines_carry_the_via(self):
        sent = []
        g = gh.Ghost(sent.append)
        g.on()
        g.update(self.st(self.UN, "Hold still."))
        n = len(sent)
        g.update(self.st(self.TG))
        self.assertTrue(all(" via " in x for x in sent[n:]), sent[n:])
        self.assertTrue(all(len(x.split()) == 20 for x in sent[n:]))
