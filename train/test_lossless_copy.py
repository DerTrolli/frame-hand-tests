import csv, json, os, sys, tempfile, unittest, zlib
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "shrink"))
import lossless_copy as lc


def take(d, name, z=False, n=12, w=64, h=48):
    t = os.path.join(d, name); os.makedirs(t)
    rng = np.random.default_rng(3)
    data = b"".join((np.clip(np.linspace(0, 200, w * h).reshape(h, w) + rng.normal(0, 5, (h, w)), 0, 255).astype(np.uint8)).tobytes() for _ in range(n))
    if z:
        open(os.path.join(t, "cam3.raw.z"), "wb").write(zlib.compress(data))
    else:
        open(os.path.join(t, "cam3.raw"), "wb").write(data)
    with open(os.path.join(t, "frames.csv"), "w", newline="") as f:
        wr = csv.writer(f); wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
        for i in range(n):
            wr.writerow(["3", i, i, w, h, i * w * h])
    return t


class Lossless(unittest.TestCase):
    def test_copy_verify_and_detect_damage(self):
        with tempfile.TemporaryDirectory() as d:
            src, out = f"{d}/src", f"{d}/out"
            os.makedirs(src); take(src, "a"); take(src, "b/c", z=True)
            open(f"{src}/manifest.json", "w").write("{}")
            for codec in ("ffv1", "x265_lossless"):
                o = f"{out}_{codec}"
                self.assertEqual(lc.main(["copy", src, o, "--codec", codec]), 0)
                self.assertEqual(lc.main(["copy", src, o, "--codec", codec]), 0)           # rerun skips
                self.assertTrue(os.path.exists(f"{o}/manifest.json"))
                self.assertEqual(lc.main(["verify", src, o]), 0)
                info = json.load(open(f"{o}/b/c/compressed.json"))["cameras"]["3"]
                self.assertTrue(info["lossless"] and info["frames"] == 12 and info["bytes"] < info["source_bytes"])
            import autolabel as al                                                                # the readers get the same pictures
            raw0 = open(f"{src}/a/cam3.raw", "rb").read()
            c = al.Clip(f"{out}_ffv1/a", "3")
            self.assertEqual(c.frame(64, 48, 5 * 64 * 48).tobytes(), raw0[5 * 64 * 48:6 * 64 * 48])
            o = f"{out}_ffv1"                                                                   # damage a source frame: verify must fail
            raw = f"{src}/a/cam3.raw"; b = bytearray(open(raw, "rb").read()); b[100] ^= 1; open(raw, "wb").write(bytes(b))
            self.assertEqual(lc.main(["verify", src, o]), 1)


if __name__ == "__main__":
    unittest.main()


class BenchScriptWithSpaces(unittest.TestCase):
    """lossless_bench.sh and variants_pc.sh must work when the NAS path has a space ('Handtracking Data')."""
    def test_size_and_variants_with_space_in_path(self):
        import subprocess
        sh = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "shrink", "lossless_bench.sh")
        with tempfile.TemporaryDirectory() as td:
            nas = os.path.join(td, "Handtracking Data", "recordings")
            for i in range(7):
                take(os.path.join(nas, "pl", f"20261220_x_benchroom{i}"), "t1", n=12)
            boxes = os.path.join(td, "my boxes")
            for i in range(7):
                os.makedirs(os.path.join(boxes, f"20261220_x_benchroom{i}")); open(os.path.join(boxes, f"20261220_x_benchroom{i}", "t1.jsonl"), "w").write('{"node":"3","role":"x","frame":4,"boxes":[]}\n')
            env = dict(os.environ, NAS=nas, W=os.path.join(td, "out dir"), PY=sys.executable, CODEC_TMP=os.path.join(td, "tmp"), BOXES=boxes)
            r = subprocess.run(["bash", sh, "size"], env=env, capture_output=True, text=True)
            self.assertIn("ffv1: ", r.stdout); self.assertNotIn("bytes of 0 raw", r.stdout, r.stdout + r.stderr)
            self.assertIn("x265_lossless:", r.stdout)
            r = subprocess.run(["bash", sh, "variants"], env=env, capture_output=True, text=True)
            self.assertNotIn("FAILED", r.stdout, r.stdout + r.stderr)
            self.assertTrue(os.path.exists(os.path.join(td, "out dir", "variants", "a_ffv1", "20261220_x_benchroom0", "t1", "compressed.json")), r.stdout + r.stderr)
            self.assertTrue(os.path.exists(os.path.join(td, "out dir", "variants", "b_ffv1", "20261220_x_benchroom0", "t1", "compressed.json")))
