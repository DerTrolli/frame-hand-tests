"""handcheck.py: the app's half of the live hand check (ghost goal vs finder boxes, 2D) and the top-camera inset."""
import json, os, shutil, sys, tempfile, time, unittest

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

    def box_at(self, u, v, p_right=0.95, gate=1):
        return [u - 60, v - 60, u + 60, v + 60, 0.9, p_right, gate]

    def test_a_box_where_the_ghost_is_turns_green(self):
        u, v = self.uv
        self.assertTrue(self.hc.feed(self.st, self.seen([self.box_at(u + 30, v - 20)]), now=NOW))
        self.assertEqual(self.hc.ok, {"right": True})

    def test_far_away_new_or_still_boxes_and_wrong_side_do_not(self):
        u, v = self.uv
        for b in (self.box_at(u + 400, v), self.box_at(u, v, gate=0), self.box_at(u, v, gate=2),
                  self.box_at(u, v, p_right=0.05)):
            hc = hck.HandCheck(self.td, calib=self.hc.calib)
            hc.feed(self.st, self.seen([b]), now=NOW)
            self.assertEqual(hc.ok, {"right": False}, b)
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

    def test_inset_for_hands_above_the_head(self):
        sh = next(x for x in rs.SHOTS if x["id"] == "both_hands_up_1")
        st = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"],
                  cues=[c["text"] for c in sh["cues"]], cue=2, targets=sh["targets"][2])
        self.assertTrue(all(t[1] < 0 for t in st["targets"].values()))
        self.assertIsNone(self.hc.inset(self.st))           # nothing above: no picture
        for cam in ("upper_left", "upper_right"):
            findcheck.write_pgm(os.path.join(self.td, f"inset_{cam}.pgm"),
                                *findcheck.downscale(640, 480, bytes(640 * 480)))
        cam, (w, h, _), pts = self.hc.inset(st, said=handrec.App.said(st))
        self.assertIn(cam, ("upper_left", "upper_right"))
        self.assertEqual((w, h), (213, 160))
        self.assertEqual(set(pts), {"left", "right"})
        for u, v in pts.values():
            self.assertTrue(0 <= u < w and 0 <= v < h)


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
                res = replay_check.replay(sdir, helper, 0.12, lines.append)
            finally:
                helper.close()
            self.assertEqual(len(res), 1)
            self.assertTrue(any(k in res[0] for k in ("left", "right")))
            self.assertIn("quick_palms_1", lines[0])


if __name__ == "__main__":
    unittest.main()
