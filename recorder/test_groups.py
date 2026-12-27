#!/usr/bin/env python3
"""The group checklist (docs/GROUP-CHECKLIST.md), as tests. Every group the app offers goes through all of them, so a
new or changed group can't forget a "yes", a rest after tiring parts, a preview, or a voice line (Trolli, Dec 16).
Needs Pillow (fonts are drawn once, as on the PC that builds the kit)."""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "handrec")]
import record_shots as rs  # noqa: E402
import voicecmd  # noqa: E402
import make_voice  # noqa: E402
import texts  # noqa: E402
import handrec  # noqa: E402
import theme  # noqa: E402
import canvas  # noqa: E402

ASSETS = None
SHOTS = {s["id"]: s for s in rs.SHOTS}
FORBIDDEN = ("standby", "relax", "clip", "sweep", "piece", "ssh")


def group_takes():
    """(group, shot) for every shot of every group the app offers, both crossing orders, sitting and standing."""
    out = []
    for g, _, _ in rs.GROUPS:
        for person, pos in (("p1", "sitting"), ("p2", "sitting"), ("p1", "standing"), ("p2", "standing")):
            if not rs.group_available(g, pos):
                continue
            for sid in rs.group_ids(g, person, pos):
                if sid != "ref" and (g, SHOTS[sid]) not in out:
                    out.append((g, SHOTS[sid]))
    return out


def staged_takes(moves=False):
    """Staged takes; fast-move takes (the ghost hands carry them: no dots, no setup line) only with moves=True."""
    return [(g, s) for g, s in group_takes() if s.get("script") and (moves or "moves" not in s["extra"])]


class FastMoves(unittest.TestCase):
    """Groups 17 and 18 (Trolli, Dec 19): every spoken step names a move the ghost can play in that group's postures,
    first slow then full speed; no dots on the card; status carries the move for the ghost hands."""

    def test_moves_exist_and_fit_the_posture(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "handrec"))
        import moves
        seen = set()
        for g in ("17", "18"):
            for pos in ("sitting", "standing"):
                if not rs.group_available(g, pos):
                    continue
                for sid in rs.group_takes(g, pos):
                    s = next(x for x in rs.SHOTS if x["id"] == sid)
                    mv = s["extra"]["moves"]
                    self.assertEqual(len(mv), len(rs.script_texts(s["script"])), sid)
                    self.assertIsNone(mv[-1], sid)                  # the closing "Hands down" plays nothing
                    self.assertTrue(all(t == {} for t in s["targets"]), sid)
                    for m in mv[:-1]:
                        self.assertIn(m[0], moves.MOVES, sid)
                        self.assertTrue(moves.available(m[0], pos), (sid, m[0], pos))
                        seen.add(m[0])
                    self.assertEqual([m[1] for m in mv[:-1]][:2], [0.6, 1.0], sid)
        self.assertEqual(seen, set(moves.MOVES))                    # every move the ghost thread made is used
        self.assertFalse(rs.group_available("18", "sitting"))

    def test_status_carries_the_move(self):
        s = next(x for x in rs.SHOTS if x["id"] == "fast_shapes")
        sess = rs.Session.__new__(rs.Session)
        sess.phase, sess.cue = "recording", 1
        self.assertEqual(sess.move_now(s), dict(move="shake_both", move_tempo=1.0))
        sess.cue = len(s["extra"]["moves"]) - 1
        self.assertEqual(sess.move_now(s), {})


def sentences(text):
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", text or "") if x.strip()]


ENV = None


def setUpModule():
    global ASSETS, ENV
    ENV = dict(os.environ)
    ASSETS = tempfile.mkdtemp()
    for what in ("fonts", "poses"):
        subprocess.run([sys.executable, os.path.join(HERE, "handrec", "make_assets.py"), what, ASSETS], check=True,
                       capture_output=True)


def tearDownModule():
    shutil.rmtree(ASSETS, ignore_errors=True)
    os.environ.clear()
    os.environ.update(ENV)          # HANDREC_RUNTIME pointed into removed folders


class Families(unittest.TestCase):
    """0. Groups in three families, kept small (Trolli, Dec 16), and the default path in every general take."""

    def test_every_group_has_a_family_and_the_list_stays_small(self):
        keys = [g for g, _, _ in rs.GROUPS]
        self.assertEqual(sorted(rs.GROUP_FAMILY), sorted(keys))
        fams = [f for f, _ in rs.FAMILIES]
        self.assertEqual(fams, ["general", "focus", "shapes"])
        for f in fams:
            self.assertIn(f, rs.GROUP_FAMILY.values())
        self.assertLessEqual(len(keys), 18)     # 17 Fast moves, 18 Draw on a wall (Trolli, Dec 19)
        for g in keys:      # small focused groups (Trolli, Dec 16 18:10 CET): a few minutes each, both postures
            for pos in ("sitting", "standing"):
                if rs.group_available(g, pos):
                    self.assertLess(handrec.group_minutes(g, pos), 5, (g, pos))   # real time incl. waits (Dec 17)
        # the menu shows one family at a time, in GROUPS order (group 15 "No hands" came later, into General)
        self.assertEqual([rs.GROUP_FAMILY[g] for g in ("1", "2")], ["general", "general"])
        self.assertEqual(rs.SHORT_SET, ("1", "2", "3"))
        for g in rs.SHORT_SET:          # the quick session works sitting and standing
            self.assertTrue(rs.group_available(g, "sitting") and rs.group_available(g, "standing"), g)

    def test_focus_file_names_only_focus_groups(self):
        focus = handrec.load_focus()
        self.assertTrue(focus)
        for g in focus:
            self.assertEqual(rs.GROUP_FAMILY[g], "focus", g)

    def test_no_take_is_offered_twice(self):
        seen = {}
        for g, _, ids in rs.GROUPS:
            for i in ids:
                self.assertNotIn(i, seen, f"{i} in groups {seen.get(i)} and {g}")
                seen[i] = g

    def test_general_takes_run_the_square_into_the_lap(self):
        """Every part of a palms/backs/fists/pinch take: top, side edges, down the sides, lap (standing: hips), up."""
        n = 0
        for g, s in staged_takes():
            if s["extra"].get("motion") not in ("sweep_quick", "sweep_edges", "sweep_square"):
                continue
            n += 1
            says = rs.script_texts(s["script"])
            square = rs.SQUARE_STANDING if s["extra"].get("standing") else rs.SQUARE
            k = says.index(square[0])
            head = [x.split(". ")[0].rstrip(".") for x in says[k:k + len(square)]]   # shape / "elbows bent" follow
            self.assertEqual(head, [x.split(". ")[0].rstrip(".") for x in square], s["id"])
            tg = s["targets"]
            low, up = tg[k + 3], tg[k + 4]
            self.assertTrue(all(v[1] > 1.0 for v in low.values()), (s["id"], low))       # below the view
            self.assertTrue(all(0.3 < v[0] < 0.7 for v in low.values()), (s["id"], low))  # bottom centre
            self.assertEqual({h: v[:2] for h, v in up.items()}, {h: list(rs.CENTER[h]) for h in up}, s["id"])
        self.assertGreaterEqual(n, 6)

    def test_standing_takes_never_say_lap(self):
        n = 0
        for g, s in staged_takes():
            if g == "4":     # arms down, hands up: standing only
                n += 1
                text = " ".join([s["text"]] + rs.script_texts(s["script"])).lower()
                self.assertNotIn("lap", text, s["id"])
                self.assertNotIn("thigh", text, s["id"])
        self.assertGreater(n, 0)

    def test_two_hand_takes_start_with_one_hand_alone(self):
        """Training needs extra.first and the first hand alone at the start, or the take gets no left/right."""
        for g, s in staged_takes():
            if len(s["hands"]) != 2 or rs.continues(s):
                continue
            self.assertIn(s["extra"].get("first"), ("left", "right"), s["id"])
            first = rs.script_texts(s["script"])[0].lower()
            self.assertIn(s["extra"]["first"], first, s["id"])
            self.assertEqual(list(s["targets"][0]), [s["extra"]["first"]], s["id"])


class StartStopPause(unittest.TestCase):
    """1. Start, stop, pause."""

    def test_default_start_is_voice_also_for_old_settings(self):
        self.assertEqual(handrec.Settings.DEFAULTS["start"], "voice")
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "s.json")
            with open(p, "w") as f:
                f.write('{"start": "hand"}')          # a v1 file froze the old default
            self.assertEqual(handrec.Settings(p)["start"], "voice")

    def test_brief_and_start_say_pause_and_stop(self):
        for t in (rs.BRIEF, rs.ANYTIME_HINT):
            self.assertIn("pause", t.lower())
            self.assertIn("stop", t.lower())
        start = [t for t in texts.START_LINES if "stop" not in t.lower()]
        for t in (rs.BRIEF_MAIN, *start):           # no "stop" in them, so a real "stop" counts while they play
            self.assertNotIn("stop", t.lower())
            self.assertNotIn("pause", t.lower())
        named = [t for t in texts.START_LINES if "stop" in t.lower()]     # Dec 20 walkthrough: say how to stop,
        self.assertEqual(len(named), 1)                                    # in a line of its own, guarded
        self.assertEqual(rs.spoken_commands(named[0]), ("stop",))
        src = open(os.path.join(HERE, "handrec", "handrec.py")).read()
        self.assertIn('Say "pause" to rest, or "stop" to end, at any time.', src)
        for t in make_voice.all_texts():
            self.assertNotIn("ssh", t.lower(), t)

    def test_command_words(self):
        for w in ("yes", "next", "stop", "pause"):
            self.assertIn(w, voicecmd.WORDS)
        self.assertEqual(set(voicecmd.ANYTIME), {"stop", "pause"})

    def test_own_stop_and_pause_sentences_do_not_count(self):
        hits = []

        class Audio:
            n = 0
            def read(self, k):
                Audio.n += 1
                return b"x" if Audio.n <= 2 else b""
        lis = voicecmd.Listener(recognizer=lambda d: (None, "say pause to rest or stop to end"), audio=Audio())
        lis.on_stop, lis.on_pause = (lambda: hits.append("stop")), (lambda: hits.append("pause"))
        lis.speaking(True, guard=True)                 # the brief plays and names both words
        lis._run()
        self.assertEqual(hits, [])

    def test_pause_is_heard_any_time(self):
        hits = []

        class Audio:
            n = 0
            def read(self, k):
                Audio.n += 1
                return b"x" if Audio.n <= voicecmd.Listener.PARTIAL_RUN else b""
        lis = voicecmd.Listener(recognizer=lambda d: (None, "pause"), audio=Audio())
        lis.on_pause = lambda: hits.append("pause")
        lis.speaking(True)                             # our voice plays (no guard): pause still counts
        lis._run()
        self.assertEqual(hits, ["pause"])

    def test_pause_goes_back_to_the_first_part(self):
        tid = next(t for t, ids in rs.PARTS.items() if len(ids) >= 2)
        ids = rs.PARTS[tid]
        s = object.__new__(rs.Session)
        s.shots = [rs.REF] + [SHOTS[i] for i in ids]
        s.i = next(k for k in range(1, len(s.shots)) if rs.continues(s.shots[k])) if any(
            rs.continues(SHOTS[i]) for i in ids) else 1
        s.pause_req, s.manifest, s.sdir = True, {}, None
        said = []
        s.status = lambda *a, **k: None
        s.speak = lambda t, **k: said.append(t) or True
        orig = rs.rp.write_manifest
        rs.rp.write_manifest = lambda *a: None
        try:
            s.paused()
        finally:
            rs.rp.write_manifest = orig
        self.assertFalse(rs.continues(s.shots[s.i]))
        self.assertEqual(said, [rs.Session.PAUSED])
        self.assertEqual(s.phase, "paused")
        self.assertFalse(s.pause_req)

    def test_pause_while_asking_is_said_once_and_costs_no_try(self):
        """Trolli, Dec 16: "pause" before "yes" repeated "Take your time..." five times in a row."""
        s = object.__new__(rs.Session)
        s.shots, s.i, s.abort, s.pause_req, s.manifest = [rs.REF], 0, False, False, {}
        said = []
        s.status = lambda *a, **k: None
        s.speak = lambda t, **k: said.append(t) or True
        calls = []

        class Lis:
            def ask(self):
                pass

            def close_ask(self):
                pass

            def wait(self, t):
                calls.append(1)
                if len(calls) <= 2 * (rs.Session.ASK_TRIES + 2):
                    if len(calls) % 2:
                        s.pause_req = True      # "pause" heard (its callback sets the flag)
                    return None
                return "yes"
        s.listener = Lis()
        orig = rs.rp.unmute
        rs.rp.unmute = lambda: None
        try:
            got = s.ask_ready()
        finally:
            rs.rp.unmute = orig
        self.assertEqual(got, "go")
        self.assertEqual(said.count(rs.Session.ASK_REST), 1)
        self.assertNotIn(rs.Session.ASK_AGAIN, said)

    def test_stop_heard_before_the_ask_is_answered_first(self):
        """C9 desk check: a stop during the take, then the ask was "said" muted before the stop question."""
        s = object.__new__(rs.Session)
        s.shots, s.i, s.abort, s.pause_req, s.stop_req, s.manifest, s.sdir = [rs.REF], 0, False, True, True, {}, None
        said = []
        s.status = lambda *a, **k: None
        s.speak = lambda t, **k: said.append(t) or True

        class Lis:
            def ask(self):
                pass

            def close_ask(self):
                pass

            def wait(self, t):
                return "yes"
        s.listener = Lis()
        orig = rs.rp.write_manifest, rs.rp.unmute
        rs.rp.write_manifest, rs.rp.unmute = (lambda *a: None), (lambda: None)
        try:
            self.assertEqual(s.ask_ready(), "go")
        finally:
            rs.rp.write_manifest, rs.rp.unmute = orig
        self.assertEqual(said, [rs.STOP_ASK])

    def test_pause_and_stop_are_wired_to_the_session(self):
        """3480958: the listener heard "pause" but nothing was connected to it (Trolli: pause never worked)."""
        import io, contextlib, queue as Q

        class Lis:
            on_stop = on_pause = None
        s = object.__new__(rs.Session)
        s.abort, s.pause_req, s.cue_q, s.phase = False, False, Q.Queue(), "recording"
        s.status = lambda *a, **k: None
        s.cue_q.put("Hold still.")
        lis, q = Lis(), Q.Queue()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rs.wire_voice(s, lis, q)
            self.assertIs(s.listener, lis)
            self.assertTrue(callable(lis.on_pause) and callable(lis.on_stop))
            lis.on_pause()
            self.assertTrue(s.pause_req)
            self.assertTrue(s.cue_q.empty())
            self.assertTrue(rs.rp._PLAYING["muted"])     # cut at once; paused() unmutes
            rs.rp.unmute()
            s.stop_armed = True             # the first "stop" asks (StopIsSafe); this is the second one
            lis.on_stop()
        self.assertTrue(s.abort)
        self.assertEqual(q.get_nowait(), "stop")
        self.assertIn("heard: pause", err.getvalue())
        rs.rp.unmute()

    def test_injected_words_count_like_heard_ones(self):
        """Desk checks: HANDREC_HEAR_FIFO lets a check say "yes", "pause" or "stop" without a microphone."""
        lis = voicecmd.Listener(recognizer=lambda d: None, audio=None)
        got = []
        lis.on_stop, lis.on_pause = (lambda: got.append("stop")), (lambda: got.append("pause"))
        lis.ask()
        for w in ("yes", "pause", "stop", "banana"):
            lis.inject(w)
        self.assertEqual(got, ["pause", "stop"])
        self.assertEqual(lis.wait(0.01), "yes")

    def test_stop_before_the_first_take_ends_the_run(self):
        """Trolli (Dec 16): "stop" during the start and the brief did nothing until the recording began."""
        import render_menu as rm
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.person, app.place, app.light, app.position = "p2", "room1", "C", "sitting"
            app.consent = dict(person="p2")
            app.say = lambda t: (said.append(t), app.stop_requested or t != texts.START_LINES[0] or setattr(
                app, "stop_requested", True))
            said, runs = [], []
            app.run_one = lambda *a: runs.append(a) or "finished"
            app.run_groups(["1"])
            self.assertEqual(runs, [])                      # the recorder never started
            self.assertEqual(app.last_outcome, "stopped")
            self.assertEqual(said[-1], texts.STOPPED_EARLY)
            self.assertIn("hide-dashboard", app.panel.sent)

    def test_session_sentences_are_phrases(self):
        for t in (rs.Session.ASK, rs.Session.ASK_AGAIN, rs.Session.ASK_REST, rs.Session.PAUSED, rs.Session.REST):
            self.assertIn(t, rs.PHRASES)

    def test_every_spoken_line_is_logged(self):
        import io, contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rs.rp.speak("Ready? Say yes.")
            rs.Session.silent("Hands down. Rest your arms for a moment.")
        self.assertIn("say: Ready? Say yes.", err.getvalue())
        self.assertIn("say: Hands down. Rest your arms for a moment. (quiet)", err.getvalue())


class Breaks(unittest.TestCase):
    """2. Breaks for arms and shoulders."""

    def test_tiring_parts_are_followed_by_a_rest_and_a_fresh_start(self):
        seen = 0
        for tid, ids in rs.PARTS.items():
            for a, b in zip(ids, ids[1:]):
                pa, pb = SHOTS[a], SHOTS[b]
                tired = rs.tiring(rs.script_texts(pa["script"]))
                self.assertEqual(rs.needs_rest(pa), tired, a)
                if tired:
                    seen += 1
                    self.assertFalse(rs.continues(pb), b)
                    self.assertFalse(rs.more_follow(pa), a)
                    self.assertTrue(pb["text"].startswith("Next part."), b)
                    says = rs.script_texts(pb["script"])
                    self.assertTrue(says[0].endswith("Hold still."), b)    # first hand alone, then 3-2-1
                    self.assertIn(("count",), pb["script"])
        self.assertGreater(seen, 0)

    def test_one_crossing_per_part_with_arms_further_out(self):
        for g, s in staged_takes():
            says = [t.lower() for t in rs.script_texts(s["script"])]
            out = any(w in t for t in says for w in ("further out", "stretch", "arms almost straight", "reach forward"))
            crossings = sum(1 for t in says if re.search(r"\bcross (your|again|them)", t))
            if out:
                self.assertLessEqual(crossings, 1, s["id"])

    def test_no_part_is_longer_than_60_s(self):
        for g, s in staged_takes(moves=True):
            self.assertLessEqual(rs.real_seconds(s["script"]), rs.PIECE_MAX_S, s["id"])


class ShowWhatComes(unittest.TestCase):
    """3. Text, voice and a picture before each take."""

    def test_default_path_is_a_square_with_the_lap(self):
        """Trolli (Dec 16): every moving take draws a square over the whole view, into the lap, and straight up."""
        for sid in ("quick_palms_1", "both_sweep_backs_1"):
            says = rs.script_texts(SHOTS[sid]["script"])
            lap = next(x for x in says if x.startswith("Down onto your thighs."))
            tg = SHOTS[sid]["targets"][says.index(lap)]
            self.assertTrue(all(v[1] > 1.0 for v in tg.values()))     # below the view

    def test_lap_and_standing_groups(self):
        names = {g: ids for g, _, ids in rs.GROUPS}
        self.assertIn("both_lap_pinch", names["3"])
        self.assertTrue({"both_lap_rest", "both_low_use"} <= set(names["5"]))
        self.assertTrue({"both_hang", "both_hands_up"} <= set(names["4"]))
        self.assertEqual(rs.group_takes("1", "standing"), ["stand_palms", "both_overhead"])   # over the head: everyone (Dec 17)
        self.assertEqual(rs.group_takes("3", "standing"), ["both_cross_right_first"])    # no lap taps standing
        self.assertTrue(rs.needs_rest(SHOTS["both_hands_up_1"]))          # arms up: rest between the parts

    def test_every_take_has_a_setup_with_shape_and_first_hand(self):
        for g, s in staged_takes():
            if rs.continues(s):
                continue
            t = s["text"]
            self.assertTrue(t, s["id"])
            badge = handrec.App.badge(s["hands"], [t] + rs.script_texts(s["script"])[:3])
            self.assertTrue(badge, f"{s['id']}: no hand shape named in {t!r}")
            first = s["extra"].get("first") or next(iter(s["hands"]))
            self.assertIn(first, t.lower(), s["id"])

    def test_every_spoken_step_has_targets_in_the_view(self):
        for g, s in staged_takes():
            says = rs.script_texts(s["script"])
            self.assertEqual(len(s["targets"]), len(says), s["id"])
            for tg in s["targets"]:
                self.assertTrue(tg, s["id"])
                for hand, v in tg.items():
                    self.assertIn(hand, ("left", "right"))
                    self.assertTrue(-0.1 <= v[0] <= 1.1 and -0.1 <= v[1] <= 1.1, (s["id"], v))
                    if len(v) > 2:
                        self.assertIn(v[2], (rs.NEAR, rs.FURTHER, rs.FAR), s["id"])

    def test_depth_words_set_the_dot_size(self):
        for g, s in staged_takes():
            for t, tg in zip(rs.script_texts(s["script"]), s["targets"]):
                lo = t.lower()
                z = {v[2] if len(v) > 2 else 1.0 for v in tg.values()}
                if "close to your face" in lo:
                    self.assertEqual(z, {rs.NEAR}, (s["id"], t))
                elif "stretch your arms out" in lo:
                    self.assertEqual(z, {rs.FAR}, (s["id"], t))
                elif "further out" in lo:
                    self.assertEqual(z, {rs.FURTHER}, (s["id"], t))


class TextAndVoice(unittest.TestCase):
    """4. Every sentence is pre-rendered, short, and in plain words."""

    def said(self):
        out = set(rs.PHRASES)
        for g, s in group_takes():
            out |= {s["text"]} | set(rs.script_texts(s.get("script") or [])) | {c["text"] for c in s.get("cues", [])}
        return {t for t in out if t}

    def test_every_sentence_is_in_the_voice_list(self):
        voice = set(make_voice.all_texts())
        for t in self.said():
            self.assertIn(t, voice)

    def test_sentences_are_short_full_and_plain(self):
        for t in self.said():
            for sn in sentences(t):
                self.assertLessEqual(len(sn), 70, sn)
                self.assertRegex(sn, r"[.!?]$", sn)
            for w in FORBIDDEN:
                self.assertNotRegex(t.lower(), rf"\b{w}", t)


class Drawing(unittest.TestCase):
    """3 and 5: what the card draws, in every phase of every take."""

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.mkdtemp()
        os.environ["HANDREC_RUNTIME"] = cls.td
        cls.app = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), os.path.join(cls.td, "root"), voice=False,
                              settings=handrec.Settings(os.path.join(cls.td, "s.json")), mode=handrec.FakeMode(),
                              tracker_on=True, is_installed=lambda t: False)
        cls.app.person, cls.app.place, cls.app.light = "p1", "room1", "C"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.td, ignore_errors=True)

    def states(self, g, s):
        """Every phase the card shows for one take, as (label, state, now)."""
        cues = [c["text"] for c in s["cues"]]
        base = dict(group=g, shot=s["id"], total=6, index=2, kept=1, staged=True, title=s["title"], hands=s["hands"],
                    instruction=s["text"], cues=cues, says=len(cues), part=s["extra"].get("part"),
                    parts=s["extra"].get("parts"), piece=rs.continues(s))
        out = []
        if not rs.continues(s):
            for rest in (False, True):
                out.append((f"asking rest={rest}", dict(base, phase="asking", rest=rest,
                                                        targets=s.get("start_targets")), 1000.0))
        out.append(("ready", dict(base, phase="ready", targets=s.get("start_targets")), 1000.0))
        for c in range(len(cues)):
            out.append((f"cue {c + 1}", dict(base, phase="recording", cue=c, since=990.0, targets=s["targets"][c]),
                        1000.0))
        out.append(("saving", dict(base, phase="saving", more=rs.more_follow(s)), 1000.0))
        out.append(("paused", dict(base, phase="paused"), 1000.0))
        return out

    def test_no_text_is_cut_or_runs_into_the_bar(self):
        app, calls = self.app, []
        orig = canvas.Canvas.text
        bar_top = theme.CARD_H - 120 - 16

        def text(cv, font, x, y, s, anchor="l", max_w=None):
            calls.append((font.name if hasattr(font, "name") else "", y, font.h, s,
                          max_w is not None and font.width(s) > max_w))
            return orig(cv, font, x, y, s, anchor, max_w)
        canvas.Canvas.text = text
        bad = []
        try:
            for g, s in staged_takes():
                for label, st, now in self.states(g, s):
                    calls.clear()
                    app._dots = {}
                    app.draw_card(st, (int(g), 6), now=now)
                    if app.card_cut:        # a bullet or line left out for lack of room (brief, Dec 16)
                        bad.append(f"{s['id']} {label}: words left out")
                    for name, y, h, line, cut in calls:
                        if cut or line.endswith(" …"):        # a cut line ("Saving…" is a word)
                            bad.append(f"{s['id']} {label}: cut {line!r}")
                        if y < bar_top and y + h > bar_top:
                            bad.append(f"{s['id']} {label}: into the bar {line!r}")
        finally:
            canvas.Canvas.text = orig
        self.assertEqual(bad, [])

    def test_brief_and_other_text_cards_show_every_sentence(self):
        app = self.app
        for phase, text in (("brief", rs.BRIEF), ("note", texts.STILL_THERE)):
            app.draw_card(dict(group="1", shot="ref", total=6, index=1, phase=phase, text=text, since=990.0),
                          (1, 6), now=1000.0)
            self.assertFalse(app.card_cut, phase)

    def test_preview_shows_route_and_hand_shape(self):
        app = self.app
        app.gl = True
        try:
            for g, s in staged_takes():
                if rs.continues(s):
                    continue
                st = dict(self.states(g, s)[0][1])
                self.assertTrue(app.previewing(st), s["id"])
                seen = []
                orig = app.draw_route
                app.draw_route = lambda cv, route, *a: seen.append(len(route)) or orig(cv, route, *a)
                words = []
                otext = canvas.Canvas.text
                canvas.Canvas.text = lambda cv, f, x, y, t, *a, **k: words.append(t) or otext(cv, f, x, y, t, *a, **k)
                try:
                    pics = {hash(bytes(app.draw_card(st, (int(g), 6), now=k * app.PREVIEW_STEP_S).px))
                            for k in range(len(s["targets"]))}
                finally:
                    canvas.Canvas.text = otext
                    del app.draw_route
                self.assertTrue(seen and seen[0] == len(s["targets"]), s["id"])
                self.assertIn("Hand shape", words, s["id"])
                if len({str(t) for t in s["targets"]}) > 1:
                    self.assertGreater(len(pics), 1, f"{s['id']}: the preview dots don't walk with GL")
        finally:
            app.gl = False

    def test_dot_letters_fit(self):
        app = self.app
        for style in ("dot_l", "dot_r"):
            for d in range(30, int(2.2 * app.DOT) + 2, 2):
                f = app.a.font(style if d >= 46 else style + "_s")
                self.assertLessEqual(f.width("L" if style == "dot_l" else "R"), d - 8, (style, d))
                self.assertLessEqual(f.h, d, (style, d))

    def test_nothing_moves_without_gl(self):
        app = self.app
        app.gl = False
        g, s = next((g, s) for g, s in staged_takes() if len(s["targets"]) > 2)
        prev = s["targets"][0]
        st = dict(self.states(g, s)[-3][1])                 # a recording cue: dots would glide with GL
        app._dots = {}
        app.anim_targets(prev, 999.0)
        a = app.draw_card(st, (int(g), 6), now=1000.0).px
        b = app.draw_card(st, (int(g), 6), now=1000.4).px
        self.assertTrue(a == b, "dots glide on file pictures")
        pre = dict(self.states(g, s)[0][1])                 # the preview: no walking dots on files
        self.assertTrue(app.draw_card(pre, (int(g), 6), now=1000.0).px ==
                        app.draw_card(pre, (int(g), 6), now=1000.0 + app.PREVIEW_STEP_S).px, "preview walks on files")



class Menu(unittest.TestCase):
    """The tab: every screen and the naming walk, clicked through App.click like the headset (Trolli, Dec 16)."""

    def test_walk_and_every_screen(self):
        import render_menu as rm
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.a = handrec.Assets(ASSETS)
            frames, problems = rm.walk(app, td, save=False)
            self.assertEqual(problems, [])
            self.assertIn("keyboard p2 ", app.panel.sent)
            self.assertEqual(app.settings["names"].get("p2"), "Alex")
            self.assertIsNone(getattr(app, "kb_for", None))
            app = rm.make_app(td)
            app.a = handrec.Assets(ASSETS)
            frames, problems = rm.every_screen(app, td, save=False)
            self.assertEqual(problems, [])

    def test_consent_is_asked_once_per_person(self):
        import render_menu as rm
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.a = handrec.Assets(ASSETS)
            app.person, app.place, app.sun, app.lamps, app.light = "p1", "room1", False, True, "C"
            app.screen = "place"
            app.act("consent")
            self.assertEqual(app.screen, "consent")
            app.act("agree")
            self.assertEqual(app.screen, "groups")
            app.new_visit()
            app.person, app.place, app.sun, app.lamps, app.light = "p1", "room2", False, True, "C"
            app.act("consent")
            self.assertEqual(app.screen, "groups")              # p1 agreed already
            self.assertEqual(app.consent["person"], "p1")
            self.assertTrue(app.consent["agreed_at"])
            app.new_visit()
            app.person, app.place, app.sun, app.lamps, app.light = "p2", "room2", False, True, "C"
            app.act("consent")
            self.assertEqual(app.screen, "consent")             # a new person hears it

    def test_any_press_cuts_the_voice(self):
        import render_menu as rm
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.a = handrec.Assets(ASSETS)
            app.screen = "home"
            app.draw_screen()
            app.speaking = True
            app.voice_q.put("a queued line")
            b = next(x for x in app.buttons if x.id == "settings")
            with mock.patch.object(handrec.rp, "stop_audio") as stop:
                app.click(b.x + 5, b.y + 5)
            stop.assert_called_once()
            self.assertTrue(app.voice_q.empty())

    def test_desk_check_never_stops_for_presence(self):
        import render_menu as rm
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.awake, app.worn, app.off_since, app.stop_requested, app.moved_t = True, False, 0.0, False, -1e9
            app.desk_check = True
            self.assertFalse(app.presence_check(now=1e6))
            self.assertFalse(app.stop_requested)
            app.desk_check = False
            app.panel.send = lambda line: None
            app.presence_check(now=1e6)
            self.assertTrue(app.stop_requested)

    def test_nothing_is_marked_before_a_person_is_picked(self):
        import render_menu as rm
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.a = handrec.Assets(ASSETS)
            app.person = "p1"
            app.screen = "person"
            app.draw_screen()
            self.assertEqual([b.id for b in app.buttons if b.kind == "on" and b.id.startswith("person:")], [])



class Review(unittest.TestCase):
    """Before anything is sent: every take can be checked, and a take or one camera's track deleted (Trolli, Dec 16)."""

    def session(self, td):
        sdir = os.path.join(td, "root", "20261216_130000_C_p1_room1_g1_sweep")
        for rel in ("quick_palms_1", "rejected/quick_backs_1_take1"):
            t = os.path.join(sdir, rel)
            os.makedirs(t)
            with open(os.path.join(t, "frames.csv"), "w") as f:
                f.write("node,width,height,file_offset\n")
                for n in ("0", "1", "2", "3"):
                    for k in range(4):
                        f.write(f"{n},8,6,{k * 48}\n")
            for n in ("0", "1", "2", "3"):
                with open(os.path.join(t, f"cam{n}.raw"), "wb") as f:
                    f.write(bytes([40 * int(n) + 20]) * 48 * 4)
                open(os.path.join(t, f"cam{n}.av1_crf30.mkv"), "wb").close()
            json.dump({"cameras": {n: {} for n in "0123"}}, open(os.path.join(t, "compressed.json"), "w"))
        rs.rp.write_manifest(sdir, dict(finished=True, poses=[dict(id="quick_palms_1")],
                                        rejected=[dict(id="quick_backs_1", dir="rejected/quick_backs_1_take1")]))
        return sdir

    def test_review_lists_and_deletes(self):
        import render_menu as rm
        import review
        with tempfile.TemporaryDirectory() as td:
            sdir = self.session(td)
            app = rm.make_app(td)
            app.a = handrec.Assets(ASSETS)
            app.visit_sessions, app.results = [sdir], {"1": (2, 2, "finished")}
            app.screen = "done"
            app.act("review")
            self.assertEqual(app.screen, "review")
            self.assertEqual([t["kind"] for t in app.review_list], ["kept", "set aside"])
            self.assertEqual(app.compress_mode(), "hold")         # nothing encodes while files may go
            app.draw_screen()
            self.assertEqual(rm.specs_problems(app, "review"), [])
            self.assertEqual(len(app.review_pics[app.review_list[0]["dir"]]), 4)     # a picture per camera
            app.act("rv:cam:1")                                   # first tap arms only
            self.assertTrue(os.path.exists(os.path.join(sdir, "quick_palms_1", "cam1.raw")))
            app.act("rv:cam:1")
            t = os.path.join(sdir, "quick_palms_1")
            self.assertEqual(review.cameras(t), ["0", "2", "3"])
            self.assertFalse(any(r.startswith("1,") for r in open(os.path.join(t, "frames.csv"))))
            self.assertNotIn("1", json.load(open(os.path.join(t, "compressed.json")))["cameras"])
            man = json.load(open(os.path.join(sdir, "manifest.json")))
            self.assertEqual(man["poses"][0]["deleted_cameras"], ["1"])
            app.act("rv:next")
            app.act("rv:take")
            app.act("rv:take")
            self.assertFalse(os.path.exists(os.path.join(sdir, "rejected", "quick_backs_1_take1")))
            man = json.load(open(os.path.join(sdir, "manifest.json")))
            self.assertEqual(man["rejected"], [])
            self.assertEqual([d["what"] for d in man["deleted_in_review"]], ["camera", "take"])
            app.act("back")
            self.assertEqual(app.screen, "done")


class Cameras(unittest.TestCase):
    def test_all_four_cameras_by_default(self):
        import render_menu as rm
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.person, app.place, app.light, app.position = "p2", "room1", "C", "sitting"
            app.briefed = True
            self.assertNotIn("--lower-only", app.recorder_cmd("1", td, "c.json"))
            app.settings.set("upper", False)
            self.assertIn("--lower-only", app.recorder_cmd("1", td, "c.json"))

    def test_empty_session_is_not_compressed(self):
        import compress
        with tempfile.TemporaryDirectory() as td:
            c = compress.Compressor(encoder="/bin/true", outbox=td)
            os.makedirs(os.path.join(td, "s1"))
            c.add(os.path.join(td, "s1"))
            self.assertEqual(list(c.queue), [])

    def test_consent_names_four_cameras_and_review(self):
        self.assertIn("four cameras", texts.CONSENT)
        self.assertIn("delete", texts.CONSENT)
        self.assertNotIn("not recorded. The", texts.CONSENT)


if __name__ == "__main__":
    unittest.main()


class Posture(unittest.TestCase):
    """Trolli, Dec 16: standing, the takes said lap, thighs and knees. Standing hands can't reach the knees."""

    def texts_of(self, g, posture, person):
        shots = {x["id"]: x for x in rs.SHOTS}
        out = []
        for sid in rs.group_ids(g, person, posture):
            x = shots[sid]
            out += [x["text"] or ""] + rs.script_texts(x.get("script") or []) + \
                [c[1] if isinstance(c, (list, tuple)) else c.get("text", "") for c in x.get("extra", {}).get("cues", [])]
        return out

    def test_no_standing_take_mentions_lap_thighs_or_knees(self):
        for g, title, _ in rs.GROUPS:
            if not rs.group_available(g, "standing"):
                continue
            for person in ("p1", "p2"):
                for t in self.texts_of(g, "standing", person):
                    self.assertIsNone(rs.SITTING_WORDS.search(t), f"group {g} standing, {person}: {t!r}")

    def test_sitting_takes_never_ask_to_stand(self):
        for g, title, _ in rs.GROUPS:
            if rs.group_available(g, "sitting"):
                for t in self.texts_of(g, "sitting", "p1"):
                    self.assertNotRegex(t.lower(), r"\bstanding\b|arms? hang|let your .* arm hang", f"group {g}")

    def test_lap_group_is_sitting_only_and_standing_group_standing_only(self):
        self.assertFalse(rs.group_available("5", "standing"))
        self.assertFalse(rs.group_available("6", "standing"))
        self.assertFalse(rs.group_available("4", "sitting"))
        self.assertTrue(rs.group_available("1", "standing") and rs.group_available("1", "sitting"))

    def test_standing_twins_keep_the_path(self):
        a, b = rs.group_ids("7", "p1", "sitting"), rs.group_ids("7", "p1", "standing")
        self.assertEqual(len(a), len(b))
        self.assertTrue(all(x.replace("_st", "") == y.replace("_st", "") or x == y for x, y in zip(b, a)))

    def test_menu_hides_what_the_posture_cannot_do(self):
        import render_menu as rm
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.a = handrec.Assets(ASSETS)
            app.screen = "place"
            app.act("pos:standing")
            self.assertEqual(app.selected, {"1", "2", "3"})
            app.act("fam:focus")
            app.act("group:5")                          # hands in the lap: sitting only
            self.assertNotIn("5", app.selected)
            app.act("sel:all")
            self.assertNotIn("5", app.selected)
            self.assertIn("4", app.selected)
            app.act("pos:sitting")
            self.assertNotIn("4", app.selected)

    def test_daylight_without_lamps_is_its_own_light(self):
        import handrec
        self.assertEqual(handrec.light_key(True, False), "A")
        self.assertEqual(rs.LIGHTS["A"][0], "Natural light only")     # Trolli, Dec 17: natural, not "sunlight"
        self.assertEqual([handrec.light_key(n, a) for n, a in ((True, True), (False, True), (False, False))],
                         ["S", "C", "D"])          # the session-name codes stay as before (training)


class DistanceAndCounts(unittest.TestCase):
    """Trolli, Dec 16 15:26: say the normal distance (half an arm's length) before "stretch"; one unit for counts."""

    def test_practice_names_the_normal_distance(self):
        """Dec 20 walkthrough: three rules in the brief; the practice teaches the distance by doing it."""
        self.assertTrue(any("about a forearm away" in p[0] for p in rs.PRACTICE))

    def test_brief_says_hands_stay_down_while_listening(self):
        """Alex, Dec 16: unsure during the brief whether to put his hands out already."""
        self.assertTrue(rs.BRIEF_MAIN.startswith("Just listen for now, with your hands down."))

    def test_every_lap_or_hip_stop_says_the_palm_direction(self):
        """Alex, Dec 16: "into your lap" got palms down while the take wanted palms facing him."""
        for x in rs.SHOTS:
            for t in rs.script_texts(x.get("script") or []):
                self.assertNotIn("..", t, x["id"])
                if any(k in t.lower() for k in rs.LAP_STOPS):
                    self.assertRegex(t.lower(), r"facing|same hand shape|(palms?|backs?) up", f"{x['id']}: {t}")
                    if re.search(r"palms|backs", x["text"] or "", re.I) and "fist" not in (x["text"] or "").lower():
                        self.assertRegex(t.lower(), r"facing|(palms?|backs?) up", f"{x['id']}: name palms/backs: {t}")

    def test_after_stretched_arms_the_words_say_bend_them_again(self):
        """Alex, Dec 16: kept his arms stretched after "back to the center"."""
        self.assertIn("Straight up. Elbows bent again. Back to the center.",
                      rs.script_texts(SHOTS["quick_palms_2"]["script"]))
        for x in rs.SHOTS:
            says = rs.script_texts(x.get("script") or [])
            tg = x.get("targets") or []
            for i in range(1, min(len(says), len(tg))):
                was = [v[2] for v in tg[i - 1].values() if len(v) > 2 and v[2] < 1]
                now = [v for v in tg[i].values() if len(v) == 2 and 0 <= v[1] <= 1]     # back in view, normal
                if was and now and len(now) == len(tg[i]):
                    self.assertRegex(says[i].lower(), r"elbows? bent|forearm away|close to your face|lap|hips",
                                     f"{x['id']}: {says[i]!r}")

    def test_practice_runs_after_the_brief_and_records_nothing(self):
        lines = [p[0] for p in rs.PRACTICE]
        self.assertIn("Nothing is recorded", lines[0])
        self.assertTrue(any("forearm away" in t for t in lines))
        self.assertTrue(any("stretch" in t.lower() for t in lines))
        self.assertIn("behind you, out of view", lines[-1])
        s = object.__new__(rs.Session)
        s.abort, s.quiet = False, False
        seen, said = [], []
        s.status = lambda text, final=True: seen.append((s.phase, text))
        s.speak = lambda t, **k: said.append(t) or True
        self.assertTrue(s.practice(pause_s=0.0))
        self.assertEqual(said, lines)
        self.assertTrue(all(ph == "practice" for ph, _ in seen))
        self.assertIsNone(s.practice_targets)
        src = open(os.path.join(HERE, "record_shots.py")).read()
        self.assertIn("sess.practice()", src)      # wired after the brief
        for t in lines:
            self.assertIn(t, make_voice.all_texts())

    def test_every_fresh_two_hand_start_names_the_distance(self):
        for x in rs.SHOTS:
            sc = rs.script_texts(x.get("script") or [])
            ex = x.get("extra", {})
            if not ex.get("motion", "").startswith("sweep") or ex.get("low") or ex.get("continues") and not ex.get("rest"):
                continue
            if any(t.endswith(" hand in. Hold still.") for t in sc):
                self.fail(f"{x['id']}: first hand comes in without the distance")

    def test_stretch_comes_after_the_normal_distance_was_said(self):
        for x in rs.SHOTS:
            sc = rs.script_texts(x.get("script") or [])
            for i, t in enumerate(sc):
                if t.lower().startswith("stretch your arms out") and "fists" not in t.lower():
                    self.assertIn("almost straight", t, x["id"])

    def test_one_unit_on_tile_intro_and_card(self):
        for g, title, _ in rs.GROUPS:
            for pos in ("sitting", "standing"):
                if not rs.group_available(g, pos):
                    continue
                n = len(rs.group_takes(g, pos))
                word = texts.unit(g, pos, n)
                intro = texts.group_intro(g, title, n, texts.group_is_sweep(rs.group_ids(g, posture=pos)))
                self.assertIn(f"{n} {word}.", intro, (g, pos))

    def test_card_counts_takes_not_parts(self):
        import render_menu as rm
        with tempfile.TemporaryDirectory() as td:
            app = rm.make_app(td)
            app.position, app.person = "sitting", "p1"
            takes = rs.group_takes("1", "sitting", "p1")
            ids = rs.group_ids("1", "p1", "sitting")
            last = ids[-1]
            self.assertEqual(app.take_pos("1", last), (len(takes), len(takes)))
            self.assertEqual(app.take_pos("1", ids[1]), (1, len(takes)))
            self.assertEqual(app.take_pos("1", "ref")[0], 0)


class StopIsSafe(unittest.TestCase):
    """Alex, Dec 16: one panicked "stop" in a later take; it sounded like everything was gone."""

    def session(self, phase="recording", armed=False):
        import queue as Q
        s = object.__new__(rs.Session)
        s.abort, s.pause_req, s.stop_req, s.stop_armed = False, False, False, armed
        s.cue_q, s.phase = Q.Queue(), phase
        s.status = lambda *a, **k: None
        return s

    def test_first_stop_asks_second_ends(self):
        import io, contextlib, queue as Q

        class Lis:
            on_stop = on_pause = None
        s, lis, q = self.session(), Lis(), Q.Queue()
        with contextlib.redirect_stderr(io.StringIO()):
            rs.wire_voice(s, lis, q)
            lis.on_stop()
            self.assertFalse(s.abort)
            self.assertTrue(s.stop_req and s.pause_req)
            rs.rp.unmute()
            s.stop_req = s.pause_req = False
            s.stop_armed = True
            lis.on_stop()
        self.assertTrue(s.abort)
        self.assertEqual(q.get_nowait(), "stop")
        rs.rp.unmute()

    def test_stop_in_the_brief_ends_at_once(self):
        import io, contextlib, queue as Q

        class Lis:
            on_stop = on_pause = None
        for phase in ("brief", "practice"):
            s, lis, q = self.session(phase), Lis(), Q.Queue()
            with contextlib.redirect_stderr(io.StringIO()):
                rs.wire_voice(s, lis, q)
                lis.on_stop()
            self.assertTrue(s.abort, phase)
            rs.rp.unmute()

    def test_stop_in_take_n_keeps_takes_1_to_n_minus_1(self):
        with tempfile.TemporaryDirectory() as d:
            s = self.session()
            s.sdir, s.manifest = d, {}
            s.shots = [rs.REF, SHOTS["quick_palms_1"], SHOTS["quick_palms_2"], SHOTS["quick_backs_1"]]
            for x in s.shots:
                os.makedirs(os.path.join(d, x["id"]))
                open(os.path.join(d, x["id"], "frames.csv"), "w").write("x")
            s.i = 3
            orig = rs.rp.write_manifest
            rs.rp.write_manifest = lambda *a: None
            said = []
            s.speak = lambda t, **k: said.append(t) or True
            try:
                import io, contextlib
                with contextlib.redirect_stderr(io.StringIO()):
                    s.discard("voice: stop")
                    s.stop_ask()
            finally:
                rs.rp.write_manifest = orig
            left = sorted(os.listdir(d))
            self.assertEqual(left, sorted(x["id"] for x in s.shots[:3]))
            self.assertEqual(said, [rs.STOP_ASK])
            self.assertTrue(s.stop_armed)
            self.assertTrue(handrec.has_frames(d))       # the app keeps a session that has finished takes

    def test_later_groups_never_say_nothing_was_recorded(self):
        src = open(os.path.join(HERE, "record_shots.py")).read()
        self.assertIn('STOPPED_EARLY if getattr(sess, "phase_before_stop", None) in ("brief", "practice")', src)

    def test_ask_starts_behind_the_back(self):
        self.assertTrue(rs.Session.ASK.startswith("Hands behind you, out of view."))


class FalseStops(unittest.TestCase):
    """Alex's run, Dec 16: "Okay, stopped" with nobody speaking. Vosk partials flash "stop" (PC repro)."""

    def run_listener(self, outputs, speaking=False):
        hits, it = [], iter(outputs)

        class Audio:
            def read(self, k):
                return b"x" if Audio.left.__next__() else b""
        Audio.left = iter([True] * len(outputs) + [False])
        lis = voicecmd.Listener(recognizer=lambda d: next(it), audio=Audio())
        lis.on_stop, lis.on_pause = (lambda: hits.append("stop")), (lambda: hits.append("pause"))
        if speaking:
            lis.speaking(True)
        lis._run()
        return hits

    def test_flashing_partials_do_not_stop(self):
        # "Hello there." -> partial "stop", final "[unk]"; "Ready? Say yes." -> partial "[unk] stop"
        self.assertEqual(self.run_listener([(None, "stop"), (None, "stop"), ("[unk]", "")]), [])
        self.assertEqual(self.run_listener([(None, "[unk] stop"), (None, "[unk] stop"), (None, "[unk] stop"),
                                            (None, "[unk] stop"), (None, "[unk] stop"), ("[unk] yes", "")]), [])

    def test_a_final_with_other_sounds_does_not_stop(self):
        self.assertEqual(self.run_listener([("[unk] stop", "")]), [])
        self.assertEqual(self.run_listener([("yes stop", "")]), [])

    def test_a_clear_stop_still_works_also_while_our_voice_plays(self):
        self.assertEqual(self.run_listener([("stop", "")]), ["stop"])
        n = voicecmd.Listener.PARTIAL_RUN
        self.assertEqual(self.run_listener([(None, "stop")] * n, speaking=True), ["stop"])
        self.assertEqual(self.run_listener([(None, "stop")] * (n - 1) + [("[unk]", "")]), [])


class FalseStopsGerman(unittest.TestCase):
    """Alex, Dec 16: "Index ist der Zeigefinger?" stopped the run. Like Vosk's partials for it: "stop" flashes
    inside other sounds, and the final is not "stop" alone. Never a stop; a confirmed stop still works."""

    def test_question_in_german_does_not_stop(self):
        f = FalseStops()
        outs = [(None, "[unk]"), (None, "[unk] stop"), (None, "stop"), (None, "stop [unk]"), (None, "[unk] stop"),
                ("[unk] stop [unk]", "")]
        self.assertEqual(f.run_listener(outs), [])


class CrossingSaysPalmsOrBacks(unittest.TestCase):
    """Alex, Dec 16: in the first crossing take he was unsure whether palms or backs were wanted."""

    def test_every_crossing_line_names_the_side_facing_him(self):
        n = 0
        for x in rs.SHOTS:
            for t in rs.script_texts(x.get("script") or []):
                if re.match(r"(cross your hands|cross again|cross them again)\b", t.lower()):
                    n += 1
                    self.assertRegex(t, r"(Palms?|Backs?) facing you", f"{x['id']}: {t}")
        self.assertGreater(n, 0)

    def test_badge_matches_the_crossing_line(self):
        for sid, want in (("both_cross_right_first_1", "PALMS"), ("both_cross_left_first_1", "BACKS")):
            says = rs.script_texts(SHOTS[sid]["script"])
            line = next(t for t in says if t.startswith("Cross your hands"))
            self.assertEqual(handrec.App.badge(SHOTS[sid]["hands"], [SHOTS[sid]["text"], line]), want)


class LapWords(unittest.TestCase):
    """Alex, Dec 16: one lap word (thighs), never knees; every tap names the fingers."""

    def test_no_knees_and_taps_name_the_fingers(self):
        for x in rs.SHOTS:
            for t in rs.script_texts(x.get("script") or []) + [x["text"] or ""]:
                self.assertNotRegex(t.lower(), r"\bknees?\b", x["id"])
                if re.search(r"\btap\b", t.lower()):
                    self.assertRegex(t.lower(), r"finger", f"{x['id']}: {t}")
                self.assertNotRegex(t.lower(), r"\btap\b.*\btwice\b", f"{x['id']}: {t}")   # Alex: just "tap"

    def test_fists_in_the_lap_say_where_the_hands_stay(self):
        says = rs.script_texts(SHOTS["both_lap_pinch"]["script"])
        self.assertIn("Palms down on your thighs. Make fists.", says)     # place and palm named (Dec 17)
