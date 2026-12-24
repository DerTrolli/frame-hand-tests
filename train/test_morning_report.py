import json, os, tempfile, unittest
import morning_report as mr


class Report(unittest.TestCase):
    def test_empty_and_filled(self):
        with tempfile.TemporaryDirectory() as t:
            runs, o, out = os.path.join(t, "runs"), os.path.join(t, "o"), os.path.join(t, "M.md")
            os.makedirs(o)
            args = ["--out", out, "--runs", runs, "--o", o, "--rim", os.path.join(t, "rim"), "--labelq", os.path.join(t, "lq"), "--no-laptop"]
            self.assertEqual(mr.main(args), 0)                       # nothing exists yet: still writes
            self.assertIn("not run yet", open(out).read())
            for n in ("r3_raw_darkbed_s1", "r3_shard_darkbed_s1"):
                d = os.path.join(runs, n); os.makedirs(d)
                json.dump(dict(check=dict(recall=.9, precision=.95, side_acc=.9, empty_alarm=1, empty_frames=10), training_pictures=5, minutes=3, onnx="written"), open(os.path.join(d, "metrics.json"), "w"))
            open(os.path.join(o, "progress.txt"), "w").write("12-18 23:00 FAILED prepare_av1\n")
            self.assertEqual(mr.main(args), 0)
            s = open(out).read()
            self.assertIn("r3_shard_darkbed_s1", s)
            self.assertIn("FAILED prepare_av1", s)


if __name__ == "__main__":
    unittest.main()
