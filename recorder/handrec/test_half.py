"""Half closed must be still before it records (Trolli, Dec 27 eve; agreed with the eye thread): HalfStill and
half_hold_judge without a clock, then the run. Synthetic data only: the first case is made up to the shape of the
levels run that went wrong (in the green but swinging 0.50-0.69 for a second, then fully open twice in the hold)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import eyes3  # noqa: E402
from test_eyes import Base, eyes_at  # noqa: E402
from test_eyes3 import REF, run3  # noqa: E402

DT = 1 / 15                       # one picture every 1/15 s


def course(*parts):
    """[(seconds, rel or callable(i))] -> [(t, rel)] at DT."""
    out, t = [], 0.0
    for sec, v in parts:
        for i in range(int(round(sec / DT))):
            out.append((round(t, 4), v(i) if callable(v) else v))
            t += DT
    return out


def run(hs, pts):
    """Feed until done; the time it was done or None."""
    for t, x in pts:
        if hs.feed(t, x) == "done":
            return t
    return None


# made up, shaped like levels 20261227-215008: closing from open, then a second in the green swinging 0.50-0.69
SWINGING = course((1.0, lambda i: 0.9 - 0.02 * i), (1.0, lambda i: (0.50, 0.58, 0.69, 0.62, 0.55)[i % 5]))
# its hold as it went: drifting up, fully open twice, then steady at 0.50-0.56
BAD_HOLD = course((0.9, lambda i: 0.60 + 0.01 * i), (0.3, 0.95), (0.6, 0.45), (0.4, 1.0), (1.8, lambda i: 0.50 + 0.002 * i))


class Still(unittest.TestCase):
    def test_a_swinging_eye_in_the_green_never_locks(self):
        hs = eyes3.HalfStill()
        self.assertAlmostEqual(hs.low, 0.4)
        self.assertAlmostEqual(hs.high, 0.7)
        self.assertIsNone(run(hs, SWINGING))           # the old rule locked here after 1 s in the green
        self.assertIn(hs.phase, ("settling", "out"))

    def test_still_then_a_full_second_of_fill(self):
        hs = eyes3.HalfStill()
        pts = course((0.5, 0.9), (4.0, lambda i: 0.55 + 0.01 * (i % 3)))
        t = run(hs, pts)
        start = next(u for u, x in pts if x < 0.7)
        self.assertIsNotNone(t)
        self.assertGreaterEqual(t - start, eyes3.HALF_STILL_S + eyes3.HALF_IN_S - 0.01)   # 1 s still + 1 s fill
        self.assertLessEqual(t - start, eyes3.HALF_STILL_S + eyes3.HALF_IN_S + 2 * DT)
        self.assertEqual(hs.still_spread, 0.02)

    def test_a_blink_in_the_fill_pauses_it(self):
        hs = eyes3.HalfStill()
        pts = course((1.5, 0.55), (0.3, 0.1), (2.0, 0.55))       # still, fill 0.5 s, blink 0.3 s, back
        t = run(hs, pts)
        self.assertIsNotNone(t)
        base = run(eyes3.HalfStill(), course((1.5, 0.55), (2.0, 0.55)))
        self.assertGreaterEqual(t - base, 0.3 - DT)      # the blink's 0.3 s added (and at most 0.3 s more,
        self.assertLessEqual(t - base, 0.3 + 0.3)        # the pictures left out around it), nothing started again
        hs2 = eyes3.HalfStill()
        t2 = run(hs2, course((1.5, 0.55), (0.7, 0.1), (3.0, 0.55)))  # a long blink: from the start
        self.assertAlmostEqual(t2, 1.5 + 0.7 + 2.0, delta=3 * DT)

    def test_real_blinks_with_pictures_on_the_way_only_pause(self):
        """Eye thread, Dec 27 eve: a real blink has pictures on the way down and up (0.42, 0.35 ...). 1.5 s at 0.55,
        the blink, 0.55 again: done at most 0.3 s later than without the blink plus the blink's own length."""
        base = run(eyes3.HalfStill(), course((1.5, 0.55), (3.0, 0.55)))
        for blink in ((0.42, 0.2, 0.05, 0.1, 0.34, 0.5), (0.35, 0.1, 0.1, 0.35), (0.1, 0.1, 0.1, 0.1)):
            pts = course((1.5, 0.55), (len(blink) * DT, lambda i, b=blink: b[i]), (3.0, 0.55))
            t = run(eyes3.HalfStill(), pts)
            self.assertIsNotNone(t, blink)
            self.assertLessEqual(t - base, len(blink) * DT + 0.3, (blink, t, base))

    def test_leaving_the_green_upward_resets_at_once(self):
        hs = eyes3.HalfStill()
        t = run(hs, course((1.7, 0.55), (DT, 0.8), (3.0, 0.55)))
        self.assertAlmostEqual(t, 1.7 + DT + 2.0, delta=3 * DT)

    def test_a_slow_drift_through_the_green(self):
        """0.70 down to 0.40 in 3 s (0.10 a second): never 0.08 still... 0.10/s over 1 s is 0.10 > 0.08."""
        hs = eyes3.HalfStill()
        self.assertIsNone(run(hs, course((3.0, lambda i: 0.70 - 0.1 * i * DT))))
        hs2 = eyes3.HalfStill()                          # half as fast (0.05 a second): still, it records
        self.assertIsNotNone(run(hs2, course((6.0, lambda i: 0.70 - 0.05 * i * DT))))


class HoldJudge(unittest.TestCase):
    def test_the_bad_hold_fails(self):
        t, x = zip(*BAD_HOLD)
        j = eyes3.half_hold_judge(t, x, 4.0)
        self.assertEqual(j["check"], "unsteady", j)
        self.assertGreater(j["hold_spread"], eyes3.HALF_HOLD_SPREAD)

    def test_steady_ok_blinks_and_edges_left_out(self):
        pts = course((0.3, 1.0), (1.0, 0.55), (0.2, 0.05), (2.4, 0.56), (0.1, 1.0))
        t, x = zip(*pts)
        j = eyes3.half_hold_judge(t, x, 4.0)
        self.assertEqual((j["check"], j["hold_spread"]), ("ok", 0.01))

    def test_outside_the_green(self):
        t, x = zip(*course((4.0, 0.85)))
        self.assertEqual(eyes3.half_hold_judge(t, x, 4.0)["check"], "not_half")
        self.assertEqual(eyes3.half_hold_judge([], [], 4.0)["check"], "no_data")


class HalfRun(Base):
    HALF = eyes3.item("half_closed", "half", "ahead", "Close your eyes halfway.", 4)

    def go(self, hold_rel, target_rel=0.55):
        """In the run: target_rel until the hold, hold_rel(n) in hold n (fake shut of the clock: values per phase)."""
        n = {"holds": 0}
        orig = eyes3.EyeRunV3._do_hold

        def do_hold(self_, it, *a, **kw):
            n["holds"] += it["label"] == "half_closed"
            return orig(self_, it, *a, **kw)
        eyes3.EyeRunV3._do_hold = do_hold
        self.addCleanup(setattr, eyes3.EyeRunV3, "_do_hold", orig)

        def live(b):
            if not any(s.get("phase") == "count" for s in b.segments):
                return eyes_at(1.0)
            if any(s.get("phase") == "target" for s in b.segments) and n["holds"]:
                return eyes_at(hold_rel(n["holds"]))
            return eyes_at(target_rel)
        return run3(self, live=live, items=[REF, self.HALF], scale=0.05, live_scale=0.05, check=True)

    def test_steady_hold_ok(self):
        b, r, out, m, *_ = self.go(lambda n: 0.55)
        hold = [s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold"]
        self.assertEqual([s["check"] for s in hold], ["ok"])
        self.assertEqual(m["flagged"], [])

    def test_open_hold_once_more_then_flagged(self):
        b, r, out, m, *_ = self.go(lambda n: 1.0 if n == 1 else 0.95)
        hold = [s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold"]
        self.assertEqual([s["check"] for s in hold], ["repeat", "failed"])
        self.assertEqual([f["why"] for f in m["flagged"]], ["not half closed"])
        self.assertIn(eyes3.LINES3["again"], self.said)

    def test_open_hold_then_good(self):
        b, r, out, m, *_ = self.go(lambda n: 1.0 if n == 1 else 0.55)
        hold = [s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold"]
        self.assertEqual([s["check"] for s in hold], ["repeat", "ok"])
        self.assertEqual(m["flagged"], [])

    def test_giving_up_only_flags(self):
        b, r, out, m, *_ = self.go(lambda n: 1.0, target_rel=1.0)
        tgt = [s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "target"]
        hold = [s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold"]
        self.assertEqual([s["target"] for s in tgt], ["no"])
        self.assertEqual([s["check"] for s in hold], ["failed"])
        self.assertEqual(len(m["flagged"]), 1)


if __name__ == "__main__":
    unittest.main()
