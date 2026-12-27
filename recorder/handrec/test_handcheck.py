"""handcheck.py: the app's half of the live hand check (ghost goal vs finder boxes, 2D) and the top-camera inset."""
import json
import math, os, shutil, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import findcheck  # noqa: E402
import ghost as gh  # noqa: E402
import handcheck as hck  # noqa: E402
import handrec  # noqa: E402
import record_shots as rs  # noqa: E402

TEST_CALIB = os.path.join(HERE, "testdata", "fake_frame_calib.json")
NOW = 1000.0


def state(targets, since=NOW - 5):
    return dict(shot="t1", phase="recording", hands={k: "cameras" for k in targets}, instruction="Palm facing you.",
                cues=[], cue=None, targets=targets, since=since)


class Check(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        shutil.copy(TEST_CALIB, os.path.join(self.td, "xrservice.json"))
        self.logs = []
        self.hc = hck.HandCheck(self.td, log=self.logs.append,
                                calib=gh.load_calibration(TEST_CALIB, device_config="/nonexistent"))
        self.st = state({"right": [0.5, 0.72]})
        self.uv = gh.project("right", self.st, self.hc.calib, "slam_right")
        self.assertIsNotNone(self.uv)
        self.round = 0

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def seen(self, boxes, cam="slam_right", t=NOW):
        self.round += 1
        return dict(time=t, round=self.round, cams={cam: dict(w=1056, h=1024, boxes=boxes)})

    def box_at(self, u, v, p_right=0.95, gate=1, score=0.9):
        return [u - 60, v - 60, u + 60, v + 60, score, p_right, gate]

    def test_a_box_where_the_ghost_is_turns_green(self):
        u, v = self.uv
        self.assertTrue(self.hc.feed(self.st, self.seen([self.box_at(u + 30, v - 20)]), now=NOW))
        self.assertEqual(self.hc.ok, {"right": True})

    def test_far_away_new_or_still_boxes_and_wrong_side_do_not(self):
        u, v = self.uv
        for b in (self.box_at(u + 400, v), self.box_at(u, v, gate=0, score=0.6), self.box_at(u, v, gate=2, score=0.6),
                  self.box_at(u, v, p_right=0.05)):
            hc = hck.HandCheck(self.td, calib=self.hc.calib)
            hc.feed(self.st, self.seen([b]), now=NOW)
            self.assertEqual(hc.ok, {"right": False}, b)
        hc = hck.HandCheck(self.td, calib=self.hc.calib)      # a first sighting counts when the finder is sure
        hc.feed(self.st, self.seen([self.box_at(u, v, gate=0, score=0.9)]), now=NOW)
        self.assertEqual(hc.ok, {"right": True})
        hc = hck.HandCheck(self.td, calib=self.hc.calib)      # an unsure side counts for either hand
        hc.feed(self.st, self.seen([self.box_at(u, v, p_right=0.5)]), now=NOW)
        self.assertEqual(hc.ok, {"right": True})

    def test_no_judgement_while_gliding_or_on_old_news(self):
        u, v = self.uv
        self.hc.feed(state({"right": [0.5, 0.72]}, since=NOW - 0.5), self.seen([self.box_at(u, v)]), now=NOW)
        self.assertEqual(self.hc.ok, {})
        self.hc.feed(self.st, self.seen([self.box_at(u, v)]), now=NOW)
        self.assertEqual(self.hc.ok, {"right": True})
        self.assertTrue(self.hc.feed(self.st, self.seen([self.box_at(u, v)], t=NOW - 5), now=NOW))
        self.assertEqual(self.hc.ok, {})

    def test_no_judgement_at_the_fisheye_rim(self):
        u, v = self.uv
        old = hck.RIM
        try:
            hck.RIM = 0.01                  # everything counts as rim: the hand can't be judged, not "not there"
            self.assertEqual(self.hc.judge(self.st, self.seen([self.box_at(u, v)])), {})
        finally:
            hck.RIM = old

    def test_green_stays_through_one_miss(self):
        u, v = self.uv
        self.hc.feed(self.st, self.seen([self.box_at(u, v)]), now=NOW)
        self.hc.feed(self.st, self.seen([]), now=NOW)
        self.assertEqual(self.hc.ok, {"right": True})
        self.hc.feed(self.st, self.seen([]), now=NOW)
        self.assertEqual(self.hc.ok, {"right": False})
        self.assertFalse(self.hc.feed(self.st, dict(self.seen([]), round=self.round), now=NOW))   # same round again

    def test_per_take_journal_line(self):
        u, v = self.uv
        self.hc.feed(self.st, self.seen([self.box_at(u, v)]), now=NOW)
        self.hc.feed(self.st, self.seen([]), now=NOW)
        self.hc.feed(dict(self.st, shot="t2"), self.seen([]), now=NOW)
        self.assertIn("hand check: t1 right 1/2", self.logs)

    def test_crossed_hands_trust_no_side(self):
        st = state({"left": [0.7, 0.7], "right": [0.3, 0.7]})
        uv = gh.project("left", st, self.hc.calib, "slam_right") or gh.project("left", st, self.hc.calib, "slam_left")
        cam = "slam_right" if gh.project("left", st, self.hc.calib, "slam_right") else "slam_left"
        self.hc.feed(st, self.seen([self.box_at(*uv, p_right=0.99)], cam=cam), now=NOW)
        self.assertTrue(self.hc.ok.get("left"))

    def test_calibration_from_the_session_folder(self):
        hc = hck.HandCheck(self.td, log=self.logs.append)
        self.assertIn("slam_left", hc.calibration())
        hc = hck.HandCheck(os.path.join(self.td, "none"))
        self.assertIsNone(hc.calibration())

    def test_camera_views_above_and_below(self):
        def st_of(sid, cue):
            sh = next(x for x in rs.SHOTS if x["id"] == sid)
            return dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"],
                        cues=[c["text"] for c in sh["cues"]], cue=cue, targets=sh["targets"][cue])
        self.assertIsNone(self.hc.views(self.st))           # nothing outside the view: no window
        for cam, (w, h) in (("upper_left", (640, 480)), ("upper_right", (640, 480)), ("slam_left", (1280, 1024)),
                            ("slam_right", (1280, 1024))):
            findcheck.write_pgm(os.path.join(self.td, f"inset_{cam}.pgm"), *findcheck.downscale(w, h, bytes(w * h)))
        up = st_of("both_hands_up_1", 2)
        v = self.hc.views(up, said=handrec.App.said(up))
        self.assertEqual(v["where"], "above")
        self.assertEqual([t["cam"] for t in v["tiles"]], ["upper_left", "upper_right"])
        for t in v["tiles"]:
            for x, y in t["dots"].values():
                self.assertTrue(0 <= x < t["w"] and 0 <= y < t["h"])
        low = next((x["id"], k) for x in rs.SHOTS for k, tg in enumerate(x.get("targets") or [])
                   if tg and all(len(p) > 1 and p[1] > 1.0 for p in tg.values()))
        v = self.hc.views(st_of(*low))
        self.assertEqual(v["where"], "below")
        self.assertEqual([t["cam"] for t in v["tiles"]], ["slam_left", "slam_right"])

    def test_dots_follow_the_head(self):
        """Trolli, Dec 19: "if I move my head, the dots have to move too". The panel's head (relative to the ghost's
        anchor) turns the goal's direction and its place in the cameras."""
        st = state({"right": [0.5, 0.72]})
        a0 = self.hc.goal_angles("right", st)
        self.hc.head = hck.head_pose(math.radians(30), 0.0, (0, 0, 0))       # head turned 30 deg left
        a1 = self.hc.goal_angles("right", st)
        self.assertAlmostEqual(a1[0], a0[0] - 30, delta=1.5)
        self.hc.head = hck.head_pose(0.0, math.radians(-40), (0, 0, 0))      # looking down 40 deg
        a2 = self.hc.goal_angles("right", st)
        self.assertGreater(a2[1], a0[1] + 25)                                 # the goal is higher in the view
        self.hc.head = hck.head_pose(0.0, 0.0, (0, 0.2, 0))                  # standing up 20 cm: the goal is lower
        self.assertLess(self.hc.goal_angles("right", st)[1], a0[1] - 5)
        self.hc.head = None
        self.assertEqual(self.hc.goal_angles("right", st), a0)

    def test_side_window_for_hands_past_the_left_or_right(self):
        for cam, (w, h) in (("upper_left", (640, 480)), ("upper_right", (640, 480)), ("slam_left", (1280, 1024)),
                            ("slam_right", (1280, 1024))):
            findcheck.write_pgm(os.path.join(self.td, f"inset_{cam}.pgm"), *findcheck.downscale(w, h, bytes(w * h)))
        st = state({"left": [0.3, 0.6]})
        self.assertIsNone(self.hc.views(st))                                  # in view: no window
        self.hc.head = hck.head_pose(math.radians(-70), 0.0, (0, 0, 0))      # head turned far right: hand off left
        v = self.hc.views(st)
        self.assertEqual(v["where"], "left")
        self.assertEqual([t["cam"] for t in v["tiles"]], ["upper_left", "slam_left"])
        self.hc.head = hck.head_pose(0.0, math.radians(60), (0, 0, 0))       # looking up: the hand is below
        self.assertEqual(self.hc.views(st)["where"], "below")

    def test_hands_out_on_both_sides_get_one_picture_per_side(self):
        """Trolli, Dec 20: left hand out left, right hand out right showed both left pictures, on the left."""
        for cam, (w, h) in (("upper_left", (640, 480)), ("upper_right", (640, 480)), ("slam_left", (1280, 1024)),
                            ("slam_right", (1280, 1024))):
            findcheck.write_pgm(os.path.join(self.td, f"inset_{cam}.pgm"), *findcheck.downscale(w, h, bytes(w * h)))
        v = self.hc.views(state({"left": [-0.2, 0.5], "right": [1.2, 0.5]}))
        self.assertEqual(v["where"], "sides")
        self.assertEqual([t["cam"].split("_")[1] for t in v["tiles"]], ["left", "right"])   # left first = drawn left
        self.assertEqual([t["part"] for t in v["tiles"]], ["left", "right"])
        self.assertEqual([list(t["dots"]) for t in v["tiles"]], [["left"], ["right"]])       # each hand on its side
        self.assertTrue(all(t["cam"].startswith("slam_") for t in v["tiles"]))              # below eye level: lower cams
        app = handrec.App.__new__(handrec.App)
        self.assertLess(app.cams_offset("sides")[0], 0)                                      # under the card
        v = self.hc.views(state({"left": [-0.2, 0.5]}))                                      # one hand out: as before
        self.assertEqual(v["where"], "left")

    def test_turning_puts_the_wearers_up_on_top(self):
        for cam in ("upper_left", "upper_right", "slam_left", "slam_right"):
            ang = self.hc.up_angle(cam)
            c = self.hc.calib[cam]
            R, t = c["head_from_camera"]
            # a point above the camera's view centre (head frame) must land above the centre once turned
            axis = tuple(R[i][2] for i in range(3))                  # the camera's look direction in the head frame
            pos = t
            p0 = tuple(pos[i] + axis[i] for i in range(3))
            p1 = (p0[0], p0[1] + 0.1, p0[2])
            a, b = gh.project_point(p0, self.hc.calib, cam, inside=False), gh.project_point(p1, self.hc.calib, cam, inside=False)
            w, h = c["width"], c["height"]
            turn = hck.Turn(w, h, ang, w, h)
            ta, tb = turn.point(*a), turn.point(*b)
            self.assertLess(tb[1], ta[1], cam)                        # higher up = higher in the picture
            self.assertLess(abs(tb[0] - ta[0]), abs(tb[1] - ta[1]), cam)

    def test_turn_table_matches_turn_point(self):
        w, h, tw, th, ang = 40, 30, 50, 40, 0.7
        turn = hck.Turn(w, h, ang, tw, th)
        u, v = turn.point(10, 12)
        got = turn.table[int(round(v)) * tw + int(round(u))]
        self.assertLessEqual(abs(got % w - 10) + abs(got // w - 12), 2)    # the same pixel, give or take rounding
        self.assertEqual(turn.table[0], w * h)                        # a corner: outside the picture

    def test_turned_picture_fits_whole(self):
        """Dec 18: fingers over the head were cut off; every corner of the turned picture stays in the tile."""
        for ang in (0.0, 0.7, -1.47, 1.41, 2.16, math.pi):
            turn = hck.Turn(320, 240, ang, 530, 400)
            for x, y in ((0, 0), (319, 0), (0, 239), (319, 239)):
                u, v = turn.point(x, y)
                self.assertTrue(-1 <= u <= 530 and -1 <= v <= 400, (ang, x, y, u, v))

    def test_dropped_pixels_are_left_out_and_the_rest_fills_the_tile(self):
        w, h = 40, 30
        drop = bytes(1 if y < 20 else 0 for y in range(h) for x in range(w))     # keep only the bottom third
        turn = hck.Turn(w, h, 0.0, 80, 24, drop)
        kept = [i for i in turn.table if i < w * h]
        self.assertTrue(kept and all(i // w >= 20 for i in kept))
        self.assertGreater(len(kept), 80 * 24 * 0.8)                  # cut to the bottom: it fills the tile (whole: ~13%)
        u, v = turn.point(20, 25)
        self.assertTrue(0 <= u < 80 and 0 <= v < 24)

    def test_window_keeps_only_what_lies_past_the_view(self):
        checked = 0
        for cam, where in (("slam_left", "below"), ("slam_right", "below"), ("upper_left", "above"),
                           ("upper_right", "above")):
            c = self.hc.calib[cam]
            R, t = c["head_from_camera"]
            w, h = 80, 60
            half = 30.0             # the fake calibration's cameras look less far out than the Frame's
            m = hck.seen_part(c, w, h, where, cut=(half, half), step=1)
            pts = [((0.0, 0.0, -2.0), 1)]                                  # straight ahead: seen in the display
            for ax, ay in ((0.0, 0.0), (0.3, 0.0), (-0.3, 0.0), (0.0, 1.0), (0.0, -1.0), (0.0, 2.0), (0.0, -2.0)):
                d = tuple(R[i][2] + ax * R[i][0] + ay * R[i][1] for i in range(3))
                el = math.degrees(math.asin(d[1] / math.sqrt(sum(x * x for x in d))))
                past = el < -half - 2 if where == "below" else el > half + 2
                inside = abs(el) < half - 2
                if past or inside:
                    pts.append((tuple(t[i] + d[i] for i in range(3)), 0 if past else 1))
            for p, want in pts:
                uv = gh.project_point(p, self.hc.calib, cam)
                if uv is None:
                    continue
                x, y = int(uv[0] * w / c["width"]), int(uv[1] * h / c["height"])
                self.assertEqual(m[y * w + x], want, (cam, p))
                checked += want == 0
        self.assertGreater(checked, 3)                                # kept points were really looked at
        for c in self.hc.calib.values():
            u, v = gh.kb4_project(c["kb"], hck.kb4_unproject(c["kb"], 400.0, 300.0))
            self.assertAlmostEqual(u, 400.0, 3)
            self.assertAlmostEqual(v, 300.0, 3)

class InTheApp(unittest.TestCase):
    """App.live_tick: seen.json -> green dot state, the ghost's "ok" verb on a change, never an error into the run."""

    @classmethod
    def setUpClass(cls):
        import test_handrec as th
        th.setUpModule()
        cls.th = th

    @classmethod
    def tearDownClass(cls):
        cls.th.tearDownModule()

    def test_live_tick(self):
        with tempfile.TemporaryDirectory() as td:
            shutil.copy(TEST_CALIB, os.path.join(td, "xrservice.json"))
            os.environ["HANDREC_RUNTIME"] = td
            app = handrec.App(handrec.Assets(self.th.ASSETS), handrec.FakePanel(), td, voice=False,
                              settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                              tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            self.assertFalse(app.live_tick())                   # the check is off: nothing
            app.hc = hck.HandCheck(td, log=lambda s: None)
            sh = next(x for x in rs.SHOTS if x["id"] == "quick_palms_1")
            app.card_state = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"],
                                  cues=[c["text"] for c in sh["cues"]], cue=1, targets=sh["targets"][1],
                                  since=time.time() - 5)
            gs = app.guide_state(app.card_state)
            eff = dict(gs, targets=app.view_targets(gs))
            said = app.said(gs)
            seen = dict(time=time.time(), round=1, cams={})
            for side in eff["targets"]:
                for cam in ("slam_left", "slam_right"):
                    uv = gh.project(side, eff, app.hc.calibration(), cam, said=said)
                    if uv:
                        c = seen["cams"].setdefault(cam, dict(w=1280, h=1024, boxes=[]))
                        c["boxes"].append([uv[0] - 50, uv[1] - 50, uv[0] + 50, uv[1] + 50, 0.9,
                                           0.95 if side == "right" else 0.05, 1])
            with open(os.path.join(td, "seen.json"), "w") as f:
                json.dump(seen, f)

            class G:
                active = True
            app.ghost = G()
            self.assertTrue(app.live_tick())
            self.assertEqual(app.hc.ok, {s: True for s in eff["targets"]})
            self.assertIn("ghost R ok 1", app.panel.sent)
            tile = dict(cam="upper_left", w=32, h=24, grey=bytes(32 * 24), angle=0.5, dots={"left": (10.0, 5.0)},
                        boxes=[])
            app.show_cams(dict(where="above", tiles=[tile]), {"left": True})
            line = app.panel.sent[-1].split()
            self.assertEqual(line[0], "cams")
            self.assertGreater(float(line[2]), 0.4)              # above the card
            app.show_cams(dict(where="above", tiles=[tile]), {"left": True})
            self.assertEqual(app.panel.sent[-1].split()[0], "cams")
            n = len(app.panel.sent)
            app.show_cams(dict(where="above", tiles=[tile]), {"left": True})
            self.assertEqual(len(app.panel.sent), n)              # the same picture: nothing sent
            app.show_cams(dict(where="below", tiles=[dict(tile, cam="slam_right")]), {})
            self.assertLess(float(app.panel.sent[-1].split()[2]), -0.4)   # below the card
            app.show_cams(None, {})
            self.assertEqual(app.panel.sent[-1], "cams-hide")
            app.hc.read_seen = lambda: 1 / 0                    # a broken check switches itself off
            app.live_tick()
            self.assertIsNone(app.hc)
            os.environ.pop("HANDREC_RUNTIME", None)



class Replay(unittest.TestCase):
    """replay_check.py runs end to end on a made-up session (the PC runs it on real ones)."""

    def test_made_up_session(self):
        import replay_check
        sys.path.insert(0, os.path.dirname(HERE))
        import test_findcheck
        with tempfile.TemporaryDirectory() as td:
            sdir = os.path.join(td, "s")
            tdir = os.path.join(sdir, "quick_palms_1")
            os.makedirs(tdir)
            shutil.copy(TEST_CALIB, os.path.join(sdir, "xrservice.json"))
            sh = next(x for x in rs.SHOTS if x["id"] == "quick_palms_1")
            cues = [[2.0 * k, c["text"]] for k, c in enumerate(sh["cues"])]
            json.dump(dict(position="sitting", cameras={"0": dict(role="slam_left"), "3": dict(role="slam_right")},
                           poses=[dict(id=sh["id"], extra=dict(cues=cues))]), open(os.path.join(sdir, "manifest.json"), "w"))
            w, h = 64, 32
            with open(os.path.join(tdir, "frames.csv"), "w") as f:
                f.write("node,seq,timestamp_ns,width,height,file_offset\n")
                for node in ("0", "3"):
                    with open(os.path.join(tdir, f"cam{node}.raw"), "wb") as raw:
                        for i in range(60):
                            raw.write(bytes([i % 200]) * (w * h))
                            f.write(f"{node},{i},{int(i * 0.25e9)},{w},{h},{i * w * h}\n")
            exe = test_findcheck.write_exe(os.path.join(td, "fc"), test_findcheck.FAKE)
            helper = findcheck.Helper(exe, log=lambda s: None)
            try:
                lines = []
                res = replay_check.replay(sdir, helper, 0.12, lines.append, sheet_dir=td)
            finally:
                helper.close()
            self.assertEqual(len(res), 1)
            self.assertTrue(any(k in res[0] for k in ("left", "right")))
            self.assertIn("quick_palms_1", lines[0])


if __name__ == "__main__":
    unittest.main()
