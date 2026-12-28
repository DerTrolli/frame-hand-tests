"""Several eye runs per headset position (`eyes --run levels,faces1`, eye thread Dec 26). The runs are fakes that
write a manifest the way a finished run does; the order, the wears, the fits and the restarts are what is tested."""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import eyes  # noqa: E402
import eyes3  # noqa: E402


class FakeRuns:
    """v3_class stand-in. plan: list of outcomes handed out in order (default finished)."""

    def __init__(self, plan=None):
        self.plan, self.done, self.n = list(plan or []), [], 0

    def __call__(self, run):
        outer = self

        class Run:
            def __init__(self, client, say, voice_wait, worn, person, place, light, version, consent, wear, fit=None,
                         **kw):
                self.meta = dict(person=person, wear=wear, fit=fit, routine=eyes3.ROUTINES[run])
                self.kw = kw

            def run(self):
                outcome = outer.plan.pop(0) if outer.plan else "finished"
                outer.n += 1
                outer.done.append(dict(run=run, outcome=outcome, **self.meta))
                sess = f"s{len(os.listdir(eyes.eye_root())) if os.path.isdir(eyes.eye_root()) else 0:03d}"
                d = os.path.join(eyes.eye_root(), sess)
                os.makedirs(d)
                json.dump(dict(outcome=outcome, meta=self.meta), open(os.path.join(d, "manifest.json"), "w"))
                return dict(outcome=outcome, message="", session=sess)
        return Run


class RunSet(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.env = dict(os.environ)
        os.environ["HOME"] = self.td
        os.environ["XDG_RUNTIME_DIR"] = self.td
        os.environ["HANDREC_EYE_ROOT"] = os.path.join(self.td, "eye-shots")
        os.environ["XDG_STATE_HOME"] = os.path.join(self.td, "state")
        os.environ.pop("HANDREC_EYE_STATE", None)
        self.said, self.worn = [], [True]
        self.orig = eyes.v3_class

    def tearDown(self):
        eyes.v3_class = self.orig
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.td, ignore_errors=True)

    def go(self, runs, fake, wears=3):
        eyes.v3_class = fake
        offs = []

        def wait_worn(want):
            offs.append(want)
            self.worn[0] = want
            return True
        return eyes.run_wears(lambda: None, self.said.append, lambda: None, lambda: self.worn[0], wait_worn, "p1",
                              "bedroom", "C", "test", {}, wears=wears, run=runs, log=lambda m: None,
                              step_scale=0.001, sleep=lambda s: None, run_kw={"levels": dict(extra=1)})

    def test_normal_order_three_positions(self):
        fake = FakeRuns()
        self.go("levels,faces1", fake)
        got = [(d["run"], d["wear"], d["fit"]) for d in fake.done]
        self.assertEqual(got, [("levels", 1, "usual"), ("faces1", 1, "usual"), ("levels", 2, "higher"),
                               ("faces1", 2, "higher"), ("levels", 3, "lower"), ("faces1", 3, "lower")])
        self.assertEqual(self.said.count(eyes.LINES["set_break"]), 3)
        self.assertEqual(self.said[-1], eyes.LINES["set_done"])
        self.assertNotIn(eyes.LINES["all_done"], self.said)
        self.assertEqual(self.said.count(eyes.LINES["fit_higher"]), 1)
        self.assertEqual(self.said.count(eyes.LINES["fit_lower"]), 1)
        for r in ("levels", "faces1"):
            self.assertEqual(eyes.kept_runs("p1", eyes3.ROUTINES[r]), 3)

    def test_manifest_meta_has_the_set(self):
        captured = []
        fake = FakeRuns()

        def cls(run):
            c = fake(run)
            orig_run = c.run

            def run_(self_):
                captured.append(dict(self_.meta, kw=sorted(self_.kw)))
                return orig_run(self_)
            c.run = run_
            return c
        self.go("levels,faces1", cls, wears=1)
        self.assertEqual(captured[0]["run_set"], ["levels", "faces1"])
        self.assertEqual((captured[0]["set_index"], captured[1]["set_index"]), (0, 1))
        self.assertEqual(captured[0]["set_position"], 1)
        self.assertIn("extra", captured[0]["kw"])           # run_kw goes to its own run only
        self.assertNotIn("extra", captured[1]["kw"])

    def test_taken_off_in_the_second_run(self):
        fake = FakeRuns(["finished", "finished", "finished", "taken_off"])     # position 2: faces1 comes off
        self.go("levels,faces1", fake)
        got = [(d["run"], d["wear"], d["fit"], d["outcome"]) for d in fake.done]
        self.assertEqual(got[:4], [("levels", 1, "usual", "finished"), ("faces1", 1, "usual", "finished"),
                                   ("levels", 2, "higher", "finished"), ("faces1", 2, "higher", "taken_off")])
        self.assertEqual(got[4], ("faces1", 3, "higher", "finished"))        # again, new wear, same fit
        self.assertEqual(got[5:], [("levels", 4, "lower", "finished"), ("faces1", 4, "lower", "finished")])
        for r in ("levels", "faces1"):
            self.assertEqual(eyes.kept_runs("p1", eyes3.ROUTINES[r]), 3)

    def test_restart_halfway(self):
        fake = FakeRuns(["finished", "finished", "finished", "error"])        # stops in position 2's second run
        self.go("levels,faces1", fake)
        self.assertEqual([d["run"] for d in fake.done], ["levels", "faces1", "levels", "faces1"])
        self.assertEqual(eyes.kept_runs("p1", eyes3.ROUTINES["levels"]), 2)
        self.assertEqual(eyes.kept_runs("p1", eyes3.ROUTINES["faces1"]), 1)
        fake2 = FakeRuns()
        self.said.clear()
        self.go("levels,faces1", fake2)
        got = [(d["run"], d["wear"], d["fit"]) for d in fake2.done]
        # levels has position 2 already: only faces1 at "higher", on a new wear (a restart can't tell), then lower
        self.assertEqual(got, [("faces1", 3, "higher"), ("levels", 4, "lower"), ("faces1", 4, "lower")])
        self.assertEqual(self.said[0], eyes.LINES["fit_higher"])

    def test_taken_off_in_the_break(self):
        fake = FakeRuns()
        eyes.v3_class = fake
        breaks = []

        def say(t):
            self.said.append(t)
            if t == eyes.LINES["set_break"] and not breaks:
                breaks.append(1)
                self.worn[0] = False                  # taken off during the first short break

        def wait_worn(want):
            self.worn[0] = want
            return True
        eyes.run_wears(lambda: None, say, lambda: None, lambda: self.worn[0], wait_worn, "p1", "bedroom", "C",
                       "test", {}, wears=1, run="levels,faces1", log=lambda m: None, step_scale=0.001,
                       sleep=lambda s: None)
        self.assertEqual([(d["run"], d["wear"], d["fit"]) for d in fake.done],
                         [("levels", 1, "usual"), ("faces1", 2, "usual")])
        self.assertEqual(self.said[-1], eyes.LINES["set_done"])

    def test_the_wearer_decides_when_the_next_run_starts(self):
        """Dec 27 eve (coordinator: 10 s is short for tired eyes): between two runs it waits until the headset came
        off and is back on (a new wear, the same fit), or eyes --continue (the same wear); no speech needed."""
        fake = FakeRuns()
        eyes.v3_class = fake
        eyes.PAUSE = eyes.Pause(log=lambda m: None)
        self.addCleanup(setattr, eyes, "PAUSE", None)
        t, state = [0.0], {"n": 0, "back": None}

        def say(text):
            self.said.append(text)
            if text == eyes.LINES["off_on"]:
                state["n"] += 1
                if state["n"] == 1:
                    self.worn[0], state["back"] = False, 30     # first break: off for 3 s, then on again
                else:
                    state["cont"] = True                         # second break: stays on, the command goes on

        def sleep(s):
            t[0] += 0.1
            if state.pop("cont", None):
                eyes.PAUSE.resume("eyes --continue")
            if state["back"] is not None:
                state["back"] -= 1
                if state["back"] <= 0:
                    self.worn[0], state["back"] = True, None

        def wait_worn(want):
            self.worn[0] = want
            return True
        eyes.run_wears(lambda: None, say, lambda: None, lambda: self.worn[0], wait_worn, "p1", "bedroom", "C",
                       "test", {}, wears=1, run="levels,faces1,faces2", log=lambda m: None, step_scale=0.001,
                       sleep=sleep, clock=lambda: t[0])
        self.assertEqual([(d["run"], d["wear"], d["fit"]) for d in fake.done],
                         [("levels", 1, "usual"), ("faces1", 2, "usual"), ("faces2", 2, "usual")])
        self.assertGreaterEqual(t[0], 3.0 + eyes.BACK_ON_S)             # it waited for the wearer, not 10 s
        self.assertEqual(self.said.count(eyes.LINES["off_on"]), 2)
        self.assertEqual(self.said[-1], eyes.LINES["set_done"])

    def test_off_too_long_in_the_break_ends_the_set(self):
        """Eye thread, Dec 27 eve: nobody else is recorded after the wearer left: off OFF_LIMIT_S in the break ends."""
        fake = FakeRuns()
        eyes.v3_class = fake
        eyes.PAUSE = eyes.Pause(log=lambda m: None)
        self.addCleanup(setattr, eyes, "PAUSE", None)
        t = [0.0]

        def say(text):
            self.said.append(text)
            if text == eyes.LINES["off_on"]:
                self.worn[0] = False                # and never back on

        def sleep(s):
            t[0] += 1.0
        eyes.run_wears(lambda: None, say, lambda: None, lambda: self.worn[0], lambda w: True, "p1", "bedroom", "C",
                       "test", {}, wears=1, run="levels,faces1", log=lambda m: None, step_scale=0.001, sleep=sleep,
                       clock=lambda: t[0])
        self.assertEqual([d["run"] for d in fake.done], ["levels"])
        self.assertEqual(eyes.PAUSE.ended, "off_limit")
        self.assertNotIn(eyes.LINES["set_done"], self.said)

    def test_a_restart_of_one_run_is_a_new_wear(self):
        """Eye thread, Dec 27 eve: run_set counted a restart as a new wear, run_wears did not (wear 1 and 1)."""
        for n in (1, 2):
            fake = FakeRuns(["error"])
            eyes.v3_class = fake
            eyes.run_wears(lambda: None, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
                           "bedroom", "C", "test", {}, wears=1, run="eyes", log=lambda m: None)
            self.assertEqual(fake.done[0]["wear"], n)

    def test_back_on_is_waited_for_at_most_the_off_limit(self):
        import threading
        import handrec
        t = [0.0]

        def sleep(s):
            t[0] += s
        w = handrec.worn_waiter(lambda: False, threading.Event(), sleep, lambda: t[0])
        self.assertFalse(w(True))
        self.assertAlmostEqual(t[0], eyes.OFF_LIMIT_S, delta=0.5)
        t[0] = 0.0
        w_on = handrec.worn_waiter(lambda: True, threading.Event(), sleep, lambda: t[0])
        self.assertFalse(w_on(False))                    # taking it off: 600 s as before
        self.assertAlmostEqual(t[0], 600, delta=0.5)
        self.assertTrue(handrec.worn_waiter(lambda: True, threading.Event(), sleep, lambda: t[0])(True))

    def test_single_run_unchanged(self):
        fake = FakeRuns()
        eyes.v3_class = fake
        rs = eyes.run_wears(lambda: None, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
                            "bedroom", "C", "test", {}, wears=2, run="levels", log=lambda m: None,
                            run_kw={"levels": dict(extra=1), "pupils": dict(flash=True)})
        self.assertEqual([r["outcome"] for r in rs], ["finished", "finished"])
        self.assertEqual(self.said[-1], eyes.LINES["set_done"])          # two asked: not "All three..."
        self.assertNotIn(eyes.LINES["all_done"], self.said)

    def test_lines_have_german(self):
        de = json.load(open(os.path.join(os.path.dirname(HERE), "lang_de.json")))
        for k in ("set_done", "set_break"):
            self.assertIn(eyes.LINES[k], de)
        self.assertIn(eyes.LINES["set_done"], eyes.spoken_lines())


if __name__ == "__main__":
    unittest.main()
