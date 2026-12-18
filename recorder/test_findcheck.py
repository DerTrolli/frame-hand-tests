"""findcheck.py: the recorder's live hand check feed (fht_findcheck helper, seen.json, upper-camera insets)."""
import json, os, shutil, stat, sys, tempfile, threading, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import findcheck as fc  # noqa: E402
import record_shots as rs  # noqa: E402

# A stand-in for fht_findcheck speaking its protocol (finder thread, PR 16 3d307c1): one box per frame, its left edge
# at the frame's first byte, side right, gate 1; camera "die" makes it exit.
FAKE = r'''#!/usr/bin/env python3
import sys
out, inp = sys.stdout, sys.stdin.buffer
out.write("ready 384 0.40 fake.onnx\n"); out.flush()
while True:
    head = inp.readline()
    if not head:
        sys.exit(0)
    p = head.split()
    cam, w, h = p[1].decode(), int(p[2]), int(p[3])
    img = inp.read(w * h)
    if cam == "die":
        sys.exit(2)
    out.write("boxes %s 1 %d 10 %d 50 0.9 0.95 1 3.5\n" % (cam, img[0], img[0] + 40)); out.flush()
'''


def write_exe(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
    return path


class Parse(unittest.TestCase):
    def test_boxes_line(self):
        cam, boxes, ms = fc.parse_boxes("boxes slam_left 2 1 2 3 4 0.9 0.1 1 5 6 7 8 0.5 0.5 2 12.5")
        self.assertEqual((cam, ms, len(boxes)), ("slam_left", 12.5, 2))
        self.assertEqual(boxes[0], dict(x0=1, y0=2, x1=3, y1=4, score=0.9, p_right=0.1, gate=1))
        self.assertEqual(boxes[1]["gate"], 2)
        self.assertEqual(fc.parse_boxes("boxes c 0 4.0"), ("c", [], 4.0))

    def test_bad_lines(self):
        for bad in ("", "error model", "boxes c 1 1 2 3", "boxes c x 1", "boxes c 1 1 2 3 4 5 6 7"):
            self.assertIsNone(fc.parse_boxes(bad), bad)


class HelperProcess(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.exe = write_exe(os.path.join(self.td, "fht_findcheck"), FAKE)
        self.logs = []

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def test_asks_and_reads_boxes(self):
        h = fc.Helper(self.exe, log=self.logs.append)
        self.assertTrue(h.ok)
        self.assertIn("ready 384", self.logs[0])
        boxes, ms = h.ask("slam_left", 4, 2, bytes([7] * 8), t=1.0)
        self.assertEqual((boxes[0]["x0"], boxes[0]["gate"], ms), (7, 1, 3.5))
        h.close()
        self.assertFalse(h.ok)

    def test_a_dying_helper_switches_the_check_off(self):
        h = fc.Helper(self.exe, log=self.logs.append)
        self.assertIsNone(h.ask("die", 2, 2, bytes(4)))
        self.assertFalse(h.ok)
        self.assertIsNone(h.ask("slam_left", 2, 2, bytes(4)))
        self.assertTrue(any("live check off" in s for s in self.logs))

    def test_a_helper_that_never_starts(self):
        bad = write_exe(os.path.join(self.td, "bad"), "#!/bin/sh\necho 'error no model'\nexit 1\n")
        h = fc.Helper(bad, log=self.logs.append)
        self.assertFalse(h.ok)

    def test_helper_path(self):
        os.environ["FHT_FINDCHECK"] = self.exe
        try:
            self.assertEqual(fc.helper_path(), self.exe)
            os.environ["FHT_FINDCHECK"] = os.path.join(self.td, "missing")
            self.assertIsNone(fc.helper_path())
        finally:
            del os.environ["FHT_FINDCHECK"]


class Pictures(unittest.TestCase):
    def test_downscale_and_brighten(self):
        w, h = 640, 480
        img = bytes((x // 10) % 60 for y in range(h) for x in range(w))      # dim, like an upper camera
        tw, th, data = fc.downscale(w, h, img)
        self.assertEqual((tw, th, len(data)), (320, 240, 320 * 240))
        self.assertGreater(max(data), 200)

    def test_pgm_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "a.pgm")
            fc.write_pgm(p, 3, 2, b"\x00\x01\x02\x03\x04\x05")
            self.assertEqual(fc.read_pgm(p), (3, 2, b"\x00\x01\x02\x03\x04\x05"))
            self.assertIsNone(fc.read_pgm(os.path.join(td, "none.pgm")))


class WatcherRuns(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.exe = write_exe(os.path.join(self.td, "fht_findcheck"), FAKE)
        self.frames = {0: (8, 4, bytes([20] * 32)), 3: (8, 4, bytes([30] * 32)), 9: (640, 480, bytes(640 * 480))}

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def watcher(self, helper=True):
        h = fc.Helper(self.exe, log=lambda s: None) if helper else None
        return fc.Watcher(lambda n: self.frames.get(n), {"slam_left": "0", "slam_right": "3"},
                          {"upper_left": "9"}, self.td, helper=h)

    def test_one_round_writes_seen_json(self):
        w = self.watcher()
        w.look_once()
        seen = json.load(open(os.path.join(self.td, "seen.json")))
        self.assertEqual(seen["round"], 1)
        self.assertEqual(seen["cams"]["slam_left"]["boxes"][0][:4], [20, 10, 60, 50])
        self.assertEqual(seen["cams"]["slam_right"]["node"], "3")
        self.assertEqual(w.found, 1)
        w.inset_once(["upper_left"])
        self.assertEqual(fc.read_pgm(os.path.join(self.td, "inset_upper_left.pgm"))[:2], (320, 240))
        w.close()
        self.assertFalse(any(f == "seen.json" or f.startswith("inset_") for f in os.listdir(self.td)))   # live only

    def test_thread_follows_set(self):
        w = self.watcher()
        w.start()
        try:
            time.sleep(0.2)
            self.assertFalse(os.path.exists(os.path.join(self.td, "seen.json")))      # nothing asked: nothing looked at
            w.set(check=True, inset=["upper_left", "upper_right"])
            self.assertEqual(w.inset, ["upper_left"])                                 # only cameras it has
            w.set(check=True, inset=["slam_left"])                                    # hands below the view
            self.assertEqual(w.inset, ["slam_left"])
            w.set(check=True, inset=["upper_left"])
            t0 = time.time()
            while w.rounds < 2 and time.time() - t0 < 5:
                time.sleep(0.05)
            self.assertGreaterEqual(w.rounds, 2)
            self.assertTrue(os.path.exists(os.path.join(self.td, "inset_upper_left.pgm")))
        finally:
            w.close()
        self.assertFalse(w.is_alive())

    def test_no_helper_means_no_check_but_insets_work(self):
        w = self.watcher(helper=False)
        w.set(check=True, inset=["upper_left"])
        self.assertFalse(w.check)
        self.assertEqual(w.inset, ["upper_left"])


class RecorderHook(unittest.TestCase):
    """Session.live_update: the check runs while dots show; the inset while a dot is above the view."""

    class FakeLive:
        upper = {"upper_left": "9", "upper_right": "13"}

        def set(self, check=False, inset=()):
            self.got = (check, list(inset))

    def test_phases_and_above(self):
        s = rs.Session.__new__(rs.Session)
        s.live = self.FakeLive()
        s.live_update(dict(phase="recording", targets={"right": [0.5, 0.5]}))
        self.assertEqual(s.live.got, (True, []))
        s.live_update(dict(phase="recording", targets={"right": [0.5, -0.2]}))
        self.assertEqual(s.live.got, (True, ["upper_left", "upper_right"]))
        s.live.lower = {"slam_left": "0", "slam_right": "3"}
        s.live_update(dict(phase="recording", targets={"right": [0.5, 1.3]}))
        self.assertEqual(s.live.got, (True, ["slam_left", "slam_right"]))
        s.live_update(dict(phase="saving", targets={"right": [0.5, -0.2]}))
        self.assertEqual(s.live.got, (False, []))
        s.live_update(dict(phase="recording", targets=None))
        self.assertEqual(s.live.got, (False, []))

    def test_start_live_check_without_helper(self):
        class Recv:
            def snapshot(self, n):
                return None
        os.environ["FHT_FINDCHECK"] = "/nonexistent"
        with tempfile.TemporaryDirectory() as td:
            try:
                w = rs.start_live_check(td, Recv(), {"0": "slam_left", "3": "slam_right", "9": "upper_left"})
                self.assertIsNone(w.helper)
                self.assertEqual(w.upper, {"upper_left": "9"})
                self.assertEqual(w.lower, {"slam_left": "0", "slam_right": "3"})
                w.close()
            finally:
                del os.environ["FHT_FINDCHECK"]


if __name__ == "__main__":
    unittest.main()
