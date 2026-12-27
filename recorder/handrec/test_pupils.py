"""The pupils run (eyes_pupils.py, EYE-RUN-V3-PUPILS.md): script rules, a whole fake run, the screen at every end,
the quick-change limits on the app side. The panel's own limits: panel/test_panel_core.cpp. Synthetic data only."""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))         # recorder/lang.py, before anything imports canvas
import eyes  # noqa: E402
import eyes3  # noqa: E402
import eyes_pupils as P  # noqa: E402
from test_eyes import Base, LoopPanel, eyes_at, loop_dots  # noqa: E402
from test_eyes3 import FakeSounds  # noqa: E402

SQUINTS = ("laugh", "evil_squint")


def levels(steps):
    """Each step with the screen level it runs at."""
    lv, out = None, []
    for s in steps:
        if s["kind"] == "screen":
            lv = s["level"]
        out.append((s, lv))
    return out


class Script(unittest.TestCase):
    def test_parts_and_counts(self):
        st = P.script(1)
        self.assertEqual(st[0]["kind"], "screen")
        self.assertEqual(P.quick_changes(st), 5)
        self.assertLessEqual(P.quick_changes(st), eyes.QUICK["most"])
        self.assertEqual(P.quick_changes(P.script(1, flash=False)), 0)
        self.assertNotIn(P.LINES["flash"], P.spoken(P.script(1, flash=False)))
        holds = [s["label"] for s in st if s["kind"] == "hold" and s["part"] == 2]
        self.assertEqual(holds, ["laugh", "evil_squint"] * 6)
        self.assertEqual(sum(1 for s in st if s["kind"] == "hum"), 3)
        self.assertEqual([s["at"] for s in st if s["part"] == 4 and s["kind"] == "dot"][:6],
                         [(0.0, float(p)) for p in (0, -10, -15, -20, -25, -30)])
        self.assertEqual([s["at"] for s in st if s["kind"] == "hold" and s["part"] == 4],
                         [(0.0, -15.0), (0.0, -25.0)])
        side = [s["at"][0] for s in st if s["part"] == 5 and s["kind"] == "dot"]
        self.assertEqual(side, [12, 14, 16, 18, 20, 24, 0, -12, -14, -16, -18, -20, -24, 0])

    def test_cut_order(self):
        self.assertFalse([s for s in P.script(1, cut=1) if s["part"] == 5])
        self.assertEqual(sum(1 for s in P.script(1, cut=2) if s["kind"] == "hold" and s["part"] == 2), 6)
        self.assertTrue([s for s in P.script(1, cut=0) if s["part"] == 5])

    def test_three_wears_three_orders(self):
        firsts = []
        for w in (1, 2, 3):
            lv = [s["level"] for s in P.script(w) if s["kind"] == "screen" and s["part"] == 2]
            self.assertEqual(sorted(lv), [P.DARK, P.MID, P.BRIGHT])
            firsts.append(lv[0])
        self.assertEqual(sorted(firsts), [P.DARK, P.MID, P.BRIGHT])
        self.assertEqual(P.script(4), P.script(1))

    def test_part2_squints_bracketed_4s_same_level(self):
        for w in (1, 2, 3):
            for cut in (0, 2):
                st = levels(P.script(w, cut=cut))
                for i, (s, lv) in enumerate(st):
                    if s["kind"] != "hold" or s["part"] != 2:
                        continue
                    for side in (-1, 1):
                        n = st[i + side]
                        self.assertEqual(n[0]["kind"], "open", (w, i, side))
                        self.assertEqual(n[1], lv)
                        self.assertGreaterEqual(n[0]["seconds"], 4)

    def test_every_squint_between_open_parts_same_level(self):
        for w in (1, 2, 3):
            st = levels(P.script(w))
            for i, (s, lv) in enumerate(st):
                if s["kind"] in ("hold", "hum"):
                    for side in (-1, 1):
                        self.assertIn(st[i + side][0]["kind"], ("open", "dot"), (w, i))
                        self.assertEqual(st[i + side][1], lv)

    def test_voice_never_right_before_or_in_a_squint(self):
        for w in (1, 2, 3):
            st = P.script(w)
            for i, s in enumerate(st):
                if s["kind"] in ("hold", "hum"):
                    self.assertFalse(s.get("say") or s.get("text"))
                    prev = st[i - 1]
                    if s["label"] == "shut":                             # Dec 26 eve: no tick, a silent settle
                        self.assertGreater(s.get("settle_s") or 0, 0)
                        continue
                    if s["kind"] == "hum":      # eye thread, review of fac2044: the end of the count is the go
                        self.assertTrue(prev.get("count_go"), (w, i))
                        continue
                    self.assertTrue(prev.get("squint_next"), (w, i))   # the runner keeps its last 2 s quiet
                if s["kind"] == "say":                                   # a line between parts: never next to one
                    self.assertNotIn(st[i + 1]["kind"], ("hold", "hum"))

    def test_fixed_length_and_screen_cap(self):
        for w in (1, 2, 3):
            f = P.fixed_seconds(P.script(w))
            self.assertLess(f, P.LIMIT_S)
        self.assertLess(P.LIMIT_S, 1800)      # the panel's ScreenGlide kMaxShownS

    def test_length_lists_missing_voices(self):
        r = P.length(1, speech=lambda t: None)
        self.assertFalse(r["complete"])
        self.assertEqual(P.auto_cut(1, speech=lambda t: None)["cut"], 0)
        self.assertEqual(P.auto_cut(1, speech=lambda t: 1.0)["cut"], 0)
        self.assertEqual(P.auto_cut(1, speech=lambda t: 5.0)["cut"], 1)
        self.assertEqual(P.auto_cut(1, speech=lambda t: 6.0)["cut"], 2)
        self.assertEqual(P.length(1, speech=lambda t: 0.0)["total_s"], P.fixed_seconds(P.script(1)))
        # a 1 s line inside a 5 s open part adds nothing; before a squint it needs its quiet 2 s after it
        self.assertEqual(P.run_seconds([P.step("open", "normal_open", 5, 2, say="x")], lambda t: 1.0), 5)
        self.assertEqual(P.run_seconds([P.step("open", "normal_open", 5, 2, say="x", squint_next=True)],
                                       lambda t: 4.0), 6)
        self.assertEqual(P.run_seconds([P.step("say", text="x", part=1)], lambda t: 4.0), 4)

    def test_lines_have_german_and_voice_list(self):
        import make_voice
        de = json.load(open(os.path.join(os.path.dirname(HERE), "lang_de.json")))
        for t in P.spoken_lines():
            self.assertIn(t, de)
            self.assertIn(t, make_voice.all_texts())


class QuickLimitApp(unittest.TestCase):
    def test_limits(self):
        q = eyes.QuickLimit()
        self.assertEqual(q.ask(0.0, False), "not-shown")
        self.assertIsNone(q.ask(10.0))
        self.assertEqual(q.ask(12.0), "gap")
        for k in range(5):
            self.assertIsNone(q.ask(20.0 + 5 * k))
        self.assertEqual(q.ask(100.0), "count")
        q.reset()
        self.assertIsNone(q.ask(200.0))


def run_p(test, live=None, scale=0.02, panel_scale=0.02, stop_after=None, stop_by="cancel", check=False, **kw):
    test.serve(live=live)
    panel = LoopPanel()
    panel.quick = eyes.QuickLimit(panel_scale)
    snd = FakeSounds()
    said = []

    def say(t):
        said.append((time.monotonic(), t))
        test.said.append(t)
    keep = [True]
    if stop_after is not None:
        orig = panel.screen.send

        def send(line):
            orig(line)
            if line.startswith("screen-quick") and sum(1 for x in panel.sent if x.startswith("screen-quick")) >= \
                    stop_after:
                keep[0] = False
        panel.screen.send = send
    worn = (lambda: keep[0]) if stop_by == "off" else (lambda: True)
    r = P.EyeRunPupils(eyes.Client(), say, lambda: None, worn, "p1", "bedroom", "C", "test",
                       test.consent, kw.pop("wear", 1), cancelled=(lambda: not keep[0]) if stop_by == "cancel" else
                       (lambda: False), step_scale=scale, log=lambda m: None, live_poll_s=0.01,
                       ready_scale=0.01, dots=loop_dots(), screen=panel.screen, sounds=snd, cut=kw.pop("cut", 0), **kw)
    r.section_check = check
    out = r.run()
    mp = os.path.join(eyes.eye_root(), out["session"], "manifest.json") if out.get("session") else None
    m = json.load(open(mp)) if mp and os.path.exists(mp) else None        # taken off: the run is discarded
    return r, out, m, panel, snd, said


class RunPupils(Base):
    def test_shut_eyes_open_are_caught_three_times_then_flagged(self):
        """Dec 26 evening: Trolli kept the eyes open in "close both eyes" and the run went on."""
        r, out, m, panel, snd, said = run_p(self, live=lambda b: eyes_at(1.0), check=True)
        self.assertEqual(out["outcome"], "finished", out)
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in shut],
                         [("broken", "open"), ("broken", "open"), ("hold", "failed")])
        self.assertEqual(self.said.count(eyes3.LINES3["shut_again"]), 2)
        self.assertEqual([f["why"] for f in m["flagged"]], ["eyes open in the shut hold"])
        self.assertIn(eyes.LINES["flagged_end"], self.said)
        self.assertIn("Not used for training", out["message"])

    def test_shut_eyes_shut_pass_once(self):
        def live(b):
            last = self.said[-1] if self.said else ""
            return eyes_at(0.12 if last == P.LINES["shut"] else 1.0)
        r, out, m, panel, snd, said = run_p(self, live=live, check=True)
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in shut], [("hold", "shut")])
        self.assertLess(shut[0]["more_open_p50"], 0.5)
        self.assertEqual(m["flagged"], [])
        self.assertNotIn(eyes.LINES["flagged_end"], self.said)

    def test_whole_run_fake(self):
        r, out, m, panel, snd, said = run_p(self, live=lambda b: eyes_at(1.0))
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(m["meta"]["routine"], "pupils-v3")
        self.assertEqual(m["live_check"], "saved; only the shut hold is judged (eyes.CHECK)")
        self.assertEqual(m["live"]["judged"], "shut holds only")
        self.assertNotIn("card", m)
        self.assertEqual(said[0][1], P.LINES["intro"])
        # no card command at all, no hint: every line said is one of the run's own
        self.assertFalse([x for x in panel.sent if x.startswith("eyecard")])
        self.assertTrue(set(t for _, t in said) <= set(P.spoken_lines()))
        # the screen: on first, off last, five quick changes
        self.assertTrue(panel.sent[[x.split()[0] for x in panel.sent].index("screen")])
        self.assertEqual(panel.sent[-1].split()[0] if not panel.sent[-1].startswith("dot") else "screen-off",
                         "screen-off")
        self.assertIn("screen-off", [x.split()[0] for x in panel.sent])
        self.assertEqual(sum(1 for x in panel.sent if x.startswith("screen-quick")), 5)
        # every segment: level, seconds since the change, part, repeat, dot
        segs = [s for s in m["segments"] if s.get("part") is not None]
        self.assertTrue(segs)
        for s in segs:
            for key in ("level", "level_name", "since_change_s", "part", "repeat", "dot"):
                self.assertIn(key, s, s)
        for s in segs:                         # eye thread, Dec 26: nobody counts the first second as a full squint
            want = P.ONSET_S if s["label"] in P.SQUINT_LABELS and s["phase"] == "hold" else None
            self.assertEqual(s.get("onset_s"), want, s)
        labels = {s["label"] for s in segs}
        self.assertTrue({"normal_open", "shut", "laugh", "evil_squint", "slow_close", "gaze_dot"} <= labels)
        self.assert_private()

    def test_voice_quiet_before_every_squint(self):
        scale = 0.05
        r, out, m, panel, snd, said = run_p(self, live=lambda b: eyes_at(1.0), scale=scale, cut=1)
        self.assertEqual(out["outcome"], "finished", out)
        starts = [e["asked_ns"] / 1e9 for e in snd.log if e["sound"] == "start"]
        self.assertEqual(len(starts), 6 * 2 + 2)     # part 2, part 4's laughs (shut: no tone; slow close: below)
        for t in starts:
            before = [ts for ts, _ in said if ts <= t]
            self.assertGreaterEqual(t - max(before), P.BEFORE_SQUINT_S * scale - 0.003)
        ticks = [e for e in snd.log if e["sound"] == "tick"]
        self.assertEqual(len(ticks), len(starts))

    def test_slow_close_hum_starts_as_the_count_ends(self):
        """Eye thread, review of fac2044: the end of "in 3, 2, 1" is the go, so the hum starts as the cue ends (no
        tick, no wait); start_neutral is taken in the second before the cue."""
        scale = 0.05
        r, out, m, panel, snd, said = run_p(self, live=lambda b: eyes_at(1.0), scale=scale, cut=1)
        self.assertEqual(out["outcome"], "finished", out)
        hums = [e for e in snd.log if e["sound"].startswith("hum_")]
        self.assertEqual(len(hums), 3)
        cues = (P.LINES["slow"], P.LINES["again"])
        for e in hums:
            t = e["asked_ns"] / 1e9
            last = max((ts, x) for ts, x in said if ts <= t)
            self.assertIn(last[1], cues)
            self.assertLess(t - last[0], 0.2)
            between = [x for x in snd.log if x["sound"] == "tick" and last[0] * 1e9 <= x["asked_ns"] <= e["asked_ns"]]
            self.assertEqual(between, [])
        moves = [s_ for s_ in m["segments"] if s_["label"] == "slow_close" and s_["phase"] == "move"]
        self.assertEqual([s_["start_neutral"] for s_ in moves], ["yes"] * 3)
        cue_segs = [s_ for s_ in m["segments"] if s_.get("go") == "cue_end"]
        self.assertEqual(len(cue_segs), 3)
        self.assertTrue(all(s_["start_neutral"] == "yes" for s_ in cue_segs))

    def test_no_live_values_goes_on(self):
        r, out, m, panel, snd, said = run_p(self, live=None, cut=1)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(m["meta"]["routine"], "pupils-v3")
        self.assertIn("screen-off", [x.split()[0] for x in panel.sent])

    def stopped_mid_quick(self, how):          # stopped, or the headset taken off, while the light flips
        r, out, m, panel, snd, said = run_p(self, live=lambda b: eyes_at(1.0), stop_after=2, stop_by=how)
        self.assertNotEqual(out["outcome"], "finished", how)
        self.assertIn("screen-off", [x.split()[0] for x in panel.sent], how)
        self.assertEqual(sum(1 for x in panel.sent if x.startswith("screen-quick")), 2, how)

    def test_cancel_mid_quick_clears_screen(self):
        self.stopped_mid_quick("cancel")

    def test_taken_off_mid_quick_clears_screen(self):
        self.stopped_mid_quick("off")

    def test_panel_refusal_ends_run_and_clears(self):
        r, out, m, panel, snd, said = run_p(self, live=lambda b: eyes_at(1.0), panel_scale=1.0)
        self.assertNotEqual(out["outcome"], "finished")
        self.assertIn("screen-off", [x.split()[0] for x in panel.sent])

    def test_no_flash(self):
        r, out, m, panel, snd, said = run_p(self, live=lambda b: eyes_at(1.0), flash=False, cut=1)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertFalse([x for x in panel.sent if x.startswith("screen-quick")])
        self.assertNotIn(P.LINES["flash"], [t for _, t in said])

    def test_needs_screen(self):
        with self.assertRaises(ValueError):
            P.EyeRunPupils(eyes.Client(), print, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                           self.consent, 1, dots=loop_dots(), screen=None, sounds=FakeSounds())


if __name__ == "__main__":
    unittest.main()
