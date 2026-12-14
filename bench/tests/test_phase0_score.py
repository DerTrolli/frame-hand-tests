"""phase0_score.py on a tiny made-up session. tests/data/synthetic_palms.txt: UmeFrame's synthetic hands
(make_synthetic_hand) as `side palm_faces_by_umeframe 26x(x y z)`: palm to the eyes, then palm down, per side."""
import csv
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import phase0_score as ps  # noqa: E402

HANDS = {}
for line in open(os.path.join(HERE, "data", "synthetic_palms.txt")):
    f = line.split()
    HANDS.setdefault(f[0], []).append((f[1] == "1", [float(x) for x in f[2:]]))


class Phase0Score(unittest.TestCase):
    def test_palm_sign_matches_umeframe(self):
        for side, hs in HANDS.items():
            for faces, pts in hs:
                self.assertEqual(ps.palm_faces(side, pts), faces, side)

    def test_session(self):
        facing_l = HANDS["left"][0][1]
        facing_r = HANDS["right"][0][1]
        poses = [dict(id="l_alone_back", extra=dict(hands={"left": "away"})),
                 dict(id="r_joins", extra=dict(hands={"left": "cameras", "right": "cameras"}, motion="join", first="left")),
                 dict(id="none", extra=dict(hands={}))]
        with tempfile.TemporaryDirectory() as td:
            json.dump(dict(poses=poses), open(os.path.join(td, "manifest.json"), "w"))
            path = os.path.join(td, "r.csv")
            with open(path, "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["pose_id", "timestamp_ns", "side", "tracked", "confidence", "ncams"] + ["j"] * 78)
                ms = 1_000_000
                for i in range(10):  # back of the left hand, but read as palm-facing in 10/10; 2 frames on the right
                    t = i * 16 * ms
                    if i < 2:
                        w.writerow(["l_alone_back", t, "right", 1, 1, 2] + facing_r)
                        w.writerow(["l_alone_back", t, "left", 0, 0, 0] + [0] * 78)
                    else:
                        w.writerow(["l_alone_back", t, "left", 1, 1, 2] + facing_l)
                        w.writerow(["l_alone_back", t, "right", 0, 0, 0] + [0] * 78)
                for i in range(60):  # left up all along, right from frame 30 (0.48 s)
                    t = i * 16 * ms
                    w.writerow(["r_joins", t, "left", 1, 1, 2] + facing_l)
                    w.writerow(["r_joins", t, "right", int(i >= 30), 1, 2] + (facing_r if i >= 30 else [0] * 78))
                for i in range(5):
                    w.writerow(["none", i * 16 * ms, "left", 0, 0, 0] + [0] * 78)
                    w.writerow(["none", i * 16 * ms, "right", 0, 0, 0] + [0] * 78)
            rows, summ = ps.score(dict(poses=poses), ps.read(path))
        r = {x["id"]: x for x in rows}
        self.assertAlmostEqual(r["l_alone_back"]["wrong_side"], 0.2)
        self.assertAlmostEqual(r["l_alone_back"]["palm_ok"], 0.0)
        self.assertAlmostEqual(summ["palm read as facing you while back faces you"], 1.0)
        self.assertAlmostEqual(r["r_joins"]["pickup_s"], 0.48)
        self.assertAlmostEqual(r["r_joins"]["both"], 0.5)
        self.assertEqual(r["r_joins"]["left_gap_ms"], 0)
        self.assertEqual(summ["a hand tracked with none up"], 0)
        self.assertAlmostEqual(summ["correct side (one hand up)"], 0.8)


if __name__ == "__main__":
    unittest.main()
