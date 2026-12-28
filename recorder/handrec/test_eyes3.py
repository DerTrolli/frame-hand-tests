"""Eye runs version 3 (eyes3.py, eyesound.py, the V3 card; EYE-RUN-V3-SPEC section 10). Synthetic data only."""
import json
import math
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import eyecard  # noqa: E402
import eyes  # noqa: E402
import eyes3  # noqa: E402
import eyesound  # noqa: E402
from test_eyes import Base, eyes_at, loop_dots  # noqa: E402


class FakeCard:
    """Takes the card's states like eyecard.EyeCard, draws nothing."""

    def __init__(self):
        self.states, self.placed, self.hidden = [], [], 0
        self.errors, self.reports, self.offs = [], [], []
        self.st, self.sent = None, 0

    def set(self, **st):
        self.st = st
        self.states.append(st)

    def place(self, d):
        self.placed.append(d)

    def hide(self):
        self.st = None
        self.hidden += 1


class FakeSounds:
    """eyesound.Sounds without a player: the log only."""

    def __init__(self, quiet=False):
        self.log, self.quiet = [], quiet
        self.voice_wait = lambda: None

    def play(self, name):
        if self.quiet and not name.startswith("hum_"):
            return None
        e = dict(sound=name, asked_ns=time.monotonic_ns(), seconds=0.0)
        self.log.append(e)
        return e

    def wait(self):
        pass


def speech_s(sec):
    return lambda text: sec


class Script(unittest.TestCase):
    def test_eyes_run_order(self):
        items = eyes3.script("eyes", 1)
        labels = [it["label"] for it in items]
        self.assertEqual(labels[:4], ["normal_open", "normal_open", "relaxed", "relaxed"])
        self.assertEqual(items[0]["ref"], "ahead")
        down = [it for it in items if it["dir"] == "down" and it["label"] == "normal_open"]
        self.assertEqual(down[0]["ref"], "down")
        half = [it for it in items if it["label"] == "half_closed"]
        self.assertEqual([it["dir"] for it in half], ["ahead", "up", "down", "left", "right"])
        self.assertLess(labels.index("normal_open"), labels.index("half_closed"))
        self.assertNotIn(("relaxed", "up"), [(it["label"], it["dir"]) for it in items])   # Trolli: no relaxed up
        self.assertEqual(sum(1 for it in items if it["label"] == "slow_close"), 3)
        self.assertEqual(sum(1 for it in items if it["label"] == "blink"), 2)
        self.assertEqual(sum(1 for it in items if it["label"] == "wide"), 3)
        self.assertIn("wink_left", labels)
        self.assertNotIn("wink_left", [it["label"] for it in eyes3.script("eyes", 1, winks=False)])
        self.assertTrue(all(it["brows"] == "neutral" for it in items if it["kind"] != "follow"))

    def test_cut_order_eyes(self):
        lab = lambda c: [(it["label"], it["repeat"]) for it in eyes3.script("eyes", 1, cut=c)]
        self.assertNotIn(("blink", 2), lab(1))
        self.assertIn(("wink_left", 1), lab(1))
        self.assertNotIn(("wink_left", 1), lab(2))
        self.assertIn(("normal_open", 2), lab(2))
        self.assertNotIn(("normal_open", 2), lab(3))

    def test_faces_every_label_complete(self):
        items = eyes3.script("faces", 2)
        got = {}
        for it in items:
            if it["kind"] == "move":
                key = (it["label"], it["dir"], it["brows"] if it["label"] == "brows" else "free")
                got[key] = got.get(key, 0) + 1
        for label, d, n, brows, _ in eyes3.FACE_TABLE:
            self.assertEqual(got[(label, d, brows)], n, (label, d, brows))
        self.assertEqual([it["label"] for it in items if it["kind"] == "break"], ["break", "break"])
        self.assertEqual([it.get("face") for it in items if it["kind"] == "follow"], ["smile", "frown"])
        self.assertIn("talk", [it["label"] for it in items])
        # its own reference points right after normal open: five dots in a line, both eyes shut 3 s; never cut
        for cut in (0, 3):
            it = eyes3.script("faces", 2, cut=cut)
            self.assertEqual([x["label"] for x in it[:3]], ["normal_open", "gaze_dots", "shut"])
            self.assertEqual(it[1]["points"], [(0, 20), (0, 9), (0, 0), (0, -9), (0, -24)])
            self.assertEqual(it[2]["hold"], 3)

    def test_faces_order_seeded_never_three_in_a_row(self):
        for wear in range(1, 30):
            a, b = eyes3.script("faces", wear), eyes3.script("faces", wear)
            self.assertEqual(a, b)
            labels = [it["label"] for it in a if it["kind"] == "move"]
            for i in range(len(labels) - 2):
                self.assertFalse(labels[i] == labels[i + 1] == labels[i + 2], (wear, i, labels))
        firsts = {eyes3.face_order(w)[0][0] for w in range(1, 30)}
        self.assertGreater(len(firsts), 3)       # no label always at the same time of the run

    def test_no_single_again_in_any_v4_run(self):
        for run in ("eyes", "levels") + tuple(eyes3.FACE_PARTS):
            self.assertNotIn(eyes3.LINES3["again"], [it["cue"] for it in eyes3.script(run, 1, cut=0)], run)

    def test_faces_repeats_say_their_own_cue_and_new_directions_are_said(self):
        """Redesign (Dec 27): the name is the go, so a repeat says the face's cue again, never "Again."; a face in
        another direction than the step before gets the direction line in its Ready; no drawing before the name."""
        for run in eyes3.FACE_PARTS:
            items = eyes3.script(run, 1)
            prev = "ahead"
            for it in items:
                self.assertNotEqual(it["cue"], eyes3.LINES3["again"])
                self.assertIsNone(it.get("preview"))
                if it["kind"] == "move":
                    self.assertEqual(it["cue"], eyes3.face_cue(it["label"], it["brows"]))
                    self.assertEqual(it.get("dir_line"), None if it["dir"] == prev else eyes3.LINES3["look_" + it["dir"]])
                if it["kind"] in ("move", "break", "hold"):
                    prev = it["dir"]

    def test_cut_faces(self):
        # eye thread, Dec 26 (after the levels run): third repeats ahead first, then the second sun squint, then smile
        full = eyes3.script("faces", 1, cut=0)
        c1 = eyes3.script("faces", 1, cut=1)
        for lb in ("laugh", "frown", "evil_squint"):
            self.assertEqual(sum(1 for it in full if it["label"] == lb and it["dir"] == "ahead"), 3)
            self.assertEqual(sum(1 for it in c1 if it["label"] == lb and it["dir"] == "ahead"), 2)
        self.assertEqual(sum(1 for it in c1 if it["label"] == "sun_squint"), 2)
        self.assertIn("smile", [it["label"] for it in c1])
        c2 = eyes3.script("faces", 1, cut=2)
        self.assertEqual(sum(1 for it in c2 if it["label"] == "sun_squint"), 1)
        self.assertIn("smile", [it["label"] for it in c2])
        c3 = eyes3.script("faces", 1, cut=3)
        self.assertNotIn("smile", [it["label"] for it in c3])
        for it in c3:                            # a cut first repeat: the next one says the full cue
            if it["kind"] == "move" and not it["again"]:
                self.assertNotEqual(it["cue"], "Again.")

    def test_fixed_seconds_short_repeats(self):
        it = eyes3.move("laugh", "ahead", "x")
        again = eyes3.move("laugh", "ahead", "Again.", 2, True)
        # redesign: Ready 1 s, the name and 1 s, hold 3 s, relax 2 s; a repeat is the same (no short repeats)
        self.assertEqual(eyes3.fixed_seconds([it], True), 1 + 1 + 3 + 2)
        self.assertEqual(eyes3.fixed_seconds([again], True), 1 + 1 + 3 + 2)
        self.assertEqual(eyes3.fixed_seconds([again], False), 1 + 1 + 3 + 2)

    def test_auto_cut(self):
        r = eyes3.auto_cut("faces", 1, speech=speech_s(0.0))
        self.assertEqual(r["cut"], 0)
        r = eyes3.auto_cut("faces", 1, speech=speech_s(2.5))
        self.assertGreater(r["cut"], 0)
        self.assertTrue(r["total_s"] <= eyes3.FACES_LIMIT_S or r["why"].startswith("over"))
        r = eyes3.auto_cut("eyes", 1, speech=lambda t: None)
        self.assertEqual((r["cut"], r["complete"]), (0, False))

    def test_lines_have_german(self):
        import lang
        de = lang.load("de") if hasattr(lang, "load") else json.load(open(os.path.join(HERE, "..", "lang_de.json")))
        missing = [t for t in eyes3.spoken_lines() if t not in de]
        self.assertEqual(missing, [])

    def test_no_next_word(self):
        for t in eyes3.spoken_lines():
            self.assertFalse(t.startswith("Next"), t)      # "weiter" is a voice command (STYLE.md)


class Hum(unittest.TestCase):
    def test_one_phase_right_pitch_no_clip(self):
        for kind in eyesound.CURVES:
            xs = eyesound.hum_samples(kind)
            self.assertEqual(len(xs), round(eyesound.curve_seconds(kind) * eyesound.RATE))
            self.assertLess(max(abs(x) for x in xs), 32767)
            self.assertEqual(xs[0], 0)
            # no jump: the step between samples never larger than the steepest a 330 Hz sine with that peak allows
            peak = max(abs(x) for x in xs)
            limit = peak * 2 * math.pi * eyesound.HUM_OPEN_HZ * 2 / eyesound.RATE * 1.2
            self.assertLessEqual(max(abs(b - a) for a, b in zip(xs, xs[1:])), limit)
        self.assertAlmostEqual(eyesound.hum_hz("slow", 0.0), 330.0)
        self.assertAlmostEqual(eyesound.hum_hz("slow", 3.0), 165.0)
        self.assertAlmostEqual(eyesound.hum_hz("slow", 6.0), 330.0)
        self.assertAlmostEqual(eyesound.hum_hz("slow", 1.25), (330 + 165) / 2)
        self.assertAlmostEqual(eyesound.curve_seconds("slow"), 6.0)
        self.assertAlmostEqual(eyesound.curve_seconds("blink3"), 3 * 1.75)

    def test_measured_pitch(self):
        """The organ's pitch (its first partial) by autocorrelation: the strongest repeat between 2.5 and 8 ms."""
        xs = eyesound.hum_samples("slow")
        R = eyesound.RATE

        def f0(a, b):
            seg = xs[int(a * R):int(b * R)]
            best = max(range(int(R / 400), int(R / 120)),
                       key=lambda lag: sum(seg[i] * seg[i + lag] for i in range(0, len(seg) - lag, 2)))
            return R / best
        self.assertAlmostEqual(f0(2.7, 2.8), 165, delta=4)
        self.assertAlmostEqual(f0(0.2, 0.3), 330, delta=8)

    def test_drawing_follows_the_curve(self):
        for t, k in ((0.0, 0.0), (3.0, 1.0), (6.0, 0.0)):
            _, strength = eyecard.card_state("normal_open", "hold", t, 6.0, "hum:slow")
            self.assertAlmostEqual(strength, k, places=6)

    def test_files_and_loudness(self):
        import tempfile
        d = tempfile.mkdtemp()
        paths = eyesound.make_all(d)
        self.assertEqual(sorted(paths), sorted(eyesound.sound_names()))
        for name, p in paths.items():
            xs, rate = eyesound.read_wav(p)
            self.assertEqual(rate, 48000)
            r = eyesound.rms_dbfs(xs)
            self.assertAlmostEqual(r, eyesound.SOUND_RMS_DBFS + eyesound.REL_DB[name], delta=0.2)
            e = int(0.005 * rate)           # no click: the first and last 5 ms stay quiet (the recipe's check: < 0.02)
            self.assertLess(max(abs(x) for x in xs[:e]) / 32767, 0.02, name)
            self.assertLess(max(abs(x) for x in xs[-e:]) / 32767, 0.02, name)
            self.assertLessEqual(max(abs(x) for x in xs) / 32767, 10 ** (eyesound.PEAK_DBFS / 20) + 1e-4, name)

    def test_soft_organ_as_trolli_heard_it(self):
        """The final files (eye-redesign/final-sounds/MEASURED.json, Trolli's pick Dec 27): same lengths and plain
        RMS; nothing above D5."""
        measured = {"hum_slow": (6.0, -25.4), "hum_blink3": (5.25, -26.4), "chime_2": (1.15, -27.5),
                    "chime_3": (1.15, -29.3), "release": (1.8, -28.5), "tick": (0.12, -27.5), "start": (0.35, -27.1),
                    "done": (0.35, -25.8)}
        for name, (sec, rms) in measured.items():
            xs = eyesound.samples(name)
            self.assertAlmostEqual(len(xs) / eyesound.RATE, sec, places=3, msg=name)
            self.assertAlmostEqual(eyesound.rms_dbfs(xs), rms, delta=0.1, msg=name)
        notes = list(eyesound.CHIMES.values()) + [hz for _, hz, _ in eyesound.RELEASE] + \
            [v[0] for v in eyesound.TONES.values()]
        self.assertLessEqual(max(notes), 587.0)
        self.assertEqual(eyesound.HUM_FADE_S, 0.15)

    def test_quiet_keeps_the_hum(self):
        import tempfile
        s = eyesound.Sounds(tempfile.mkdtemp(), quiet=True, player="")
        self.assertIsNone(s.play("tick"))
        self.assertIsNotNone(s.play("hum_slow"))

    def test_never_on_top_of_each_other(self):
        import tempfile
        waits = []
        s = eyesound.Sounds(tempfile.mkdtemp(), voice_wait=lambda: waits.append(1), player="")
        t0 = time.monotonic()
        s.play("start")
        s.play("done")
        self.assertGreaterEqual(time.monotonic() - t0, 0.2)     # the second waited for the first
        self.assertEqual(len(waits), 2)                         # and both for the voice


class Follow(unittest.TestCase):
    def test_path(self):
        for sec in (30, 15):
            p = eyes3.FollowPath(sec)
            self.assertGreaterEqual(p.loops, 1)
            v = eyes3.path_speeds(p, 60)
            self.assertLessEqual(max(v), eyes3.FOLLOW_VMAX + 0.1)
            xs = p.samples(30)
            self.assertEqual(xs[0][1:], (0.0, 0.0))
            self.assertEqual(xs[-1][1:], (0.0, 0.0))
            ys, ps = [x[1] for x in xs], [x[2] for x in xs]
            self.assertAlmostEqual(min(ys), -20, delta=0.5)
            self.assertAlmostEqual(max(ys), 20, delta=0.5)
            self.assertAlmostEqual(max(ps), 15, delta=0.5)
            self.assertAlmostEqual(min(ps), -20, delta=0.5)
            still = [x for x in xs if x[0] <= 1.0]
            self.assertTrue(all(x[1:] == (0.0, 0.0) for x in still))
            acc = [abs(b - a) * 60 for a, b in zip(v, v[1:])]
            self.assertLess(max(acc), 2 * eyes3.FOLLOW_ACCEL)        # no jump in speed


def run3(test, run="eyes", live=None, items=None, scale=0.02, check=False, **kw):
    """check: the section check (eyes.CHECK); off unless a test is about it (the fake eyes don't follow the script)."""
    b = test.serve(live=live)
    card, snd = FakeCard(), FakeSounds()
    dots = loop_dots()
    sent = []
    orig = dots.send
    dots.send = lambda line: (sent.append(line), orig(line))[1]
    r = eyes3.EyeRunV3(eyes.Client(), test.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                       test.consent, 1, step_scale=scale, log=lambda m: None, live_scale=kw.pop("live_scale", 0.3),
                       live_poll_s=0.01, ready_scale=0.01, dots=dots, card=card, sounds=snd, run=run, cut=0, **kw)
    r.section_check = check
    if items is not None:
        r.items = items
    out = r.run()
    m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json"))) if out.get("session") else None
    return b, r, out, m, card, snd, sent


REF = eyes3.item("normal_open", "hold", "ahead", "Look at me, as if we're talking.", 3, ref="ahead")


class RunV3(Base):
    def test_card_and_dot_show_from_the_intro_on(self):
        """Trolli, Dec 27: only grey while the voice explained."""
        b, r, out, m, card, snd, sent = run3(self, "levels", live=lambda b: eyes_at(1.0), scale=0.01, live_scale=0.05)
        self.assertEqual(card.states[0].get("title"), "Listen first")
        self.assertEqual(self.said[0], eyes3.LINES3["intro_levels"])
        self.assertTrue(sent and sent[0].startswith("dot "), sent[:2])

    def test_red_bar_words_for_talking_and_blinks(self):
        """Eye thread, review of d42fecc: "Recording · Hold" is wrong while talking and blinking."""
        b, r, out, m, card, snd, sent = run3(self, "eyes", live=lambda b: eyes_at(1.0), scale=0.01, live_scale=0.05)
        blink = [st for st in card.states if st["phase"] == "hold" and st.get("words") == eyes3.HOLD_WORDS["blink3"]]
        self.assertEqual(len(blink), 2)
        self.tearDown()
        self.setUp()
        b, r, out, m, card, snd, sent = run3(self, "faces1", live=lambda b: eyes_at(1.0), scale=0.01, live_scale=0.05)
        talk = [st for st in card.states if st["phase"] == "hold" and st.get("words") == eyes3.HOLD_WORDS["talk"]]
        self.assertEqual(len(talk), 1)
        import lang
        for w in eyes3.HOLD_WORDS.values():
            self.assertNotIn("·", lang.tr(w.split(" · ")[1], "de"))
            self.assertNotEqual(lang.tr(w.split(" · ")[1], "de"), w.split(" · ")[1])

    def test_faces_whole_run_fake(self):
        b, r, out, m, card, snd, sent = run3(self, "faces1", live=lambda b: eyes_at(1.0), scale=0.01,
                                             live_scale=0.05)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(m["meta"]["routine"], "faces1-v4")
        self.assertEqual(m["version"], 3)
        self.assertEqual(m["meta"]["cues_version"], eyes3.CUES_VERSION)
        self.assertEqual(len(m["meta"]["face_order"]), len(eyes3.FACE_PART_TABLE["faces1"]))
        self.assertEqual(self.said[0], eyes3.LINES3["intro_faces1"])
        # the rehearsal before Babble starts (nothing recorded), ending with a rest
        n = len(eyes3.REHEARSAL)
        self.assertEqual(self.said[1:3 + n], eyes3.rehearsal_lines("faces1"))
        self.assertEqual([x["label"] for x in m["rehearsal"]["faces"]], [lb for lb, _ in eyes3.REHEARSAL])
        self.assertLess(m["rehearsal"]["faces"][-1]["end_ns"], min(s["start_ns"] for s in m["segments"]))
        self.assertIn("follow", [s["label"] for s in m["segments"]])
        dots = [s for s in m["segments"] if s["label"] == "gaze_dot"]
        self.assertEqual([eyes.DOTS13[s["dot"]] for s in dots], eyes3.LINE_DOTS)
        self.assertEqual(m["meta"]["hold_view"], "small")      # Dec 26 eve: the eyes stay in the hold
        self.assertEqual(m["pattern"]["name"], "ready-go-hold-relax-1")
        self.assertEqual(snd.log, [])                          # no tick or tone anywhere in a faces run
        for s in m["segments"]:
            if s["phase"] == "hold" and s["label"] not in ("normal_open", "shut", "gaze_dot", "follow", "break"):
                self.assertIn(s["guided"], ("bar", "words"), s)
        self.assert_private()

    def test_eyes_whole_run_fake(self):
        b, r, out, m, card, snd, sent = run3(self, "eyes", live=lambda b: eyes_at(1.0), scale=0.01, live_scale=0.05)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(m["meta"]["routine"], "eyes-v4")
        self.assertIn(eyes3.LINES3["hum_intro"], self.said)
        names = [e["sound"] for e in snd.log]
        self.assertEqual(names, ["hum_slow"] * 4 + ["hum_blink3"] * 2)   # the preview, 3 slow closes, 2 blink rounds
        moves = [s for s in m["segments"] if s["phase"] == "move" and s.get("curve")]
        self.assertTrue(all(s["hum"]["asked_ns"] for s in moves))
        self.assertEqual([s["guided"] for s in moves], ["bar"] * 3 + ["words"] * 2)
        self.assertEqual((m["segments"][0]["label"], m["segments"][0]["phase"]), ("normal_open", "hold"))
        guide = [st for st in card.states if st["phase"] == "guide"]
        self.assertTrue(guide and all(st["barc"]["follow"] == "slow" and st["barc"]["at"] == "edge" for st in guide))
        self.assertEqual(self.said.count(eyes3.SLOW_CUE), 3)            # the whole sentence every time

    def test_dot_distance_in_every_segment(self):
        b, r, out, m, card, snd, sent = run3(self, "eyes", live=lambda b: eyes_at(1.0), scale=0.01, live_scale=0.05)
        for s in m["segments"]:
            if s["label"] == "gaze_dot":
                continue
            self.assertIn("dot", s, s)
            if s["label"] == "follow":
                self.assertEqual(s["dot"]["dist_m"], 2.0)
            else:
                self.assertEqual(s["dot"]["dist_m"], eyecard.CARD_DIST_M, s)
        card_dots = [ln for ln in sent if ln.startswith("dot ")]
        self.assertTrue(any(ln.split()[3] == "1.30" for ln in card_dots))

    def test_four_phases_and_no_sound(self):
        """Redesign (Dec 27): Ready (a "count" segment), the name is the go ("move"), the hold, "Now relax." ("rest");
        no tick or tone anywhere; a repeat says its whole cue."""
        items = [REF, eyes3.move("laugh", "ahead", "Laugh."), eyes3.move("laugh", "ahead", "Laugh.", 2)]
        b, r, out, m, card, snd, sent = run3(self, "faces1", live=lambda b: eyes_at(1.0), items=items)
        self.assertEqual(snd.log, [])
        counts = [s for s in m["segments"] if s["phase"] == "count"]
        self.assertEqual([(c["count"], c["start_neutral"]) for c in counts], [("ready", "yes")] * 2)
        steps = self.said[self.said.index(eyes3.LINES3["red_dot"]):]     # after the rehearsal
        self.assertEqual(steps.count(eyes3.LINES3["relax_now"]), 2)
        self.assertNotIn("Relax.", self.said)
        phases = [s["phase"] for s in m["segments"] if s["step"] in (1, 2)]
        self.assertEqual(phases, ["count", "move", "hold", "rest"] * 2)
        go = [s for s in m["segments"] if s["phase"] == "move"]
        self.assertEqual([g["settled"] for g in go], ["no", "no"])      # eyes_at(1.0) never moved: 4 s at most
        # the card: open eyes in Ready (the face never before its name), the face in Go, red only in the hold
        ph = [st["phase"] for st in card.states]
        i = ph.index("ready")
        self.assertEqual(card.states[i]["name"], "normal_open")
        self.assertEqual(card.states[ph.index("go")]["name"], eyes3.EyeRunV3._shape(items[1]))

    def test_ready_asks_once_then_goes_on(self):
        items = [REF, eyes3.move("frown", "ahead", "Angry, eyes open.")]

        def live(b):
            return eyes_at(1.0 if not any(s.get("phase") == "hold" for s in b.segments) else 0.5)
        b, r, out, m, *_ = run3(self, live=live, items=items, scale=0.05, live_scale=0.05)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(self.said.count(eyes3.LINES3["ready_again"]), 1)
        c = next(s for s in m["segments"] if s["phase"] == "count")
        self.assertEqual((c["start_neutral"], c["asked_open"]), ("no", True))
        self.assertAlmostEqual(c["neutral_lid"], 0.5, places=2)
        hold = next(s for s in m["segments"] if s["label"] == "frown" and s["phase"] == "hold")
        self.assertEqual(hold["start_neutral"], "no")

    def test_fits_no_break(self):
        items = [REF, eyes3.item("shut", "hold", "ahead", "Close both eyes.", 6)]
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(0.1 if sum(s.get("label") == "count" for s in
                                                                         b.segments) >= 1 else 1.0), items=items,
                                check=True)
        holds = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in holds], [("hold", "shut")])
        self.assertLess(holds[0]["more_open_p50"], 0.5)
        self.assertEqual(m["flagged"], [])

    def test_stops_fitting_in_the_middle(self):
        st = {}

        def live(b):
            if any(s.get("phase") == "broken" for s in b.segments):
                return eyes_at(1.3, widen=0.5)         # after the break: wide (also fine for Ready: lid 1.3)
            if not any(s.get("phase") == "move" for s in b.segments):
                return eyes_at(1.0)                    # the reference, Ready and Go
            st.setdefault("t", time.monotonic())
            return eyes_at(1.3, widen=0.5) if time.monotonic() - st["t"] < 0.2 else eyes_at(1.0)
        items = [REF, eyes3.item("wide", "hold", "ahead", "Eyes wide.", 20)]
        b, r, out, m, card, snd, sent = run3(self, live=live, items=items, scale=0.05, live_scale=0.3)
        segs = [s for s in m["segments"] if s.get("label") == "wide" and s["phase"] in ("broken", "hold")]
        self.assertEqual([s["phase"] for s in segs], ["broken", "hold"])
        self.assertEqual(self.said.count("Open your eyes."), 1)         # the hint, once
        self.assertEqual(segs[1]["attempt"], 2)
        self.assertGreater(segs[1]["end_ns"] - segs[1]["start_ns"], 0.9 * 20 * 0.05 * 1e9)
        self.assertIn("fit_share", segs[0])
        # after the break: Ready and the name again, never a count
        self.assertEqual([s["phase"] for s in m["segments"] if s["step"] == 1 and s["phase"] in ("count", "move")],
                         ["count", "move", "count", "move"])
        hint_at = [s for s in card.states if s.get("hint")]
        self.assertTrue(all(s["phase"] == "broken" for s in hint_at))

    def test_never_fits_goes_on(self):
        items = [REF, eyes3.item("wide", "hold", "ahead", "Eyes wide.", 10),
                 eyes3.item("relaxed", "hold", "ahead", "Relax.", 2)]
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0), items=items, scale=0.05, live_scale=0.3)
        self.assertEqual(out["outcome"], "finished")
        segs = [s["phase"] for s in m["segments"] if s.get("label") == "wide" and s["phase"] in ("broken", "hold")]
        self.assertEqual(segs, ["broken", "hold"])                 # one restart, then on
        self.assertEqual(self.said.count("Open your eyes."), 1)
        self.assertIn("relaxed", [s["label"] for s in m["segments"]])

    def test_shut_eyes_hear_only_the_voice(self):
        """Trolli, Dec 26: ticks and tones while the eyes were shut read as "open now". Dec 27: the cue ends "Close
        your eyes in 3, 2, 1."; its end is the go, then a silent settle, the hold, "Open your eyes."."""
        items = [REF, eyes3.item("shut", "hold", "ahead", eyes3.LINES3["shut"], 3, rest=2),
                 eyes3.item("laugh", "hold", "ahead", "Laugh.", 3)]
        b, r, out, m, card, snd, sent = run3(self, live=lambda b: eyes_at(1.0), items=items, scale=0.05,
                                             live_scale=0.3)
        self.assertEqual(out["outcome"], "finished", out)
        segs = [(s["label"], s["phase"]) for s in m["segments"] if s["step"] == 1]
        self.assertEqual(segs, [("count", "count"), ("shut", "hold"), ("rest", "rest")])
        self.assertEqual(m["segments"][[s["step"] for s in m["segments"]].index(1)]["count"], "voice")
        self.assertEqual(snd.log, [])
        self.assertTrue(eyes3.LINES3["shut"].endswith("Close your eyes in 3, 2, 1."))
        i = self.said.index(eyes3.LINES3["shut"])
        self.assertEqual(self.said[i + 1], eyes3.LINES3["open_eyes"])
        # open eyes on the card while the count is said
        st = next(x for x in card.states if x.get("title") == "Eyes shut in 3, 2, 1")
        self.assertEqual(st["name"], "normal_open")
        # the laugh never breaks and nothing tells the eyes to open (eyes_at(1.0) is no squint)
        self.assertEqual([s["phase"] for s in m["segments"] if s["label"] == "laugh" and s["phase"] != "move"],
                         ["hold"])
        self.assertEqual(self.said.count(eyes3.LINES3["red_dot"]), 1)

    def test_loose_rules_never_restart(self):
        items = [REF, eyes3.item("wink_left", "hold", "ahead", "Wink.", 6, loose=True),
                 eyes3.item("relaxed", "hold", "ahead", "Relax.", 6)]
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(0.05 if len(b.segments) > 3 else 1.0), items=items,
                                scale=0.05, live_scale=0.3)
        self.assertEqual([s for s in m["segments"] if s["phase"] == "broken"], [])

    def test_no_live_values(self):
        items = [REF, eyes3.item("half_closed", "half", "ahead", "Close your eyes halfway.", 4),
                 eyes3.item("shut", "hold", "ahead", "Close both eyes.", 4)]
        b, r, out, m, card, *_ = run3(self, live=None, items=items)
        self.assertEqual(out["outcome"], "finished")
        self.assertIn(eyes3.LINES3["half_no_live"], self.said)
        self.assertFalse(any(s.get("barc") or s.get("half") for s in card.states))     # no bar
        self.assertFalse(any(s.get("hint") for s in card.states))          # no hints
        self.assertEqual([s for s in m["segments"] if s["phase"] == "broken"], [])
        self.assertEqual(next(s for s in m["segments"] if s["phase"] == "count")["start_neutral"], "no_data")


class HalfBar(Base):
    def test_enters_and_leaves_never_in_a_hold(self):
        st = {}

        def live(b):
            if not any(s.get("phase") == "count" for s in b.segments):
                return eyes_at(1.0)             # the reference hold and the Ready
            st.setdefault("t", time.monotonic())
            dt = time.monotonic() - st["t"]
            # in the target, out again, then in for good
            return eyes_at(0.55 if dt < 0.05 else 0.95 if dt < 0.2 else 0.55)
        items = [REF, eyes3.item("half_closed", "half", "ahead", "Close your eyes halfway.", 4)]
        b, r, out, m, card, snd, sent = run3(self, live=live, items=items, scale=0.05, live_scale=0.5)
        tgt = next(s for s in m["segments"] if s["phase"] == "target")
        self.assertEqual(tgt["target"], "yes")
        bars = [s["barc"] for s in card.states if s.get("phase") == "stair" and s.get("barc")]
        self.assertTrue(bars and all(b_.get("at", "dot") == "dot" for b_ in bars))      # bar C beside the dot
        self.assertTrue(any(b_["marker"] is not None and b_["marker"] < b_["zone"][0] for b_ in bars))  # left once
        hold_states = [s for s in card.states if s["phase"] == "hold" and s.get("title") == "Half closed"]
        self.assertTrue(hold_states)
        self.assertTrue(all(s["barc"]["state"] == "frozen" for s in hold_states))      # frozen grey in the hold
        self.assertEqual(snd.log, [])
        hold = next(s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold")
        self.assertEqual((hold["guided"], hold["target"]["target"]), ("bar", "yes"))

    def test_down_uses_the_down_reference(self):
        items = [REF, eyes3.item("normal_open", "hold", "down", "Down.", 3, ref="down"),
                 eyes3.item("half_closed", "half", "down", "Halfway, down.", 3)]

        def live(b):
            n = sum(1 for s in b.segments if s.get("phase") == "hold")
            c = any(s.get("phase") == "count" for s in b.segments)
            return eyes_at(1.0 if n < 1 else 0.5 if (n < 2 or not c) else 0.3)    # 0.3 = 0.6 of the down ref 0.5
        b, r, out, m, *_ = run3(self, live=live, items=items, scale=0.05, live_scale=0.5)
        tgt = next(s for s in m["segments"] if s["phase"] == "target")
        hold = next(s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold")
        self.assertEqual(hold["target"]["reference"], "normal_open_down")
        self.assertEqual(tgt["target"], "yes")
        self.assertEqual(m["live_ref_down"]["left"]["lid"], 0.5)


class SectionCheck(Base):
    """Dec 26 evening: Trolli kept the eyes open in "close both eyes" and the run went on (eyes.CHECK)."""
    SHUT = eyes3.item("shut", "hold", "ahead", eyes3.LINES3["shut"], 3, rest=1)

    def by_line(self, lids, default=1.0):
        """Live values by the last line said: {line: lid or callable}."""
        def live(b):
            last = self.said[-1] if self.said else ""
            v = lids.get(last, default)
            return eyes_at(v() if callable(v) else v)
        return live

    def test_open_eyes_in_the_shut_hold_three_tries_then_flagged(self):
        b, r, out, m, card, *_ = run3(self, live=lambda b: eyes_at(1.0), items=[REF, self.SHUT], scale=0.05,
                                      check=True)
        self.assertEqual(out["outcome"], "finished", out)
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in shut],
                         [("broken", "open"), ("broken", "open"), ("hold", "failed")])
        self.assertEqual(self.said.count(eyes3.LINES3["shut_again"]), 2)
        self.assertEqual(self.said.count(eyes3.LINES3["shut"]), 3)          # the whole cue again every time
        self.assertEqual(m["flagged"][0]["label"], "shut")
        self.assertEqual(m["flagged"][0]["section"], 1)
        self.assertEqual(self.said[-2:], [eyes.LINES["flagged_end"], eyes3.LINES3["done_eyes"]])
        self.assertIn("shut (section 1: eyes open in the shut hold)", out["message"])
        self.assertEqual(m["section_check"]["limits"]["shut_open"], 0.5)
        hints = [st for st in card.states if st.get("hint")]
        self.assertTrue(hints and all(st["phase"] == "broken" for st in hints))  # never shown in a hold

    def test_shut_eyes_pass_and_a_late_close_or_single_high_pictures_do_not_fail(self):
        """No clock (eye thread review of 0cb56c9): 40 pictures, open in the first 0.2 s (a late close) and every 12th
        reading 0.9 (night5: 10 of 152 shut pictures reached 0.5)."""
        times = [3.0 * (i + 0.5) / 40 for i in range(40)]
        vals = [0.9 if t < 0.2 or i % 12 == 11 else 0.15 for i, t in enumerate(times)]
        res = eyes3.shut_judge(times, vals, 3.0)
        self.assertEqual((res["check"], res["steady"], res["more_open_p10"]), ("shut", True, 0.15))
        self.fake_watch([res])
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0), items=[REF, self.SHUT], scale=0.05, check=True)
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in shut], [("hold", "shut")], shut)
        self.assertFalse(shut[0]["broke_early"])
        self.assertEqual(m["flagged"], [])
        self.assertNotIn(eyes3.LINES3["shut_again"], self.said)
        self.assertNotIn(eyes3.LINES3["shut_steady_again"], self.said)

    def fake_watch(self, results):
        """shut_watch per try from a list of shut_judge results (no clock, no live pictures; eye thread review)."""
        it = iter(results)
        orig = eyes3.EyeRunV3.shut_watch
        eyes3.EyeRunV3.shut_watch = lambda self_, seconds: next(it)
        self.addCleanup(setattr, eyes3.EyeRunV3, "shut_watch", orig)

    @staticmethod
    def pictures(n_high, high=0.6, low=0.12, n=40, held=3.0, early=False):
        """n pictures evenly over a held-second hold; n_high of them at high (spread over the hold, or all in the
        first 0.3 s if early)."""
        times = [held * (i + 0.5) / n for i in range(n)]
        if early:
            hi = {i for i, t in enumerate(times) if t < 0.3}
            assert len(hi) >= n_high
            hi = set(sorted(hi)[:n_high])
        else:
            hi = {int(round(k * n / n_high)) % n for k in range(n_high)} if n_high else set()
            assert len(hi) == n_high
        return times, [high if i in hi else low for i in range(n)]

    def test_judge_steady_unsteady_open_early(self):
        J = eyes3.shut_judge
        r = J(*self.pictures(3), 3.0)
        self.assertEqual((r["check"], r["steady"], r["pictures"]), ("shut", True, 40))
        r = J(*self.pictures(13), 3.0)
        self.assertEqual((r["check"], r["steady"], r["more_open_p90"], r["more_open_p10"]), ("shut", False, 0.6, 0.12))
        self.assertGreater(r["open_share"], 0.1)
        r = J(*self.pictures(30), 3.0)
        self.assertEqual(r["check"], "open")
        r = J(*self.pictures(4, early=True), 3.0)       # opened only in the first 0.3 s (still closing): steady
        self.assertEqual((r["check"], r["steady"], r["open_share"]), ("shut", True, 0.0))
        t, v = self.pictures(0)
        v[-1] = 0.9                                     # the last 0.1 s doesn't count either
        self.assertEqual(J(t, v, 3.0)["open_share"], 0.0)
        self.assertEqual(J([], [], 3.0)["check"], "no_data")

    def test_unsteady_shut_hold_is_done_once_more(self):
        """Eye thread, Dec 27 (levels shut hold p10-p90 spread 0.42): accepted but not steady -> once more."""
        J = eyes3.shut_judge
        self.fake_watch([J(*self.pictures(13), 3.0), J(*self.pictures(3), 3.0)])
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0), items=[REF, self.SHUT], scale=0.05, check=True)
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"], s["steady"]) for s in shut],
                         [("hold", "repeat", False), ("hold", "shut", True)])
        self.assertEqual(shut[0]["more_open_p90"], 0.6)
        self.assertEqual(self.said.count(eyes3.LINES3["shut_steady_again"]), 1)
        self.assertNotIn(eyes3.LINES3["shut_again"], self.said)
        self.assertEqual(m["flagged"], [])

    def test_unsteady_twice_is_kept_and_flagged(self):
        J = eyes3.shut_judge
        self.fake_watch([J(*self.pictures(13), 3.0), J(*self.pictures(13), 3.0)])
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0), items=[REF, self.SHUT], scale=0.05, check=True)
        self.assertEqual(out["outcome"], "finished", out)
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in shut], [("hold", "repeat"), ("hold", "shut")])
        self.assertEqual([f["why"] for f in m["flagged"]], ["shut hold not steady"])
        self.assertEqual(m["flagged"][0]["more_open_p90"], 0.6)

    def test_open_then_unsteady_then_steady(self):
        """The opened-eyes tries and the one steady repeat are counted apart."""
        J = eyes3.shut_judge
        self.fake_watch([J(*self.pictures(30), 3.0), J(*self.pictures(13), 3.0), J(*self.pictures(3), 3.0)])
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0), items=[REF, self.SHUT], scale=0.05, check=True)
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in shut],
                         [("broken", "open"), ("hold", "repeat"), ("hold", "shut")])
        self.assertEqual(m["flagged"], [])

    def test_eyes_shut_on_the_second_try(self):
        tries = [0]
        orig = eyes3.EyeRunV3.shut_watch

        def watch(self_, seconds):
            tries[0] += 1
            return orig(self_, seconds)
        eyes3.EyeRunV3.shut_watch = watch
        try:
            b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0 if tries[0] < 2 else 0.1),
                                    items=[REF, self.SHUT], scale=0.05, check=True)
        finally:
            eyes3.EyeRunV3.shut_watch = orig
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in shut], [("broken", "open"), ("hold", "shut")])
        self.assertEqual(m["flagged"], [])

    def test_no_live_values_never_fail(self):
        b, r, out, m, *_ = run3(self, live=None, items=[REF, self.SHUT], scale=0.05, check=True)
        shut = [s for s in m["segments"] if s["label"] == "shut"]
        self.assertEqual([(s["phase"], s["check"]) for s in shut], [("hold", "no_data")])
        self.assertEqual(m["flagged"], [])

    def test_open_step_with_shut_eyes_once_more_then_flagged(self):
        rel = eyes3.item("relaxed", "hold", "ahead", "Relax, as if you're watching TV.", 2)
        b, r, out, m, *_ = run3(self, live=self.by_line({rel["cue"]: 0.1, eyes3.LINES3["open_again"]: 0.1,
                                                          "Relax.": 0.1}), items=[REF, rel], scale=0.05, check=True)
        segs = [s for s in m["segments"] if s["label"] == "relaxed" and s["phase"] == "hold"]
        self.assertEqual([s["check"] for s in segs], ["repeat", "failed"])
        self.assertEqual(self.said.count(eyes3.LINES3["open_again"]), 1)
        self.assertEqual([f["why"] for f in m["flagged"]], ["eyes closed in an open step"])

    def test_first_reference_with_shut_eyes_is_taken_again(self):
        def live(b):
            again = eyes3.LINES3["open_again"] in self.said
            return eyes_at(1.0 if again and self.said[-1] != eyes3.LINES3["shut"] else 0.1)
        b, r, out, m, *_ = run3(self, live=live, items=[REF, self.SHUT], scale=0.05, check=True)
        refs = [s for s in m["segments"] if s["label"] == "normal_open" and s["phase"] == "hold"]
        self.assertEqual([s["check"] for s in refs], ["repeat", "ok"])
        self.assertEqual(m["live"]["reference"]["left"]["lid"], 1.0)      # from the second try only

    def test_full_laugh_where_nothing_moved_once_more(self):
        laugh = eyes3.move("laugh", "ahead", "Laugh with a wide grin. All the way.", strength="full")
        b, r, out, m, card, *_ = run3(self, live=lambda b: eyes_at(1.0), items=[REF, laugh], scale=0.05, check=True)
        segs = [s for s in m["segments"] if s["label"] == "laugh" and s["phase"] == "hold"]
        self.assertEqual([s["check"] for s in segs], ["repeat", "failed"])
        self.assertEqual(self.said.count(eyes3.LINES3["full_again"]), 1)
        self.assertNotIn(eyes3.LINES3["open_again"], self.said)
        self.assertEqual(self.said.count(laugh["cue"]), 2)              # the whole step again, from Ready

    def test_a_laugh_that_moved_and_a_little_one_pass(self):
        laugh = eyes3.move("laugh", "ahead", "Laugh with a wide grin. All the way.", strength="full")
        little = eyes3.move("laugh", "ahead", "Laugh, just a little.", strength="little")
        b, r, out, m, *_ = run3(self, live=self.by_line({laugh["cue"]: 0.6, little["cue"]: 1.0}),
                                items=[REF, laugh, little], scale=0.05, check=True)
        segs = [s for s in m["segments"] if s["label"] == "laugh" and s["phase"] == "hold"]
        self.assertEqual([s["check"] for s in segs], ["ok", "not_checked"])
        self.assertEqual(m["flagged"], [])

    def test_german_levels_with_every_repeat_finishes_whole(self):
        """Coordinator, Dec 26: repeats make a run longer; nothing may cut it. The V3 runs have no time limit while
        they run (max_record_s is only the short check's). Levels v5: eyes open everywhere, so only the shut hold is
        repeated; the six stages pass (a frown with open lids, nothing shut)."""
        import lang
        was = lang.current()
        lang.set_current("de")
        try:
            b, r, out, m, *_ = run3(self, "levels", live=lambda b: eyes_at(1.0), scale=0.01, live_scale=0.05,
                                    check=True)
        finally:
            lang.set_current(was)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertIsNone(r.max_record_s)
        its = eyes3.script("levels", 1, cut=0)
        self.assertEqual(m["sections"], list(range(len(its))))
        self.assertEqual(sorted({s["step"] for s in m["segments"]}), list(range(len(its))))     # every section
        shut = [s for s in m["segments"] if s["label"] == "shut" and s["phase"] in ("hold", "broken")]
        self.assertEqual(len(shut), eyes.CHECK["shut_tries"])
        holds = [s for s in m["segments"] if s["label"] in eyes3.LEVEL_LABELS and s["phase"] == "hold"]
        self.assertEqual(sorted(s["label"] for s in holds), sorted(eyes3.LEVEL_LABELS * 2))   # open eyes: no repeat
        self.assertEqual({s["label"]: s["check"] for s in holds}, {lb: "ok" for lb in eyes3.LEVEL_LABELS})
        self.assertNotIn("level_scale", m)
        self.assertEqual(self.said[-1], eyes3.LINES3["done_levels"])

    def test_half_closed_outside_is_flagged_never_repeated(self):
        half = eyes3.item("half_closed", "half", "ahead", "Close your eyes halfway.", 2)
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0), items=[REF, half], scale=0.05, live_scale=0.05,
                                check=True)
        segs = [s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold"]
        self.assertEqual([s["check"] for s in segs], ["failed"])
        self.assertEqual([f["why"] for f in m["flagged"]], ["not half closed"])


class LiveSaving(Base):
    def test_one_value_per_picture(self):
        t0 = time.monotonic_ns()
        pic_ns = 1e9 / 15

        def live(b):
            k = int((time.monotonic_ns() - t0) // pic_ns)
            return dict(eyes_at(1.0), _pic_ns=t0 + k * pic_ns)
        b = self.serve(live=live)
        c = eyes.Client()
        c.connect()
        c.request(dict(op="hello", protocol=eyes.PROTOCOL))
        path = os.path.join(self.td, "live.jsonl")
        lv = eyes.Live(c, path)                      # the default poll: 0.04 s
        self.assertEqual(lv.poll_s, 0.04)
        lv.start()
        time.sleep(1.5)
        lv.stop()
        rows = [json.loads(x) for x in open(path)]
        pics = [r["babble_t_ns"] - r["age_ms"] * 1e6 for r in rows]
        self.assertEqual(len(pics), len({round(p / 1e7) for p in pics}))          # never one picture twice
        seen = int((time.monotonic_ns() - t0) // pic_ns)
        self.assertGreaterEqual(len(rows), 0.8 * 1.5 * 15)                         # nearly every picture
        self.assertGreater(lv.repeats, 0)
        self.assertLessEqual(len(rows), seen + 1)
        c.close()

    def saved_only(self, kind, steps):
        self.serve(live=lambda b: eyes_at(0.05))      # never fits anything: nothing may wait or hint
        from test_eyes import LoopPanel
        p = LoopPanel()
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "t",
                        self.consent, 1, steps=steps, step_scale=0.01, log=lambda m: None, kind=kind,
                        ready_scale=0.01, live_poll_s=0.01, screen=p.screen if kind == "screen_test" else None)
        out = r.run()
        self.assertEqual(out["outcome"], kind, out)
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual(m["live_check"], "saved only, not judged")
        self.assertFalse(m["live"]["judged"])
        self.assertGreater(m["live"]["pictures"], 0)
        self.assertFalse(any(t in self.said for t in eyes.HINTS.values()))
        self.assertFalse(any(s.get("fit") is not None for s in r.segments))
        self.assertFalse(any(s.get("gaze_wait") for s in r.segments))

    def test_saved_in_the_check(self):
        self.saved_only("check", eyes.CHECK_STEPS)

    def test_saved_in_the_screen_test(self):
        self.saved_only("screen_test", eyes.SCREEN_STEPS)

    def test_no_live_screen_test_says_so(self):
        b = self.serve(live=None)
        from test_eyes import LoopPanel
        p = LoopPanel()
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "t",
                        self.consent, 1, steps=eyes.SCREEN_STEPS, step_scale=0.01, log=lambda m: None,
                        kind="screen_test", ready_scale=0.01, screen=p.screen)
        out = r.run()
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual(m["live_check"], "off (this Babble has no live request)")


class OldRuns(Base):
    def test_v2_and_v3_kept_apart(self):
        root = eyes.eye_root()
        for n, (routine, outcome) in enumerate([("eyes-v2", "finished"), (None, "finished"), ("eyes-v3", "finished"),
                                                 ("faces-v3", "finished"), ("faces-v3", "taken_off")]):
            d = os.path.join(root, f"s{n}")
            os.makedirs(d)
            meta = dict(person="p1", wear=1, **({"routine": routine} if routine else {}))
            json.dump(dict(kind="eyes", version=1 if routine != "eyes-v3" else 3, outcome=outcome, meta=meta),
                      open(os.path.join(d, "manifest.json"), "w"))
        self.assertEqual(len(eyes.list_runs()), 5)
        self.assertEqual(eyes.kept_runs("p1"), 2)               # V2 and older, as before
        self.assertEqual(eyes.kept_runs("p1", "eyes-v3"), 1)
        self.assertEqual(eyes.kept_runs("p1", "faces-v3"), 1)

    def test_run_wears_v3_counts_its_own(self):
        root = eyes.eye_root()
        for n in range(3):                                      # three kept V2 runs: they don't count for V3
            d = os.path.join(root, f"v2-{n}")
            os.makedirs(d)
            json.dump(dict(outcome="finished", meta=dict(person="p1", routine="eyes-v2")),
                      open(os.path.join(d, "manifest.json"), "w"))
        self.serve(live=None)
        orig = eyes3.script
        eyes3.script = lambda run, wear, winks=True, cut=0: [REF]
        try:
            rs = eyes.run_wears(eyes.Client, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
                                "bedroom", "C", "test", self.consent, wears=1, step_scale=0.002, log=lambda m: None,
                                dots=loop_dots(), run="faces2", ready_scale=0.01, card=FakeCard(),
                                sounds=FakeSounds(), cut=0)
        finally:
            eyes3.script = orig
        self.assertEqual([r["outcome"] for r in rs], ["finished"])
        self.assertEqual(eyes.kept_runs("p1", "faces2-v4"), 1)
        self.assertEqual(eyes.kept_runs("p1", "faces1-v4"), 0)


class SurroundRenew(unittest.TestCase):
    """Coordinator, Dec 27: the grey must stay up for a whole run, also one longer than 480 s with a long pause.
    The panel hides it after kMaxShownS in one go, so the recorder renews it well before; the alive safety stays."""

    class FakeScreen:
        def __init__(self):
            self.sent, self.shown, self.off_sent = [], False, False

        def send(self, line):
            self.sent.append(line)

        def set(self, level, glide_s):
            self.shown = True

        def off(self, glide_s):
            self.off_sent = True

        def wait_off(self, timeout):
            return True

    def test_renewed_well_before_the_panel_limit(self):
        src = open(os.path.join(HERE, "panel", "panel_core.h")).read()
        limit = float(src.split("kMaxShownS = ")[1].split(";")[0])
        self.assertGreaterEqual(limit, 1800.0)
        self.assertLessEqual(eyes.SURROUND_RENEW_S, limit / 2)       # a renew can be late once and still be in time
        self.assertGreater(eyes.SURROUND_MAX_S, 480.0)
        self.assertLessEqual(eyes.SURROUND_MAX_S, 4 * 3600.0)        # never for ever: the panel's own limit wins then

    def test_the_grey_is_behind_every_card_and_dot(self):
        """Dec 27 worn run: the grey at 0.5 m hid the card (1.3 m) and the dot (2 m). The panel refuses a card or dot
        at kFarthestShownM or farther; everything the runs show must be nearer."""
        src = open(os.path.join(HERE, "panel", "panel_core.h")).read()
        num = lambda name: float(src.split(name + " = ")[1].split(",")[0].split(";")[0].rstrip("f"))
        far, grey = num("kFarthestShownM"), num("kScreenDistM")
        self.assertGreater(grey, far)
        import eyes_pupils
        for d in (eyecard.CARD_DIST_M, eyes.DOT_DIST_M, eyes3.CARD_DOT_M, eyes3.FREE_DOT_M, eyes_pupils.DOT_M):
            self.assertLess(d, far)

    def test_renews_while_up_and_stops_at_down(self):
        sc = self.FakeScreen()
        s = eyes.Surround(sc, renew_s=0.01, max_s=60.0)
        s.up(scale=0.0)
        time.sleep(0.2)
        n = sc.sent.count("screen-renew")
        self.assertGreaterEqual(n, 3)
        s.down()
        time.sleep(0.1)
        self.assertEqual(sc.sent.count("screen-renew"), n)
        rec = s.record()
        self.assertEqual(len(rec["renewed_at_ns"]), n)
        self.assertEqual(rec["renew_s"], 0.01)

    def test_no_renew_once_off_or_after_the_maximum(self):
        sc = self.FakeScreen()
        s = eyes.Surround(sc, renew_s=0.01, max_s=0.05)
        s.up(scale=0.0)
        time.sleep(0.3)
        n = sc.sent.count("screen-renew")
        self.assertLessEqual(n, 6)                                  # stopped after max_s
        time.sleep(0.1)
        self.assertEqual(sc.sent.count("screen-renew"), n)
        sc2 = self.FakeScreen()
        s2 = eyes.Surround(sc2, renew_s=0.01, max_s=60.0)
        sc2.off_sent = True                                         # the scene is coming back: never renew it
        s2.up(scale=0.0)
        time.sleep(0.1)
        self.assertEqual(sc2.sent.count("screen-renew"), 0)
        s2.down()


class CardV3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import handrec
        cls.fonts = handrec.Assets(handrec.assets_dir())

    def test_every_header_fits_left_of_the_drawing(self):
        """Trolli, Dec 27 look check: the header ("Eyes · Look check") ran under the drawing's box. Every V3 header,
        English and German, fits in V3_META_W without being cut."""
        import lang
        f = self.fonts.font("card_meta")
        metas = list(eyes3.RUN_TITLES.values()) + ["Look check", "Card check", "Eyes"]
        self.assertLessEqual(40 + eyecard.V3_META_W, eyecard.V3_BOX[0] - 12)
        for t in metas:
            for lg in ("en", "de"):
                shown = lang.tr(t, lg)
                self.assertLessEqual(f._width(shown), eyecard.V3_META_W, (t, lg, shown))

    def test_open_full_zone_marks_a_stronger_face_green(self):
        """Eye thread, review of 0eb9cc8: with the full zone open, a marker past the bar's end (clamped there) is
        inside, so its marks are green, not amber; a closed zone still marks it amber."""
        import canvas
        import theme

        def mark(zone, marker):
            cv = canvas.Canvas(theme.CARD_W, theme.CARD_H, theme.BG)
            eyecard.draw_bar_c(cv, self.fonts, dict(zone=zone, marker=marker, state="in"))
            x, y = eyecard.barc_x("dot") + 33, int(eyecard.barc_y(marker))
            i = (y * cv.w + x) * len(theme.BG)
            return tuple(cv.px[i:i + 3])
        for p in (0.9, 1.1, 1.12, 1.3):
            self.assertEqual(mark((0.88, None), p), theme.GREEN, p)
        self.assertEqual(mark((0.88, 1.0), 1.3), theme.ACCENT)
        self.assertEqual(mark((0.88, None), 0.5), theme.ACCENT)

    def test_title_ends_above_the_bar_and_no_cue_text_is_drawn(self):
        """Dec 27 redesign: taller drawing (brows not cut), the title names the step, the voice says the cue."""
        ty, rows = eyecard.v3_rows(self.fonts)
        self.assertLess(rows[0], eyecard.V3_BAR_Y)
        self.assertGreater(ty, eyecard.V3_BOX[1] + eyecard.V3_CROP[1] - eyecard.V3_CROP[0])
        st = dict(title="Laugh", phase="intro", text="x" * 200, meta="Eyes")
        a = eyecard.draw_card_v3(self.fonts, st)
        b = eyecard.draw_card_v3(self.fonts, dict(st, text=""))
        self.assertEqual(bytes(a.px), bytes(b.px))

    def test_drawing_middle_is_the_dot(self):
        self.assertEqual(eyecard.V3_DRAW_DX_M, 0.0)
        self.assertAlmostEqual(eyecard.V3_DRAW_DY_M, (300 - eyecard.V3_MID[1]) / 1120, places=4)

    def test_draws_every_phase(self):
        for ph in ("intro", "preview", "count", "ramp", "hold", "rest", "broken", "half", "break", "wait"):
            for view in eyecard.HOLD_VIEWS:
                st = dict(name="laugh", phase=ph, title="Laugh", text="Laugh with a wide grin.", count=3,
                          half=dict(value=0.5), hold_view=view, run_p=0.5, part_p=0.5)
                cv = eyecard.draw_card_v3(self.fonts, st)
                self.assertEqual((cv.w, cv.h), (1120, 600))

    def test_hold_view_none_has_no_drawing(self):
        st = dict(name="laugh", phase="hold", title="Laugh", hold_view="none")
        a = eyecard.draw_card_v3(self.fonts, dict(st))
        b = eyecard.draw_card_v3(self.fonts, dict(st, hold_view="small"))
        top = lambda cv: bytes(cv.px[20 * 1120 * 3:120 * 1120 * 3])
        self.assertNotEqual(top(a), top(b))
        self.assertEqual(set(top(a)[400 * 3:700 * 3]), set(bytes(eyecard.theme.BG)))


if __name__ == "__main__":
    unittest.main()


class CommandV3(Base):
    def test_run_faces_from_the_command_line(self):
        import io
        import contextlib
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        os.environ["FHT_NO_HEADWATCH"] = "1"
        os.environ["FHT_NO_SYSTEMCTL"] = "1"
        os.environ["HANDREC_EYE_SCALE"] = "0.003"
        handrec.Settings().set("help", True)
        eyes.set_enabled(True)
        self.serve(live=lambda b: eyes_at(1.0))
        out = io.StringIO()
        from unittest import mock
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(eyes, "hand_run_active", lambda: False):     # other tests may run record_shots
            rc = handrec.main(["eyes", "--run", "faces1", "--fake", "--no-voice", "--agree", "--wears", "1",
                               "--hold-view", "none"])
        self.assertEqual(rc, 0, out.getvalue()[-2000:])
        self.assertEqual(eyes.kept_runs("p1", "faces1-v4"), 1)
        self.assertEqual(eyes.kept_runs("p1"), 0)
        run = next(r for r in eyes.list_runs() if r["routine"] == "faces1-v4")
        m = json.load(open(os.path.join(eyes.eye_root(), run["session"], "manifest.json")))
        self.assertEqual(m["meta"]["hold_view"], "none")
        self.assertIn("sounds", m)
        self.assertEqual(m["sounds"]["played"], [])          # faces: no sound at all since the redesign
        self.assertIn("length", m)


class VoiceSamples(unittest.TestCase):
    """voice_samples.py's cutting and checks, on synthetic sound (no voice engine here)."""

    def burst(self, sec, hz=200.0, amp=8000, rate=22050):
        return [int(amp * math.sin(2 * math.pi * hz * i / rate) * min(1, i / 200, (int(sec * rate) - i) / 200))
                for i in range(int(sec * rate))]

    def test_cuts_the_middle_of_three(self):
        import voice_samples as vs
        rate = 22050
        sil = lambda s: [0] * int(s * rate)
        xs = sil(0.1) + self.burst(0.3) + sil(0.25) + self.burst(0.4, 300) + sil(0.2) + self.burst(0.3) + sil(0.1)
        self.assertEqual(len(vs.silences(xs, rate)), 2)
        mid, why = vs.cut_middle(xs, rate)
        self.assertEqual(why, "cut")
        self.assertTrue(vs.ends_quiet(mid, rate))
        self.assertAlmostEqual(len(mid) / rate, 0.4 + 2 * vs.PAD_S, delta=0.27)
        speech = [x for x in mid if abs(x) > 100]
        self.assertGreater(len(speech), 0.35 * rate)

    def test_not_cut_without_two_silences(self):
        import voice_samples as vs
        rate = 22050
        xs = [0] * 2000 + self.burst(0.8) + [0] * 2000
        mid, why = vs.cut_middle(xs, rate)
        self.assertIsNone(mid)
        self.assertIn("not cut", why)

    def test_dips_when_no_pauses(self):
        import voice_samples as vs
        rate = 22050
        noise = lambda sec: [int(60 * math.sin(i * 1.7)) for i in range(int(sec * rate))]
        xs = [0] * 2000 + self.burst(0.3) + noise(0.05) + self.burst(0.4, 300) + noise(0.05) + self.burst(0.3) + \
            [0] * 2000                                    # 50 ms dips: under the 120 ms a pause needs
        self.assertLess(len(vs.silences(xs, rate)), 2)
        a, b = vs.dips(xs, rate)
        s1, s2 = 2000 + int(0.3 * rate), 2000 + int(0.35 * rate)
        e1, e2 = s2 + int(0.4 * rate), s2 + int(0.45 * rate)
        self.assertTrue(s1 - 0.01 * rate <= a <= s2 + 0.01 * rate, (a, s1, s2))
        self.assertTrue(e1 - 0.01 * rate <= b <= e2 + 0.01 * rate, (b, e1, e2))
        mid, why = vs.cut_at_dips(xs, rate)
        self.assertIn("dips", why)
        self.assertTrue(vs.ends_quiet(mid, rate))

    def test_level_evens_loudness(self):
        import voice_samples as vs
        rate = 22050
        xs = self.burst(0.5, amp=2000)
        out, g = vs.level(xs, rate, vs.speech_db(self.burst(0.5, amp=8000), rate))
        self.assertAlmostEqual(g, 12.04, delta=0.1)
        self.assertAlmostEqual(vs.speech_db(out, rate), vs.speech_db(self.burst(0.5, amp=8000), rate), delta=0.1)
        loud, g2 = vs.level(self.burst(0.5, amp=20000), rate, 0.0)       # never past PEAK_MAX
        self.assertLessEqual(max(abs(v) for v in loud), vs.PEAK_MAX + 1)

    def test_tries_the_phrases_in_turn(self):
        import tempfile
        import voice_samples as vs
        import make_voice
        rate = 22050

        def fake(url, text, path, voice, speed, timeout=0):
            if not text.startswith("Okay"):      # the word alone, the sentence
                vs.write(path, [0] * 2000 + self.burst(0.4, 300) + [0] * 2000, rate)
                return
            gap = [0] * int((0.25 if "..." in text else 0.03) * rate)
            vs.write(path, [0] * 2000 + self.burst(0.3) + gap + self.burst(0.4, 300) + gap + self.burst(0.3) +
                     [0] * 2000, rate)
        orig = make_voice.kokoro
        make_voice.kokoro = fake
        try:
            with tempfile.TemporaryDirectory() as d:
                vs.main([d, "--kokoro", "http://x", "--words", "1"])
                rep = json.load(open(os.path.join(d, "en", "report.json")))
        finally:
            make_voice.kokoro = orig
        w = rep["words"][0]
        self.assertEqual(w["b_cut"], "cut")
        self.assertEqual(len(w["tries"]), 2)
        self.assertIn("...", w["phrase"])
        self.assertTrue(w["checks"]["b"]["made"])
        self.assertEqual(set(w["level_gain_db"]), {"a", "b", "c"})

    def test_cut_by_word_times(self):
        import voice_samples as vs
        rate = 22050
        xs = [0] * 2000 + self.burst(0.3) + self.burst(0.4, 300) + self.burst(0.3) + [0] * 2000     # no gaps at all
        t0 = 2000 / rate
        words = [("okay", t0, t0 + 0.3), ("evil", t0 + 0.3, t0 + 0.5), ("squint", t0 + 0.5, t0 + 0.7),
                 ("good", t0 + 0.7, t0 + 1.0)]
        mid, why = vs.cut_by_words(xs, rate, words, "Okay.", "Evil squint.", "Good.")
        self.assertIn("word times", why)
        self.assertAlmostEqual(len(mid) / rate, 0.4 + 2 * vs.PAD_S, delta=2 * vs.ALIGN_EDGE_S + 0.01)
        self.assertTrue(vs.ends_quiet(mid, rate))
        wrong = [("okay", t0, t0 + 0.3), ("evil", t0 + 0.3, t0 + 0.7), ("good", t0 + 0.7, t0 + 1.0)]
        mid, why = vs.cut_by_words(xs, rate, wrong, "Okay.", "Evil squint.", "Good.")
        self.assertIsNone(mid)
        self.assertIn("not cut", why)
        self.assertEqual(vs.cut_by_words(xs, rate, None, "Okay.", "x", "Good.")[0], None)
        extra = [("okay", t0, t0 + 0.25), ("so", t0 + 0.25, t0 + 0.3), ("evil", t0 + 0.3, t0 + 0.5),
                 ("squint", t0 + 0.5, t0 + 0.7), ("good", t0 + 0.7, t0 + 1.0)]       # Vosk heard an extra "so"
        mid, why = vs.cut_by_words(xs, rate, extra, "Okay.", "Evil squint.", "Good.")
        self.assertIn("word times", why)
        self.assertAlmostEqual(len(mid) / rate, 0.4 + 2 * vs.PAD_S, delta=2 * vs.ALIGN_EDGE_S + 0.01)
        self.assertIsNone(vs.word_times("/nonexistent.wav", None))

    def test_length_safeguard_drops_b(self):
        import tempfile
        import voice_samples as vs
        import make_voice
        rate = 22050

        def fake(url, text, path, voice, speed, timeout=0):
            if text.startswith("Okay"):          # no pauses; dips cut a middle 3 times too long
                xs = [0] * 2000 + self.burst(0.3) + self.burst(1.2, 300) + self.burst(0.3) + [0] * 2000
            else:
                xs = [0] * 2000 + self.burst(0.3) + [0] * 2000
            vs.write(path, xs, rate)
        orig = make_voice.kokoro
        make_voice.kokoro = fake
        try:
            with tempfile.TemporaryDirectory() as d:
                vs.main([d, "--kokoro", "http://x", "--words", "1"])
                rep = json.load(open(os.path.join(d, "en", "report.json")))
                made_b = any(f.endswith("_b.wav") for f in os.listdir(os.path.join(d, "en")))
        finally:
            make_voice.kokoro = orig
        w = rep["words"][0]
        self.assertFalse(made_b)
        self.assertIn("use (a) or (c)", w["b_cut"])

    def test_align_checks_the_cut_take(self):
        import tempfile
        import voice_samples as vs
        import make_voice
        rate = 22050
        t0 = 2000 / rate

        def fake(url, text, path, voice, speed, timeout=0):
            if text.startswith("Okay"):          # no pauses at all
                xs = [0] * 2000 + self.burst(0.3) + self.burst(0.3, 300) + self.burst(0.3) + [0] * 2000
            else:                                # the word alone: longer, as Kokoro says it
                xs = [0] * 2000 + self.burst(0.5, 300) + [0] * 2000
            vs.write(path, xs, rate)
        first = vs.short_lines()[0][0]                    # the first sample word ("A grin." since levels v5)
        toks = [x.strip(".,").lower() for x in first.split()]
        heard_alone = {"v": list(toks)}

        def times(path, model):
            if "_phrase" in path:
                step = 0.28 / len(toks)
                return [("okay", t0, t0 + 0.3), ("so", t0 + 0.3, t0 + 0.32)] + \
                    [(x, t0 + 0.32 + i * step, t0 + 0.32 + (i + 1) * step) for i, x in enumerate(toks)] + \
                    [("good", t0 + 0.6, t0 + 0.9)]
            return [(x, 0.0, 0.1) for x in heard_alone["v"]]
        orig, orig_t = make_voice.kokoro, vs.word_times
        make_voice.kokoro, vs.word_times = fake, times
        try:
            for alone, made in ((list(toks), True), (["something", "else"], False)):
                heard_alone["v"] = alone
                with tempfile.TemporaryDirectory() as d:
                    vs.main([d, "--kokoro", "http://x", "--words", "1", "--align", d])
                    rep = json.load(open(os.path.join(d, "en", "report.json")))
                    has_b = any(f.endswith("_b.wav") for f in os.listdir(os.path.join(d, "en")))
                w = rep["words"][0]
                self.assertEqual(has_b, made, w["b_cut"])
                if made:          # 0.62 of (a): inside 0.5-1.5 with word times
                    self.assertEqual(w["b_cut"], "cut at the word times Vosk heard")
                else:
                    self.assertIn("no (b)", w["b_cut"])
                    self.assertNotIn("dips", json.dumps(w["tries"]))
        finally:
            make_voice.kokoro, vs.word_times = orig, orig_t

    def test_override_takes(self):
        import tempfile
        import voice_samples as vs
        import record_poses
        with tempfile.TemporaryDirectory() as d:
            w = os.path.join(d, "b.wav")
            vs.write(w, self.burst(0.3), 22050)
            vs.main(["--override", f"Again.={w}", "--overrides", os.path.join(d, "ov")])
            dst = os.path.join(d, "ov", "en", os.path.basename(record_poses.voice_file("Again.")))
            self.assertTrue(os.path.exists(dst))

    def test_german_lines_say_whole_phrases(self):
        """Trolli, Dec 26: German single words sound odd and "Böse kneifen" was not understood."""
        import lang
        import eyes_pupils
        for t in set(eyes3.spoken_lines()) | set(eyes_pupils.spoken_lines()):
            de = lang.tr(t, "de")
            self.assertNotIn("kneif", de.lower(), t)
            self.assertGreaterEqual(len(de.split()), 3, (t, de))

    def test_samples_have_german(self):
        import voice_samples as vs
        import lang
        de = lang.table("de")
        v3, v2 = vs.short_lines()
        self.assertEqual(v3, ["A grin.", "Again.", "Angry.", "Eyebrows normal.", "Look sad.", "More.", "Now relax.",
                              "Puppy eyes.", "Shocked."])
        for w in (v3 + v2)[:6]:
            self.assertIn(w, de)
            self.assertIn(vs.SENTENCE[w], de)


class WalkV3(unittest.TestCase):
    def test_walk_matches_the_plan_and_has_german(self):
        import lang
        for run in ("eyes", "faces1", "faces2", "levels"):
            rows, total = eyes3.walk(run, 1, tr=lambda t: lang.tr(t, "de"))
            self.assertAlmostEqual(total, eyes3.fixed_seconds(eyes3.script(run, 1), eyes3.short(run)), places=3)
            for t, part, en, de, where, note in rows:
                if en:
                    self.assertTrue(de and de != en, (run, en))
            self.assertEqual(rows[0][2], eyes3.LINES3["intro_" + run])
            self.assertEqual(rows[-1][2], eyes3.LINES3["done_" + run])
