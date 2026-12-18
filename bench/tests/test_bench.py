#!/usr/bin/env python3
"""Bench tests: curl classifier unit tests + fht_replay end to end on a fake session. Run: python3 tests/test_bench.py"""
import csv, json, math, os, subprocess, sys, tempfile, unittest, warnings
warnings.simplefilter("ignore")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import score  # noqa: E402
import gen_fake_session  # noqa: E402

REPLAY = os.environ.get("FHT_REPLAY", os.path.join(ROOT, "build", "fht_replay"))
MODELS = os.environ.get("FHT_MODELS", os.path.join(ROOT, "..", ".cache", "models"))


def make_hand(curl_deg=(0, 0, 0, 0), thumb_out=True):
    """26 joints in meters, hand pointing -z, palm toward -y. curl_deg: per-finger bend at each of 3 joints (index..pinky)."""
    J = [(0.0, 0.0, 0.0)] * 26
    J = list(J)
    J[1] = (0, 0, 0)       # wrist
    J[0] = (0, 0, -0.04)   # palm
    xs = {"index": -0.03, "middle": -0.01, "ring": 0.01, "pinky": 0.03}
    for i, f in enumerate(("index", "middle", "ring", "pinky")):
        c = score.CHAINS[f]
        x = xs[f]
        pos = [0, 0, 0]
        pts = [(x, 0, -0.02)]                        # metacarpal base
        pos = [x, 0, -0.02]
        direction = (0.0, 0.0, -1.0)
        lens = [0.045, 0.04, 0.025, 0.02]            # mc->prox, prox->int, int->dist, dist->tip
        bend = [0, curl_deg[i], curl_deg[i], curl_deg[i]]  # bend before each bone after the first
        ang = 0.0
        pts = [tuple(pos)]
        for b in range(4):
            ang += math.radians(bend[b])
            d = (0.0, math.sin(ang), -math.cos(ang))   # curls toward +y (palm side, we call it +y here)
            pos = [pos[0] + d[0] * lens[b], pos[1] + d[1] * lens[b], pos[2] + d[2] * lens[b]]
            pts.append(tuple(pos))
        for k, j in enumerate(c):
            J[j] = pts[k]
    # thumb: mc, prox, dist, tip
    if thumb_out:
        J[2], J[3], J[4], J[5] = (-0.02, 0, -0.01), (-0.04, 0, -0.03), (-0.06, 0, -0.05), (-0.08, 0, -0.07)
    else:
        J[2], J[3], J[4], J[5] = (-0.02, 0, -0.01), (-0.025, 0.01, -0.035), (-0.02, 0.015, -0.05), (-0.01, 0.015, -0.06)
    return J


class Curl(unittest.TestCase):
    def test_straight_is_up(self):
        h = make_hand((0, 0, 0, 0), True)
        for f in score.CHAINS:
            self.assertLess(score.finger_flexion_deg(h, f), 5)
        self.assertEqual(set(score.classify_fingers(h).values()), {"up"})

    def test_fist_is_down(self):
        h = make_hand((75, 75, 75, 75), False)
        for f in score.CHAINS:
            self.assertGreater(score.finger_flexion_deg(h, f), 200)
        self.assertEqual(set(score.classify_fingers(h).values()), {"down"})

    def test_mixed_only_middle_up(self):
        h = make_hand((75, 0, 75, 75), False)
        c = score.classify_fingers(h)
        self.assertEqual(c, dict(thumb="down", index="down", middle="up", ring="down", pinky="down"))

    def test_slightly_relaxed_still_up(self):
        h = make_hand((10, 10, 10, 10), True)  # 30 deg total
        self.assertEqual(score.classify_fingers(h)["index"], "up")

    def test_confusion_note(self):
        frames = [dict(ts=i * 33_000_000, tracked=True, conf=1.0, joints=make_hand((0, 75, 75, 75), False)) for i in range(10)]
        labels = dict(thumb="down", index="down", middle="up", ring="down", pinky="down")
        r = score.score_side(frames, labels)
        self.assertIsNotNone(r["note"])
        self.assertEqual(r["finger_acc_pct"]["index"], 0.0)
        self.assertEqual(r["finger_acc_pct"]["middle"], 0.0)
        self.assertEqual(r["finger_acc_pct"]["ring"], 100.0)

    def test_jitter_and_ttf(self):
        h = make_hand()
        h2 = [(x + 0.001, y, z) for x, y, z in h]  # 1 mm every frame
        frames = [dict(ts=0, tracked=False, conf=0, joints=h)]
        frames += [dict(ts=(i + 1) * 33_000_000, tracked=True, conf=1, joints=h if i % 2 else h2) for i in range(6)]
        r = score.score_side(frames, None)
        self.assertAlmostEqual(r["time_to_first_track_s"], 0.033, places=3)
        self.assertAlmostEqual(r["jitter_mm"], 1.0, places=3)
        self.assertAlmostEqual(r["tracked_pct"], 600 / 7, places=3)


@unittest.skipUnless(os.path.exists(REPLAY), "fht_replay not built")
class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.session = os.path.join(cls.tmp.name, "session")
        gen_fake_session.write(cls.session, seconds=2.0)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_replay(self, backend):
        conf = os.path.join(self.tmp.name, backend + ".conf")
        open(conf, "w").write(f"backend = {backend}\n")
        out = os.path.join(self.tmp.name, backend + ".csv")
        stats = os.path.join(self.tmp.name, backend + ".json")
        p = subprocess.run([REPLAY, "--session", self.session, "--conf", conf, "--out", out, "--stats", stats,
                            "--models", MODELS], capture_output=True, text=True, timeout=600)
        self.assertEqual(p.returncode, 0, p.stderr)
        return out, json.load(open(stats)), p.stderr

    def check_sets(self, stats):
        self.assertEqual(set(stats["poses"]), {"fake_a", "fake_b"})
        for pid, s in stats["poses"].items():
            self.assertEqual(s["cameras"], 2)
            # 30 scene frames/s per camera -> ~30 sets/s, all full (both cameras in)
            self.assertGreater(s["sets_per_s"], 27, s)
            self.assertLess(s["sets_per_s"], 33, s)
            self.assertGreaterEqual(s["full_sets"], 0.9 * s["sets"], s)
            self.assertAlmostEqual(s["scene"], s["dark"], delta=3)

    def test_umetrack_no_hands(self):
        out, stats, err = self.run_replay("umetrack")
        self.check_sets(stats)
        rows = list(csv.DictReader(open(out)))
        self.assertGreater(len(rows), 100)
        self.assertEqual(sum(r["tracked"] == "1" for r in rows), 0)
        self.assertEqual({r["side"] for r in rows}, {"left", "right"})
        self.assertGreaterEqual(sum(r["ncams"] == "2" for r in rows), 0.9 * len(rows))

    def test_synthetic_tracks_hands(self):
        out, stats, err = self.run_replay("synthetic")
        self.check_sets(stats)
        rows = list(csv.DictReader(open(out)))
        tracked = [r for r in rows if r["tracked"] == "1"]
        self.assertGreater(len(tracked), 0.9 * len(rows))
        self.assertEqual(len(rows[0]), 6 + 78)
        # and the scorer runs on it (labels say all fingers up)
        manifest = json.load(open(os.path.join(self.session, "manifest.json")))
        sc = score.score_session(manifest, score.read_results(out))
        self.assertGreater(sc["fake_a"]["sides"]["right"]["tracked_pct"], 90)
        self.assertIsNotNone(sc["fake_a"]["sides"]["right"]["jitter_mm"])

    def test_score_cli_two_confs(self):
        for b in ("synthetic", "null"):
            open(os.path.join(self.tmp.name, b + ".conf"), "w").write(f"backend = {b}\n")
        od = os.path.join(self.tmp.name, "scores")
        p = subprocess.run([sys.executable, os.path.join(ROOT, "score.py"), "--session", self.session, "--conf",
                            os.path.join(self.tmp.name, "synthetic.conf"), "--conf", os.path.join(self.tmp.name, "null.conf"),
                            "--out-dir", od, "--replay", REPLAY, "--models", MODELS], capture_output=True, text=True, timeout=600)
        self.assertEqual(p.returncode, 0, p.stderr)
        rep = json.load(open(os.path.join(od, "report.json")))
        self.assertEqual(set(rep["confs"]), {"synthetic", "null"})
        self.assertEqual(rep["confs"]["null"]["fake_a"]["sides"]["right"]["tracked_pct"], 0)
        md = open(os.path.join(od, "report.md")).read()
        self.assertIn("| pose | side | synthetic | null |", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
