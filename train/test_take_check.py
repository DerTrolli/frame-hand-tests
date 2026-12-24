import json, os, tempfile, unittest
import take_check


class Apply(unittest.TestCase):
    def test_verdicts_to_dropped(self):
        with tempfile.TemporaryDirectory() as t:
            v, o = os.path.join(t, "v.json"), os.path.join(t, "tc.json")
            json.dump([dict(session="s_bench", take="a", verdict="match"), dict(session="s_bench", take="b", verdict="mismatch", note="lap"),
                       dict(session="s_bench", take="c", verdict="partial")], open(v, "w"))
            self.assertEqual(take_check.main(["apply", v, "--out", o]), 0)
            self.assertEqual(take_check.dropped(o), {("s_bench", "b"), ("s_bench", "c")})
            self.assertEqual(take_check.dropped(o, keep_partial=True), {("s_bench", "b")})

    def test_bad_verdict_is_refused(self):
        with tempfile.TemporaryDirectory() as t:
            v = os.path.join(t, "v.json")
            json.dump([dict(session="s", take="a", verdict="maybe")], open(v, "w"))
            with self.assertRaises(SystemExit):
                take_check.main(["apply", v, "--out", os.path.join(t, "o.json")])


if __name__ == "__main__":
    unittest.main()
