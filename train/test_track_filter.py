import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import track_filter as tf


class T(unittest.TestCase):
    def test_motion_bridges_a_missed_detection(self):
        pos = [0, 1, 2, 4, 5]                                  # position 3 missed: 6 original frames, hand 1 width per 3 frames
        fr = [[[100 + 50 * p, 100, 150 + 50 * p, 150, 0.5]] for p in pos]
        idx = [3 * p for p in pos]
        self.assertEqual(len(tf.link2(fr, idx, motion=True)), 1)
        self.assertGreater(len(tf.link2(fr, idx, motion=False)), 1)

    def test_fuse_makes_one_box_and_keeps_far_box(self):
        out = tf.fuse([[10, 10, 50, 50, 0.5], [12, 12, 70, 70, 0.4], [200, 200, 240, 240, 0.3]])
        self.assertEqual(len(out), 2); self.assertEqual(out[0][4], 0.5)

    def test_order_of_scores_does_not_decide(self):
        a = [[[10, 10, 50, 50, 0.50], [200, 10, 240, 50, 0.49]], [[14, 10, 54, 50, 0.48], [196, 10, 236, 50, 0.52]]]
        t = tf.link2(a, [0, 3])
        self.assertEqual(sorted(len(x) for x in t), [2, 2])   # each hand continues its own track, whatever scores

    def test_two_hands_crossing_keep_their_tracks(self):
        fr = [[[100 + 30 * i, 100, 150 + 30 * i, 150, 0.5], [400 - 30 * i, 100, 450 - 30 * i, 150, 0.5]] for i in range(10)]
        t = tf.link2(fr, [3 * i for i in range(10)])
        self.assertEqual(sorted(len(x) for x in t), [10, 10])
        xs = sorted(x[0][1][0] for x in t); self.assertEqual(xs, [100, 400])
        for x in t:                                              # a track never jumps to the other hand
            self.assertTrue(all(abs(b[1][0] - a[1][0]) <= 40 for a, b in zip(x, x[1:])))


if __name__ == "__main__":
    unittest.main()


class Replay(unittest.TestCase):
    def test_diag_eye_score(self):
        import csv, json, tempfile, io, contextlib
        import numpy as np
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "shrink"))
        import filter_v2_replay as fr
        with tempfile.TemporaryDirectory() as d:
            ses, take = "20261220_x_S", "g17_fast"; w, h, n = 128, 96, 40
            tdir = f"{d}/raw/{ses}/{take}"; os.makedirs(tdir)
            open(f"{tdir}/cam3.raw", "wb").write(np.random.default_rng(0).integers(0, 255, (n, h, w), dtype=np.uint8).tobytes())
            with open(f"{tdir}/frames.csv", "w", newline="") as fh:
                wr = csv.writer(fh); wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
                [wr.writerow(["3", i, i, w, h, i * w * h]) for i in range(n)]
            def arm(name, frames, jitter):
                os.makedirs(f"{d}/{name}/{ses}")
                with open(f"{d}/{name}/{ses}/{take}.jsonl", "w") as f:
                    for i in frames:
                        box = [20 + i, 20, 60 + i, 60, 0.5]; wide = [20 + i - 8, 20 - 8, 60 + i + 8, 60 + 8, 0.5 + jitter]   # hand and hand+wrist
                        keep = wide if jitter else box                                        # old filter follows the top-scored one
                        f.write(json.dumps(dict(node="3", role="slam_left", frame=i, boxes=[dict(box=keep[:4], role="hand", score=keep[4])], raw=[box, wide])) + "\n")
                json.dump([dict(session=ses, take=take, hands={"right": "c"})], open(f"{d}/{name}/summary.json", "w"))
                return f"{d}/{name}"
            C = arm("C", range(0, n, 2), 0); R2 = arm("R2", range(0, n, 2), 0); R3 = arm("R3", range(0, n, 3), 0); P = arm("P", range(0, n, 3), 0.1)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                fr.main(["diag", f"C={C}", f"R2={R2}", f"R3={R3}", f"P={P}", "--min-cover", "0.15"])
            self.assertIn("STABILITY:", buf.getvalue()); self.assertIn("fuse_motion", buf.getvalue())
            out = f"{d}/eye"
            with contextlib.redirect_stdout(buf):
                self.assertEqual(fr.main(["eye", f"R3={R3}", "--raw", f"{d}/raw", "--variant", "fuse", "--out", out, "--n", "8"]), 0)
            self.assertTrue(os.path.exists(f"{out}/judge.tsv"))
            lines = open(f"{out}/judge.tsv").read().splitlines()
            open(f"{out}/judge.tsv", "w").write("\n".join(lines[:1] + [l + "B" for l in lines[1:]]) + "\n")
            with contextlib.redirect_stdout(buf):
                self.assertEqual(fr.main(["score", f"{out}/judge.tsv"]), 0)
            self.assertIn("EYE CHECK PASS", buf.getvalue())


class PerFrame(unittest.TestCase):
    def test_threshold_and_count(self):
        raw = [[[10, 10, 50, 50, 0.6], [12, 12, 70, 70, 0.4], [200, 10, 240, 50, 0.5]], [[10, 10, 50, 50, 0.2]], [[10, 10, 50, 50, 0.9]]]
        one = tf.perframe(raw, 1, 0.3)
        self.assertEqual([len(x) for x in one], [1, 0, 1])            # frame 1: best score 0.2 < 0.3: no label
        two = tf.perframe(raw, 2, 0.3)
        self.assertEqual([len(x) for x in two], [2, 0, 0])            # frame 2 has only one hand box: left out, not labelled with one
        self.assertEqual(tf.perframe(raw, 0, 0.0), [[], [], []])      # a take without hands gets no hand boxes here
