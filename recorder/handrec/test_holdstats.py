"""eye_holdstats on a synthetic session (no real recordings in git)."""
import contextlib
import io
import json
import os
import tempfile
import unittest

import eye_holdstats


def session(d, shut_lid):
    segs = [dict(label="normal_open", phase="hold", step=0, start_ns=0, end_ns=int(2e9), run="eyes-v3"),
            dict(label="count", of="shut", phase="count", step=1, start_ns=int(2e9), end_ns=int(5e9)),
            dict(label="shut", phase="hold", step=1, start_ns=int(5e9), end_ns=int(8e9), rule="shut", fit_share=0.0)]
    os.makedirs(d)
    with open(os.path.join(d, "manifest.json"), "w") as f:
        json.dump(dict(segments=segs, live=dict(reference={"left": {"lid": 0.8}, "right": {"lid": 0.8}})), f)
    with open(os.path.join(d, "live.jsonl"), "w") as f:
        for k in range(80):
            t = k * 0.1
            lid = 0.8 if t < 3.5 else shut_lid
            f.write(json.dumps(dict(t_ns=int(t * 1e9), left={"lid": lid}, right={"lid": lid})) + "\n")


class HoldStats(unittest.TestCase):
    def test_open_eyes_are_flagged_and_shut_ones_are_not(self):
        with tempfile.TemporaryDirectory() as d:
            session(os.path.join(d, "good1"), 0.08)
            session(os.path.join(d, "open1"), 0.8)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                eye_holdstats.main([os.path.join(d, "good1"), os.path.join(d, "open1"), "--good", "good",
                                    "--bad", "open", "--key", "lid", "--json", os.path.join(d, "o.json")])
            text = out.getvalue()
            rows = json.load(open(os.path.join(d, "o.json")))
        shut = {r["session"]: r for r in rows if r["label"] == "shut" and r["phase"] == "hold"}
        self.assertEqual(shut["good1"]["more_open_p50"], 0.1)
        self.assertEqual(shut["good1"]["closed_after_s"], 1.5)     # the settle began at 2 s, eyes shut at 3.5 s
        self.assertIsNone(shut["open1"]["closed_after_s"])
        self.assertIn("good: 1 shut holds", text)
        self.assertIn("  0.7: 0 of 1", text)
        self.assertIn("bad: 1 shut holds", text)
        self.assertIn("  0.9: 1 of 1", text)


if __name__ == "__main__":
    unittest.main()
