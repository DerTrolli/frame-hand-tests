"""Pause and go on in the V3 eye runs (Trolli, Dec 26): a paused part is kept but never counts, the run goes on in
a new Babble session with the reference holds again and the interrupted section from its start."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import eyes  # noqa: E402
import eyes3  # noqa: E402
from test_eyes import Base, eyes_at, loop_dots  # noqa: E402
from test_eyes3 import FakeCard, FakeSounds  # noqa: E402


class Pause(Base):
    def setUp(self):
        super().setUp()
        eyes.PAUSE = eyes.Pause(log=lambda m: None)
        self.worn = True
        self.pause_at = []          # cues: a pause is asked when this one is said (one per pause)
        self.off_in_pause = False

    def tearDown(self):
        eyes.PAUSE = None
        super().tearDown()

    def say(self, text):
        self.said.append(text)
        if self.pause_at and text == self.pause_at[0]:
            self.pause_at.pop(0)
            eyes.PAUSE.request("test")
        if text in (eyes.LINES["paused"], eyes.LINES["paused_quiet"]):
            if self.off_in_pause:
                self.worn = False
            self.worn_after = True
            eyes.PAUSE.resume("test")

    def go(self, run="levels", serve=True):
        if serve:
            self.serve(live=lambda b: eyes_at(1.0))

        def make(resume):
            return eyes3.EyeRunV3(eyes.Client(), self.say, lambda: None, lambda: self.worn, "p1", "bedroom", "C",
                                  "test", self.consent, 1, step_scale=0.01, log=lambda m: None, live_scale=0.05,
                                  live_poll_s=0.01, ready_scale=0.01, dots=loop_dots(), card=FakeCard(),
                                  sounds=FakeSounds(), run=run, cut=0, resume=resume)

        def wait_worn(want):
            self.worn = want
            return True
        res = eyes.run_parts(make, self.say, lambda: None, lambda: self.worn, wait_worn, log=lambda m: None,
                             sleep=lambda s: None)
        ms = [json.load(open(os.path.join(eyes.eye_root(), s, "manifest.json"))) for s in res["parts"]]
        return res, ms

    def items(self, run="levels"):
        return eyes3.script(run, 1, cut=0)

    @staticmethod
    def mid(its):
        """A section in the middle whose cue is said once (levels v4: "Laugh, halfway.")."""
        return next(i for i, it in enumerate(its) if it["cue"] == "Laugh, halfway.")

    def test_pause_in_the_middle_of_a_section(self):
        its = self.items()
        k = self.mid(its)
        self.pause_at = [its[k]["cue"]]
        res, ms = self.go()
        self.assertEqual(res["outcome"], "finished", res)
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        p, f = ms
        self.assertEqual(p["paused"]["interrupted_section"], k)
        self.assertTrue(all(s.get("interrupted") for s in p["segments"] if s["step"] == k))
        self.assertIn("interrupted", [s["label"] for s in p["segments"]])
        self.assertFalse(any(s.get("interrupted") for s in p["segments"] if s["step"] < k))
        refs = [i for i in range(k) if its[i].get("ref") or its[i]["label"] == "shut"]
        self.assertEqual(refs, [0, 1])
        self.assertEqual(f["meta"]["resume"]["first_section"], k)
        self.assertEqual(f["meta"]["resume"]["repeated_references"], refs)
        self.assertEqual(f["meta"]["resume"]["continues"], res["parts"][0])
        self.assertEqual(f["sections"], refs + list(range(k, len(its))))
        self.assertFalse(f["meta"]["resume"]["off_in_pause"])
        self.assertEqual(eyes.kept_runs("p1", "levels-v4"), 1)          # the paused part never counts
        self.assertEqual(self.said.count(eyes.LINES["paused_quiet"]), 1)     # no listener in tests: "Pause." only
        self.assertEqual(self.said.count(eyes.LINES["resumed"]), 1)
        for m in ms:                                                     # every part's times are its own, in order
            ts = [(s["start_ns"], s["end_ns"]) for s in m["segments"]]
            self.assertTrue(all(a <= b for a, b in ts))

    def test_a_section_flagged_before_the_pause_is_named_at_the_end(self):
        """Eye thread, review of d810ac2: the end only knew the last part's flags. Here the eyes stay open (fake
        values 1.0), so the shut hold fails in the first part; after the pause the eyes are shut."""
        its = self.items()
        k = self.mid(its)
        self.pause_at = [its[k]["cue"]]
        state = {"paused": False}
        orig_say = self.say

        def say(text):
            orig_say(text)
            if text == eyes.LINES["resumed"]:
                state["paused"] = True
        self.say = say
        self.serve(live=lambda b: eyes_at(0.1 if state["paused"] and self.said[-1] == eyes3.LINES3["shut"]
                                          else 1.0))
        res, ms = self.go(serve=False)
        p, f = ms
        self.assertIn("shut", [x["label"] for x in p["flagged"]])         # (and the unmoved laughs: values 1.0)
        self.assertNotIn("shut", [x["label"] for x in f["flagged"]])     # shut again after the pause: fine
        self.assertEqual(f["flagged_earlier_parts"][0]["part_session"], res["parts"][0])
        self.assertIn("shut (section 1: eyes open in the shut hold)", res["message"])
        self.assertEqual(self.said.count(eyes.LINES["flagged_end"]), 1)  # once, at the very end

    def test_two_pauses_in_a_row(self):
        its = self.items()
        ks = [self.mid(its), None, next(i for i, it in enumerate(its) if it["kind"] == "half")]
        self.pause_at = [its[ks[0]]["cue"], its[ks[2]]["cue"]]
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "paused", "finished"])
        self.assertEqual(ms[0]["paused"]["interrupted_section"], ks[0])
        self.assertEqual(ms[1]["paused"]["interrupted_section"], ks[2])
        self.assertEqual(ms[2]["meta"]["resume"]["continues"], res["parts"][1])
        self.assertEqual(ms[2]["meta"]["resume"]["part"], 3)
        self.assertEqual(ms[2]["sections"][:2], [0, 1])
        self.assertEqual(ms[2]["sections"][2], ks[2])
        self.assertEqual(eyes.kept_runs("p1", "levels-v4"), 1)

    def test_a_second_pause_in_the_repeated_references_goes_on_at_the_same_section(self):
        its = self.items()
        k = self.mid(its)
        self.pause_at = [its[k]["cue"], its[1]["cue"]]                  # the second in the repeated "eyes shut"
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "paused", "finished"])
        self.assertEqual(ms[1]["paused"]["interrupted_section"], k)
        self.assertEqual(ms[2]["meta"]["resume"]["first_section"], k)

    def test_a_staircase_after_a_pause_gets_this_part_s_own_full_faces(self):
        """Eye thread, review of fac2044: the resumed part repeats the full pairs when a staircase is still ahead."""
        its = self.items()
        k = next(i for i, it in enumerate(its) if it["kind"] == "stair")
        self.pause_at = [its[k]["cue"]]                 # said only with a bar (scale known)
        full = [i for i, it in enumerate(its) if it.get("full_pair")]
        holder = {}
        orig = eyes3.EyeRunV3.__init__

        def init(self_, *a, **kw):
            orig(self_, *a, **kw)
            holder["r"] = self_

        def live(b):
            r = holder.get("r")
            st = r.card.st if r is not None and r.card is not None else None
            now = getattr(r, "step_now", None) or {}
            if not st or r.live_ref is None:
                return eyes_at(1.0)
            barc = st.get("barc")
            if barc and barc.get("zone") and st["phase"] in ("stair", "hold") and now.get("kind") == "stair":
                lo, hi = barc["zone"]
                p = (lo + hi) / 2 if hi is not None else lo + 0.1
                return eyes_at(1 - p * 0.5)
            if now.get("full_pair") and st["phase"] in ("go", "hold"):
                return eyes_at(0.5)
            return eyes_at(1.0)
        self.serve(live=live)
        eyes3.EyeRunV3.__init__ = init
        try:
            res, ms = self.go(serve=False)
        finally:
            eyes3.EyeRunV3.__init__ = orig
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"], res)
        f = ms[1]
        self.assertEqual(f["meta"]["resume"]["repeated_references"], [0, 1] + full)
        self.assertAlmostEqual(f["level_scale"]["laugh"]["scale"], 0.5, places=2)
        holds = [s for s in f["segments"] if s["phase"] == "hold" and s.get("asked_share") is not None]
        self.assertTrue(holds and all(s["guided"] == "bar" for s in holds))

    def test_pause_in_the_last_section(self):
        its = self.items()
        self.pause_at = [its[-1]["cue"]]
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        self.assertEqual(ms[1]["sections"], [0, 1, len(its) - 1])

    def test_pause_after_the_last_section_waits_before_the_next_run(self):
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["finished"])
        eyes.PAUSE.request("test")                  # asked in the closing words: this run is complete
        n = len(self.said)
        res, ms = self.go(serve=False)              # the next run waits for "weiter" before it starts
        self.assertEqual(self.said[n:n + 2], [eyes.LINES["paused_quiet"], eyes.LINES["resumed"]])
        self.assertEqual([m["outcome"] for m in ms], ["finished"])
        self.assertEqual(eyes.kept_runs("p1", "levels-v4"), 2)

    def test_off_in_the_pause_is_marked_and_the_references_come_again(self):
        its = self.items()
        k = next(i for i, it in enumerate(its) if it["kind"] == "move")
        self.pause_at = [its[k]["cue"]]
        self.off_in_pause = True
        res, ms = self.go()
        self.assertEqual(res["outcome"], "finished", res)
        self.assertTrue(ms[1]["meta"]["resume"]["off_in_pause"])
        self.assertEqual(ms[1]["sections"][:2], [0, 1])

    def test_again_after_a_pause_says_the_whole_cue(self):
        its = eyes3.script("eyes", 1, cut=0)
        k = next(i for i, it in enumerate(its) if it["again"] and it["label"] != its[0]["label"])
        r = eyes3.EyeRunV3(eyes.Client(), self.say, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                           self.consent, 1, run="eyes", cut=0, resume=dict(item=k, part=2, **{"from": "x"}))
        first = r.items[r.item_map.index(k)]
        self.assertFalse(first["again"])
        self.assertNotEqual(first["cue"], eyes3.LINES3["again"])

    def test_without_pause_nothing_changes(self):
        eyes.PAUSE = None
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["finished"])
        self.assertEqual(ms[0]["sections"], list(range(len(self.items()))))
        self.assertNotIn("resume", ms[0]["meta"])


class Ipd(Base):
    """Trolli, Dec 26: the lens distance in every recording, unknown never a default; a clear change is said."""

    def tearDown(self):
        eyes.IPD_NOW = lambda: None
        super().tearDown()

    def test_saved_in_every_manifest_and_compared(self):
        self.serve()
        eyes.IPD_NOW = lambda: 0.0650
        r, out = self.run_once()
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual((m["ipd"]["start_m"], m["ipd"]["end_m"], m["ipd"]["changed"]), (0.065, 0.065, False))
        self.assertEqual(m["ipd"]["changes"], [])
        line, off = eyes.ipd_note("p1", 0.0650)
        self.assertFalse(off)
        self.assertIn("65.00 mm", line)
        line, off = eyes.ipd_note("p1", 0.0654)
        self.assertTrue(off, line)
        self.assertFalse(eyes.ipd_note("p1", 0.0652)[1])
        self.assertFalse(eyes.ipd_note("p2", 0.0700)[1])            # another person: nothing to compare
        self.assertIn("unknown", eyes.ipd_note("p1", None)[0])

    def test_target_wins_and_changes_are_logged(self):
        eyes.set_ipd_target("p1", 0.065)
        self.assertFalse(eyes.ipd_note("p1", 0.0652)[1])
        self.assertTrue(eyes.ipd_note("p1", 0.0666)[1])
        d = eyes.Dots(lambda line: None)
        seen = []
        d.on_ipd_change = lambda a, b: seen.append((a, b))
        d.on_event(["ipd", "0.065012835"])
        d.on_event(["ipd", "0.065012835"])
        d.on_event(["ipd", "0.066700000"])
        self.assertEqual(seen, [(0.065012835, 0.0667)])
        eyes.IPD_LOG = lambda: list(d.ipd_log)
        rec = eyes.ipd_record(0.065012835, 0.0667, since_ns=0)
        self.assertTrue(rec["changed"])
        self.assertEqual([c["m"] for c in rec["changes"]], [0.065012835, 0.065012835, 0.0667])
        eyes.IPD_LOG = lambda: []

    def test_only_a_real_turn_pauses_and_only_with_the_listener(self):
        class R:
            ipd_start = 0.0650
        self.assertFalse(eyes.ipd_should_pause(R(), 0.06501, True))         # a flicker: saved, no pause
        self.assertFalse(eyes.ipd_should_pause(R(), 0.06529, True))
        self.assertTrue(eyes.ipd_should_pause(R(), 0.0653, True))          # 0.3 mm from this part's start
        self.assertTrue(eyes.ipd_should_pause(R(), 0.0646, True))
        self.assertFalse(eyes.ipd_should_pause(R(), 0.0660, False))        # no "weiter" possible: never trapped
        self.assertFalse(eyes.ipd_should_pause(None, 0.0660, True))        # no run going
        R.ipd_start = None
        self.assertFalse(eyes.ipd_should_pause(R(), 0.0660, True))

    def test_german_has_no_spoken_pause(self):
        import handrec
        import lang
        was = lang.current()
        try:
            lang.set_current("de")
            self.assertIsNone(handrec.eye_listener(None, eyes.Pause(log=lambda m: None), None))
        finally:
            lang.set_current(was)

    def test_unknown_is_never_a_default(self):
        self.serve()
        r, out = self.run_once()
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual((m["ipd"]["start_m"], m["ipd"]["end_m"]), ("unknown", "unknown"))


class Command(unittest.TestCase):
    def test_pause_and_continue_need_a_running_eye_run(self):
        import tempfile
        import handrec
        env = dict(os.environ)
        try:
            os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp()
            self.assertEqual(handrec.main(["eyes", "--pause"]), 1)
            self.assertEqual(handrec.main(["eyes", "--continue"]), 1)
        finally:
            os.environ.clear()
            os.environ.update(env)


if __name__ == "__main__":
    unittest.main()
