"""Pause and go on in the V3 eye runs (Trolli, Dec 26): a paused part is kept but never counts, the run goes on in
a new Babble session with the interrupted section from its start. Dec 27 eve: no intro again; the reference holds
again only when the headset came off; the headset off is itself a pause, and back on goes on."""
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
        self.off_at = []            # cues: the headset comes off when this one is said
        self.by_headset = False     # go on by taking the headset off and on (no "next")
        self.t, self.back_on_in = 0.0, None

    def tearDown(self):
        eyes.PAUSE = None
        super().tearDown()

    PAUSE_LINES = (eyes.LINES["paused"], eyes.LINES["paused_quiet"])

    def say(self, text):
        self.said.append(text)
        if self.pause_at and text == self.pause_at[0]:
            self.pause_at.pop(0)
            eyes.PAUSE.request("test")
        if self.off_at and text == self.off_at[0]:
            self.off_at.pop(0)
            self.worn = False
        if text in self.PAUSE_LINES and self.worn is False:     # the headset off was the pause
            self.back_on_in = 5             # polls until it is back on
        elif text in self.PAUSE_LINES:
            if self.by_headset:
                self.worn, self.back_on_in = False, 5
                return
            if self.off_in_pause:           # off, and --continue while it is still off: back on a moment later
                self.worn, self.back_on_in = False, 5
            eyes.PAUSE.resume("test")

    def tick(self, s):
        """The fake sleep in the pause: the clock goes on, and the headset is back on after a few polls."""
        self.t += eyes.PAUSE_POLL_S
        if self.back_on_in is not None:
            self.back_on_in -= 1
            if self.back_on_in <= 0:
                self.worn, self.back_on_in = True, None

    def test_heard_pause_counts_only_from_the_intro_on(self):
        """Dec 27 faces1 start: the listener heard "pause" before the first line and the run paused at once."""
        eyes.PAUSE.request("heard pause")                    # while getting ready: ignored
        self.assertFalse(eyes.PAUSE.wanted())
        self.assertEqual(eyes.PAUSE.ignored, 1)
        eyes.PAUSE.request("eyes --pause")                   # the command always counts
        self.assertTrue(eyes.PAUSE.wanted())
        eyes.PAUSE.resume("test")
        heard = []
        orig = self.say

        def say(text):
            if text == eyes3.LINES3["intro_levels"]:
                heard.append(eyes.PAUSE.heard_from.is_set())
            orig(text)
        self.say = say
        res, ms = self.go()
        self.assertEqual(heard, [True])                     # armed before the intro is said
        eyes.PAUSE.request("heard pause")
        self.assertTrue(eyes.PAUSE.wanted())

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
                             sleep=self.tick, clock=lambda: self.t)
        ms = [json.load(open(os.path.join(eyes.eye_root(), s, "manifest.json"))) for s in res["parts"]]
        return res, ms

    def items(self, run="levels"):
        return eyes3.script(run, 1, cut=0)

    @staticmethod
    def mid(its):
        """A section in the middle whose cue is said once (levels v5: the angry looks' overview)."""
        return next(i for i, it in enumerate(its) if it["kind"] == "overview" and it["label"] == "angry_looks")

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
        self.assertEqual(f["meta"]["resume"]["first_section"], k)
        self.assertEqual(f["meta"]["resume"]["repeated_references"], [])     # the headset stayed on: carried
        self.assertEqual(f["meta"]["resume"]["references"], "carried")
        self.assertEqual(f["meta"]["resume"]["references_from"], res["parts"][0])
        self.assertEqual(f["meta"]["resume"]["continues"], res["parts"][0])
        self.assertEqual(f["meta"]["resume"]["earlier_parts"], res["parts"][:1])
        self.assertEqual(f["sections"], list(range(k, len(its))))
        self.assertEqual(f["live"]["reference"], p["live"]["reference"])
        self.assertFalse(f["meta"]["resume"]["off_in_pause"])
        self.assertEqual(eyes.kept_runs("p1", "levels-v5"), 1)          # the paused part never counts
        self.assertEqual(self.said.count(eyes.LINES["paused_quiet"]), 1)    # no listener: off and on to go on
        # no intro again (Trolli, Dec 27 eve: it sounded like starting over), only the resume line
        self.assertEqual(self.said.count(eyes3.LINES3["intro_levels"]), 1)
        self.assertEqual(self.said.count(eyes3.LINES3["red_dot"]), 1)
        self.assertEqual(self.said.count(eyes.LINES["resumed"]), 1)
        nxt = self.said[self.said.index(eyes.LINES["resumed"]) + 1]
        self.assertEqual(nxt, its[k]["cue"])                            # straight into the interrupted step
        for m in ms:                                                     # the parts name each other
            self.assertEqual([r["session"] for r in m["run_parts"]], res["parts"])
            self.assertEqual([r["off_in_pause_before"] for r in m["run_parts"]], [None, False])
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
        self.assertEqual(ms[2]["meta"]["resume"]["references_from"], res["parts"][0])   # measured in part 1
        self.assertEqual(ms[2]["sections"][0], ks[2])
        self.assertEqual(eyes.kept_runs("p1", "levels-v5"), 1)

    def test_a_second_pause_in_the_repeated_references_goes_on_at_the_same_section(self):
        its = self.items()
        k = self.mid(its)
        self.off_in_pause = True                                         # off: the references come again
        self.pause_at = [its[k]["cue"], its[1]["cue"]]                  # the second in the repeated "eyes shut"
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "paused", "finished"])
        self.assertEqual(ms[1]["paused"]["interrupted_section"], k)
        self.assertEqual(ms[2]["meta"]["resume"]["first_section"], k)

    def test_pause_in_the_last_section(self):
        its = self.items()
        self.pause_at = [its[-1]["cue"]]
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        self.assertEqual(ms[1]["sections"], [len(its) - 1])

    def test_pause_after_the_last_section_waits_before_the_next_run(self):
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["finished"])
        eyes.PAUSE.request("test")                  # asked in the closing words: this run is complete
        n = len(self.said)
        res, ms = self.go(serve=False)              # the next run waits for "weiter" before it starts
        self.assertEqual(self.said[n:n + 2], [eyes.LINES["paused_quiet"], eyes.LINES["resumed"]])
        self.assertEqual([m["outcome"] for m in ms], ["finished"])
        self.assertEqual(eyes.kept_runs("p1", "levels-v5"), 2)

    def test_off_in_the_pause_is_marked_and_the_references_come_again(self):
        """Also: eyes --continue while the headset is still off goes on only once it is back on (eye thread)."""
        its = self.items()
        k = next(i for i, it in enumerate(its) if it["kind"] == "move")
        self.pause_at = [its[k]["cue"]]
        self.off_in_pause = True
        res, ms = self.go()
        self.assertEqual(res["outcome"], "finished", res)
        self.assertTrue(ms[1]["meta"]["resume"]["off_in_pause"])
        self.assertEqual(ms[1]["meta"]["resume"]["references"], "repeated")    # eye thread: own open and shut
        self.assertIsNone(ms[1]["meta"]["resume"]["references_from"])
        self.assertEqual(ms[1]["sections"][:2], [0, 1])

    def test_the_headset_off_is_a_pause_and_back_on_goes_on(self):
        """Dec 27 eve: a pause that needs no speech. The finished steps stay; back on BACK_ON_S, it goes on with the
        interrupted step after its own open and shut eyes, never "taken off, not kept"."""
        its = self.items()
        k = self.mid(its)
        self.off_at = [its[k]["cue"]]
        res, ms = self.go()
        self.assertEqual(res["outcome"], "finished", res)
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        self.assertNotIn(eyes.LINES["taken_off"], self.said)
        self.assertEqual(self.said.count(eyes.LINES["paused_quiet"]), 1)
        self.assertEqual(ms[0]["paused"]["interrupted_section"], k)
        r = ms[1]["meta"]["resume"]
        self.assertTrue(r["off_in_pause"])
        self.assertEqual((r["references"], r["first_section"]), ("repeated", k))
        self.assertEqual(ms[1]["sections"], [0, 1] + list(range(k, len(its))))
        self.assertTrue(res["off_in_pause"])
        self.assertEqual([x["off_in_pause_before"] for x in ms[1]["run_parts"]], [None, True])
        self.assertGreaterEqual(self.t, eyes.BACK_ON_S)                  # it waited until it was back on that long
        self.assertEqual(self.said.count(eyes3.LINES3["intro_levels"]), 1)

    def test_a_quiet_pause_goes_on_by_taking_the_headset_off_and_on(self):
        its = self.items()
        k = self.mid(its)
        self.pause_at = [its[k]["cue"]]
        self.by_headset = True
        res, ms = self.go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        self.assertTrue(ms[1]["meta"]["resume"]["off_in_pause"])
        self.assertEqual(ms[1]["meta"]["resume"]["references"], "repeated")

    def test_wait_go_needs_the_headset_back_on_long_enough(self):
        eyes.PAUSE.request("headset off", why="off")
        seq = iter([False] * 3 + [True] * 3 + [False] + [True] * 100)
        t = [0.0]

        def sleep(s):
            t[0] += 0.5
        went, off = eyes.wait_go(lambda: next(seq), lambda: False, sleep, lambda: t[0], off=True)
        self.assertEqual((went, off), (True, True))
        self.assertFalse(eyes.PAUSE.wanted())
        self.assertGreaterEqual(t[0], 0.5 * (3 + 3 + 1) + eyes.BACK_ON_S)    # off once more in between: anew

    def test_off_too_long_ends_the_wait_on_long_stays(self):
        """Eye thread, Dec 27 eve: someone else putting the headset on an hour later must never be recorded. Off
        OFF_LIMIT_S in a row ends the pause; a pause by command with the headset on has no limit."""
        t = [0.0]

        def sleep(s):
            t[0] += 1.0
        eyes.PAUSE.request("headset off", why="off")
        went, off = eyes.wait_go(lambda: False, lambda: False, sleep, lambda: t[0], off=True)
        self.assertEqual((went, off, eyes.PAUSE.ended), (False, True, "off_limit"))
        self.assertAlmostEqual(t[0], eyes.OFF_LIMIT_S, delta=1.0)
        eyes.PAUSE.resume("test")
        eyes.PAUSE.request("eyes --pause")
        t[0] = 0.0

        def sleep2(s):
            t[0] += 1.0
            if t[0] >= 3 * eyes.OFF_LIMIT_S:
                eyes.PAUSE.resume("eyes --continue")
        went, off = eyes.wait_go(lambda: True, lambda: False, sleep2, lambda: t[0])
        self.assertEqual((went, off, eyes.PAUSE.ended), (True, False, None))

    def test_off_too_long_ends_the_run_with_its_parts_kept(self):
        its = self.items()
        k = self.mid(its)
        self.off_at = [its[k]["cue"]]
        orig = self.tick

        def tick(s):                        # never back on
            self.back_on_in = None
            orig(s)
        self.tick = tick
        res, ms = self.go()
        self.assertEqual(res["outcome"], "paused")
        self.assertEqual(res["message"], eyes.MESSAGES["off_limit"])
        self.assertEqual([m["outcome"] for m in ms], ["paused"])
        self.assertGreaterEqual(self.t, eyes.OFF_LIMIT_S)
        self.assertEqual(eyes.kept_runs("p1", "levels-v5"), 0)

    def wears_go(self):
        """A whole levels run through run_wears (the wear numbers), the headset back on by a timer."""
        import threading
        import tempfile
        os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(dir=self.td)
        self.serve(live=lambda b: eyes_at(1.0))
        was = eyes.BACK_ON_S
        eyes.BACK_ON_S = 0.2
        self.addCleanup(setattr, eyes, "BACK_ON_S", was)
        orig_say = self.say

        def say(text):
            orig_say(text)
            if text in self.PAUSE_LINES and self.worn is False:
                threading.Timer(0.3, lambda: setattr(self, "worn", True)).start()
        self.say = say

        def wait_worn(want):
            self.worn = want
            return True
        eyes.run_wears(eyes.Client, self.say, lambda: None, lambda: self.worn, wait_worn, "p1", "bedroom", "C",
                       "test", self.consent, wears=1, run="levels", log=lambda m: None, step_scale=0.01,
                       live_scale=0.05, live_poll_s=0.01, ready_scale=0.01, dots=loop_dots(), card=FakeCard(),
                       sounds=FakeSounds(), cut=0)
        ms = [json.load(open(os.path.join(eyes.eye_root(), s, "manifest.json")))
              for s in sorted(os.listdir(eyes.eye_root()))]
        return sorted(ms, key=lambda m: m["babble_session"])

    def test_off_and_on_is_a_new_wear_continue_is_not(self):
        """Eye thread, Dec 27 eve: run, off, on: part 2 has wear + 1, its own references, the same fit; going on
        without the headset off: the same wear, references carried."""
        its = self.items()
        k = self.mid(its)
        self.off_at = [its[k]["cue"]]
        ms = self.wears_go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        self.assertEqual(ms[1]["meta"]["wear"], ms[0]["meta"]["wear"] + 1)
        self.assertEqual(ms[1]["meta"]["fit"], ms[0]["meta"]["fit"])
        self.assertEqual(ms[1]["meta"]["resume"]["references"], "repeated")

    def test_continue_without_off_keeps_the_wear(self):
        its = self.items()
        k = self.mid(its)
        self.pause_at = [its[k]["cue"]]
        ms = self.wears_go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        self.assertEqual(ms[1]["meta"]["wear"], ms[0]["meta"]["wear"])
        self.assertEqual(ms[1]["meta"]["resume"]["references"], "carried")

    def test_off_while_the_next_part_gets_ready_is_an_off(self):
        """Eye thread, Dec 27 eve: after --continue, off and on in the next part's ready wait was taken as the same
        wear with carried references. Now it is a pause again: a new wear and its own references."""
        import threading
        its = self.items()
        k = self.mid(its)
        self.pause_at = [its[k]["cue"]]
        orig = eyes.EyeRun._ready_wait
        n = {"waits": 0}

        def ready_wait(self_, eye):
            n["waits"] += 1
            if n["waits"] == 2:             # the part after the pause: off for a moment, then on again
                self.worn = False
                threading.Timer(0.3, lambda: setattr(self, "worn", True)).start()
            return orig(self_, eye)
        eyes.EyeRun._ready_wait = ready_wait
        self.addCleanup(setattr, eyes.EyeRun, "_ready_wait", orig)
        ms = self.wears_go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        self.assertEqual(ms[1]["meta"]["wear"], ms[0]["meta"]["wear"] + 1)
        self.assertEqual(ms[1]["meta"]["resume"]["references"], "repeated")
        self.assertTrue(ms[1]["meta"]["resume"]["off_in_pause"])
        for m in ms:        # eye thread, Dec 28: the attempt that ended in its ready wait has no session; its off counts
            self.assertEqual([(r["part"], r["off_in_pause_before"]) for r in m["run_parts"]], [(1, None), (2, True)])

    def test_off_in_a_first_ready_wait_ends_after_the_limit(self):
        self.serve(live=lambda b: eyes_at(1.0))
        self.worn = False
        r = eyes3.EyeRunV3(eyes.Client(), self.say, lambda: None, lambda: self.worn, "p1", "bedroom", "C", "test",
                           self.consent, 1, step_scale=0.01, log=lambda m: None, ready_scale=0.002,
                           dots=loop_dots(), card=FakeCard(), sounds=FakeSounds(), run="levels", cut=0)
        out = r.run()
        self.assertEqual(out["outcome"], "off_limit")
        self.assertIsNone(out["session"])                               # nothing was started

    def test_after_an_off_the_steps_still_to_come_are_the_same(self):
        """Eye thread, Dec 27 eve: levels / faces1 / faces2 shuffle by wear; a part after an off is wear + 1 but must
        keep the first part's order. Every resume point, every run, wears 1-3: the steps still to come (cue, label,
        direction) are the same as in part 1."""
        for run in ("eyes", "levels", "faces1", "faces2"):
            for wear in (1, 2, 3):
                first = eyes3.EyeRunV3(eyes.Client(), self.say, lambda: None, lambda: True, "p1", "bedroom", "C",
                                       "test", self.consent, wear, run=run, cut=0)
                full = [(it["label"], it["dir"], it["cue"]) for it in first.items]
                for k in range(len(full)):
                    nxt = eyes3.EyeRunV3(eyes.Client(), self.say, lambda: None, lambda: True, "p1", "bedroom", "C",
                                         "test", self.consent, wear + 1, run=run, cut=0,
                                         resume=dict(item=k, part=2, off_in_pause=True, order_wear=first.order_wear,
                                                     **{"from": "x"}))
                    rest = [(it["label"], it["dir"], it["cue"]) for n, it in zip(nxt.item_map, nxt.items) if n >= k]
                    want = full[k:]
                    if rest and rest[0] != want[0]:     # "Again." at the start becomes the whole cue (tested above)
                        rest[0] = want[0] if rest[0][:2] == want[0][:2] else rest[0]
                    self.assertEqual(rest, want, (run, wear, k))
                    self.assertEqual((nxt.meta["order_wear"], nxt.wear), (wear, wear + 1))

    def test_pupils_keeps_its_order_after_an_off(self):
        import eyes_pupils

        class Screen:
            errors = []
        a = eyes_pupils.EyeRunPupils(eyes.Client(), self.say, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                                  self.consent, 1, cut=0, screen=Screen())
        b = eyes_pupils.EyeRunPupils(eyes.Client(), self.say, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                                  self.consent, 2, cut=0, screen=Screen(),
                                  resume=dict(item=0, part=2, off_in_pause=True, order_wear=1, **{"from": "x"}))
        self.assertEqual(a.meta["level_order"], b.meta["level_order"])
        self.assertEqual(a.plan, b.plan)

    def test_a_short_off_between_polls_in_the_next_ready_wait_is_an_off(self):
        """Eye thread: 0.25 s off between two polls of the camera wait: the watcher saw it, the ready wait cleared it."""
        its = self.items()
        k = self.mid(its)
        self.pause_at = [its[k]["cue"]]
        orig = eyes.EyeRun._ready_wait
        n = {"waits": 0}

        def ready_wait(self_, eye):
            n["waits"] += 1
            if n["waits"] == 2:
                self_.off_seen.set()            # as the watcher thread does for an off the polls missed
            return orig(self_, eye)
        eyes.EyeRun._ready_wait = ready_wait
        self.addCleanup(setattr, eyes.EyeRun, "_ready_wait", orig)
        ms = self.wears_go()
        self.assertEqual([m["outcome"] for m in ms], ["paused", "finished"])
        self.assertEqual(ms[1]["meta"]["wear"], ms[0]["meta"]["wear"] + 1)
        self.assertEqual(ms[1]["meta"]["resume"]["references"], "repeated")
        self.assertEqual(ms[1]["meta"]["order_wear"], ms[0]["meta"]["order_wear"])

    def test_a_resumed_part_waits_only_briefly(self):
        r = eyes3.EyeRunV3(eyes.Client(), self.say, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                           self.consent, 1, run="levels", cut=0, resume=dict(item=3, part=2, **{"from": "x"}))
        self.assertEqual(r.ready_worn_s, eyes.RESUME_WORN_S)
        self.assertEqual(r._intro_line(), eyes.LINES["resumed"])
        first = eyes3.EyeRunV3(eyes.Client(), self.say, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                               self.consent, 1, run="levels", cut=0)
        self.assertEqual(first.ready_worn_s, eyes.READY_WORN_S)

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
