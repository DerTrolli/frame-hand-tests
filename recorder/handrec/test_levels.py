"""The levels run and the neutral check before the count (EYE-RUN-V3-LEVELS.md). Synthetic data only."""
import hashlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))         # recorder/lang.py, before anything imports canvas
import eyecard  # noqa: E402
import eyes3  # noqa: E402
from test_eyes import Base, eyes_at  # noqa: E402
from test_eyes3 import REF, run3  # noqa: E402

# the eyes and faces step lists (section 2 must not change them): eyes as at d4928ad; faces with the new cut ranks
# (eye thread, Dec 26: third repeats ahead first, then the second sun squint, then smile), steps otherwise as at d4928ad
OLD = {("eyes", 1): "382a9610f5be0e61", ("eyes", 2): "382a9610f5be0e61", ("eyes", 3): "382a9610f5be0e61",
       ("faces", 1): "e9d208c958ff5f9d", ("faces", 2): "4097051a21d3f589", ("faces", 3): "d231075f6fb9b187"}

# the same at d4928ad, cut ranks left out
FACES_NO_CUT = {1: "b08d13a67dfd8bb3", 2: "c70f511d19685265", 3: "551af6f956c1cd65"}


def fp(items):
    """Dec 26 eve: only the shut cue's words changed (no tone while shut); the guard keeps the rest pinned."""
    old = {eyes3.LINES3["shut"]: "Close both eyes. Open them at the tone.",
           "Look at the dot, as if you're talking to someone.": "Look at me, as if we're talking.",
           "First, look at the dot, as if you're talking to someone.": "First, look at me, as if we're talking."}
    items = [dict(i, cue=old[i["cue"]]) if i.get("cue") in old else i for i in items]
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()[:16]


class Script(unittest.TestCase):
    def test_old_runs_unchanged(self):
        for (run, w), want in OLD.items():
            self.assertEqual(fp(eyes3.script(run, w)), want, (run, w))
        for w in (1, 2, 3):                      # faces: only the cut ranks moved
            no_cut = lambda it: {k: v for k, v in it.items() if k != "cut"}
            self.assertEqual(fp([no_cut(i) for i in eyes3.script("faces", w)]), FACES_NO_CUT[w])
        self.assertEqual(eyes3.fixed_seconds(eyes3.script("eyes", 1), False), 300.6)      # shut: no 3-2-1 (-1.5 s)
        self.assertEqual(eyes3.fixed_seconds(eyes3.script("faces", 1), True), 454.75)

    def test_levels_steps(self):
        for w in (1, 2, 3):
            st = eyes3.script("levels", w)
            self.assertEqual([(i["label"], i["kind"]) for i in st[:4]],
                             [("normal_open", "hold"), ("shut", "hold"), ("laugh", "move"), ("evil_squint", "move")])
            self.assertEqual(st[0].get("ref"), "ahead")
            self.assertEqual([i["strength"] for i in st[2:4]], ["full", "full"])
            mix = st[4:-1]
            self.assertEqual(sorted((i["label"], i["kind"]) for i in mix),
                             sorted([(lb, kd) for lb in ("laugh", "evil_squint") for kd in ("two", "slow")] * 2))
            labels = [i["label"] for i in st[2:-1]]
            self.assertFalse([k for k in range(len(labels) - 2) if labels[k] == labels[k + 1] == labels[k + 2]])
            self.assertEqual((st[-1]["label"], st[-1]["kind"]), ("half_closed", "half"))
            for i in mix:
                self.assertEqual(i["pace"], "slow" if i["kind"] == "slow" else "normal")
                self.assertTrue(i["loose"])
            slow = [i for i in mix if i["kind"] == "slow"]
            self.assertTrue(all((i["ramp"], i["hold"], i["rest"]) == (4, 2, 4) for i in slow))
            two = [i for i in mix if i["kind"] == "two"]
            self.assertTrue(all((i["ramp"], i["hold"], i["rest"]) == (2, 2, 2) for i in two))
        orders = {tuple((i["label"], i["kind"]) for i in eyes3.script("levels", w)) for w in (1, 2, 3)}
        self.assertEqual(len(orders), 3)
        self.assertEqual(eyes3.script("levels", 1), eyes3.script("levels", 1))

    def test_levels_short_lines(self):
        """Eye thread, Dec 26: the full cue the first time per expression and kind, then short, still naming it."""
        short = {"Laugh, just a little.", "Very angry, just a little.", "Laugh, slowly.", "Very angry, slowly."}
        for w in (1, 2, 3):
            seen = set()
            for i in eyes3.script("levels", w):
                if i["kind"] not in ("two", "slow"):
                    continue
                key = (i["label"], i["kind"])
                if key in seen:
                    self.assertIn(i["cue"], short)
                    self.assertTrue(i["cue"].startswith(eyes3.LEVEL_SHORT[i["label"]]))
                else:
                    self.assertTrue(i["cue"].startswith(eyes3.LEVEL_BASE[i["label"]]))
                    seen.add(key)
                self.assertNotEqual(i["cue"], eyes3.LINES3["again"])
        self.assertEqual(eyes3.LEVELS_LIMIT_S, 240)

    def test_levels_length(self):
        st = eyes3.script("levels", 1)
        self.assertEqual(eyes3.fixed_seconds(st, False), 162.5)     # Dec 26 eve: no 3-2-1 before shut eyes (-1.5 s)
        r = eyes3.length("levels", 1, speech=lambda t: None)
        self.assertFalse(r["complete"])
        self.assertEqual(r["limit_s"], eyes3.LEVELS_LIMIT_S)
        lines = eyes3.spoken_in(st, "levels")
        self.assertEqual(lines[:3], [eyes3.LINES3["intro_levels"], eyes3.LINES3["red_dot"],
                                     eyes3.LINES3["neutral_intro"]])
        self.assertEqual(lines.count(eyes3.LINES3["all_the_way"]), 4)

    def test_range_drawing(self):
        _, k0 = eyecard.card_state("laugh", "ramp", 0.0, 2.0, "range:0:0.4")
        _, k1 = eyecard.card_state("laugh", "ramp", 2.0, 2.0, "range:0:0.4")
        _, kb = eyecard.card_state("laugh", "rest", 4.0, 4.0, "range:1:0")
        self.assertEqual((k0, round(k1, 3), kb), (0.0, 0.4, 0.0))


def neutral_segs(m):
    return [s for s in m["segments"] if s["phase"] == "count" and "start_neutral" in s]


class Neutral(Base):
    def test_neutral_yes(self):
        items = [REF, eyes3.move("laugh", "ahead", "Laugh.")]
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0), items=items, scale=0.05, live_scale=0.05)
        self.assertEqual(out["outcome"], "finished", out)
        segs = neutral_segs(m)
        self.assertEqual(segs[0]["start_neutral"], "no_data")         # before the reference exists
        self.assertTrue(segs[1:])                                         # (a broken hold's second count too)
        self.assertEqual({s["start_neutral"] for s in segs[1:]}, {"yes"})
        self.assertEqual(self.said.count(eyes3.neutral_intro(r.run_name)), 1)
        self.assertNotIn(eyes3.LINES3["neutral_again"], self.said)

    def test_not_neutral_is_recorded_only(self):
        """Trolli, Dec 26: "Eyes open first." before a laugh made the laugh unnatural: now recorded, nothing said."""
        holder = {}
        live = lambda b: eyes_at(0.5 if holder["r"].live_ref is not None else 1.0)
        items = [REF, eyes3.move("laugh", "ahead", "Laugh.")]
        import eyes
        orig = eyes3.EyeRunV3.__init__

        def init(self_, *a, **kw):
            orig(self_, *a, **kw)
            holder["r"] = self_
        eyes3.EyeRunV3.__init__ = init
        try:
            b, r, out, m, *_ = run3(self, live=live, items=items, scale=0.05, live_scale=0.05)
        finally:
            eyes3.EyeRunV3.__init__ = orig
        self.assertEqual(out["outcome"], "finished", out)
        segs = [s for s in neutral_segs(m) if s["step"] == 1]
        self.assertEqual([(s["start_neutral"], s["count_attempt"]) for s in segs], [("no", 1)])
        self.assertEqual(self.said.count(eyes3.LINES3["neutral_again"]), 0)
        self.assertTrue([s for s in m["segments"] if s["phase"] == "hold" and s["step"] == 1])
        self.assertIsNotNone(eyes)

    def test_no_live_goes_on(self):
        items = [REF, eyes3.move("evil_squint", "ahead", "Squint.")]
        b, r, out, m, *_ = run3(self, live=None, items=items)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual({s["start_neutral"] for s in neutral_segs(m)}, {"no_data"})

    def test_relaxed_not_checked(self):
        items = [REF, eyes3.item("relaxed", "hold", "ahead", "Relax.", 3)]
        b, r, out, m, *_ = run3(self, live=None, items=items)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertFalse([s for s in neutral_segs(m) if s["step"] == 1])

    def test_half_closed_not_checked(self):
        items = [REF, eyes3.item("half_closed", "half", "ahead", "Halfway.", 4)]
        b, r, out, m, *_ = run3(self, live=None, items=items)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertFalse([s for s in neutral_segs(m) if s["step"] == 1])


class LevelsRun(Base):
    def test_whole_run_fake(self):
        b, r, out, m, card, snd, sent = run3(self, "levels", live=lambda b: eyes_at(1.0), scale=0.01,
                                             live_scale=0.05)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(m["meta"]["routine"], "levels-v3")
        self.assertEqual(self.said[0], eyes3.LINES3["intro_levels"])
        st = r.items
        for k, it in enumerate(st):
            segs = [s for s in m["segments"] if s["step"] == k]
            if it["kind"] == "two":
                holds = [s["strength"] for s in segs if s["phase"] == "hold"]
                self.assertEqual(holds, ["little", "full"])
                self.assertEqual([s["pace"] for s in segs if s["phase"] == "ramp"], ["normal", "normal"])
            if it["kind"] == "slow":
                self.assertEqual([s["phase"] for s in segs if s["phase"] in ("ramp", "hold", "back")],
                                 ["ramp", "hold", "back"])
                self.assertTrue(all(s["pace"] == "slow" for s in segs if s["phase"] in ("ramp", "back")))
        self.assertEqual(self.said.count(eyes3.LINES3["all_the_way"]), 4)
        ticks = sum(1 for e in snd.log if e["sound"] == "tick")
        counts = sum(1 for s in m["segments"] if s["phase"] == "count" and s.get("count") != "none")   # shut: silent
        self.assertEqual(ticks, 3 * counts + 4 * (eyes3.SLOW_S * 2))       # the counts, and 4 slow moves there + back
        self.assertTrue(any(s.get("motion", "").startswith("range:") for s in card.states if s.get("motion")))
        self.assert_private()


if __name__ == "__main__":
    unittest.main()
