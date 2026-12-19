#!/usr/bin/env python3
"""compare_finders.py on a tiny fake session with stub models. Run: python3 bench/tests/test_compare_finders.py"""
import csv, json, os, sys, tempfile, unittest

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import compare_finders as cf  # noqa: E402

W, H, G = 64, 64, 8


def stub(cells, side):
    """A model whose heat is high at grid cells cells(frame_mean) with right-score side."""
    def run(img):
        out = np.full((6, G, G), -10.0, np.float32)
        out[2:4] = 0.0
        for (y, x) in cells(float(img.mean())):
            out[0, y, x] = 5.0
            out[1, y, x] = 5.0 if side(float(img.mean())) else -5.0
        return out
    return run


def make_session(root, takes):
    man = dict(cameras={"0": dict(role="slam_left"), "9": dict(role="upper_left")}, poses=[{"id": t} for t in takes])
    with open(os.path.join(root, "manifest.json"), "w") as f:
        json.dump(man, f)
    for t, values in takes.items():
        d = os.path.join(root, t)
        os.makedirs(d)
        with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
            for node in (0, 9):
                for i in range(len(values)):
                    w.writerow([node, i, int(i * 0.1e9), W, H, i * W * H])
        for node in (0, 9):
            with open(os.path.join(d, f"cam{node}.raw"), "wb") as f:
                for v in values:
                    f.write(np.full((H, W), v, np.uint8).tobytes())


class T(unittest.TestCase):
    def test_gate_flips_ref_and_agreement(self):
        with tempfile.TemporaryDirectory() as root:
            make_session(root, {"ref": [0] * 5, "hands": [10, 10, 200, 200, 10, 10]})
            steady = stub(lambda m: [(4, 4)] if m > 0 else [], lambda m: m > 100)   # flips side at frames 2 and 4
            never = stub(lambda m: [], lambda m: True)
            res = cf.compare(root, {"a": steady, "b": never}, 0.4, ["slam_left"], 0.1, log=lambda *x, **k: None)
            self.assertEqual([r["camera"] for r in res], ["slam_left", "slam_left"])  # upper camera left out
            ref, hands = res
            self.assertTrue(ref["no_hands"])
            self.assertEqual(ref["models"]["a"]["boxed"], 0)
            a = hands["models"]["a"]
            self.assertEqual((a["searches"], a["boxed"], a["gated"]), (6, 6, 5))  # first search has no previous one
            self.assertEqual((a["left"], a["right"], a["flips"]), (3, 2, 2))
            self.assertEqual(hands["agree"], dict(both=0, only_first=5, only_second=0, neither=1))
            md = cf.markdown(root, res, ["a", "b"], 0.4, 0.1, 1)
            self.assertIn("No-hands takes", md)

    def test_still_spot_ignored_after_5_s(self):
        with tempfile.TemporaryDirectory() as root:
            make_session(root, {"hands": [10] * 70})  # 7 s of a box that never moves
            m = stub(lambda v: [(4, 4)], lambda v: True)
            res = cf.compare(root, {"a": m}, 0.4, ["slam_left"], 0.1, log=lambda *x, **k: None)
            a = res[0]["models"]["a"]
            self.assertEqual(a["boxed"], 70)
            self.assertLess(a["gated"], 55)  # searches after 5 s don't count

    def test_wider_gate_keeps_a_fast_hand(self):
        # a box about 2 cells wide that moves one cell per search
        with tempfile.TemporaryDirectory() as root:
            make_session(root, {"hands": [10, 30, 50, 70, 90, 110], "none_look_1": [10] * 3})
            def fast(img):
                out = np.full((6, G, G), -10.0, np.float32)
                out[2:4] = 0.7  # box ~2 cells wide
                x = int((float(img.mean()) - 10) / 20)  # moves one cell per search
                out[0, 4, min(x, G - 1)] = 5.0
                return out
            res = cf.compare(root, {"m": fast}, 0.4, ["slam_left"], 0.1, log=lambda *x, **k: None,
                             gates=[(0.3, 1), (1.0, 1), (0.3, 2)])
            hands = [r for r in res if r["take"] == "hands"][0]["models"]
            self.assertEqual(hands["m@0.3x1"]["gated"], 0)   # a step of one cell is more than 0.3 x the box
            self.assertEqual(hands["m@1x1"]["gated"], 5)
            self.assertEqual(hands["m@0.3x2"]["gated"], 0)
            none = [r for r in res if r["take"] == "none_look_1"][0]
            self.assertTrue(none["no_hands"])

    @unittest.skipUnless(os.environ.get("FHT_FORK"), "set FHT_FORK to a trolli-hand-tracking checkout")
    def test_reference_matches_fork(self):
        mine = open(os.path.join(os.path.dirname(HERE), "finder_reference.py")).read().split("\n", 2)[2]
        fork = open(os.path.join(os.environ["FHT_FORK"], "tools", "finder", "reference.py")).read()
        self.assertEqual(mine, fork)

    def test_search_pace(self):
        rows = [(i, int(i * 0.05e9), 1, 1, 0) for i in range(20)]
        self.assertEqual(cf.search_frames(rows, 0.14), [0, 3, 6, 9, 12, 15, 18])


if __name__ == "__main__":
    unittest.main()
