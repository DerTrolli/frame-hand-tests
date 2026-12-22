import json, os, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); SH = os.path.join(HERE, "..", "tools", "shrink")
sys.path.insert(0, HERE); sys.path.insert(0, SH)
import ablation_eval, filter_replay, frames_file


def arm(d, name, frames, hand_every=1, drop=()):
    os.makedirs(f"{d}/{name}/S1")
    with open(f"{d}/{name}/S1/g17_fast.jsonl", "w") as f:
        for i in frames:
            b = [] if (i in drop or i % hand_every) else [dict(box=[10 + i % 3, 10, 60, 60], role="hand", score=.5)]
            f.write(json.dumps(dict(node="3", role="slam_left", frame=i, boxes=b, raw=[[10, 10, 60, 60, .5]])) + "\n")
    json.dump([dict(session="S1", take="g17_fast", hands={"right": "x"}, cameras={})], open(f"{d}/{name}/summary.json", "w"))
    return f"{d}/{name}"


class Ablation(unittest.TestCase):
    def test_factor_separation(self):
        with tempfile.TemporaryDirectory() as d:
            fr3 = list(range(0, 120, 3)); fr2 = list(range(0, 120, 2))
            C = arm(d, "C", fr2); R2 = arm(d, "R2", fr2); R3 = arm(d, "R3", fr3)
            P = arm(d, "P", fr3, drop=set(range(30, 90, 3)))        # compression loses the hand in half the frames
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ablation_eval.main([f"C={C}", f"R2={R2}", f"R3={R3}", f"P={P}", "--min-common", "10"])
            out = buf.getvalue()
            self.assertIn("flags INCOMPLETE", out); self.assertIn("spacing INCOMPLETE", out)
            self.assertIn("compression FAIL", out); self.assertIn("pilot FAIL", out)

    def test_frames_file_and_skips(self):
        with tempfile.TemporaryDirectory() as d:
            C = arm(d, "C", [0, 2, 4])
            open(f"{d}/t.txt", "w").write("place/S1/other\n")
            self.assertEqual(frames_file.main(["--boxes", C, f"{d}/o.json", "--takes", f"{d}/t.txt"]), 1)   # take name does not match: nothing silently used
            open(f"{d}/t.txt", "w").write("place/S1/g17_fast\n")
            self.assertEqual(frames_file.main(["--boxes", C, f"{d}/o.json", "--takes", f"{d}/t.txt"]), 0)
            self.assertEqual(json.load(open(f"{d}/o.json"))["S1"]["g17_fast"]["3"], [0, 2, 4])

    def test_filter_replay_runs(self):
        with tempfile.TemporaryDirectory() as d:
            C = arm(d, "C", list(range(0, 90, 2))); P = arm(d, "P", list(range(0, 90, 3)))
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                filter_replay.main([P, C, "--min-common", "5"])
            self.assertIn("frames9", buf.getvalue()); self.assertIn("3 frames apart", buf.getvalue())


if __name__ == "__main__":
    unittest.main()


class FramesFile(unittest.TestCase):
    def test_owl_label_labels_exactly_the_listed_frames(self):
        import csv, numpy as np, owl_label as ol
        with tempfile.TemporaryDirectory() as td:
            sdir = os.path.join(td, "shots", "S1"); d = os.path.join(sdir, "r_palm"); os.makedirs(d)
            w, h = 64, 48; rows = []
            with open(os.path.join(d, "cam3.raw"), "wb") as f:
                for i in range(30):
                    rows.append(("3", i, i * 11_000_000, w, h, f.tell())); f.write(np.full((h, w), 110, np.uint8).tobytes())
            with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                wr = csv.writer(f); wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"]); wr.writerows(rows)
            json.dump(dict(cameras={"3": {"role": "slam_left"}}, rejected=[], poses=[dict(id="r_palm", extra=dict(hands={"right": "c"}))]), open(os.path.join(sdir, "manifest.json"), "w"))
            ff = os.path.join(td, "f.json"); json.dump({"S1": {"r_palm": {"3": [1, 4, 5, 99]}}}, open(ff, "w"))
            out = os.path.join(td, "o")
            self.assertEqual(ol.main([os.path.join(td, "shots"), "--out", out, "--frames-file", ff, "--min-cover", "0.1"], det=lambda im, thr: [[5.0, 5.0, 30.0, 30.0, 0.3]]), 0)
            got = [json.loads(x)["frame"] for x in open(os.path.join(out, "S1", "r_palm.jsonl"))]
            self.assertEqual(got, [1, 4, 5])


class SpacingAwareLink(unittest.TestCase):
    def test_gap_in_original_frames(self):
        import owl_label as ol
        box = [10, 10, 50, 50, 0.5]
        fr = [[box], [box], [box]]
        idx = [0, 3, 12]                                          # the last two analysed frames are 9 original frames apart
        self.assertEqual(len(ol.link(fr)), 1)                     # default: positions, joined
        self.assertEqual(len(ol.link(fr, idx=idx, max_gap_frames=9)), 1)
        self.assertEqual(len(ol.link(fr, idx=idx, max_gap_frames=6)), 2)   # 9 > 6: the track breaks


class Audit(unittest.TestCase):
    def test_superset_and_extras(self):
        sys.path.insert(0, SH)
        import archive_audit as aa
        with tempfile.TemporaryDirectory() as d:
            for name, kept in (("plain", [0, 3, 6]), ("final", [0, 3, 4, 6]), ("bad", [0, 3])):
                t = f"{d}/{name}/pl/S/t1"; os.makedirs(t)
                json.dump({"cameras": {"3": {"kept": kept}}}, open(f"{t}/compressed.json", "w"))
            self.assertEqual(aa.superset(f"{d}/plain", f"{d}/final"), 0)
            self.assertEqual(aa.superset(f"{d}/plain", f"{d}/bad"), 1)
            os.makedirs(f"{d}/raw/pl/S/t1"); open(f"{d}/raw/pl/S/t1/frames.csv", "w").write("x"); open(f"{d}/raw/pl/S/t1/imu_3.bin", "w").write("abc")
            self.assertEqual(aa.extras(f"{d}/raw", f"{d}/final"), 0)
