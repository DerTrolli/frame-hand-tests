import json, os, subprocess, sys, tempfile, unittest, io, contextlib
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "tools", "shrink"))
import variant_table as vt


def cj(d, name, lossless, byt, mx=0, mean=0.0, g4=0.0):
    os.makedirs(f"{d}/{name}/S/t", exist_ok=True)
    json.dump(dict(cameras={"3": dict(bytes=byt, source_bytes=1000, lossless=lossless, max_abs_diff=mx, mean_abs_diff=mean, share_diff_gt4=g4)}), open(f"{d}/{name}/S/t/compressed.json", "w"))


def ev(d, m, v, tp, fp):
    os.makedirs(f"{d}/evals", exist_ok=True)
    json.dump(dict(all=dict(tp=tp, fn=10, fp=fp, side_ok=50, side_n=60, empty_alarm=3, empty_frames=40, frames=200, f1=0.9)), open(f"{d}/evals/{m}__{v}.json", "w"))


class T(unittest.TestCase):
    def test_rule(self):
        with tempfile.TemporaryDirectory() as d:
            json.dump({"S/t": 1000}, open(f"{d}/raw_bytes.json", "w"))
            cj(d, "a_ok", True, 300); cj(d, "a_big", True, 700); cj(d, "c_ok", False, 250, 6, 0.3, 0.001); cj(d, "c_bad", False, 150, 30, 2.0, 0.05); cj(d, "a_scoreshift", True, 300)
            for m in ("A2", "B2"):
                for v in ("raw", "a_ok", "a_big", "c_ok", "c_bad"):
                    ev(d, m, v, 100, 20)
                ev(d, m, "a_scoreshift", 101, 20)
                ev(d, m, "c_ok", 100, 21)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                vt.main([d, "--eval", f"{d}/evals"])
            out = buf.getvalue().splitlines()[-1]
            for want in ("a_ok PASS", "a_big quality ok, size missed", "c_ok PASS", "c_bad FAIL quality", "a_scoreshift FAIL quality"):
                self.assertIn(want, out)


if __name__ == "__main__":
    unittest.main()
