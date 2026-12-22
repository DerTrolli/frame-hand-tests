"""Checks for owl_label.py with a stand-in detector: python3 -m unittest test_owl_label (needs numpy, opencv)."""
import csv
import json
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import owl_label as ol


class Filter(unittest.TestCase):
    def test_clean_drops_sizes_and_overlaps(self):
        raw = [[100, 100, 200, 200, 0.3], [105, 100, 205, 198, 0.2], [0, 0, 900, 900, 0.5], [10, 10, 14, 14, 0.4]]
        self.assertEqual(ol.clean(raw, 1056, 1024), [[100, 100, 200, 200, 0.3]])
        big = [[0, 0, 600, 500, 0.4]]
        self.assertEqual(ol.clean(big, 1056, 1024), [])
        self.assertEqual(ol.clean(big, 1056, 1024, max_area=0.4), big)

    def test_steady_hand_beats_flicker(self):
        frames = []
        for t in range(20):
            boxes = [[300 + t, 400, 400 + t, 500, 0.2]]                 # the hand, drifting slowly, low score
            if t % 5 == 0:
                boxes.append([700, 100, 760, 160, 0.6])                 # a false box that flickers, high score
            if t >= 4:
                boxes.append([100, 800, 180, 880, 0.15])                # resting hand in the lap
            frames.append(boxes)
        hand, other = ol.choose(ol.link(frames), 20, want=1)
        self.assertEqual(len(hand), 1)
        self.assertEqual(len(hand[0]), 20)
        self.assertEqual(hand[0][0][1][:2], [300, 400])
        self.assertEqual(len(other), 1)                                  # the lap hand is kept as "other", the flicker is gone
        self.assertEqual(other[0][0][1][0], 100)

    def test_gap_is_bridged(self):
        frames = [[[300, 400, 400, 500, 0.2]] if t not in (5, 6) else [] for t in range(12)]
        self.assertEqual(len(ol.link(frames)), 1)


class EndToEnd(unittest.TestCase):
    def test_session_with_fake_detector(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = os.path.join(td, "shots", "20261214_000000_C_test")
            w, h = 320, 240
            for take in ("ref", "r_palm"):
                d = os.path.join(sdir, take)
                os.makedirs(d)
                rows = []
                with open(os.path.join(d, "cam3.raw"), "wb") as f:
                    for i in range(30):
                        rows.append(("3", i, i * 11_000_000, w, h, f.tell()))
                        f.write(np.full((h, w), 100 if take == "ref" else 110, np.uint8).tobytes())
                with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                    wr = csv.writer(f)
                    wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
                    wr.writerows(rows)
            with open(os.path.join(sdir, "manifest.json"), "w") as f:
                json.dump(dict(cameras={"3": {"role": "slam_left"}}, rejected=[],
                               poses=[dict(id="ref", extra=dict(hands={})), dict(id="r_palm", extra=dict(hands={"right": "cameras"}))]), f)

            def det(img, thr):
                return [[100.0, 80.0, 150.0, 130.0, 0.25]] if img.mean() > 105 else []

            out = os.path.join(td, "boxes")
            self.assertEqual(ol.main([os.path.join(td, "shots"), "--out", out], det=det), 0)
            lines = [json.loads(x) for x in open(os.path.join(out, "20261214_000000_C_test", "r_palm.jsonl"))]
            self.assertEqual(len(lines), 10)
            self.assertTrue(all(x["boxes"][0]["side"] == "right" and x["boxes"][0]["role"] == "hand" for x in lines))
            rows = json.load(open(os.path.join(out, "summary.json")))
            st = {r["take"]: r["cameras"]["slam_left"] for r in rows}
            self.assertEqual((st["r_palm"]["all_hands"], st["r_palm"]["frames"], st["ref"]["raw_any"]), (10, 10, 0))
            self.assertTrue(os.listdir(os.path.join(out, "20261214_000000_C_test", "overlay")))
            # somebody else in the room: a hand-like box that is not the take's hand flags that second, the span
            # goes to exclude.json and prepare leaves those frames out
            import bystander as by
            import finder as fd
            jp = os.path.join(out, "20261214_000000_C_test", "r_palm.jsonl")
            for x in lines[:3]:                                  # the first 3 labelled frames (0.0 to 0.07 s)
                x["raw"].append([250.0, 10.0, 270.0, 30.0, 0.3])
            with open(jp, "w") as f:
                f.write("".join(json.dumps(x) + "\n" for x in lines))
            self.assertEqual(len(by.stray_boxes(lines[0])), 1)
            self.assertEqual(by.stray_boxes(lines[5]), [])
            self.assertEqual(by.spans_of({0, 1, 7}), [[0.0, 3.0], [6.0, 9.0]])
            bdir = os.path.join(td, "by")
            self.assertEqual(by.main(["scan", os.path.join(td, "shots"), out, "--out", bdir]), 0)
            with open(os.path.join(bdir, "exclude.json")) as f:
                ex = json.load(f)
            self.assertEqual(ex, {"20261214_000000_C_test": {"r_palm": [[0.0, 2.0]]}})
            self.assertTrue(os.path.isfile(os.path.join(bdir, "20261214_000000_C_test__r_palm__slam_left.jpg")))
            ex["20261214_000000_C_test"]["r_palm"] = [[0.0, 0.1]]
            with open(os.path.join(bdir, "exclude.json"), "w") as f:
                json.dump(ex, f)
            for name, extra in (("c_all", []), ("c_ex", ["--exclude", os.path.join(bdir, "exclude.json")])):
                self.assertEqual(fd.main(["prepare", os.path.join(td, "shots"), out, "--out", os.path.join(td, name),
                                          "--size", "64"] + extra), 0)
            n = {}
            for name in ("c_all", "c_ex"):
                with open(os.path.join(td, name, "index.json")) as f:
                    n[name] = {t["take"]: t["frames"] for t in json.load(f)["takes"]}["r_palm"]
            self.assertEqual((n["c_all"], n["c_ex"]), (10, 6))   # frames at 0, 33, 66, 99 ms fall in the span
            # the same work split in two parts gives the same summary, whichever part finishes last
            out2 = os.path.join(td, "boxes2")
            for part in ("2/2", "1/2"):
                self.assertEqual(ol.main([os.path.join(td, "shots"), "--out", out2, "--part", part], det=det), 0)
            with open(os.path.join(out2, "summary.json")) as f:
                rows2 = json.load(f)
            strip = lambda rs: sorted((r["take"], json.dumps(r["cameras"], sort_keys=True)) for r in rs)
            self.assertEqual(strip(rows2), strip(rows))
            self.assertEqual(len(os.listdir(os.path.join(out2, "parts"))), 2)


class SweepSession(unittest.TestCase):
    def test_sweep_session_goes_through_sheets_and_prepare(self):
        import bystander as by
        import finder as fd
        with tempfile.TemporaryDirectory() as td:
            ses = "20261215_000000_C_p0_room1_g1_sweep"
            sdir, w, h = os.path.join(td, "shots", ses), 320, 240
            for take in ("ref", "both_sweep_palms"):
                d = os.path.join(sdir, take)
                os.makedirs(d)
                rows = []
                with open(os.path.join(d, "cam3.raw"), "wb") as f:
                    for i in range(60):
                        rows.append(("3", i, i * 33_000_000, w, h, f.tell()))
                        f.write(np.full((h, w), 100 if take == "ref" else 110, np.uint8).tobytes())
                with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                    wr = csv.writer(f)
                    wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
                    wr.writerows(rows)
            with open(os.path.join(sdir, "manifest.json"), "w") as f:
                json.dump(dict(cameras={"3": {"role": "slam_left"}}, rejected=[], poses=[
                    dict(id="ref", extra=dict(hands={})),
                    dict(id="both_sweep_palms", extra=dict(hands={"left": "a", "right": "a"}, first="right",
                                                           motion="sweep_palms"))]), f)
            n = [0]

            def det(img, thr):                          # right hand from the start, left hand from frame 20
                if img.mean() < 105:
                    return []
                n[0] += 1
                k = n[0]
                return [[200.0, 80.0, 250.0, 130.0, 0.4]] + ([[40.0, 80.0, 90.0, 130.0, 0.35]] if k > 20 else [])

            out = os.path.join(td, "boxes")
            self.assertEqual(ol.main([os.path.join(td, "shots"), "--out", out, "--stride", "1", "--min-cover", "0.15"], det=det), 0)
            bdir = os.path.join(td, "by")
            self.assertEqual(by.main(["scan", os.path.join(td, "shots"), out, "--out", bdir]), 0)
            self.assertTrue(os.path.isfile(os.path.join(bdir, ses + "__both_sweep_palms__slam_left.jpg")))
            with open(os.path.join(bdir, "exclude.json")) as f:
                self.assertEqual(json.load(f), {})
            cache = os.path.join(td, "cache")
            self.assertEqual(fd.main(["prepare", os.path.join(td, "shots"), out, "--out", cache, "--size", "64"]), 0)
            with open(os.path.join(cache, "index.json")) as f:
                st = json.load(f)["stats"]
            self.assertEqual((st["sweep_frames"], st["sweep_side_frames"]), (60, 60))
            z = np.load(os.path.join(cache, ses + "__both_sweep_palms.npz"))
            labs = json.loads(str(z["labels"]))
            self.assertEqual(sorted(p[4] for p in labs[-1]["pos"]), [0, 1])
            self.assertLess([p for p in labs[-1]["pos"] if p[4] == 0][0][0], 0.3)      # the later, left-hand box


if __name__ == "__main__":
    unittest.main()


class CompareLabels(unittest.TestCase):
    def test_match_and_compare(self):
        import compare_labels as cl
        A = {("s", "t", "slam_left"): {0: [[0, 0, 100, 100]], 1: [[0, 0, 100, 100]], 2: []}}
        B = {("s", "t", "slam_left"): {0: [[2, 2, 102, 102]], 2: [[0, 0, 5, 5]]}}
        r = cl.compare(A, B)[0]
        self.assertEqual(r["common"], 2)
        self.assertEqual(r["both"], 1)
        self.assertEqual(r["agree"], 1.0)
        self.assertEqual(cl.match([[0, 0, 10, 10]], [[50, 50, 60, 60]]), 0)


class ResumeTest(unittest.TestCase):
    def test_limit_and_resume_slice_a_run_and_keep_every_row(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = os.path.join(td, "shots", "20261214_000000_C_test")
            w, h = 320, 240
            for take in ("t1", "t2", "t3"):
                d = os.path.join(sdir, take)
                os.makedirs(d)
                rows = []
                with open(os.path.join(d, "cam3.raw"), "wb") as f:
                    for i in range(12):
                        rows.append(("3", i, i * 11_000_000, w, h, f.tell()))
                        f.write(np.full((h, w), 110, np.uint8).tobytes())
                with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                    wr = csv.writer(f)
                    wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
                    wr.writerows(rows)
            with open(os.path.join(sdir, "manifest.json"), "w") as f:
                json.dump(dict(cameras={"3": {"role": "slam_left"}}, rejected=[],
                               poses=[dict(id=t, extra=dict(hands={"right": "cameras"})) for t in ("t1", "t2", "t3")]), f)
            det = lambda img, thr: [[100.0, 80.0, 150.0, 130.0, 0.25]]
            out = os.path.join(td, "boxes")
            import io, contextlib
            seen = []
            for _ in range(4):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    ol.main([os.path.join(td, "shots"), "--out", out, "--stride", "1", "--part", "1/1", "--resume", "--limit", "2"], det=det)
                seen.append([l for l in buf.getvalue().splitlines() if l.startswith("REMAINING")][-1])
                if seen[-1] == "REMAINING 0":
                    break
            self.assertEqual(seen[:2], ["REMAINING 1", "REMAINING 0"])            # 3 takes: 2 then 1
            rows = json.load(open(os.path.join(out, "summary.json")))
            self.assertEqual(sorted(r["take"] for r in rows), ["t1", "t2", "t3"])  # rows of the first slice survive the second
