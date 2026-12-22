import json
import os
import subprocess
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al  # noqa: E402
import shrink_session as ss  # noqa: E402

W, H, N = 128, 96, 24


def make_take(root, name="take1"):
    t = os.path.join(root, "sess", name)
    os.makedirs(t)
    rng = np.random.default_rng(1)
    base = np.linspace(40, 200, W)[None, :].repeat(H, 0)
    frames = []
    with open(os.path.join(t, "cam7.raw"), "wb") as f, open(os.path.join(t, "frames.csv"), "w") as c:
        c.write("node,seq,timestamp_ns,width,height,file_offset\n")
        for k in range(N):
            im = np.clip(base + rng.normal(0, 2, base.shape) + 10 * np.sin(np.arange(W) / 9 + k / 3)[None, :], 0, 255).astype(np.uint8)
            if k == 6:
                im = (im * 0.2).astype(np.uint8)            # a dark exposure the labeller skips
            frames.append(im)
            f.write(im.tobytes())
            c.write(f"7,{1000 + k},{k * 33_000_000},{W},{H},{k * W * H}\n")
    return t, frames


class ShrinkTest(unittest.TestCase):
    def run_codec(self, codec):
        with tempfile.TemporaryDirectory() as d:
            t, frames = make_take(d)
            lab = os.path.join(d, "labels", "sess")
            os.makedirs(lab)
            fl = os.path.join(d, "finger-labels", "sess")                # finger rows also name frames (here 5)
            os.makedirs(fl)
            with open(os.path.join(fl, "take1.jsonl"), "w") as f:
                f.write(json.dumps(dict(session="sess", take="take1", node="7", track="0", frame=5)) + "\n")
            with open(os.path.join(lab, "take1.jsonl"), "w") as f:       # a label on frame 4, which the stride does not pick
                f.write(json.dumps(dict(node="7", role="x", frame=4, hands=[])) + "\n")
            out = os.path.join(d, "out", "sess")
            rc = ss.main([os.path.join(d, "sess"), out, "--codec", codec, "--labels", os.path.join(d, "labels"), os.path.join(d, "finger-labels")])
            self.assertEqual(rc, 0)
            cj = json.load(open(os.path.join(out, "take1", "compressed.json")))
            cam = cj["cameras"]["7"]
            kept = cam["kept"]
            self.assertIn(4, kept)                                      # labelled frame is never lost
            self.assertNotIn(6, kept)                                   # dark exposure not picked
            self.assertEqual(kept, [0, 3, 4, 5, 7, 10, 13, 16, 19, 22])    # phase shifts after the skipped dark frame 6, as in the labeller
            self.assertEqual(open(os.path.join(out, "take1", "frames.csv")).read(), open(os.path.join(t, "frames.csv")).read())
            clip = al.Clip(os.path.join(out, "take1"), "7")              # old readers: original frame number -> picture
            for k in kept:
                im = clip.frame(W, H, k * W * H)
                self.assertIsNotNone(im)
                self.assertLess(np.abs(im.astype(int) - frames[k].astype(int)).mean(), 8)
            self.assertIsNone(clip.frame(W, H, 1 * W * H))              # thinned-out frame
            self.assertTrue(os.path.isfile(os.path.join(t, "cam7.raw")))  # source untouched
            self.assertEqual(rc, 0)
            self.assertEqual(ss.main([os.path.join(d, "sess"), out, "--codec", codec]), 0)   # rerun skips finished takes
            self.assertEqual(len(open(os.path.join(out, "manifest.jsonl")).read().splitlines()), 1)

    def test_av1(self):
        self.run_codec("av1_crf25")

    def test_hevc_switch(self):
        self.run_codec("hevc_sw_crf24")

    def test_same_folder_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit):
                ss.main([d, d])


if __name__ == "__main__":
    unittest.main()


class LossTest(unittest.TestCase):
    def test_counts_rows_without_picture(self):
        import shrink_label_loss as sl
        with tempfile.TemporaryDirectory() as d:
            t = os.path.join(d, "arch", "place", "sess", "take1")
            os.makedirs(t)
            json.dump(dict(cameras={"7": dict(kept=[0, 3], width=10, height=10, bytes=40)}), open(os.path.join(t, "compressed.json"), "w"))
            fl = os.path.join(d, "fl", "sess")
            os.makedirs(fl)
            with open(os.path.join(fl, "take1.jsonl"), "w") as f:
                for fr in (0, 3, 4):
                    f.write(json.dumps(dict(node="7", frame=fr)) + "\n")
            os.makedirs(os.path.join(d, "fl", "other"))
            open(os.path.join(d, "fl", "other", "x.jsonl"), "w").write(json.dumps(dict(node="7", frame=1)) + "\n")
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(sl.main([os.path.join(d, "arch"), os.path.join(d, "fl"), "--fail-on-loss"]), 1)
            self.assertIn("unique extra frames 1, raw 0.00 GB", buf.getvalue())                  # frame 4 only, 10x10 raw bytes
            self.assertIn("estimated compressed", buf.getvalue())
            self.assertEqual(sl.main([os.path.join(d, "arch"), os.path.join(d, "fl")]), 0)


class RoleLabelTest(unittest.TestCase):
    def test_labels_with_role_only_are_kept_and_counted(self):
        import io, contextlib, shard_labels as sl_, shrink_label_loss as ll
        with tempfile.TemporaryDirectory() as d:
            t, frames = make_take(os.path.join(d, "raw", "place"))
            json.dump(dict(cameras={"7": dict(role="slam_left")}), open(os.path.join(d, "raw", "place", "sess", "manifest.json"), "w"))
            sh = os.path.join(d, "shards")
            os.makedirs(sh)
            labs = [dict(pos=[], ign=[], role="slam_left", frame=k) for k in (1, 2, 5, 9)]       # frames the picks do not contain
            json.dump(labs, open(os.path.join(sh, "a.json"), "w"))
            json.dump(dict(size=8, npy=True, takes=[dict(file="a.npy", labels_file="a.json", session="sess", take="take1", frames=4)]), open(os.path.join(sh, "index.json"), "w"))
            lab = os.path.join(d, "shard_labels")
            self.assertEqual(sl_.main([sh, "--out", lab, "--every", "1"]), 0)
            out = os.path.join(d, "arch", "place", "sess")
            self.assertEqual(ss.main([os.path.join(d, "raw", "place", "sess"), out, "--codec", "av1_crf25", "--labels", lab]), 0)
            kept = json.load(open(os.path.join(out, "take1", "compressed.json")))["cameras"]["7"]
            self.assertEqual(kept["role"], "slam_left")
            for k in (1, 2, 5, 9):
                self.assertIn(k, kept["kept"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ll.main([os.path.join(d, "arch"), lab, "--raw", os.path.join(d, "raw"), "--fail-on-loss"])
            self.assertEqual(rc, 0, buf.getvalue())
            self.assertIn("LOSE their picture 0", buf.getvalue())


    def test_every_slices_like_load_cache(self):
        import shard_labels as sl_
        with tempfile.TemporaryDirectory() as d:
            sh = os.path.join(d, "shards")
            os.makedirs(sh)
            json.dump([dict(role="r", frame=f) for f in (1, 2, 5, 9, 12, 14, 20)], open(os.path.join(sh, "a.json"), "w"))
            json.dump(dict(size=8, npy=True, takes=[dict(file="a.npy", labels_file="a.json", session="s", take="t", frames=7)]), open(os.path.join(sh, "index.json"), "w"))
            sl_.main([sh, "--out", os.path.join(d, "o"), "--every", "3"])
            rows = [json.loads(x)["frame"] for x in open(os.path.join(d, "o", "s", "t.jsonl"))]
            self.assertEqual(sorted(rows), [1, 9, 20])                     # labels[::3] = positions 0, 3, 6


class ExactCheckTest(unittest.TestCase):
    def test_exact_rule_with_labels(self):
        chk = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "shrink", "independent_check.py")
        with tempfile.TemporaryDirectory() as d:
            t, frames = make_take(d)
            lab = os.path.join(d, "labels", "sess")
            os.makedirs(lab)
            open(os.path.join(lab, "take1.jsonl"), "w").write(json.dumps(dict(node="7", frame=4)) + "\n" + json.dumps(dict(role="slam_left", frame=5)) + "\n")
            json.dump(dict(cameras={"7": dict(role="slam_left")}), open(os.path.join(d, "sess", "manifest.json"), "w"))
            out = os.path.join(d, "out", "sess")
            self.assertEqual(ss.main([os.path.join(d, "sess"), out, "--codec", "av1_crf25", "--labels", os.path.join(d, "labels")]), 0)
            run = lambda: subprocess.run([sys.executable, "-I", chk, os.path.join(d, "sess"), out, "--labels", os.path.join(d, "labels")], capture_output=True, text=True)
            r = run()
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("kept == every-3rd picks", r.stdout)
            # a kept frame nobody named and no pick: the exact rule fails (the old ratio band would have passed)
            os.remove(os.path.join(lab, "take1.jsonl"))
            open(os.path.join(lab, "take1.jsonl"), "w").write(json.dumps(dict(node="7", frame=4)) + "\n")
            r = run()
            self.assertEqual(r.returncode, 1)
            self.assertIn("unexplained [5]", r.stdout)
