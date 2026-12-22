#!/usr/bin/env python3
"""Workflow walk: every group, both postures, start to finish, the way a person goes through it (Trolli, Dec 20:
"a simple check that checks when does what happen with the recording" would have caught tonight's issues).

Must pass before ANY headset delivery (docs/DELIVERY-CHECKS.md). It walks:
  1. the menu: pick one group the way a person does (into a family, back, into another) -> only that group runs,
     and the Start button names it;
  2. every take's spoken order: a hand that is not used next is told to go down, with time to do it, before the
     next move; every fast move exists for the posture;
  3. every step's camera window: a goal out of the view gets a window, the window's pictures come from the side the
     hand is on (left camera left, right camera right), and fast moves over the head get one too.
No headset, no SteamVR: fake calibration, blank camera pictures, the app's own functions."""
import json, os, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REC = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REC)
import findcheck  # noqa: E402
import ghost as gh  # noqa: E402
import handcheck as hck  # noqa: E402
import handrec  # noqa: E402
import moves  # noqa: E402
import record_shots as rs  # noqa: E402
import texts  # noqa: E402
import test_handrec  # noqa: E402
from test_handrec import click_id  # noqa: E402

TEST_CALIB = os.path.join(HERE, "testdata", "fake_frame_calib.json")
POSTURES = ("sitting", "standing")
PEOPLE = ("p1", "p2")           # odd and even person numbers run some takes in another order


def setUpModule():
    test_handrec.setUpModule()


def tearDownModule():
    test_handrec.tearDownModule()


def group_keys():
    return [g for g, _, _ in rs.GROUPS]


def shots_of(take):
    """The recorded pieces of a take, in order (a long take is split into parts)."""
    ids = rs.PARTS.get(take) or [take]
    return [next(x for x in rs.SHOTS if x["id"] == i) for i in ids]


def step_states(sh):
    """The status the recorder writes for every spoken step of a recording (as record_shots.status does)."""
    cues = [c["text"] for c in sh.get("cues") or []]
    tgs = sh.get("targets") or []
    mv = sh.get("extra", {}).get("moves") or []
    for k in range(max(len(cues), len(tgs))):
        st = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"], cues=cues, cue=k,
                  targets=tgs[k] if k < len(tgs) else {}, since=0.0)
        if k < len(mv) and mv[k]:
            st.update(move=mv[k][0], move_tempo=mv[k][1])
        yield k, st



def settings_on(path):
    """Settings with the Help area turned on, as on a headset that already records: the walk starts at Home's Record."""
    st = handrec.Settings(path)
    st.set("help", True)
    return st


class MenuWalk(unittest.TestCase):
    """1. Picking groups: what the person picks is what runs."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.environ["HANDREC_RUNTIME"] = os.path.join(self.td, "rt")
        os.environ["HANDREC_PRIVATE"] = os.path.join(self.td, "private")
        self.ran = []

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)
        os.environ.pop("HANDREC_RUNTIME", None)
        os.environ.pop("HANDREC_PRIVATE", None)
        gh.set_arm_scale(1.0)       # a picked height scales the module-wide arm: no other test inherits it

    def app_at_groups(self, posture):
        a = handrec.App(handrec.Assets(test_handrec.ASSETS), handrec.FakePanel(), os.path.join(self.td, "shots"),
                        voice=False, settings=settings_on(os.path.join(self.td, "s.json")),
                        mode=handrec.FakeMode(), tracker_on=True)
        a.start_run = lambda: self.ran.append([g for g, _, _ in rs.GROUPS if g in a.selected])
        a.go("home")
        click_id(a, "start")
        click_id(a, "person:p1")
        if a.screen == "height":
            click_id(a, "height:170")
        click_id(a, "sun:no")
        click_id(a, "lamps:no")
        click_id(a, f"pos:{posture}")
        click_id(a, "consent")
        if a.screen == "consent":
            click_id(a, "agree")
        self.assertEqual(a.screen, "groups")
        return a

    def start(self, a):
        """Start; a new person is first offered the practice run (PracticeRun), skipped here."""
        click_id(a, "go")
        if a.screen == "practice":
            click_id(a, "practice_skip")

    def start_sub(self, a):
        a.draw_screen()
        return next(b.sub for b in a.buttons if b.id == "go")

    def test_trollis_path_picks_only_group_17(self):
        """Dec 20: General, back, Focus, 17, Start -> Palms and Backs ran first."""
        a = self.app_at_groups("standing")
        click_id(a, "fam:general")
        click_id(a, "back")
        click_id(a, "fam:focus")
        click_id(a, "group:17")
        self.assertTrue(self.start_sub(a).startswith("Group 17 ·"), self.start_sub(a))
        self.start(a)
        self.assertEqual(self.ran, [["17"]])

    def test_every_group_alone(self):
        for posture in POSTURES:
            for g in group_keys():
                a = self.app_at_groups(posture)
                if not a.avail(g):
                    continue
                self.ran.clear()
                click_id(a, f"fam:{rs.GROUP_FAMILY[g]}")
                click_id(a, f"group:{g}")
                self.assertTrue(self.start_sub(a).startswith(f"Group {g} ·"), (posture, g, self.start_sub(a)))
                self.start(a)
                self.assertEqual(self.ran, [[g]], (posture, g))

    def test_later_picks_add_and_untick(self):
        a = self.app_at_groups("standing")
        click_id(a, "fam:focus")
        click_id(a, "group:17")
        click_id(a, "group:18")
        self.assertTrue(self.start_sub(a).startswith("Groups 17, 18 ·"))
        click_id(a, "group:17")
        self.start(a)
        self.assertEqual(self.ran, [["18"]])

    def test_height_is_asked_once_and_sets_the_ghost_arm(self):
        """Ghost thread, Dec 20: the generic arm is a median woman's; Trolli's stretched crossing went past it."""
        a = handrec.App(handrec.Assets(test_handrec.ASSETS), handrec.FakePanel(), os.path.join(self.td, "shots"),
                        voice=False, settings=settings_on(os.path.join(self.td, "h.json")),
                        mode=handrec.FakeMode(), tracker_on=True)
        try:
            a.go("home")
            click_id(a, "start")
            click_id(a, "person:p2")
            self.assertEqual(a.screen, "height")
            click_id(a, "height:190")
            self.assertEqual(a.screen, "place")
            self.assertAlmostEqual(gh.arm_scale, gh.arm_scale_for_height(1.90))
            click_id(a, "back")
            click_id(a, "person:p2")                        # asked once: straight on to the room
            self.assertEqual(a.screen, "place")
            click_id(a, "back")
            click_id(a, "height_person")                    # changing it later
            click_id(a, "person:p2")
            self.assertEqual(a.screen, "height")
            click_id(a, "height:0")                         # "Don't know": the generic arm, not asked again
            self.assertEqual((a.screen, gh.arm_scale), ("place", 1.0))
            click_id(a, "back")
            click_id(a, "person:p2")
            self.assertEqual(a.screen, "place")
        finally:
            gh.set_arm_scale(1.0)

    def test_untouched_quick_session_still_runs_as_shown(self):
        a = self.app_at_groups("sitting")
        sub = self.start_sub(a)
        self.start(a)
        self.assertEqual(sub.split(" ·")[0], "Groups " + ", ".join(self.ran[0]))


class SpokenOrder(unittest.TestCase):
    """2. What is said, in order, for every take of every group."""

    def test_a_hand_not_used_next_goes_down_first_with_time(self):
        checked = 0
        for sh in rs.SHOTS:
            mv = sh.get("extra", {}).get("moves")
            if not mv:
                continue
            says = [c["text"] for c in sh["cues"]]
            self.assertEqual(len(says), len(mv), sh["id"])
            prev = set()
            for k, m in enumerate(mv):
                if not m:
                    continue
                now = rs.move_hands(m[0])
                if prev - now and (k == 0 or mv[k - 1] is None or mv[k - 1][0] != m[0]):
                    gone = sorted(prev - now, reverse=True)
                    for j, side in enumerate(gone):     # the line just before the move's own line
                        self.assertEqual(says[k + j], rs.HAND_DOWN[side], (sh["id"], k, says))
                    checked += 1
                if says[k] not in rs.HAND_DOWN.values():
                    prev = now
            times = [c["t"] for c in sh["cues"]]
            for k, s in enumerate(says[:-1]):
                if s in rs.HAND_DOWN.values():
                    self.assertGreaterEqual(times[k + 1] - times[k], rs.MOVE_SWITCH_S, (sh["id"], s))
        self.assertGreaterEqual(checked, 2)     # waves up (right -> left) and wall circles (right -> left)

    def test_every_move_exists_where_its_group_runs(self):
        for posture in POSTURES:
            for g in group_keys():
                if not rs.group_available(g, posture):
                    continue
                for take in rs.group_takes(g, posture, "p1"):
                    for sh in shots_of(take):
                        for m in sh.get("extra", {}).get("moves") or []:
                            if m:
                                self.assertTrue(moves.available(m[0], posture), (g, posture, sh["id"], m[0]))

    def test_no_move_step_is_silent_about_where_to_go(self):
        """The card says "Follow the ghost hands" and the ghost shows the move on every move step."""
        for sh in rs.SHOTS:
            mv = sh.get("extra", {}).get("moves") or []
            for k, m in enumerate(mv):
                if m:
                    self.assertTrue(moves.paths(m[0], "standing") or moves.paths(m[0], "sitting"), (sh["id"], m))


class CameraWindowWalk(unittest.TestCase):
    """3. Every step of every group: is there a camera window when a hand goes out of the view, from the right side."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.calib = gh.load_calibration(TEST_CALIB, device_config="/nonexistent")
        for cam, (w, h) in (("upper_left", (640, 480)), ("upper_right", (640, 480)), ("slam_left", (1280, 1024)),
                            ("slam_right", (1280, 1024))):
            findcheck.write_pgm(os.path.join(self.td, f"inset_{cam}.pgm"), *findcheck.downscale(w, h, bytes(w * h)))

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def walk(self, posture):
        hc = hck.HandCheck(self.td, calib=self.calib)
        hc.posture = posture
        seen = set()
        for g in group_keys():
            if not rs.group_available(g, posture):
                continue
            for person in PEOPLE:
                for take in rs.group_takes(g, posture, person):
                    for sh in shots_of(take):
                        if sh["id"] in seen:
                            continue
                        seen.add(sh["id"])
                        for k, st in step_states(sh):
                            yield g, sh, k, st, hc

    def check_step(self, where_out, v, ctx):
        if not where_out:
            return
        self.assertIsNotNone(v, ("no camera window", ctx, where_out))
        tiles = v["tiles"]
        self.assertTrue(tiles, ctx)
        if v["where"] == "sides":
            self.assertEqual([t["cam"].rsplit("_", 1)[1] for t in tiles], ["left", "right"], ctx)
            for t in tiles:
                self.assertTrue(set(t["dots"]) <= set(where_out.get(t["part"], ())), ctx)
        elif v["where"] in ("left", "right"):
            self.assertTrue(all(t["cam"].endswith(v["where"]) for t in tiles), ctx)
            other = "right" if v["where"] == "left" else "left"
            self.assertFalse(where_out.get(other), ("hands out on both sides need one picture per side", ctx))
        else:
            want = "upper_" if v["where"] == "above" else "slam_"
            self.assertTrue(all(t["cam"].startswith(want) for t in tiles), ctx)
        shown = {s for t in tiles for s in t["dots"]}
        out_here = set(where_out.get(v["where"], ())) if v["where"] != "sides" else \
            set(where_out.get("left", ())) | set(where_out.get("right", ()))
        self.assertTrue(out_here <= shown, ("a hand out of the view has no dot in the window", ctx, out_here, shown))

    def test_every_step_of_every_group(self):
        counts = dict(steps=0, windows=0, moves_out=0, sides=0)
        for posture in POSTURES:
            for g, sh, k, st, hc in self.walk(posture):
                eff = handrec.App.window_state(st)
                said = handrec.App.said(st)
                tg = eff.get("targets") or {}
                where_out = {}
                for side in tg:
                    a = hc.goal_angles(side, eff, said)
                    for w in ("above", "below", "left", "right"):
                        if a and hck.out_of_view(a, w):
                            where_out.setdefault(w, []).append(side)
                v = hc.views(eff, said)
                ctx = (posture, g, sh["id"], k, (st.get("cues") or [""])[k] if st.get("cues") else "", st.get("move"))
                self.check_step(where_out, v, ctx)
                counts["steps"] += 1
                counts["windows"] += bool(v)
                counts["moves_out"] += bool(v and st.get("move"))
                counts["sides"] += bool(v and v["where"] == "sides")
        self.assertGreater(counts["steps"], 300, counts)
        self.assertGreater(counts["windows"], 20, counts)
        self.assertGreater(counts["moves_out"], 1, counts)      # low waves standing: cameras below, with the loop

    def test_high_waves_stay_in_view(self):
        """Dec 20: Trolli had to tilt his head up to find the waving ghost. The high waves now play at the top of
        the view (ghost thread PR 44), so no window and no looking up; the words say so."""
        sh = next(x for x in rs.SHOTS if x["id"] == "fast_waves_up")
        self.assertFalse(any("above your head" in c["text"] for c in sh["cues"]))
        for posture in POSTURES:
            hc = hck.HandCheck(self.td, calib=self.calib)
            hc.posture = posture
            for k, st in step_states(sh):
                if st.get("move"):
                    eff = handrec.App.window_state(st)
                    for side in eff["targets"]:
                        el = hc.goal_angles(side, eff, handrec.App.said(st))[1]
                        self.assertLess(el, hck.OUT_DEG[1], (posture, st["move"], side, el))

    def test_a_move_out_of_view_shows_its_loop(self):
        """The window draws the move's whole loop (the ghost's own goals), not one spot that lags a fast hand."""
        hc = hck.HandCheck(self.td, calib=self.calib)
        hc.posture = "standing"
        st = dict(shot="fast_waves_low", phase="recording", hands={"left": "away", "right": "away"},
                  instruction="", cues=["Lower. Keep waving."], cue=0, targets={}, since=0.0,
                  move="wave_low_both", move_tempo=1.0)
        v = hc.views(handrec.App.window_state(st), handrec.App.said(st))
        self.assertIsNotNone(v)
        for t in v["tiles"]:
            self.assertEqual(set(t["tracks"]), set(t["dots"]))
            for pts in t["tracks"].values():
                self.assertGreaterEqual(len(pts), 2)
                xs = [p[0] for p in pts]
                self.assertGreater(max(xs) - min(xs), 1.0)          # it swings: the ends are apart

    def test_recorder_keeps_camera_pictures_fresh_during_moves(self):
        """The window needs the recorder's small pictures: on during a move step even with no dots to check."""
        class Live:
            upper, lower = ("upper_left", "upper_right"), ("slam_left", "slam_right")

            def set(self, check=False, inset=()):
                self.check, self.inset = check, list(inset)
        s = rs.Session.__new__(rs.Session)
        s.live, s.resting = Live(), False
        s.live_update(dict(phase="recording", targets={}, move="wave_up_right"))
        self.assertEqual((s.live.check, len(s.live.inset)), (False, 4))
        s.live_update(dict(phase="recording", targets={}))
        self.assertEqual(s.live.inset, [])



class FirstTimerGerman(unittest.TestCase):
    """Dec 20 (Trolli): his mum (German only, first time in VR) must understand the test set by just listening.
    Script review: no line over ~20 words in the welcome and the rules, no "skip" offer, no group numbers, light cues
    plainly for the helper."""

    def de(self, t):
        import lang
        return lang.tr(t, "de")

    def test_welcome_and_rules_are_short_german_lines(self):
        for line in (*handrec.texts.FIRST_START_LINES, *rs.BRIEF_LINES, rs.ANYTIME_HINT):
            de = self.de(line)
            self.assertNotEqual(de, line, line)                  # translated
            self.assertLessEqual(len(de.split()), 20, de)

    def test_group_start_in_the_test_set_is_plain_and_german(self):
        for g in rs.SHORT_SET + rs.TEST_ONLY_GROUPS:
            for posture in POSTURES:
                if not rs.group_available(g, posture):
                    continue
                title = next(t for k, t, _ in rs.GROUPS if k == g)
                t = handrec.texts.group_intro(g, title, len(rs.group_takes(g, posture)), True, plain=True)
                de = self.de(t)
                self.assertNotIn("Gruppe", de)
                self.assertFalse(any(c.isdigit() for c in de), de)
                self.assertFalse(any(w in de for w in ("parts", "part.", "Group")), de)     # nothing left in English

    def test_no_skip_offer_in_the_test_set(self):
        said = []

        class Sess:
            listener, abort, skip_intro, phase = None, False, False, None

            def status(self, *a, **k):
                pass

            def speak(self, t):
                said.append(t)

            def practice(self):
                said.append("<practice>")
        rs.run_brief(Sess(), offer_skip=False)
        self.assertNotIn(rs.SKIP_HINT, said)
        self.assertEqual(said[:len(rs.BRIEF_LINES)], list(rs.BRIEF_LINES))
        self.assertEqual(said[-1], "<practice>")
        said.clear()
        rs.run_brief(Sess())                      # training rooms: the skip offer stays (Trolli, Dec 17)
        self.assertEqual(said[0], rs.SKIP_HINT)

    def test_german_listener_takes_her_four_words(self):
        """Dec 20 review (MUST): "ja", "stopp", "Pause", "weiter" work in a German run, also right after the app's own
        voice (the own-voice guard holds stop/pause only while a line plays plus a short tail)."""
        import io
        import lang
        import time
        import voicecmd
        old = lang.current()
        lang.set_current("de")
        try:
            for word, want in (("ja", "yes"), ("stopp", "stop"), ("pause", "pause"), ("weiter", "next"),
                               ("Ja", "yes"), ("Stopp", "stop")):
                self.assertEqual(voicecmd.pick(word), want, word)
            hits = []
            lis = voicecmd.Listener(recognizer=lambda d: None, audio=io.BytesIO(b""))
            lis.on_stop = lambda: hits.append("stop")
            lis.on_pause = lambda: hits.append("pause")
            lis.on_next = lambda: hits.append("next")
            lis.ask()
            lis.inject("ja")
            self.assertEqual(lis.wait(0.5), "yes")
            for w in ("stopp", "pause", "weiter"):
                lis.inject(w)
            self.assertEqual(hits, ["stop", "pause", "next"])
            # after a line of our own: the guard ends with its tail, then her "stopp" counts again
            got = []
            lis2 = voicecmd.Listener(recognizer=lambda d: ("stopp", ""), audio=io.BytesIO(b"x" * 4000))
            lis2.on_stop = lambda: got.append(1)
            lis2.speaking(True, guard=["stop", "pause"])
            lis2.speaking(False, guard=["stop", "pause"])
            self.assertLess(lis2.guard_until - time.monotonic(), 3.0)      # a short tail, not the rest of the run
            lis2.guard_until = time.monotonic() - 0.01                     # the tail is over
            lis2._run()
            self.assertEqual(got, [1])
        finally:
            lang.set_current(old)

    def test_listen_check_shows_stop_and_pause(self):
        """Dec 20 desk check: `voicecmd.py listen` printed yes/next but never stop/pause (any-time words go to
        callbacks, and the check set none)."""
        import contextlib
        import io
        import lang
        import voicecmd
        old, orig = lang.current(), voicecmd.Listener.start
        lang.set_current("de")
        words = iter(["stopp", "pause", "ja", "weiter"] + [None] * 10)

        def start(self):
            import time
            self.rec = lambda d: (time.sleep(0.1), next(words))[1:] + ("",)     # after main() has set it up
            self.audio = io.BytesIO(b"x" * 4000 * 14)
            import threading
            threading.Thread(target=self._run, daemon=True).start()
            return None
        voicecmd.Listener.start = start
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                voicecmd.main(["listen", "1.5"])
        finally:
            voicecmd.Listener.start = orig
            lang.set_current(old)
        heard = [ln.split()[-1] for ln in out.getvalue().splitlines() if ln[:2].isdigit()]
        self.assertEqual(heard, ["stop", "pause", "yes", "next"], out.getvalue())

    def test_light_cues_are_plain_german(self):
        for cue in (rs.LIGHTS_OFF_CUE, rs.LIGHTS_ON_CUE):
            self.assertTrue(self.de(cue).startswith("Jetzt bitte das Licht"), self.de(cue))
            self.assertNotIn("weiter", self.de(cue).lower())       # a command word: never in the voice

    def test_no_command_word_in_any_test_set_line(self):
        """ "weiter" / "stopp" / "pause" in a spoken German line would trigger the listener (Dec 19 self-stop)."""
        lines = [*handrec.texts.FIRST_START_LINES[:1], *rs.BRIEF_LINES, *(p[0] for p in rs.PRACTICE)]
        for g in rs.SHORT_SET + rs.TEST_ONLY_GROUPS:
            for take in rs.group_takes(g, "sitting", "p1"):
                for sh in shots_of(take):
                    lines += [sh["text"]] + [c["text"] for c in sh.get("cues") or []]
        for line in lines:
            self.assertNotRegex(self.de(line).lower(), r"\b(weiter|nochmal)\b", line)   # Dec 20 review: nochmal too

class BusyWarning(unittest.TestCase):
    """Dec 20: a YouTube tab (Firefox 43 %, its web content 56 % of one core) set off the spoken warning on every
    group. Now 80 % of one core per app, and said at most once per 30 minutes."""

    def test_said_once_per_half_hour(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "said")
            self.assertTrue(rs.busy_say_ok(now=1000.0, path=p))
            self.assertFalse(rs.busy_say_ok(now=1000.0 + rs.BUSY_QUIET_S - 1, path=p))
            self.assertTrue(rs.busy_say_ok(now=1000.0 + rs.BUSY_QUIET_S + 1, path=p))
        self.assertGreater(rs.BUSY_LIMIT, 56)


class RoomNames(unittest.TestCase):
    """Dec 20 (Trolli): a new test room typed as "Schlafzimmer" sat next to the Bedroom, which German also shows as
    "Schlafzimmer", and nobody could tell them apart. Rename on the place screen; a room with recordings keeps its id
    (it is in the session folder names) and only its shown name changes; a test room's tile says so."""

    def setUp(self):
        import lang
        self.lang = lang
        self.td = tempfile.mkdtemp()
        os.environ["HANDREC_RUNTIME"] = os.path.join(self.td, "rt")
        os.environ["HANDREC_PRIVATE"] = os.path.join(self.td, "private")
        self.cfg = os.path.join(self.td, "s.json")
        self.takes = []
        a = handrec.App(handrec.Assets(test_handrec.ASSETS), handrec.FakePanel(), os.path.join(self.td, "shots"),
                        voice=False, settings=settings_on(self.cfg), mode=handrec.FakeMode(), tracker_on=True)
        a.coverage_records = lambda: [{"place": p} for p in self.takes]
        a.go("home")
        click_id(a, "start")
        click_id(a, "person:p1")
        if a.screen == "height":
            click_id(a, "height:170")
        self.assertEqual(a.screen, "place")
        self.a = a

    def tearDown(self):
        self.lang.set_current("en")
        shutil.rmtree(self.td, ignore_errors=True)
        os.environ.pop("HANDREC_RUNTIME", None)
        os.environ.pop("HANDREC_PRIVATE", None)
        gh.set_arm_scale(1.0)

    def tiles(self):
        self.a.draw_screen()
        return {b.id: b for b in self.a.buttons if b.id.startswith("room")}

    def new_room(self, name):
        click_id(self.a, "room_new")
        self.a.handle(["name", "room"] + name.split())

    def rename(self, name):
        n = len(self.a.panel.sent)
        click_id(self.a, "room_rename")
        self.assertTrue(any(x.startswith("keyboard rename ") for x in self.a.panel.sent[n:]), self.a.panel.sent[n:])
        self.a.handle(["name", "rename"] + name.split())

    def test_german_cannot_add_a_second_schlafzimmer(self):
        self.lang.set_current("de")
        before = self.a.rooms()
        self.new_room("Schlafzimmer")
        self.assertEqual(self.a.rooms(), before)
        self.assertEqual(self.a.room_note, "That name is taken. Pick another.")

    def test_rename_a_new_test_room_moves_its_id(self):
        self.new_room("Schlafzimmer")           # English: allowed, Bedroom shows "Bedroom"
        click_id(self.a, "room:schlafzimmer")
        self.a.settings.set("test_option", True)
        click_id(self.a, "use:test")
        self.assertEqual(self.tiles()["room:schlafzimmer"].sub, "test set only")
        self.rename("Eltern-Schlafzimmer")
        self.assertIn("Eltern-Schlafzimmer", self.a.rooms())
        self.assertNotIn("Schlafzimmer", self.a.rooms())
        self.assertEqual(self.a.place, "elternschlafzimmer")
        self.assertEqual(self.a.settings["test_rooms"], ["elternschlafzimmer"])
        self.assertTrue(self.a.is_test())
        self.assertEqual(self.tiles()["room:bedroom"].sub, "")    # the other room is still for training

    def test_room_with_recordings_keeps_its_id(self):
        self.takes = ["bedroom", "benchlivingroom"]
        click_id(self.a, "room:bedroom")
        self.rename("Trollis Zimmer")
        self.assertIn("Bedroom", self.a.rooms())
        self.assertEqual(self.a.place, "bedroom")
        self.assertEqual(self.a.session_place(), "bedroom")
        self.assertEqual(self.a.settings["room_labels"], {"bedroom": "Trollis Zimmer"})
        self.assertEqual(self.tiles()["room:bedroom"].label, "Trollis Zimmer")
        self.lang.set_current("de")
        self.assertEqual(self.tiles()["room:bedroom"].label, "Trollis Zimmer")     # used as typed
        self.assertIn("Trollis Zimmer", self.a.who())
        again = handrec.Settings(self.cfg)            # the label survives a restart
        self.assertEqual(again["room_labels"], {"bedroom": "Trollis Zimmer"})

    def test_label_per_language(self):
        self.a.settings.set("room_labels", {"bedroom": {"en": "Trolli's room", "de": "Trollis Zimmer"}})
        self.assertEqual(self.tiles()["room:bedroom"].label, "Trolli's room")
        self.lang.set_current("de")
        self.assertEqual(self.tiles()["room:bedroom"].label, "Trollis Zimmer")

    def test_rename_to_a_name_another_room_shows_is_refused(self):
        click_id(self.a, "room:livingroom")
        self.rename("Bedroom")
        self.assertEqual(self.a.room_note, "That name is taken. Pick another.")
        self.assertIn("Living room", self.a.rooms())
        self.assertEqual(self.a.place, "livingroom")


class FreePlayScript(unittest.TestCase):
    """Dec 20 (Trolli, first test-set run): free play gave one hint every 15 s, so he often didn't know what to do,
    and he switched the light himself because nothing said the voice would ask. Now: a short, concrete prompt about
    every 7 s, no ghost hands or dots, the light is announced up front, and the light take says who switches."""

    def shots(self):
        return [next(s for s in rs.SHOTS if s["id"] == x[0]) for x in rs.FREE_SHOTS]

    def test_a_prompt_at_least_every_eight_seconds_that_fits_its_gap(self):
        for sh in self.shots():
            times = [c["t"] for c in sh["cues"]] + [sh["seconds"]]
            self.assertLessEqual(times[0], 6.0, sh["id"])
            for c, nxt in zip(sh["cues"], times[1:]):
                self.assertLessEqual(nxt - c["t"], 8.0, (sh["id"], c["text"]))
                said = len(c["text"].split()) / rs.SPEECH_WPS + 0.4
                self.assertLess(said + 1.0, nxt - c["t"], (sh["id"], c["text"]))     # a breath before the next

    def test_hands_move_their_own_way(self):
        for sh in self.shots():
            self.assertFalse(sh.get("targets"), sh["id"])          # no dots, no ghost goals
            self.assertFalse(sh["extra"].get("moves"), sh["id"])    # no ghost loop

    def test_light_is_announced_and_cued_on_time(self):
        self.assertIn("light", self.shots()[0]["text"].lower())
        lt = next(s for s in self.shots() if s["id"] == "free_lights")
        self.assertIn("alone", lt["text"])
        cue_at = {c["text"]: c["t"] for c in lt["cues"]}
        for sw, cue in zip(lt["extra"]["light_switch"], (rs.LIGHTS_OFF_CUE, rs.LIGHTS_ON_CUE)):
            self.assertEqual(cue_at[cue], sw["t_s"])

    def test_takes_say_which_prompt_list_they_used(self):
        rec = rs.Session.__new__(rs.Session)
        rec.manifest = {"position": "sitting"}
        for sh in self.shots():
            self.assertEqual(rec.bench_fields(sh)["free_script"], rs.FREE_SCRIPT)
        self.assertNotIn("free_script", rec.bench_fields(rs.SHOTS[0]))

    def test_every_free_play_line_is_german(self):
        import lang
        for sh in self.shots():
            for line in [sh["text"]] + [c["text"] for c in sh["cues"]]:
                de = lang.tr(line, "de")
                self.assertNotEqual(de, line, line)
                self.assertNotRegex(de.lower(), r"\b(weiter|stopp|stop|pause|nochmal|ja)\b", line)


class GhostPairWalk(unittest.TestCase):
    """Dec 20 (Trolli, test room): crossed stretched arms showed the higher hand behind, thumbs clipped with the backs
    facing, hands lay on each other at the hips, and group 14's pinch had no ghost. Every step of every group, both
    postures: two ghost hands never come closer than HAND_CLEAR_M, and every "Pinch" step shows a pinch."""

    def test_no_two_ghost_hands_touch_in_any_step(self):
        n = 0
        for posture in POSTURES:
            seen = set()
            for g in group_keys():
                if not rs.group_available(g, posture):
                    continue
                for person in PEOPLE:
                    for take in rs.group_takes(g, posture, person):
                        for sh in shots_of(take):
                            if sh["id"] in seen:
                                continue
                            seen.add(sh["id"])
                            for k, st in step_states(sh):
                                st = handrec.App.window_state(st) or st
                                goals = gh.goal_pair(st, posture, handrec.App.said(st))
                                if len(goals) == 2 and goals["left"].frame == goals["right"].frame:
                                    self.assertGreaterEqual(gh.hands_gap(goals), gh.HAND_CLEAR_M - 1e-6,
                                                            (g, sh["id"], k, posture))
                                    n += 1
        self.assertGreater(n, 100)

    def test_pinch_steps_show_a_pinch(self):
        found = 0
        for posture in POSTURES:
            if not rs.group_available("14", posture):
                continue
            for take in rs.group_takes("14", posture, "p1"):
                for sh in shots_of(take):
                    for k, st in step_states(sh):
                        if not st["cues"] or "Pinch" not in st["cues"][k]:
                            continue
                        for side in (st.get("targets") or {}):
                            goal = gh.goal_for(st, side, posture)
                            self.assertEqual(goal.shape if goal else None, "pinch", (sh["id"], k, st["cues"][k]))
                            found += 1
        self.assertGreater(found, 0)


class PracticeRun(unittest.TestCase):
    """Dec 20 (Trolli): his stepdad had no "first time? try it once without recording". Someone who has never
    recorded (or is new to VR in the test set) is offered a practice run before the first real take: the same
    voice, ghost and steps, a grey bar instead of the red one, nothing saved, no game, and then the real run."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.environ["HANDREC_RUNTIME"] = os.path.join(self.td, "rt")
        os.environ["HANDREC_PRIVATE"] = os.path.join(self.td, "private")
        self.root = os.path.join(self.td, "hand-shots")
        self.records = []

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)
        for k in ("HANDREC_RUNTIME", "HANDREC_PRIVATE", "FHT_CAMTAP_SOCK", "FHT_NO_SYSTEMCTL", "FHT_IR_LED",
                  "FHT_TEST_SECONDS"):
            os.environ.pop(k, None)
        gh.set_arm_scale(1.0)

    def app_at_groups(self, test=False, recorder_args=None):
        a = handrec.App(handrec.Assets(test_handrec.ASSETS), handrec.FakePanel(), self.root,
                        recorder_args=recorder_args or [], tracker=lambda *_: None, voice=False,
                        settings=settings_on(os.path.join(self.td, "s.json")), mode=handrec.FakeMode(),
                        tracker_on=True, is_installed=lambda t: False)
        a.coverage_records = lambda: list(self.records)
        a.go("home")
        click_id(a, "start")
        click_id(a, "person:p1")
        if a.screen == "height":
            click_id(a, "height:170")
        for b in ("sun:no", "lamps:no", "pos:sitting"):
            click_id(a, b)
        if test:
            a.settings.set("test_option", True)
            click_id(a, "use:test")
        click_id(a, "consent")
        if a.screen == "about":
            for b in ("hand:medium", "nails:none", "vr:none", "about_next"):
                click_id(a, b)
        if a.screen == "consent":
            click_id(a, "agree")
        self.assertEqual(a.screen, "groups")
        return a

    def test_offered_to_someone_new_not_to_someone_who_has_recorded(self):
        a = self.app_at_groups()
        started = []
        a.start_run = lambda: started.append((a.practicing, a.practiced))
        click_id(a, "go")
        self.assertEqual((a.screen, started), ("practice", []))
        click_id(a, "back")                                 # Back: to the groups, nothing started
        self.assertEqual((a.screen, started), ("groups", []))
        click_id(a, "go")
        click_id(a, "practice_skip")                        # skip: straight into the real run, not asked again
        self.assertEqual(started, [(False, True)])
        self.records = [dict(session="s", person="p1", place="bedroom", light="C", position="sitting", group="1",
                             takes=["quick_palms_1"], date="2026-12-19")]
        b = self.app_at_groups()
        b.start_run = lambda: started.append("real")
        click_id(b, "go")
        self.assertEqual(started[-1], "real")               # has recorded before: no offer

    def test_a_first_timer_in_the_test_set_is_offered_it_even_with_old_takes(self):
        self.records = [dict(session="s", person="p1", place="benchbedroom", light="C", position="sitting",
                             group="1", takes=["quick_palms_1"], date="2026-12-19")]
        a = self.app_at_groups(test=True)
        a.start_run = lambda: None
        click_id(a, "go")
        self.assertEqual(a.screen, "practice")

    def test_practice_takes_are_short_have_hands_and_exist_for_both_postures(self):
        a = self.app_at_groups()
        for posture in POSTURES:
            a.position = posture
            for groups in ([g for g in rs.SHORT_SET], ["16", "1"], ["15"], [g for g in group_keys()]):
                g, ids = a.practice_takes(groups)
                self.assertTrue(g and ids and ids[0] == "ref", (posture, groups))
                shots = [next(s for s in rs.SHOTS if s["id"] == i) for i in ids[1:]]
                self.assertTrue(all(s["hands"] for s in shots), (posture, groups, ids))
                self.assertFalse(any(s.get("extra", {}).get("free") for s in shots))
                self.assertLessEqual(sum(s["seconds"] for s in shots), 90, (posture, groups, ids))

    def test_practice_runs_saves_nothing_then_the_real_run_records(self):
        import threading
        import time
        from test_record_poses import FakeXR
        sock = os.path.join(self.td, "camtap.sock")
        os.environ.update(FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1", FHT_IR_LED=os.path.join(self.td, "none"),
                          FHT_TEST_SECONDS="0.15")
        done, fakes = threading.Event(), []

        def feed():
            while not done.is_set():
                if os.path.exists(sock) and (not fakes or not fakes[-1].is_alive()):
                    f = FakeXR(sock)
                    f.start()
                    fakes.append(f)
                time.sleep(0.2)
        threading.Thread(target=feed, daemon=True).start()
        a = self.app_at_groups(recorder_args=["--quiet", "--pause", "0", "--ready-timeout", "0.3"])
        a.selected = {"1"}
        seen, cmds, bars = [], [], []
        orig_run_one, orig_cmd, orig_card = a.run_one, a.recorder_cmd, a.show_card

        def run_one(g, out, *k):
            r = orig_run_one(g, out, *k)
            seen.append((out, [f for _, _, fs in os.walk(out) for f in fs if f.startswith("cam")]))
            return r

        def recorder_cmd(*k):
            c = orig_cmd(*k)
            cmds.append(c)
            return c

        def show_card(st, pos):
            if st.get("phase") == "recording":
                bars.append(bool(st.get("practice")))
            return orig_card(st, pos)
        a.run_one, a.recorder_cmd, a.show_card = run_one, recorder_cmd, show_card
        try:
            click_id(a, "go")
            click_id(a, "practice_go")
            a.run_thread.join(timeout=300)
            self.assertEqual(a.screen, "practice")          # back to the choice, now "Practice done"
            self.assertTrue(a.practiced)
            self.assertIn("--practice", cmds[0])
            out, cams = seen[0]
            self.assertTrue(out.startswith(os.environ["HANDREC_RUNTIME"]))
            self.assertEqual(cams, [])                      # no camera file was written
            self.assertFalse(os.path.exists(out))           # and the scratch folder is gone
            self.assertFalse(os.path.isdir(self.root) and os.listdir(self.root))
            self.assertEqual(a.results, {})
            self.assertEqual(a.visit_sessions, [])
            self.assertTrue(bars and all(bars), bars)       # grey practice bar while "recording"
            bars.clear()
            click_id(a, "practice_skip")                    # the real run
            a.run_thread.join(timeout=300)
            self.assertNotIn("--practice", cmds[-1])
            self.assertEqual(len(os.listdir(self.root)), 1)
            self.assertTrue(bars and not any(bars))
            self.assertEqual(a.screen, "done")
            # Dec 22 training format: every take keeps every 3rd recorded frame (TrainingFormat below)
            self.assertEqual(cmds[-1][cmds[-1].index("--keep-every") + 1], "3")
            takes = [r for r, _, fs in os.walk(self.root) if "frames.csv" in fs]
            self.assertTrue(takes)
            for t in takes:
                files = os.listdir(t)
                self.assertIn("thinned.json", files, t)
                self.assertFalse([f for f in files if f.endswith(".raw") and not f.endswith(".kept.raw")], files)
                info = json.load(open(os.path.join(t, "thinned.json")))
                for node, c in info["cameras"].items():
                    self.assertEqual(os.path.getsize(os.path.join(t, c["file"])), len(c["kept"]) * c["width"] * c["height"])
                    self.assertLessEqual(len(c["kept"]), c["frames"] // 3 + 1)
        finally:
            done.set()
            for f in fakes:
                f.stop = True

class TrainingFormat(unittest.TestCase):
    """Dec 22 (Trolli): training takes are saved as every 3rd recorded frame and then compressed on the headset
    (hardware HEVC); the test set keeps every frame raw. No setting switches training back to raw."""

    setUp, tearDown, app_at_groups = PracticeRun.setUp, PracticeRun.tearDown, PracticeRun.app_at_groups

    def test_training_thins_the_test_set_keeps_all(self):
        a = self.app_at_groups()
        cmd = a.recorder_cmd("1", os.path.join(self.td, "o"), "c.json")
        self.assertEqual(cmd[cmd.index("--keep-every") + 1], "3")
        b = self.app_at_groups(test=True)
        self.assertTrue(b.is_test())
        self.assertNotIn("--keep-every", b.recorder_cmd("16", os.path.join(self.td, "o"), "c.json"))
        self.assertNotIn("compress", handrec.Settings.DEFAULTS)        # no way back to raw for training

    def test_the_encoder_queue_is_hardware_hevc_and_needs_no_setting(self):
        import compress
        self.assertEqual(compress.CODEC, "hevc_hw_qp26")
        self.assertIs(compress.Compressor.__init__.__defaults__[2], True)     # kept frames go after their check


class GuestWords(unittest.TestCase):
    """Dec 20 first-time walkthrough (menu redesign thread): what a guest hears and reads. Three rules instead of 38 s,
    no "Hands behind your back. Now we record.", how to stop and that the hands can't tap menus, rounds and minutes
    left, where the recording lives at the end, no "Good." without a check, and no jargon."""

    JARGON = ("ghost", "take", "takes", "infrared", "Group", "group")
    setUp, tearDown, app_at_groups = PracticeRun.setUp, PracticeRun.tearDown, PracticeRun.app_at_groups

    def run_mocked(self, groups, recorded_before=False):
        if recorded_before:
            self.records = [dict(session="s", person="p1", place="bedroom", light="C", position="sitting",
                                 group="1", takes=["quick_palms_1"], date="2026-12-19")]
        a = self.app_at_groups()
        a.selected = set(groups)
        said = []
        a.say = lambda t, *k, **kw: said.append(t)

        def run_one(g, out, cf, pos):
            a.results[g] = (1, 1)
            return "finished"
        a.run_one = run_one
        click_id(a, "go")
        if a.screen == "practice":
            click_id(a, "practice_skip")
        a.run_thread.join(timeout=60)
        return a, said

    def test_rounds_and_minutes_between_groups_and_the_end_line(self):
        a, said = self.run_mocked(["1", "2", "3"])
        rounds = [s for s in said if s.startswith("Round ")]
        self.assertEqual(rounds, ["Round one of three.", "Round two of three.", "Round three of three."])
        mins = [s for s in said if s.endswith("left.")]
        self.assertEqual(len(mins), 3)
        self.assertEqual(said[-1], texts.ALL_DONE)
        for w in ("headset", "OK", "delete"):
            self.assertIn(w, texts.ALL_DONE)
        a, said = self.run_mocked(["1"])
        self.assertFalse([s for s in said if s.startswith("Round ") or s.endswith("left.")])   # one group: no count

    def test_start_says_how_to_stop_and_that_hands_cannot_tap(self):
        for lines in (texts.START_LINES, texts.FIRST_START_LINES):
            words = " ".join(lines)
            self.assertIn("say stop", words)
            self.assertIn("can't point or tap", words)
        a, said = self.run_mocked(["1"])
        self.assertTrue(any("say stop" in s for s in said), said)

    def test_a_guest_hears_no_jargon_and_plain_group_names(self):
        a, said = self.run_mocked(["1", "2"])
        for s in said:
            if s in (texts.ALL_DONE,) or texts.CONSENT in s:     # v4 consent words keep "infrared"/"take" until v5 is approved
                continue
            for w in self.JARGON:
                self.assertNotRegex(s, rf"\b{w}\b", s)
        self.assertIn("Palms. Two parts.", said)
        a, said = self.run_mocked(["1"], recorded_before=True)          # someone who has recorded: group numbers
        self.assertTrue(any(s.startswith("Group one:") for s in said), said)
        for s in (texts.HEIGHT_ASK, texts.CONSENT_ASK, *rs.BRIEF_LINES, *texts.START_LINES):
            for w in self.JARGON:
                self.assertNotRegex(s, rf"\b{w}\b", s)

    def test_rules_are_three_short_lines_and_the_practice_ends_without_praise(self):
        self.assertEqual(len(rs.BRIEF_LINES), 4)                        # "Just listen..." + three rules
        self.assertTrue(all(len(l.split()) <= 14 for l in rs.BRIEF_LINES), rs.BRIEF_LINES)
        last = rs.PRACTICE[-1][0]
        self.assertFalse(last.startswith("Good"), last)
        self.assertNotIn("behind your back. Now we record", last)
        self.assertNotIn("Hands behind your back. Say yes", " ".join(rs.PHRASES))

    def test_consent_stays_v4_word_for_word_until_trolli_approves_v5(self):
        import subprocess
        old = subprocess.run(["git", "show", "09f51c7:recorder/handrec/texts.py"], capture_output=True, text=True,
                             cwd=os.path.dirname(HERE))
        if old.returncode == 0:         # the installed (v4) wording, when the history is there
            ns = {}
            exec(old.stdout.split("WELCOME =")[0], ns)
            self.assertEqual(texts.CONSENT, ns["CONSENT"])
        self.assertEqual(texts.CONSENT_VERSION, 4)      # v5 needs Trolli's OK of the wording first (Dec 21)
        for fact in ("No sound", "stop", "delete", "never published", "number", "Trolli's computer"):
            self.assertIn(fact, texts.CONSENT)

    def test_every_new_line_has_german(self):
        import lang
        lang.reset()
        for t in (*texts.progress_lines(), *texts.START_LINES, texts.NO_POINTING, texts.ALL_DONE, texts.CONSENT,
                  texts.CONSENT_ASK, *rs.BRIEF_LINES, rs.PRACTICE[-1][0], "Done · practice"):
            lang.tr(t, "de")
        self.assertEqual(sorted(lang.MISSES), [])


class StillOpenScreen(unittest.TestCase):
    """Dec 21 (Trolli): a "Still open" screen in the Help area lists where a recording helps most: room, light,
    sitting or standing, and the groups. It is read from the same list the group screen uses (headset sessions + the
    PC's coverage.json) and says plainly when the PC has not sent its list."""

    def setUp(self):
        import lang
        self.lang = lang
        self.td = tempfile.mkdtemp()
        os.environ["HANDREC_RUNTIME"] = os.path.join(self.td, "rt")
        os.environ["HANDREC_PRIVATE"] = os.path.join(self.td, "private")
        os.makedirs(os.environ["HANDREC_PRIVATE"])
        self.a = handrec.App(handrec.Assets(test_handrec.ASSETS), handrec.FakePanel(), os.path.join(self.td, "shots"),
                             voice=False, settings=settings_on(os.path.join(self.td, "s.json")),
                             mode=handrec.FakeMode(), tracker_on=True)
        self.a.settings.set("help", True)
        self.a.settings.set("rooms", ["Bedroom", "Living room", "Eltern-Schlafzimmer"])
        self.a.settings.set("test_rooms", ["elternschlafzimmer"])
        self.a.go("home")

    def tearDown(self):
        self.lang.set_current("en")
        shutil.rmtree(self.td, ignore_errors=True)
        os.environ.pop("HANDREC_RUNTIME", None)
        os.environ.pop("HANDREC_PRIVATE", None)

    def test_reached_from_help_and_back(self):
        click_id(self.a, "settings")
        click_id(self.a, "help")
        click_id(self.a, "open")
        self.assertEqual(self.a.screen, "open")
        self.a.draw_screen()
        click_id(self.a, "back")
        self.assertEqual(self.a.screen, "help")

    def test_lists_training_rooms_only_and_says_when_the_pc_list_is_missing(self):
        rows, n_open, n_all, status = self.a.open_rows()
        self.assertEqual({r["place"] for r in rows}, {"bedroom", "livingroom"})      # never the test room
        self.assertEqual(n_all, 16)
        self.assertTrue(status.startswith("Not verified"), status)

    def test_reads_the_pcs_list_and_counts_it(self):
        import json
        recs = [dict(session="a", person="p1", place="bedroom", light="D", position="standing", group="1", takes=["x"],
                     date="2026-12-20")]
        json.dump(dict(version=1, made="2026-12-21", records=recs),
                  open(os.path.join(os.environ["HANDREC_PRIVATE"], "coverage.json"), "w"))
        rows, n_open, n_all, status = self.a.open_rows()
        self.assertTrue(status.startswith("Counted: 1 group runs from the PC list"), status)
        d = next(r for r in rows if (r["place"], r["light"], r["position"]) == ("bedroom", "D", "standing"))
        self.assertNotIn("1", d["groups"])
        self.assertEqual(d["runs"], 1)

    def test_draws_in_both_languages_without_untranslated_lines(self):
        self.lang.reset()
        for code in ("en", "de"):
            self.lang.set_current(code)
            self.a.screen = "open"
            self.a.draw_screen()
        self.assertFalse(sorted(self.lang.MISSES), "Still open lines without German")


if __name__ == "__main__":
    unittest.main()
