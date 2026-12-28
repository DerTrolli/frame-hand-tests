#!/usr/bin/env python3
"""The hand recording app: pictures, the guest-mode frame filter, the menu flow, and whole recordings against the fake
camera feed (no SteamVR: the panel is faked, clicks go to the same handler the dashboard's clicks go to)."""
import contextlib
import io
import json, os, re, shutil, struct, subprocess, sys, tempfile, threading, time, unittest, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REC = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REC)
import canvas  # noqa: E402
import handrec  # noqa: E402
import record_poses as rp  # noqa: E402
import record_shots as rs  # noqa: E402
import texts  # noqa: E402
import theme  # noqa: E402
from test_record_poses import FakeXR  # noqa: E402

ASSETS = None


def setUpModule():
    """Fonts are drawn once with Pillow (as on the PC that builds the kit)."""
    global ASSETS
    ASSETS = tempfile.mkdtemp()
    subprocess.run([sys.executable, os.path.join(HERE, "make_assets.py"), "fonts", ASSETS], check=True,
                   capture_output=True)
    subprocess.run([sys.executable, os.path.join(HERE, "make_assets.py"), "poses", ASSETS], check=True,
                   capture_output=True)


def tearDownModule():
    shutil.rmtree(ASSETS, ignore_errors=True)


def png_size(path):
    d = open(path, "rb").read()
    assert d[:8] == b"\x89PNG\r\n\x1a\n"
    return int.from_bytes(d[16:20], "big"), int.from_bytes(d[20:24], "big")


def png_rgb(path):
    d = open(path, "rb").read()
    w, h = png_size(path)
    raw, i, idat = b"", 8, b""
    while i < len(d):
        n = int.from_bytes(d[i:i + 4], "big")
        if d[i + 4:i + 8] == b"IDAT":
            idat += d[i + 8:i + 8 + n]
        i += 12 + n
    raw = zlib.decompress(idat)
    rows = [raw[y * (w * 3 + 1) + 1:(y + 1) * (w * 3 + 1)] for y in range(h)]
    return w, h, rows


class Pictures(unittest.TestCase):
    def test_every_style_has_every_char(self):
        for st in theme.STYLES:
            f = canvas.Font(ASSETS, st)
            self.assertEqual(set(f.glyphs), set(theme.CHARS), st)
            self.assertGreater(f.width("Right hand"), f.width("Right"))

    def test_text_and_rounded_rect(self):
        f = canvas.Font(ASSETS, "body")
        cv = canvas.Canvas(200, 100, theme.BG)
        cv.rect(10, 10, 100, 60, theme.ACCENT, radius=20)
        cv.text(f, 0, 75, "Hi")
        with tempfile.TemporaryDirectory() as td:
            p = cv.png(os.path.join(td, "x.png"))
            w, h, rows = png_rgb(p)
            self.assertEqual((w, h), (200, 100))
            px = lambda x, y: tuple(rows[y][x * 3:x * 3 + 3])  # noqa: E731
            self.assertEqual(px(60, 40), theme.ACCENT)
            self.assertEqual(px(10, 10), theme.BG)          # the corner is cut
            self.assertEqual(px(30, 10), theme.ACCENT)
            self.assertTrue(any(px(x, y) != theme.BG for x in range(0, 40) for y in range(75, 100)))

    def test_wrap_and_ellipsis(self):
        f = canvas.Font(ASSETS, "body")
        lines = f.wrap(texts.CONSENT, 600)
        self.assertGreater(len(lines), 3)
        self.assertTrue(all(f.width(x) <= 600 for x in lines))
        self.assertEqual(" ".join(lines), " ".join(texts.CONSENT.split()))
        cv = canvas.Canvas(300, 50, theme.BG)
        self.assertLessEqual(cv.text(f, 0, 0, "A very long label that does not fit", max_w=150), 150)

    def test_every_screen_and_card_renders(self):
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, HANDREC_ASSETS=ASSETS)
            r = subprocess.run([sys.executable, os.path.join(HERE, "handrec.py"), "render", td, "--root",
                                os.path.join(td, "none")], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            names = sorted(os.listdir(td))
            self.assertIn("screen_groups.png", names)
            self.assertIn("card_recording.png", names)
            self.assertEqual(png_size(os.path.join(td, "screen_home.png")), (theme.MENU_W, theme.MENU_H))
            self.assertEqual(png_size(os.path.join(td, "card_kept.png")), (theme.CARD_W, theme.CARD_H))

    def test_buttons_stay_on_the_screen_and_do_not_overlap(self):
        td = tempfile.mkdtemp()
        app = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                          settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(), tracker_on=True)
        app.person, app.place, app.results, app.visit_sessions = "p1", "room1", {"1": (4, 4, "finished")}, ["x"]
        for s in ("home", "tracker_off", "settings", "person", "place", "consent", "groups", "done", "confirm_delete",
                  "storage"):
            app.screen = s
            app.draw_screen()
            bs = app.buttons
            for b in bs:
                self.assertTrue(0 <= b.x and b.x + b.w <= theme.MENU_W and 0 <= b.y and b.y + b.h <= theme.MENU_H,
                                (s, b.id))
            for i, a in enumerate(bs):
                for b in bs[i + 1:]:
                    apart = a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y
                    self.assertTrue(apart, (s, a.id, b.id))


class FrameFilter(unittest.TestCase):
    """Guest mode keeps one lit frame per group of three and only the lower cameras (HANDOVER.md, frame timing)."""

    def recv(self):
        r = rp.Receiver.__new__(rp.Receiver)
        r.keep_nodes, r.lit_every_ns, r.peak, r.last_kept = None, 0, {}, {}
        return r

    def test_slam_pattern(self):
        r = self.recv()
        r.keep_nodes, r.lit_every_ns = {0, 3}, int(0.85e9 / rs.GUEST_FPS)
        w = h = 64
        lit, dark = bytes([60]) * (w * h), bytes(w * h)
        kept, t, levels = [], 0, []
        steps = (8_400_000, 8_400_000, 16_700_000)
        for k in range(270):                     # 3 s at 90 frames/s: dark, lit, lit, dark, ...
            img = dark if k % 3 == 0 else lit
            ok, why = r._keep_frame(0, t, img, 0, w, h, w)
            if ok:
                kept.append(t)
                levels.append(img[0])
            t += steps[k % 3]
        self.assertTrue(all(v == 60 for v in levels))           # never a black frame
        self.assertTrue(85 <= len(kept) <= 95, len(kept))       # about 30 a second
        self.assertEqual(r._keep_frame(9, 0, lit, 0, w, h, w), (False, "camera"))

    def test_phase_shift_still_lit(self):
        r = self.recv()
        r.lit_every_ns = 1
        w = h = 32
        frames = [bytes([2]) * (w * h), bytes([40]) * (w * h)] * 20   # upper cameras: strictly alternating
        kept = [f[0] for i, f in enumerate(frames) if r._keep_frame(9, i * 10_000_000, f, 0, w, h, w)[0]]
        self.assertTrue(all(v == 40 for v in kept[1:]))
        self.assertGreaterEqual(len(kept), 19)


def click_id(app, bid):
    """Clicks the middle of a button, as the dashboard would (pixel coordinates from the top left)."""
    app.draw_screen()
    for b in app.buttons:
        if b.id == bid:
            return app.click(b.x + b.w // 2, b.y + b.h // 2)
    raise AssertionError(f"no button {bid} on {app.screen}: {[b.id for b in app.buttons]}")


class Flow(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.environ["HANDREC_RUNTIME"] = os.path.join(self.td, "rt")
        self.root = os.path.join(self.td, "hand-shots")
        self.tracker = []
        self.panel = handrec.FakePanel()
        self.mode = handrec.FakeMode()
        self.settings = handrec.Settings(os.path.join(self.td, "settings.json"))
        self.settings.set("heights", {p: 1.7 for p in handrec.PERSONS})    # the height screen: test_workflow.py
        self.settings.set("help", True)         # the Help area is on, as on a headset that already records (Dec 20)
        self.settings.set("practice", False)    # the first-timer practice run: test_workflow.py PracticeRun
        self.app = handrec.App(handrec.Assets(ASSETS), self.panel, self.root,
                               recorder_args=["--quiet", "--pause", "0", "--ready-timeout", "0.3"],
                               tracker=self.tracker.append, voice=False, settings=self.settings, mode=self.mode,
                               tracker_on=True, is_installed=lambda t: t == "gaze")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)
        os.environ.pop("HANDREC_RUNTIME", None)
        handrec.ghost.set_arm_scale(1.0)     # the preset heights scale the module-wide ghost arm

    def test_home_switches(self):
        a = self.app
        a.go("home")
        click_id(a, "mode:gaze")
        self.assertEqual(self.mode.m, 1)
        click_id(a, "mode:touch")                                # not installed: nothing changes
        self.assertEqual(self.mode.m, 1)
        click_id(a, "mode:hand")
        self.assertEqual(self.mode.m, 0)
        click_id(a, "tracker")
        self.assertEqual((a.screen, self.tracker), ("tracker_off", []))   # asks first
        click_id(a, "tracker_off")
        self.assertEqual((a.screen, self.tracker, a.tracker_on), ("home", ["stop"], False))
        click_id(a, "tracker")
        self.assertEqual((self.tracker, a.tracker_on), (["stop", "start"], True))

    def test_settings_are_kept(self):
        a = self.app
        a.go("options")
        click_id(a, "set:start:timer")
        click_id(a, "set:pause:4")
        click_id(a, "set:voice:off")
        again = handrec.Settings(self.settings.path)
        self.assertEqual((again["start"], again["pause"], again["voice"]), ("timer", 4.0, False))
        cmd = a.recorder_cmd("1", "/x", "/c")
        self.assertEqual(cmd[cmd.index("--start") + 1], "timer")
        self.assertIn("--quiet", cmd)
        self.assertIn("--brief", cmd)                         # the rules are said before the visit's first take
        self.assertEqual(cmd[cmd.index("--frames") + 1], "lit15")
        self.assertNotIn("--brief", a.recorder_cmd("15", "/x", "/c"))   # No hands: no rules, no practice (Dec 17)
        a.briefed = True
        self.assertNotIn("--brief", a.recorder_cmd("2", "/x", "/c"))
        a.briefed = False
        click_id(a, "set:intro:off")                          # "Intro and practice: Skip" (Trolli, Dec 17)
        self.assertFalse(handrec.Settings(self.settings.path)["intro"])
        self.assertNotIn("--brief", a.recorder_cmd("1", "/x", "/c"))
        click_id(a, "set:intro:on")
        self.assertIn("--brief", a.recorder_cmd("1", "/x", "/c"))

    def test_help_area_is_opt_in_and_holds_recording(self):
        """Trolli, Dec 20: everyday users see no recording. Home and Settings hold nothing about recording until
        "Help improve hand tracking" is turned on; then Record, Game mode and Storage are inside it."""
        a = self.app
        a.settings.set("help", False)
        a.go("home")
        a.draw_screen()
        ids = [b.id for b in a.buttons]
        self.assertTrue(all(i not in ids for i in ("start", "games", "storage")), ids)
        click_id(a, "settings")
        click_id(a, "help")                                   # the intro page, not the hub
        self.assertEqual([b.id for b in a.buttons if b.id.startswith("help")], ["help_on"])
        click_id(a, "settings")                               # Not now: back to Settings, still off
        self.assertFalse(a.settings["help"])
        click_id(a, "help")
        click_id(a, "help_on")
        self.assertTrue(handrec.Settings(self.settings.path)["help"])
        self.assertEqual(a.screen, "help")
        a.draw_screen()
        ids = [b.id for b in a.buttons]
        for want in ("start", "games", "more"):
            self.assertIn(want, ids)
        for gone in ("storage", "options", "help_off", "home_short"):
            self.assertNotIn(gone, ids)                       # tucked into More options
        click_id(a, "games")
        click_id(a, "back")
        self.assertEqual(a.screen, "help")                    # Game mode goes back to Help, not Home
        click_id(a, "more")
        a.draw_screen()
        ids = [b.id for b in a.buttons]
        for want in ("storage", "options", "help_off", "home_short", "test_option"):
            self.assertIn(want, ids)
        click_id(a, "storage")
        click_id(a, "back")
        self.assertEqual(a.screen, "more")
        click_id(a, "options")
        click_id(a, "back")
        self.assertEqual(a.screen, "more")
        a.go("home")
        a.draw_screen()
        self.assertIn("start", [b.id for b in a.buttons])      # the small Record shortcut
        a.go("more")
        click_id(a, "home_short")
        a.go("home")
        a.draw_screen()
        self.assertNotIn("start", [b.id for b in a.buttons])
        a.go("more")
        click_id(a, "help_off")
        self.assertEqual((a.screen, a.settings["help"]), ("settings", False))

    def test_test_set_choice_hidden_from_helpers(self):
        """First-time-user review, Dec 20: "Training / Test set only" confused helpers. Hidden unless the owner turns
        Test-set rooms on (More options) or a room is already a test room."""
        a = self.app
        a.settings.set("test_rooms", [])
        a.place, a.screen = "livingroom", "place"
        a.draw_screen()
        self.assertNotIn("use:test", [b.id for b in a.buttons])
        a.settings.set("test_option", True)
        a.draw_screen()
        self.assertIn("use:test", [b.id for b in a.buttons])

    def test_help_default_follows_earlier_use(self):
        """A headset that already has consents keeps its recording flow (Trolli, Dec 20); a fresh one starts off."""
        p = os.path.join(self.td, "mig.json")
        self.assertFalse(handrec.Settings(p)["help"])
        json.dump({"version": 2, "consented": {"p1": "v4"}}, open(p, "w"))
        self.assertTrue(handrec.Settings(p)["help"])
        json.dump({"version": 2, "consented": {"p1": "v4"}, "help": False}, open(p, "w"))
        self.assertFalse(handrec.Settings(p)["help"])         # an explicit choice wins

    def test_language_buttons(self):
        a = self.app
        a.go("settings")
        click_id(a, "set:lang:de")
        try:
            self.assertEqual(handrec.Settings(self.settings.path)["lang"], "de")
        finally:
            click_id(a, "set:lang:en")

    def test_ghost_hands_row_switches_ghost_and_check(self):
        """Trolli, Dec 19: the ghost hands and the hand check could only be switched over SSH. Settings row "Ghost
        hands": Off / On / Check (both); the guide comes and goes without an app restart."""
        a = self.app
        a.go("options")
        orig = handrec.ghost.viewer_ok
        handrec.ghost.viewer_ok = lambda: True
        try:
            click_id(a, "set:guide:check")
            s = handrec.Settings(self.settings.path)
            self.assertEqual((s["ghost"], s["check"]), (True, True))
            self.assertIsNotNone(a.ghost)
            self.assertIn("--live-check", a.recorder_cmd("1", "/x", "/c"))
            click_id(a, "set:guide:on")
            s = handrec.Settings(self.settings.path)
            self.assertEqual((s["ghost"], s["check"]), (True, False))
            self.assertIsNotNone(a.ghost)
            self.assertNotIn("--live-check", a.recorder_cmd("1", "/x", "/c"))
            click_id(a, "set:guide:off")
            s = handrec.Settings(self.settings.path)
            self.assertEqual((s["ghost"], s["check"]), (False, False))
            self.assertIsNone(a.ghost)
        finally:
            handrec.ghost.viewer_ok = orig

    def test_group_screen_offers_what_is_still_missing_here(self):
        """Trolli, Dec 18: pick who, where and which light; the app picks the groups still missing for that."""
        os.environ["HANDREC_PRIVATE"] = os.path.join(self.td, "private")       # no PC list: the headset's own runs
        try:
            for g in ("1", "2", "3"):           # p2 already did the quick session in the living room in daylight
                d = os.path.join(self.root, f"20261217_18000{g}_A_p2_livingroom_g{g}")
                os.makedirs(d)
                json.dump(dict(person="p2", place="livingroom", light="A", position="sitting", group=g,
                               finished="x", poses=[dict(id="ref"), dict(id=rs.group_ids(g, "p2")[1])]),
                          open(os.path.join(d, "manifest.json"), "w"))
            a = self.app
            a.go("home")
            click_id(a, "start")
            click_id(a, "person:p2")
            click_id(a, "room:livingroom")
            click_id(a, "sun:yes")
            click_id(a, "lamps:no")
            click_id(a, "consent")
            click_id(a, "agree")
            self.assertEqual(a.screen, "groups")
            miss = set(a.suggestion()[0])
            self.assertTrue(miss)
            self.assertFalse(miss & {"1", "2", "3"})
            self.assertEqual(a.selected, miss)                   # picked already, not the quick session again
            a.draw_screen()
            self.assertIn("sel:missing", [b.id for b in a.buttons])
            click_id(a, "sel:short")
            self.assertEqual(a.selected, {"1", "2", "3"})
            click_id(a, "sel:missing")
            self.assertEqual(a.selected, miss)
            a.go("place")                                         # another room: nothing done there yet
            click_id(a, "room:bedroom")
            click_id(a, "consent")
            self.assertEqual(a.selected, {"1", "2", "3"})         # first time there: the quick session
        finally:
            os.environ.pop("HANDREC_PRIVATE", None)

    def test_an_error_in_the_run_setup_never_leaves_a_dead_menu(self):
        """Overnight review, Dec 18: an exception before the old try (consent file, settings, pre_listen) left the
        screen on "running" until a restart."""
        a = self.app
        a.person, a.place, a.consent = "p1", "bedroom", dict(person="p1")
        a.screen = "running"

        def boom():
            raise OSError("disk full")
        a.pre_listen = boom
        a.run_groups(["2"])
        self.assertEqual(a.screen, "done")
        self.assertEqual(a.last_outcome, "error")
        self.assertIn("card-hide", self.panel.sent)

    def test_a_recorder_left_running_by_an_error_is_stopped(self):
        """Review H2: run_one raised while its recorder still ran; the tracker came back on top of it."""
        a = self.app
        a.person, a.place, a.consent = "p1", "bedroom", dict(person="p1")
        a.screen = "running"
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])

        def boom(*_a, **_k):
            a.proc = child
            raise RuntimeError("card failed")
        a.run_one = boom
        try:
            a.run_groups(["2"])
            self.assertIsNotNone(child.poll())
            self.assertEqual(a.screen, "done")
        finally:
            if child.poll() is None:
                child.kill()

    def test_menu_path_needs_place_and_consent(self):
        a = self.app
        a.go("home")
        click_id(a, "start")
        self.assertEqual(a.screen, "person")
        click_id(a, "person:p3")
        self.assertEqual((a.screen, a.person), ("place", "p3"))
        self.assertEqual(a.place, "bedroom")                    # the room used last is already picked
        click_id(a, "sun:no")
        click_id(a, "consent")
        self.assertEqual(a.screen, "place")                     # the room lights question is not answered yet
        click_id(a, "lamps:no")
        self.assertEqual((a.place, a.light), ("bedroom", "D"))  # no sun, no lights = dark
        click_id(a, "pos:standing")
        click_id(a, "consent")
        self.assertEqual(a.screen, "consent")
        self.assertIsNone(a.consent)
        click_id(a, "agree")
        self.assertEqual(a.screen, "groups")
        self.assertEqual(a.consent["person"], "p3")
        a.consent = None                                  # the same person again: consent is not asked twice
        a.go("place")
        click_id(a, "consent")
        self.assertEqual(a.screen, "groups")
        self.assertIn("not asked again", a.consent["how"])
        self.assertEqual(a.selected, {"1", "2", "3"})     # the quick session, done standing (no lap taps)
        click_id(a, "fam:general")                        # families first, then the family's groups
        click_id(a, "group:1")
        self.assertEqual(a.selected, {"1"})              # the first own pick replaces the quick session (Dec 20)
        click_id(a, "sel:famnone")
        a.draw_screen()
        self.assertNotIn("go", [b.id for b in a.buttons])        # nothing to start
        self.assertTrue(self.panel.sent[-1].startswith("menu "))
        self.assertEqual(png_size(self.panel.sent[-1][5:]), (theme.MENU_W, theme.MENU_H))

    def record(self, groups, seconds="1"):
        """Runs the selected groups for p2 in room1 against the fake cameras; returns the session folders."""
        sock = os.path.join(self.td, "camtap.sock")
        os.environ.update(FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1", FHT_IR_LED=os.path.join(self.td, "none"),
                          FHT_TEST_SECONDS=seconds)
        fakes = []

        def feed():                                  # every group's recorder opens the socket anew
            while not done.is_set():
                if os.path.exists(sock) and (not fakes or not fakes[-1].is_alive()):
                    f = FakeXR(sock)
                    f.start()
                    fakes.append(f)
                time.sleep(0.2)
        done = threading.Event()
        threading.Thread(target=feed, daemon=True).start()
        try:
            a = self.app
            a.person, a.place, a.light = "p2", "livingroom", "C"
            a.consent = dict(version=1, text=texts.CONSENT, person="p2", agreed_at="now", how="test")
            a.selected = set(groups)
            a.screen = "groups"
            click_id(a, "go")
            a.run_thread.join(timeout=240)
            self.assertFalse(a.run_thread.is_alive())
        finally:
            done.set()
            for f in fakes:
                f.stop = True
            for k in ("FHT_CAMTAP_SOCK", "FHT_NO_SYSTEMCTL", "FHT_IR_LED", "FHT_TEST_SECONDS"):
                os.environ.pop(k, None)
        return sorted(os.path.join(self.root, d) for d in os.listdir(self.root))

    def test_test_set_room_records_benchmark_sessions(self):
        """Trolli, Dec 18: a room only for the frozen test set. Flow: room marked Test set only -> three taps about the
        hands -> consent -> the test set picked (free play only there) -> raw benchmark sessions, never training."""
        a = self.app
        a.go("home")
        click_id(a, "start")
        click_id(a, "person:p4")
        click_id(a, "sun:no")
        click_id(a, "lamps:yes")
        self.assertNotIn("16", {g for g, _, _ in handrec.rs.GROUPS if a.avail(g)})    # not in a training room
        a.settings.set("test_option", True)
        click_id(a, "use:test")
        self.assertTrue(a.is_test())
        click_id(a, "consent")
        self.assertEqual(a.screen, "about")
        click_id(a, "about_next")
        self.assertEqual(a.screen, "about")                     # three answers first
        for b in ("hand:heavy", "nails:none", "vr:none"):
            click_id(a, b)
        click_id(a, "about_next")
        self.assertEqual(a.screen, "consent")
        click_id(a, "agree")
        self.assertEqual(a.screen, "groups")
        self.assertEqual(a.selected, {"1", "2", "3", "16"})
        cmd = a.recorder_cmd("16", "/x", "/c")
        self.assertEqual(cmd[cmd.index("--place") + 1], "benchbedroom")
        for flag, val in (("--purpose", "test"), ("--person-kind", "unseen"), ("--hand-build", "heavy"),
                          ("--nails", "none"), ("--vr-experience", "none")):
            self.assertEqual(cmd[cmd.index(flag) + 1], val)
        self.assertTrue(a.first_timer())
        a.start_game()
        self.assertIsNone(a.game)                               # no game in the test set
        click_id(a, "back")
        a.go("place")
        click_id(a, "use:train")                                # back to a training room: free play is gone
        self.assertFalse(a.is_test())
        self.assertNotIn("16", a.selected)
        self.assertNotIn("--purpose", a.recorder_cmd("1", "/x", "/c"))

    def test_same_groups_everywhere(self):
        """Trolli, Dec 19: the same groups and families in every build and setting. A group that can't run here is
        greyed out with its reason (Free play outside a test set room), never hidden; `groups` prints the list."""
        a = self.app
        a.go("home")
        click_id(a, "start")
        click_id(a, "person:p4")
        click_id(a, "sun:no")
        click_id(a, "lamps:yes")
        a.settings.set("test_option", True)
        click_id(a, "use:train")
        self.assertFalse(a.is_test())
        a.go("groups")
        click_id(a, "fam:general")
        tiles = {b.id: b for b in a.buttons if b.id.startswith("group:")}
        self.assertEqual(sorted(tiles, key=lambda x: int(x[6:])),
                         ["group:1", "group:2", "group:3", "group:4", "group:15", "group:16"])
        click_id(a, "group:16")
        self.assertNotIn("16", a.selected)
        self.assertIn("test set room", a.group_note)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            handrec.main(["groups"])
        text = out.getvalue()
        for line in ("General:", "16. Free play  (Test set rooms only)", "4. Arms hang, up  (Standing only)",
                     "Focus:", "5. Hands in lap  (Sitting only)", "Hand shapes:", "14. Using hands"):
            self.assertIn(line, text)

    def test_free_play_in_a_test_room_end_to_end(self):
        a = self.app
        a.settings.set("test_rooms", ["livingroom"])
        a.settings.set("bench_people", {"p2": dict(hand_build="slim", nails="polish", vr_experience="some")})
        dirs = self.record(["16"], seconds="0.5")
        self.assertEqual(len(dirs), 1)
        self.assertIn("_benchlivingroom_", os.path.basename(dirs[0]))
        self.assertTrue(os.path.basename(dirs[0]).endswith("_g16_bench"))
        man = json.load(open(os.path.join(dirs[0], "manifest.json")))
        self.assertEqual((man["purpose"], man["benchmark_version"], man["hand_build"], man["nails"],
                          man["vr_experience"]), ("test", "v1", "slim", "polish", "some"))
        poses = {p["id"]: p for p in man["poses"]}
        self.assertEqual(poses["free_fast"]["motion"], "fast")
        self.assertEqual(poses["free_play"]["motion"], "free")
        self.assertEqual(poses["ref"]["motion"], "known_pose")
        self.assertEqual([x["state"] for x in poses["free_lights"]["light_switch"]], ["dark", "bright"])
        self.assertEqual(poses["free_play"]["posture"], "sitting")
        rec = handrec.coverage.record_of(os.path.basename(dirs[0]), man)
        self.assertEqual(handrec.coverage.suggest([rec], "p2", "livingroom", "C", "sitting")[1], {})  # not training

    def test_no_hand_run_while_an_eye_run_records(self):
        """Eye and hand recording never run at once (eyes.py, Dec 25); without an eye run nothing changes."""
        old_rt = os.environ.get("XDG_RUNTIME_DIR")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        open(handrec.eyes.lock_path(), "w").write(str(os.getpid()))
        try:
            a = self.app
            a.person, a.place, a.light = "p2", "livingroom", "C"
            a.consent = dict(version=1, text=texts.CONSENT, person="p2", agreed_at="now", how="test")
            a.selected = {"1"}
            a.screen = "groups"
            click_id(a, "go")
            a.run_thread.join(timeout=60)
            self.assertEqual((a.last_outcome, a.results), ("stopped", {}))
            self.assertFalse(os.path.isdir(self.root) and [d for d in os.listdir(self.root) if "_g1" in d])
        finally:
            os.remove(handrec.eyes.lock_path())
            if old_rt is None:
                os.environ.pop("XDG_RUNTIME_DIR", None)
            else:
                os.environ["XDG_RUNTIME_DIR"] = old_rt

    def test_two_groups_hands_free(self):
        dirs = self.record(["6", "1"])
        a = self.app
        # the recorder stops the tracker right before it listens for the cameras and starts it at its end (Dec 15:
        # stopping it early from the app left the camera connection out); the app does not touch it
        self.assertEqual(self.tracker, [])
        cmd = a.recorder_cmd("1", "/x", "/c")
        self.assertNotIn("--tracker-stopped", cmd)
        self.assertNotIn("--leave-tracker-stopped", cmd)
        intros = [c for c in self.panel.sent if c.startswith("card ")]
        self.assertTrue(intros)
        self.assertEqual(len(dirs), 2)
        self.assertEqual(a.screen, "done")
        self.assertEqual(sorted(a.results), ["1", "6"])
        for d in dirs:
            man = json.load(open(os.path.join(d, "manifest.json")))
            self.assertEqual(man["person"], "p2")
            self.assertEqual(man["place"], "livingroom")
            self.assertIn("_C_p2_livingroom_g", os.path.basename(d))   # date_time_light_person_room_gN: training parses it
            self.assertEqual(man["position"], "sitting")
            self.assertEqual(man["capture"], dict(cameras="all", frames="lit15", mode="guest", keep_every=3))   # all four cameras for everyone (Trolli, Dec 16); every 3rd kept (Dec 22)
            self.assertEqual(man["keep_every"], 3)
            self.assertEqual(man["consent"]["person"], "p2")
            self.assertIn(man["outcome"], ("finished", "no hands"))
            ids = [p["id"] for p in man["poses"]]
            self.assertIn("ref", ids)          # (a slow fake camera under load can retake the ref later)
            self.assertEqual(set(man["cameras"]) >= {"0", "3"}, True)
            for p in man["poses"]:
                sh = next((s for s in rs.SHOTS if s["id"] == p["id"]), {})
                four = not (sh.get("extra", {}).get("low") or sh.get("extra", {}).get("upper") is False)
                want = list("0123") if four else ["0", "3"]       # lap/low takes: lower cameras only (Dec 17)
                self.assertEqual(sorted(p["frames"]), want, p["id"])
                secs = (p["end_timestamp_ns"] - p["start_timestamp_ns"]) / 1e9
                for n in ("0", "3") if "script" not in next((s for s in rs.SHOTS if s["id"] == p["id"]), {}) else ():
                    self.assertTrue(11 <= p["frames"][n] / secs <= 19, (p["frames"], secs))   # about 15 of 60 a second
                shot = os.path.join(d, p["id"])
                self.assertEqual(sorted(f for f in os.listdir(shot) if f.startswith("cam")), [f"cam{n}.kept.raw" for n in want])
        # the card was drawn for the phases, and the menu came back at the end
        cards = [c for c in self.panel.sent if c.startswith("card ")]
        self.assertGreater(len(cards), 5)
        self.assertEqual(png_size(cards[-1][5:]), (theme.CARD_W, theme.CARD_H))
        self.assertEqual(self.panel.sent[-1], "open")
        # delete my recording removes exactly this visit's sessions
        click_id(a, "delete")
        click_id(a, "delete_yes")
        self.assertEqual(os.listdir(self.root), [])
        self.assertEqual(a.screen, "home")


    def test_discard_mode_grabs_frames_but_writes_none(self):
        os.environ["FHT_DISCARD_FRAMES"] = "1"
        try:
            dirs = self.record(["1"], seconds="0.5")
        finally:
            os.environ.pop("FHT_DISCARD_FRAMES", None)
        man = json.load(open(os.path.join(dirs[0], "manifest.json")))
        self.assertTrue(man["poses"])
        for p in man["poses"]:
            self.assertGreater(sum(p["frames"].values()), 0)
            self.assertFalse([f for f in os.listdir(os.path.join(dirs[0], p["id"])) if f.startswith("cam")])

    def test_lap_takes_keep_the_lower_cameras_only(self):
        """Trolli, Dec 17: the upper cameras never see a hand in the lap. Lap/low takes and no-hands stretches keep
        the lower cameras (fake nodes 0 and 3); the no-hands shot at the start keeps all four."""
        dirs = self.record(["6"], seconds="0.15")
        man = json.load(open(os.path.join(dirs[0], "manifest.json")))
        poses = {p["id"]: p for p in man["poses"]}
        self.assertEqual(sorted(poses["ref"]["frames"]), ["0", "1", "2", "3"])
        self.assertEqual(poses["ref"]["cameras"], "all")
        for sid in ("r_lap_lift", "l_lap_lift"):
            self.assertEqual(sorted(poses[sid]["frames"]), ["0", "3"], sid)
            self.assertEqual(poses[sid]["cameras"], ["0", "3"])
            self.assertTrue(poses[sid]["check_passed"], poses[sid]["checks"])
            self.assertFalse([f for f in os.listdir(os.path.join(dirs[0], sid)) if f.startswith(("cam1", "cam2"))])

    def test_staged_sweeps_store_the_real_cue_times(self):
        dirs = self.record(["2"], seconds="0.15")
        man = json.load(open(os.path.join(dirs[0], "manifest.json")))
        poses = {p["id"]: p for p in man["poses"]}
        self.assertEqual([p["id"] for p in man["poses"]][0], "ref")
        ex = poses["quick_backs_1"]["extra"]
        self.assertEqual(ex["first"], "left")
        self.assertEqual(len(ex["cues"]), len(rs.script_texts(next(s for s in rs.SHOTS if s["id"] == "quick_backs_1")["script"])))
        self.assertTrue(ex["cues"][0][1].startswith("Left hand in"))
        ex2 = poses["quick_backs_2"]["extra"]                     # the next piece: its own file, chained
        self.assertEqual(ex2["continues"], "quick_backs_1")
        self.assertNotIn("first", ex2)
        self.assertEqual([c[1] for c in ex["cues"]], [c[1] for c in ex["planned_cues"]])
        times = [c[0] for c in ex["cues"]]
        self.assertEqual(times, sorted(times))

    def test_sweep_group_keeps_cues_and_first_hand(self):
        dirs = self.record(["8"], seconds="0.15")
        self.assertEqual(len(dirs), 1)
        self.assertIn("sweep", os.path.basename(dirs[0]))          # the trainer finds sweeps by session name
        man = json.load(open(os.path.join(dirs[0], "manifest.json")))
        poses = {p["id"]: p for p in man["poses"]}
        # a fake-camera "view" reset under load records the no-hands shot again, which then replaces the first one
        self.assertIn("ref", poses, (man.get("rejected"), man.get("outcome")))
        # p2 is an even person number: group 8's crossing take comes right hand first (left first for odd numbers)
        self.assertNotIn("both_cross_left_first_1", poses)
        self.assertIn("both_cross_right_first_2", poses)
        for sid, first in (("both_cross_right_first_1", "right"),):
            self.assertIn(sid, poses)
            extra = poses[sid]["extra"]
            self.assertEqual(extra["first"], first)
            self.assertTrue(extra["motion"].startswith("sweep"))
            self.assertTrue(extra["cues"] and all(len(c) == 2 for c in extra["cues"]))
        self.assertIn("8", self.app.results)

    def test_record_command_dry_run(self):
        """`handrec.py record --keep-all` (the dry run with nobody in the headset): every take kept, the tracker
        stopped and started again, ends "finished"."""
        sock = os.path.join(self.td, "camtap.sock")
        os.environ.update(FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1", FHT_IR_LED=os.path.join(self.td, "none"),
                          FHT_TEST_SECONDS="0.15", HANDREC_CONFIG=os.path.join(self.td, "cfg.json"))
        done, fakes = threading.Event(), []

        def feed():
            while not done.is_set():
                if os.path.exists(sock) and (not fakes or not fakes[-1].is_alive()):
                    f = FakeXR(sock)
                    f.start()
                    fakes.append(f)
                time.sleep(0.2)
        threading.Thread(target=feed, daemon=True).start()
        calls = []
        old = handrec.rp.systemctl
        handrec.rp.systemctl = calls.append
        try:
            rc = handrec.main(["record", "--fake", "--group", "3", "--keep-all", "--no-voice", "--person", "p1",
                               "--root", self.root])
        finally:
            handrec.rp.systemctl = old
            done.set()
            for f in fakes:
                f.stop = True
            os.environ.pop("HANDREC_CONFIG", None)
        self.assertEqual(rc, 0)
        self.assertEqual(calls, [])                 # the recorder (a subprocess) handles the tracker
        rl = open(os.path.join(os.environ["HANDREC_RUNTIME"], "recorder.log")).read().splitlines()
        self.assertTrue(rl and all(x[:4].isdigit() and x[10] == " " for x in rl))     # every line has a time
        log = open(os.path.join(os.environ["HANDREC_RUNTIME"], "recorder.log")).read() if os.path.exists(
            os.path.join(os.environ["HANDREC_RUNTIME"], "recorder.log")) else ""
        self.assertNotIn("voice missing", log)
        (d,) = os.listdir(self.root)
        man = json.load(open(os.path.join(self.root, d, "manifest.json")))
        self.assertEqual(man["outcome"], "finished")
        self.assertEqual([p["id"] for p in man["poses"]][1:], rs.group_ids("3", "p1")[1:])

    def test_game_mode_run_scores_kept_takes_and_plays_tones(self):
        """`record --game stars`: the same run path, the game counts the kept takes, asks for chimes, saves the run
        into the local scores file, and the recording itself is the same as without a game."""
        sock = os.path.join(self.td, "camtap.sock")
        games = os.path.join(self.td, "games.json")
        os.environ.update(FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1", FHT_IR_LED=os.path.join(self.td, "none"),
                          FHT_TEST_SECONDS="0.15", HANDREC_CONFIG=os.path.join(self.td, "cfg.json"),
                          HANDREC_GAMES=games)
        done, fakes = threading.Event(), []

        def feed():
            while not done.is_set():
                if os.path.exists(sock) and (not fakes or not fakes[-1].is_alive()):
                    f = FakeXR(sock)
                    f.start()
                    fakes.append(f)
                time.sleep(0.2)
        threading.Thread(target=feed, daemon=True).start()
        tones, old, old_t = [], handrec.rp.systemctl, handrec.rp.tone
        handrec.rp.systemctl = lambda *a: None
        handrec.rp.tone = lambda f, ms=150: tones.append((f, ms))
        try:
            rc = handrec.main(["record", "--fake", "--group", "3", "--keep-all", "--no-voice", "--person", "p2",
                               "--game", "stars", "--root", self.root])
        finally:
            handrec.rp.systemctl, handrec.rp.tone = old, old_t
            done.set()
            for f in fakes:
                f.stop = True
            for k in ("HANDREC_CONFIG", "HANDREC_GAMES"):
                os.environ.pop(k, None)
        self.assertEqual(rc, 0)
        (d,) = os.listdir(self.root)
        man = json.load(open(os.path.join(self.root, d, "manifest.json")))
        self.assertEqual(man["outcome"], "finished")
        self.assertEqual([p["id"] for p in man["poses"]][1:], rs.group_ids("3", "p2")[1:])   # same takes, same order
        saved = json.load(open(games))
        (run,) = saved["people"]["p2"]["runs"]
        self.assertEqual(run["mode"], "stars")
        self.assertGreaterEqual(run["takes"], len(man["poses"]) - 1)
        self.assertGreater(run["points"], 0)
        self.assertTrue(tones, "no chime was asked for")
        self.assertNotIn("p2", json.dumps(man).replace('"p2"', "").replace("person", ""))  # no game data in the recording
        self.assertFalse([f for f in os.listdir(os.path.join(self.root, d)) if "game" in f or "score" in f])

    def test_game_intro_card_once_per_game(self):
        """Trolli, Dec 18: nothing said what the game was. A card at the start names it, once."""
        a = self.app
        a.person, a.place, a.light = "p1", "bedroom", "C"
        a.settings.set("game", "stars")
        a.start_game()
        before = len(a.panel.sent)
        a.game_intro()
        cards = [x for x in a.panel.sent[before:] if x.startswith("card ")]
        self.assertEqual(len(cards), 1)
        self.assertTrue(a.game.intro_shown)
        a.game_intro()
        self.assertEqual(len([x for x in a.panel.sent[before:] if x.startswith("card ")]), 1)
        a.settings.set("game", "off")

    def test_stop_keeps_what_was_recorded(self):
        a = self.app
        a.briefed = True        # no brief or practice: the stop lands after the first takes
        threading.Timer(4.0, lambda: setattr(a, "stop_requested", True)).start()
        dirs = self.record(["6"], seconds="1")
        self.assertEqual(len(dirs), 1)
        man = json.load(open(os.path.join(dirs[0], "manifest.json")))
        self.assertEqual(man["outcome"], "stopped")
        self.assertLess(len(man["poses"]), len(rs.group_ids("6")))
        self.assertEqual(a.last_outcome, "stopped")
        self.assertEqual(self.tracker, [])


class Focus(unittest.TestCase):
    def test_focus_groups_are_marked_and_offered(self):
        with tempfile.TemporaryDirectory() as td:
            fp = os.path.join(td, "focus.json")
            json.dump({"focus": {"9": "hands near the face", "99": "no such group"}}, open(fp, "w"))
            self.assertEqual(handrec.load_focus(fp), {"9": "hands near the face"})
            app = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                              settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                              tracker_on=True)
            app.focus = handrec.load_focus(fp)
            app.new_visit()
            self.assertEqual(app.selected, set(rs.SHORT_SET))     # the quick session; focus is one tap away
            app.screen = "groups"
            app.draw_screen()
            b = {x.id: x for x in app.buttons}
            self.assertEqual(b["fam:focus"].sub, "9 groups · none picked")       # families first (Trolli, Dec 16 18:10 CET)
            app.act("fam:focus")
            app.draw_screen()
            b = {x.id: x for x in app.buttons}
            self.assertTrue(b["group:9"].sub.startswith("Needed"))
            self.assertNotIn("group:1", b)                        # only this family's groups
            app.act("sel:fam")
            self.assertTrue({"1", "2", "3", "9", "11"} <= app.selected)   # quick session ticks are kept
            self.assertNotIn("12", app.selected)
            app.act("sel:famnone")
            self.assertEqual(app.selected, {"1", "2", "3"})
            app.act("back")
            self.assertEqual((app.screen, app.family), ("groups", None))
        shipped = handrec.load_focus(os.path.join(HERE, "focus.json"))
        known = {g[0] for g in rs.GROUPS}
        self.assertTrue(shipped)                              # this release marks weak spots
        self.assertLessEqual(set(shipped), known)
        self.assertTrue(all(isinstance(v, str) and v for v in shipped.values()))


class CompressHolds(unittest.TestCase):
    def test_compressor_holds_for_the_whole_run(self):
        """C9: the encoder ran at 111% of a core between takes. Every phase of a run holds it, set down = full."""
        with tempfile.TemporaryDirectory() as td:
            os.environ["HANDREC_RUNTIME"] = td
            app = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                              settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                              tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            app.screen = "running"
            for ph in (None, "starting", "brief", "practice", "asking", "ready", "recording", "saving", "kept",
                       "paused", "stopask", "finished"):
                app.card_state = {"phase": ph} if ph else None
                self.assertEqual(app.compress_mode(), "hold", ph)
            app.screen, app.worn, app.compress_moved_t = "done", False, 0
            self.assertEqual(app.compress_mode(now=10 ** 6), "full")
            # Dec 23: 10 minutes was longer than the headset stays awake on the desk (it slept after about 6, nothing
            # was compressed). The hardware encoder starts after 60 s of a still, unworn headset; any movement or
            # "worn" holds it again (Dec 17: an encode while worn cost head tracking).
            self.assertEqual(app.compress_mode(now=30), "light")
            self.assertEqual(app.compress_mode(now=61), "full")
            app.compress_moved_t = 61           # picked up: paused at once
            self.assertEqual(app.compress_mode(now=62), "light")
            app.compress_moved_t = 0
            app.worn = True
            self.assertEqual(app.compress_mode(now=10 ** 6), "light")

    def test_waking_from_standby_is_not_a_pick_up(self):
        """Dec 23 (be59881): SteamVR left standby, the tracking restart sent "moving", the encoder paused, standby came
        back, and so on every 60 s. The pose jump after a wake does not pause it; a later move or "worn" does."""
        with tempfile.TemporaryDirectory() as td:
            os.environ["HANDREC_RUNTIME"] = td
            app = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                              settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                              tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            app.screen, app.worn, app.compress_t0 = "done", False, time.time() - 120
            self.assertEqual(app.compress_mode(), "full")
            for _ in range(3):                   # the loop: standby, wake, jump; never paused
                app.handle(["standby", "1"])
                app.handle(["standby", "0"])
                app.handle(["moving"])
                self.assertEqual(app.compress_mode(), "full")
            app.standby_exit_t = time.time() - 30
            app.handle(["moving"])                # a person moved it later: paused
            self.assertEqual(app.compress_mode(), "light")
            app.compress_moved_t = 0
            app.handle(["standby", "0"])
            app.handle(["worn", "1"])             # picked up and put on right at the wake: paused
            self.assertEqual(app.compress_mode(), "light")
            self.assertFalse([x for x in app.panel.sent if x.startswith("keepawake")])

    def test_after_the_hold_an_unused_headset_is_suspended_once(self):
        """Dec 23: after its refused suspend Steam counted itself asleep and did not try again."""
        class C:
            want = True

            def wants_awake(self):
                return self.want
        with tempfile.TemporaryDirectory() as td:
            os.environ["HANDREC_RUNTIME"] = td
            app = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                              settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                              tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            cmds, journal = [], {"out": "CSleepController: suspend imminent in 30s\n", "rc": 0}

            def run(cmd, **kw):
                cmds.append(cmd)
                if cmd[0] == "journalctl":
                    return handrec.compress.subprocess.CompletedProcess(cmd, journal["rc"], journal["out"], "")
                return handrec.compress.subprocess.CompletedProcess(cmd, 0, "", "")
            app.compressor, app.screen, app.worn, app.standby = C(), "done", False, True
            app.sleep_hold = handrec.compress.SleepHold(run=run, battery=lambda: (90, False), log=lambda m: None)
            suspends = lambda: [c for c in cmds if "suspend" in c]
            app.compress_sleep_tick(now=0)
            self.assertTrue(app.sleep_hold.held)
            app.compressor.want = False                     # done
            app.compress_sleep_tick(now=10)
            self.assertFalse(app.sleep_hold.held)
            app.compress_sleep_tick(now=10 + app.RESLEEP_AFTER_S - 1)
            self.assertEqual(suspends(), [])                # not yet
            app.compress_sleep_tick(now=10 + app.RESLEEP_AFTER_S)
            self.assertEqual(suspends(), [["systemctl", "--no-ask-password", "suspend"]])
            app.compress_sleep_tick(now=1000)
            self.assertEqual(len(suspends()), 1)            # once

            for case in ("worn", "moved", "awake", "run"):  # anybody there: never
                cmds.clear()
                app.worn, app.standby, app.screen, app.compress_moved_t = False, True, "done", -1e9
                app.compressor.want = True
                app.compress_sleep_tick(now=2000)
                app.compressor.want = False
                app.compress_sleep_tick(now=2010)
                if case == "worn":
                    app.worn = True
                elif case == "moved":
                    app.compress_moved_t = 2050
                elif case == "awake":
                    app.standby = False
                else:
                    app.screen = "running"
                app.compress_sleep_tick(now=2060)
                app.compress_sleep_tick(now=2010 + app.RESLEEP_AFTER_S + 1)
                self.assertEqual(suspends(), [], case)

            # the encode ended before Steam's timer: release only, Steam suspends as usual
            cmds.clear()
            app.worn, app.standby, app.screen, app.compress_moved_t = False, True, "done", -1e9
            journal["out"], journal["rc"] = "", 1
            app.compressor.want = True
            app.compress_sleep_tick(now=3000)
            app.compressor.want = False
            app.compress_sleep_tick(now=3010)
            app.compress_sleep_tick(now=3500)
            self.assertEqual(suspends(), [])
            self.assertFalse(app.sleep_hold.held)

    def test_set_down_counts_from_the_queue_start_too(self):
        """Dec 23: at an app start no head movement had been seen yet, so the waiting session started after 1 s."""
        with tempfile.TemporaryDirectory() as td:
            os.environ["HANDREC_RUNTIME"] = td
            app = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                              settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                              tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            app.screen, app.worn, app.compress_t0 = "done", False, 1000.0
            self.assertEqual(app.compress_mode(now=1001), "light")
            self.assertEqual(app.compress_mode(now=1061), "full")
            self.assertFalse([x for x in app.panel.sent if x.startswith("keepawake")])   # screens stay off: never raised


class Private(unittest.TestCase):
    def test_private_pictures_win_over_stand_ins(self):
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "poses"))
            src = os.path.join(ASSETS, "poses", "r_palm.rgb")
            if not os.path.exists(src):
                self.skipTest("no stand-in pictures built")
            with open(src, "rb") as f:
                data = f.read()
            with open(os.path.join(td, "poses", "r_palm.rgb"), "wb") as f:   # same size, all white
                f.write(data[:8] + b"\xff" * (len(data) - 8))
            a = handrec.Assets(ASSETS, td)
            self.assertEqual(a.pose("r_palm").data[:3], b"\xff\xff\xff")
            self.assertIsNotNone(a.pose("l_palm"))                        # falls back to the kit's stand-in
            self.assertIsNotNone(handrec.Assets(ASSETS, os.path.join(td, "none")).pose("r_palm"))


class Mode(unittest.TestCase):
    def test_mode_command_writes_the_shared_file(self):
        with tempfile.TemporaryDirectory() as td:
            kit = os.path.join(td, "kit")                     # the kit's layout: trolli-tab next to handrec/
            os.makedirs(kit)
            shutil.copy(os.path.join(HERE, "trolli-tab"), kit)
            os.symlink(HERE, os.path.join(kit, "handrec"))
            for f in ("record_poses.py", "record_shots.py", "headwatch.py", "findcheck.py", "lang.py", "lang_de.json"):    # as package.sh packs them
                os.symlink(os.path.join(REC, f), os.path.join(kit, f))
            env = dict(os.environ, TROLLI_MODE_FILE=os.path.join(td, "mode"), TROLLI_CONFIG=os.path.join(td, "cfg"))
            for name, want in (("gaze+touch", 3), ("hand", 0), ("touch", 2)):
                r = subprocess.run([os.path.join(kit, "trolli-tab"), "mode", name], env=env, capture_output=True,
                                   text=True, timeout=30)
                self.assertEqual(r.returncode, 0, r.stderr)
                data = open(os.path.join(td, "mode"), "rb").read()
                self.assertEqual(struct.unpack_from("<II", data, 0)[0], 0x314D5254)
                self.assertEqual(struct.unpack_from("<I", data, 8)[0], want)
            self.assertEqual(open(os.path.join(td, "cfg", "mode")).read().strip(), "touch")


class Place(unittest.TestCase):
    def test_named_rooms_and_light_is_two_questions(self):
        """Trolli, Dec 17: rooms by name (one tap for rooms used before, New room = type a short name), not numbers."""
        with tempfile.TemporaryDirectory() as td:
            st = handrec.Settings(os.path.join(td, "s.json"))
            st.set("room", 1)                                    # an old settings file: everything so far = bedroom
            panel = handrec.FakePanel()
            app = handrec.App(handrec.Assets(ASSETS), panel, td, voice=False, settings=st,
                              mode=handrec.FakeMode(), tracker_on=True)
            app.new_visit()
            app.person = "p1"
            app.go("place")
            self.assertEqual(app.place, "bedroom")
            self.assertEqual(app.room_name("room1"), "Bedroom")  # old session names
            click_id(app, "room:livingroom")
            self.assertEqual(app.place, "livingroom")
            self.assertIn("Living room", app.who())
            click_id(app, "room_new")
            self.assertTrue(any(x.startswith("keyboard room") for x in panel.sent))
            app.handle(["name", "room", "Kitchen", "table"])
            self.assertEqual(app.place, "kitchentable")
            self.assertEqual(st["rooms"][0], "Kitchen table")
            app.handle(["name", "room", "living", "ROOM"])      # typed again: the same room, not a second one
            self.assertEqual(app.place, "livingroom")
            self.assertEqual(len(st["rooms"]), 3)
            app.handle(["name", "room", "!!"])                   # nothing usable: nothing changes
            self.assertEqual((app.place, len(st["rooms"])), ("livingroom", 3))
            app.draw_screen()
            labels = {b.id: b.label for b in app.buttons}
            self.assertEqual(labels["room:kitchentable"], "Kitchen table")
            self.assertIn("room_new", labels)
            self.assertEqual(handrec.room_slug("Anna's flat_2"), "annasflat2")   # never a "_" in a session name
            st.set("rooms", ["Bedroom", "Living room", "Bedroom", "bed room"])     # as saved by 177b2c1 (Trolli, Dec 17)
            app.place = "room1"                                  # an old place: the recorder run saves it as Bedroom
            app.settings.set("rooms", [app.room_name(app.place)] + [r for r in app.rooms()
                                                                     if handrec.room_slug(r) != "bedroom"])
            self.assertEqual(app.rooms(), ["Bedroom", "Living room"])
            app.place = "bedroom"
            app.draw_screen()
            ids = [b.id for b in app.buttons if b.id.startswith("room:")]
            self.assertEqual(ids, ["room:bedroom", "room:livingroom"])       # each room once
            self.assertEqual(sum(b.kind == "on" for b in app.buttons if b.id.startswith("room:")), 1)
            for sun, lamps, want in (("yes", "yes", "S"), ("yes", "no", "A"), ("no", "yes", "C"), ("no", "no", "D")):
                click_id(app, "sun:" + sun)
                click_id(app, "lamps:" + lamps)
                self.assertEqual(app.light, want)
                self.assertIn(want, rs.LIGHTS)


class SelfTest(unittest.TestCase):
    def test_every_control_reacts_and_each_picture_is_a_new_file(self):
        with tempfile.TemporaryDirectory() as td:
            panel = handrec.FakePanel()
            app = handrec.App(handrec.Assets(ASSETS), panel, os.path.join(td, "shots"), voice=False,
                              settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                              tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: True)
            out = []
            self.assertEqual(handrec.self_test(app, say=out.append), [])
            self.assertGreater(len([x for x in out if x.startswith("ok")]), 50)
            pics = [c[5:] for c in panel.sent if c.startswith(("menu ", "card "))]
            self.assertEqual(len(pics), len(set(pics)))      # SteamVR shows a cached picture for a reused path
            left = [f for f in os.listdir(app.rt) if f.startswith("menu-")]
            self.assertLessEqual(len(left), 6)                # old pictures are cleaned up


class PanelNoTab(unittest.TestCase):
    """Dec 27: eye runs and record checks start the panel with --no-tab (no dashboard tab or thumbnail in SteamVR's
    menu); the menu keeps the tab."""

    def _argv_of(self, **kw):
        with tempfile.TemporaryDirectory() as td:
            exe = os.path.join(td, "fake-panel")
            out = os.path.join(td, "argv.txt")
            with open(exe, "w") as f:
                f.write("#!/bin/sh\necho \"$@\" > " + out + "\necho ready\nread x\n")
            os.chmod(exe, 0o755)
            panel = handrec.Panel(exe, "icon.png", 1024, 768, **kw)
            self.assertEqual(panel.events.get(timeout=5), ["ready"])
            panel.close()
            with open(out) as f:
                return f.read().split()

    def test_the_menu_panel_keeps_its_tab(self):
        self.assertEqual(self._argv_of(), ["1024", "768", "icon.png"])

    def test_no_tab_adds_the_flag_as_the_fourth_argument(self):
        self.assertEqual(self._argv_of(no_tab=True), ["1024", "768", "icon.png", "--no-tab"])

    def test_eye_and_record_runs_ask_for_no_tab(self):
        src = open(os.path.join(os.path.dirname(os.path.abspath(handrec.__file__)), "handrec.py")).read()
        for fn in ("def cmd_eyes", "def cmd_record"):
            body = src.split(fn, 1)[1].split("\ndef ", 1)[0]
            self.assertIn("no_tab=True", body, fn)
        run = src.split("def cmd_run", 1)[1].split("\ndef ", 1)[0]
        self.assertNotIn("no_tab", run)      # the menu app keeps its tab

    def test_panel_source_has_no_tab_and_worn_modes(self):
        cpp = open(os.path.join(os.path.dirname(os.path.abspath(handrec.__file__)), "panel", "handrec-panel.cpp")).read()
        self.assertIn('"--no-tab"', cpp)
        self.assertIn('"--worn"', cpp)
        self.assertIn("no_tab ? vr::VROverlayError_None : ov->CreateDashboardOverlay", cpp)


class SelfTestRealPanel(unittest.TestCase):
    def test_selftest_command_with_the_real_panel_class_and_a_stub_helper(self):
        """The on-device path: `handrec.py selftest` starts the helper process and talks to it over stdin/stdout."""
        with tempfile.TemporaryDirectory() as td:
            got = os.path.join(td, "got.txt")
            stub = os.path.join(td, "stub-panel")
            with open(stub, "w") as f:
                f.write("#!/usr/bin/env python3\nimport sys\nprint('ready', flush=True)\nprint('worn 1', flush=True)\n"
                        f"out = open({got!r}, 'w')\n"
                        "for line in sys.stdin:\n    out.write(line); out.flush()\n"
                        "    if line.strip() == 'quit':\n        break\nprint('bye', flush=True)\n")
            os.chmod(stub, 0o755)
            env = dict(os.environ, HANDREC_PANEL=stub, XDG_RUNTIME_DIR=td)
            r = subprocess.run([sys.executable, os.path.join(HERE, "handrec.py"), "selftest", "--open"], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
            self.assertIn("PASSED", r.stdout)
            lines = open(got).read().split("\n")
            self.assertEqual(lines[0], "open")
            menus = [x[5:] for x in lines if x.startswith("menu ")]
            self.assertGreater(len(menus), 50)
            self.assertEqual(len(menus), len(set(menus)))
            self.assertIn("quit", lines)


class Launcher(unittest.TestCase):
    def test_install_adds_and_uninstall_removes_the_program_entry(self):
        with tempfile.TemporaryDirectory() as td:
            kit = os.path.join(td, "kit")
            os.makedirs(os.path.join(kit, "handrec"))
            for f in ("trolli-tab", "install.sh", "uninstall.sh"):
                shutil.copy(os.path.join(HERE, f), kit)
            for f in ("start.sh", "handrec.py", "handrec-panel"):
                open(os.path.join(kit, "handrec", f), "w").write("#!/bin/sh\nexit 0\n")
            env = dict(os.environ, XDG_DATA_HOME=os.path.join(td, "data"), TROLLI_CONFIG=os.path.join(td, "cfg"),
                       PATH="/usr/bin:/bin")
            r = subprocess.run(["bash", os.path.join(kit, "install.sh")], env=env, capture_output=True, text=True,
                               timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            desk = os.path.join(td, "data", "applications", "trolli-tools.desktop")
            entry = open(desk).read()
            self.assertIn("Name=Trolli Tools", entry)
            self.assertIn(f'Exec="{kit}/trolli-tab" open', entry)
            self.assertIn(f"Icon={kit}/handrec/assets/icon.png", entry)
            r = subprocess.run(["bash", os.path.join(kit, "uninstall.sh")], env=env, capture_output=True, text=True,
                               timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(os.path.exists(desk))


class Storage(unittest.TestCase):
    def test_move_to_sd_verifies_and_waits_while_worn(self):
        with tempfile.TemporaryDirectory() as td:
            root, sd = os.path.join(td, "hs"), os.path.join(td, "sd")
            os.makedirs(sd)
            for name, fin in (("s1", True), ("s2", True), ("s3", False)):
                d = os.path.join(root, name, "ref")
                os.makedirs(d)
                open(os.path.join(d, "cam0.raw"), "wb").write(os.urandom(5000))
                json.dump(dict(finished="t") if fin else {}, open(os.path.join(root, name, "manifest.json"), "w"))
            worn = [True]
            m = handrec.Mover(root, sd, worn=lambda: worn[0])
            m.start()
            time.sleep(1.5)
            self.assertIn("worn", m.text)
            self.assertFalse(os.path.exists(os.path.join(sd, "hand-shots", "s1")))
            worn[0] = False
            m.join(timeout=30)
            self.assertTrue(m.finished)
            self.assertEqual(m.failed, [])
            self.assertEqual(sorted(os.listdir(os.path.join(sd, "hand-shots"))), ["s1", "s2"])
            self.assertEqual(sorted(os.listdir(root)), ["s3"])            # unfinished session stays

    def test_move_skips_busy_paths_and_this_visit(self):
        """The compressor's queue holds paths and this visit's sessions must stay for "Delete my recording" (M1)."""
        with tempfile.TemporaryDirectory() as td:
            root, sd = os.path.join(td, "hs"), os.path.join(td, "sd")
            os.makedirs(sd)
            for name in ("s1", "s2", "s3"):
                os.makedirs(os.path.join(root, name, "ref"))
                open(os.path.join(root, name, "ref", "cam0.raw"), "wb").write(b"x" * 100)
                json.dump(dict(finished="t"), open(os.path.join(root, name, "manifest.json"), "w"))
            m = handrec.Mover(root, sd, skip=[os.path.join(root, "s2"), os.path.join(root, "s3") + "/", None])
            m.start()
            m.join(timeout=30)
            self.assertEqual(os.listdir(os.path.join(sd, "hand-shots")), ["s1"])
            self.assertEqual(sorted(os.listdir(root)), ["s2", "s3"])


class VoiceRender(unittest.TestCase):
    def test_kokoro_and_every_sentence_listed(self):
        import http.server
        import make_voice
        got = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                got.append(body)
                wav = b"RIFF" + struct.pack("<I", 36) + b"WAVEfmt " + bytes(24) + b"data" + bytes(4)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav)))
                self.end_headers()
                self.wfile.write(wav)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as td:
                p = os.path.join(td, "a.wav")
                make_voice.kokoro(f"http://127.0.0.1:{srv.server_port}", "Right hand.", p, "bm_fable", 0.95)
                self.assertEqual(open(p, "rb").read()[:4], b"RIFF")
                self.assertEqual(got[0], {"text": "Right hand.", "voice": "bm_fable", "speed": 0.95})
        finally:
            srv.shutdown()
        allt = make_voice.all_texts()
        for t in texts.ALL + (rs.REF["text"], "Once more, please.", "Group done."):
            self.assertIn(t, allt)
        # every shot's own text is rendered; only a later part of a cut take (extra part > 1, it continues part 1)
        # may have none (make_voice leaves empty text out: Kokoro answers 400 to it). Dec 27: this class was hidden
        # by a second class named Voice and never ran; the old check failed on those 15 later parts.
        for s in rs.SHOTS:
            later = (s.get("extra") or {}).get("part", 1) > 1
            if not s["text"]:
                self.assertTrue(later, f"{s['id']} has no text but is not a later part of a cut take")
            else:
                self.assertIn(s["text"], allt, s["id"])
            for c in s.get("cues") or []:                        # and every timed cue in it
                self.assertIn(c["text"], allt, s["id"])



class Names(unittest.TestCase):
    """Trolli (Dec 16): "P" was unclear; people get names. Names stay in the settings, recordings keep the number."""

    def test_name_a_person(self):
        with tempfile.TemporaryDirectory() as td:
            os.environ["HANDREC_RUNTIME"] = td
            a = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                            settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                            tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            a.screen = "person"
            a.act("name_person")
            a.act("person:p1")
            self.assertIn("keyboard p1 ", a.panel.sent)
            self.assertEqual(a.screen, "person")
            a.handle(["name", "p1", "Trolli"])
            self.assertEqual(handrec.Settings(os.path.join(td, "s.json"))["names"], {"p1": "Trolli"})
            a.act("person:p1")
            self.assertEqual((a.person, a.screen), ("p1", "height"))     # asked once per person (Dec 20)
            self.addCleanup(handrec.ghost.set_arm_scale, 1.0)
            a.act("height:170")
            self.assertEqual((a.person, a.screen), ("p1", "place"))
            self.assertTrue(a.who().startswith("Trolli"))
            a.place = "room1"
            self.assertIn("p1", a.recorder_cmd("1", td, "c.json"))
            self.assertNotIn("Trolli", " ".join(a.recorder_cmd("1", td, "c.json")))
            # the consent text says a given name goes with the recording: Delete clears it (review S1, Dec 18)
            a.visit_sessions = []
            a.act("delete_yes")
            self.assertEqual(handrec.Settings(os.path.join(td, "s.json"))["names"], {})


BOTH_HANDS = {"left": "cameras", "right": "cameras"}


class MovingPose(unittest.TestCase):
    """A moving pose plays up to 5 pictures on the card (Trolli, Dec 16)."""

    def test_frames_play_in_turn(self):
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "poses"))
            for k, name in enumerate(["both_clap.rgb", "both_clap.1.rgb", "both_clap.2.rgb"]):
                with open(os.path.join(td, "poses", name), "wb") as f:
                    f.write(struct.pack("<II", 4, 4) + bytes([k * 80]) * 48)
            a = handrec.Assets(ASSETS, td)
            fr = a.pose_frames("both_clap")
            self.assertEqual([x.data[0] for x in fr], [0, 80, 160])
            self.assertEqual(len(a.pose_frames("r_palm")) <= 1, True)
            os.environ["HANDREC_RUNTIME"] = td
            app = handrec.App(a, handrec.FakePanel(), td, voice=False,
                              settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                              tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            st = dict(group="6", phase="ready", shot="both_clap", total=3, index=2, hands=BOTH_HANDS)
            app.gl = True           # GL pictures change in place: the frames play
            pics = {bytes(app.draw_card(st, None, now=t * handrec.App.FRAME_S).px) for t in range(3)}
            self.assertEqual(len(pics), 3)
            app.gl = False          # file pictures: one still picture (each change reloads the card: flicker)
            pics = {bytes(app.draw_card(st, None, now=t * handrec.App.FRAME_S).px) for t in range(3)}
            self.assertEqual(len(pics), 1)


class KeepAwakeCommand(unittest.TestCase):
    """handrec.py keepawake --raise N / --restore hand the panel helper the right flag (finder installs, Dec 18)."""

    def test_raise_and_restore(self):
        with tempfile.TemporaryDirectory() as td:
            exe, out = os.path.join(td, "panel"), os.path.join(td, "args")
            with open(exe, "w") as f:
                f.write(f"#!/bin/sh\necho \"$@\" >> {out}\n")
            os.chmod(exe, 0o755)
            env = dict(os.environ, HANDREC_PANEL=exe)
            for argv in (["--raise", "900"], ["--restore"]):
                r = subprocess.run([sys.executable, os.path.join(HERE, "handrec.py"), "keepawake", *argv], env=env,
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(open(out).read().split("\n")[:2], ["--keep-awake 900", "--restore-awake"])
            r = subprocess.run([sys.executable, os.path.join(HERE, "handrec.py"), "keepawake"], env=env,
                               capture_output=True, text=True, timeout=60)
            self.assertNotEqual(r.returncode, 0)            # one of the two is required

if __name__ == "__main__":
    unittest.main()


class Card(unittest.TestCase):
    """The floating card during a run (user, Dec 15 21:37: nothing was visible): explanation text, progress bar,
    status bar with a running clock, hand dots; never text running into the bar."""

    def app(self, td):
        os.environ["HANDREC_RUNTIME"] = td
        return handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                           settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                           tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)

    def state(self, sid, phase, cue=None, **kw):
        sh = next(s for s in rs.SHOTS if s["id"] == sid)
        g = next(k for k, _, _ in rs.GROUPS if sid in rs.group_ids(k, "p1"))
        ids = rs.group_ids(g, "p1")
        return dict(dict(group=g, phase=phase, shot=sid, total=len(ids), index=ids.index(sid) + 1, staged=True,
                         title=sh["title"], hands=sh["hands"], instruction=sh["text"], cue=cue,
                         cues=[c["text"] for c in sh["cues"]], says=len(sh["cues"]), part=sh["extra"].get("part"),
                         parts=sh["extra"].get("parts"), piece=rs.continues(sh), more=rs.more_follow(sh),
                         since=time.time() - 5,
                         targets=sh["targets"][cue] if cue is not None else sh.get("start_targets")), **kw)

    def gap_is_empty(self, cv):
        """The rows just above the status bar are background: no text ran into it."""
        by = theme.CARD_H - 120
        row = lambda y: bytes(cv.px[y * cv.w * 3:(y + 1) * cv.w * 3])  # noqa: E731
        bg = bytes(theme.BG) * cv.w
        return all(row(y) == bg for y in range(by - 6, by))

    def test_long_spoken_texts_stay_out_of_the_bar(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            for s in rs.SHOTS:
                if s.get("script") and s["text"]:
                    self.assertTrue(self.gap_is_empty(a.draw_card(self.state(s["id"], "ready") if s["id"] in
                                                                  rs.group_ids("1", "p1") else
                                                                  dict(phase="ready", shot=s["id"], staged=True,
                                                                       instruction=s["text"], total=5, index=2),
                                                                  (1, 1), now=time.time())), s["id"])
            self.assertTrue(self.gap_is_empty(a.draw_card(dict(group="1", phase="brief", shot="ref", total=7,
                                                               index=1, text=rs.BRIEF), (1, 1))))

    def test_progress_moves_forward_through_a_take(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            seq = [self.state("quick_palms_1", "ready")] + \
                [self.state("quick_palms_1", "recording", k) for k in range(len(shot_cues("quick_palms_1")))] + \
                [self.state("quick_palms_1", "saving", 6), self.state("quick_palms_2", "ready"),
                 self.state("quick_palms_2", "recording", 0)]
            runs = [a.progress(st)[0] for st in seq]
            self.assertEqual(runs, sorted(runs))
            self.assertGreater(runs[-1], runs[0])

    def test_between_pieces_says_hold_still_and_keeps_the_dots(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            st = self.state("quick_palms_2", "ready")
            self.assertEqual(set(st["targets"]), {"left", "right"})        # hands stay up: dots stay
            a.draw_card(st, (1, 1), now=time.time())
            self.assertTrue(a.draw_card(self.state("quick_palms_1", "saving", 6), (1, 1)))

    def test_standby_event_alone_does_not_alarm(self):
        """A SteamVR standby event while worn was a false alarm (Dec 15 run B): the card follows the recorder."""
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            a.screen, a.card_state, a.card_pos = "running", self.state("quick_palms_1", "recording", 2), (1, 1)
            a.handle(["standby", "1"])
            self.assertTrue(a.standby)
            seen = []
            a.draw_card = lambda st, pos, now=None: seen.append(st) or handrec.App.draw_card(a, st, pos, now)
            a.show_card(a.card_state, (1, 1))
            self.assertFalse(seen[-1].get("alert"))

    def test_head_tracking_card_and_ending(self):
        """Dec 17 (headwatch.py): head tracking broke mid-run. The card says so, the done screen says what to do,
        and the closing voice asks for a SteamVR restart."""
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            seen = []
            a.draw_card = lambda st, pos, now=None: seen.append(st) or handrec.App.draw_card(a, st, pos, now)
            st = dict(self.state("quick_palms_1", "recording", 2), phase="head_lost")
            a.show_card(st, (1, 1))
            self.assertTrue(self.gap_is_empty(handrec.App.draw_card(a, st, (1, 1), now=time.time())))
            a.person, a.place, a.results = "p1", "bedroom", {"1": (2, 4, "head tracking")}
            a.last_outcome = "head tracking"
            a.screen = "done"
            a.draw_screen()
            import inspect
            self.assertIn('"head tracking": "Stopped: SteamVR', inspect.getsource(handrec.App.screen_done))
            self.assertIn(texts.HEAD_RESTART, texts.ALL)
            self.assertIn(rs.HEAD_LOST, rs.PHRASES)

    def test_head_tracking_refusal_is_named(self):
        """The recorder refuses to start on a broken SteamVR (exit 4, no manifest): the app names it."""
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            a.person, a.place, a.position, a.light = "p1", "bedroom", "sitting", "C"
            open(os.path.join(td, "recorder.log"), "w").write(
                "x ERROR: head tracking: SteamVR's head tracking stopped working. Nothing recorded.\n")
            fake = os.path.join(td, "fake_rec.py")
            open(fake, "w").write("import sys\nprint('ERROR: head tracking: broken. Nothing recorded.', "
                                  "file=sys.stderr)\nsys.exit(4)\n")
            a.recorder_cmd = lambda g, out, cf: [sys.executable, fake]
            self.assertEqual(a.run_one("1", os.path.join(td, "out"), os.path.join(td, "c.json"), (1, 1)),
                             "head tracking")

    def test_dashboard_copy_only_while_open(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            st = self.state("quick_palms_1", "recording", 2)
            n = len(a.panel.sent)
            a.show_card(st, (1, 1))
            self.assertFalse(any(x.startswith("menu ") for x in a.panel.sent[n:]))
            a.screen, a.card_state, a.card_pos = "running", st, (1, 1)
            a.handle(["dashboard", "1"])
            self.assertTrue(any(x.startswith("menu ") for x in a.panel.sent[n:]))


    def test_badge_follows_the_words(self):
        two = {"left": "cameras", "right": "cameras"}
        B = handrec.App.badge
        self.assertEqual(B(two, ["Start with palms facing you."]), "PALMS")
        self.assertEqual(B(two, ["Start with palms facing you.", "Make a fist. Backs facing you."]), "FISTS")
        self.assertEqual(B(two, ["Palms facing you.", "Open your hands. Tap thumb and index finger together."]), "PINCH")
        self.assertIsNone(B(two, ["Both hands, palms facing each other, clap slowly."]))
        self.assertEqual(B({"right": "away"}, [""]), "BACK")
        self.assertIsNone(B({"right": "sideways"}, [""]))

    def test_one_bullet_form_and_no_title_repeat(self):
        self.assertEqual(handrec.App.bullets("Hold still."), ["Hold still"])
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            for sid in ("quick_palms_1", "quick_palms_2"):     # the title never changes inside a take
                st = self.state(sid, "kept")
                head = re.sub(r" \(\d+/\d+\)$", "", st["title"]).split(",")[0]
                a.draw_card(st, (1, 1))     # no "Keep your hands up" title any more
                self.assertNotIn("Keep your hands", head)

    def test_dots_never_hide_each_other(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            cv = handrec.Canvas(600, 600, theme.BG)
            a._dots = {}
            a.draw_view(cv, dict(hands={"left": "cameras", "right": "cameras"},
                                 targets={"left": (0.5, 0.5), "right": (0.5, 0.5)}), 0, 0, 500)
            px = cv.px
            count = lambda c: sum(1 for k in range(0, len(px), 3) if tuple(px[k:k + 3]) == tuple(c))  # noqa: E731
            self.assertGreater(count(theme.BLUE), 1500)     # most of a 54 px dot each
            self.assertGreater(count(theme.ACCENT), 1500)

    def test_endings_show_no_hand_guide(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            for ph in ("stopped", "finished"):
                cv = a.draw_card(self.state("quick_backs_1", ph, 2), (1, 1))
                self.assertFalse(any(tuple(cv.px[k:k + 3]) == tuple(theme.BLUE) for k in range(0, len(cv.px), 3)), ph)


def shot_cues(sid):
    return next(s for s in rs.SHOTS if s["id"] == sid)["cues"]


class Voice(unittest.TestCase):
    def test_everything_a_run_says_is_pre_rendered(self):
        sys.path.insert(0, os.path.dirname(HERE))
        import make_voice
        have = set(make_voice.all_texts())
        self.assertFalse([t for t in have if not t.strip()])          # Kokoro answers 400 to an empty sentence
        shots = {s["id"]: s for s in rs.SHOTS}
        for g, title, ids in rs.GROUPS:
            for person, pos in (("p1", "sitting"), ("p2", "sitting"), ("p1", "standing"), ("p2", "standing")):
                gids = rs.group_ids(g, person, pos)
                self.assertIn(texts.group_intro(g, title, len(rs.group_takes(g, pos)), texts.group_is_sweep(gids)),
                              have)
                for sid in gids:
                    s = shots[sid]
                    if s["text"]:
                        self.assertIn(s["text"], have, sid)
                    for t in rs.script_texts(s.get("script") or []):
                        self.assertIn(t, have, sid)
        for t in (texts.START, texts.ALL_DONE, texts.PAUSED, texts.BREAK, texts.STOPPED_DONE, *rs.BRIEF_LINES, rs.ANYTIME_HINT, rs.STOPPED_EARLY, rs.CAMERA_LOST,
                  rs.CAMERA_BACK, "Three.", "Two.", "One.", "Go.", "Check passed.", "Group done.",
                  "Once more, please."):
            self.assertIn(t, have)


class DoneScreen(unittest.TestCase):
    def test_nothing_recorded_says_so_and_why(self):
        with tempfile.TemporaryDirectory() as td:
            os.environ["HANDREC_RUNTIME"] = td
            a = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                            settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                            tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            a.person, a.results, a.last_outcome = "p0", {"6": (0, 6, "standby")}, "standby"
            a.screen = "done"
            a.show()
            self.assertEqual({b.id for b in a.buttons}, {"groups", "finish", "back", "quit_app"})   # nothing to delete


class TabClicks(unittest.TestCase):
    """Dec 16: under GL the tab's clicks landed mirrored and there was no way back or out."""

    def app(self, td):
        os.environ["HANDREC_RUNTIME"] = td
        return handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                           settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                           tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)

    def test_every_screen_has_back_and_close_or_stop(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            for s in ("home", "tracker_off", "settings", "person", "place", "consent", "groups", "done",
                      "confirm_delete", "storage", "running"):
                a.screen = s
                a.draw_screen()
                ids = {b.id for b in a.buttons}
                if s == "running":
                    self.assertIn("stop_run", ids)
                else:
                    self.assertIn("quit_app", ids, s)
                    self.assertEqual("back" in ids, s != "home", s)
                nav = [b for b in a.buttons if b.id in ("back", "quit_app", "stop_run")]
                for b in nav:                    # nothing else sits under the top-right controls
                    others = [o.id for o in a.buttons if o is not b and o.id not in ("back", "quit_app", "stop_run")
                              and o.x < b.x + b.w and b.x < o.x + o.w and o.y < b.y + b.h and b.y < o.y + o.h]
                    self.assertEqual(others, [], (s, b.id))

    def test_back_walks_up_and_close_quits(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            a.screen = "place"
            a.act("back")
            self.assertEqual(a.screen, "person")
            a.act("back")
            self.assertEqual(a.screen, "home")
            a.quit = False
            a.act("quit_app")
            self.assertTrue(a.quit)
            a.screen, a.stop_requested = "running", False
            a.act("stop_run")
            self.assertTrue(a.stop_requested)

    def test_click_lands_on_the_button_under_both_picture_paths(self):
        """The panel turns SteamVR's mouse y into a row from the top (panel_core click_y, also tested in C++);
        here the same rule, then the app's hit test: every button's centre lands on that button."""
        def click_y(mouse_y, h, flipped):          # mirror of panel_core.h
            return round(mouse_y) if flipped else round(h - mouse_y)
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            for s in ("home", "person", "settings", "groups"):
                a.screen = s
                a.draw_screen()
                for b in a.buttons:
                    cx, cy = b.x + b.w // 2, b.y + b.h // 2
                    for flipped in (False, True):
                        mouse_y = cy if flipped else theme.MENU_H - cy      # what SteamVR reports in each case
                        y = click_y(mouse_y, theme.MENU_H, flipped)
                        hits = [o.id for o in a.buttons if o.hit(cx, y)]
                        self.assertEqual(hits, [b.id], (s, b.id, flipped))


class Tilt(unittest.TestCase):
    """Pose pictures turned by the camera's real roll from the calibration, not a plain 180 (Dec 15: tilted ~45)."""

    def test_roll_from_cad_axes(self):
        import math
        import make_assets as m
        head = {"plus_x": [-1, 0, 0], "plus_z": [0, 0, -1]}            # up = head z x head x = +Y

        def calib(roll):
            a = math.radians(roll)
            x, y = [-1, 0, 0], [0, 1, 0]                               # upside down: picture down = world up
            cx = [x[i] * math.cos(a) + y[i] * math.sin(a) for i in range(3)]
            cy = [y[i] * math.cos(a) - x[i] * math.sin(a) for i in range(3)]
            return {"cad": {"__head": head, "cameras": [{"plus_x": cx, "plus_z": m._cross(cx, cy)}]},
                    "cameras": [{"sourceCamera": "slam_left"}]}
        self.assertEqual(abs(m.image_roll(calib(0), "slam_left")), 180)
        self.assertAlmostEqual(m.image_roll(calib(30), "slam_left"), 150, delta=0.2)
        self.assertAlmostEqual(m.image_roll(calib(-45), "slam_left"), -135, delta=0.2)
        self.assertIsNone(m.image_roll(calib(0), "slam_right"))
        self.assertIsNone(m.image_roll({}, "slam_left"))


class VoiceCache(unittest.TestCase):
    def test_second_build_asks_the_server_only_for_new_lines(self):
        import http.server
        hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                hits.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["text"])
                body = b"RIFF\0\0\0\0WAVEfmt " + b"\0" * 32
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as td:
                cmd = [sys.executable, os.path.join(os.path.dirname(HERE), "make_voice.py"), "--group", "6",
                       "--kokoro", f"http://127.0.0.1:{srv.server_port}", "--cache", os.path.join(td, "cache")]
                subprocess.run(cmd + ["--out", os.path.join(td, "a")], check=True, capture_output=True, timeout=120)
                first = len(hits)
                self.assertGreater(first, 5)
                self.assertNotIn("", hits)
                r = subprocess.run(cmd + ["--out", os.path.join(td, "b")], check=True, capture_output=True,
                                   text=True, timeout=120)
                self.assertEqual(len(hits), first)                         # all from the cache
                self.assertEqual(sorted(os.listdir(os.path.join(td, "a"))), sorted(os.listdir(os.path.join(td, "b"))))
                self.assertIn(f"{first} from the cache", r.stdout)
                idx = json.load(open(os.path.join(td, "cache", "index.json")))
                self.assertEqual(len(idx), first)
                self.assertTrue(all(e["text"] and e["engine"].startswith("kokoro|") and e["made"] for e in idx.values()))
                idx["stale.wav"] = dict(text="An old line nobody says any more.", engine="kokoro|x|1", made="then")
                json.dump(idx, open(os.path.join(td, "cache", "index.json"), "w"))
                open(os.path.join(td, "cache", "stale.wav"), "wb").write(b"RIFF")
                pr = subprocess.run(cmd + ["--prune"], check=True, capture_output=True, text=True, timeout=60)
                self.assertIn("stale.wav", pr.stdout)
                self.assertIn("nothing deleted", pr.stdout)
                self.assertTrue(os.path.exists(os.path.join(td, "cache", "stale.wav")))
        finally:
            srv.shutdown()


class Presence(unittest.TestCase):
    """Keep-awake must not leave the screens on for half an hour on a desk (burn-in): ask after 1 min without
    presence, stop and let the headset sleep after 2 min; presence back = carry on."""

    def app(self, td):
        os.environ["HANDREC_RUNTIME"] = td
        a = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                        settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                        tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
        a.awake, a.off_since, a.presence_alert, a.worn = True, None, None, True
        return a

    def test_nothing_shown_then_quiet_stop_after_5_min(self):
        """B3/B4: every presence card was read as a false standby alarm. Nothing is shown; 5 min without "worn" and
        without head movement stops the run."""
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            a.handle(["worn", "0"])
            self.assertFalse(a.presence_check(100.0))
            self.assertFalse(a.presence_check(200.0))
            self.assertFalse(a.presence_check(399.0))
            self.assertFalse(a.stop_requested)
            st = dict(group=1, phase="recording", shot="quick_palms_1", total=5, index=2)
            a.show_card(st)
            self.assertTrue(a.presence_check(401.0))
            self.assertTrue(a.stop_requested)
            self.assertIn("keepawake off", a.panel.sent)

    def test_worn_again_resets(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            a.handle(["worn", "0"])
            a.presence_check(0.0)
            a.handle(["worn", "1"])
            self.assertFalse(a.presence_check(290.0))
            a.handle(["worn", "0"])
            a.presence_check(300.0)
            self.assertFalse(a.presence_check(590.0))
            self.assertFalse(a.stop_requested)

    def test_no_keepawake_no_watch(self):
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            a.awake = False
            a.handle(["worn", "0"])
            self.assertFalse(a.presence_check(0.0))
            self.assertFalse(a.presence_check(500.0))

    def test_moving_head_counts_as_worn(self):
        """Dec 15 run B: SteamVR's "worn" dropped for over a minute while Trolli wore the headset and moved."""
        with tempfile.TemporaryDirectory() as td:
            a = self.app(td)
            a.handle(["worn", "0"])
            a.presence_check(0.0)
            for t in range(5, 700, 5):
                a.moved_t = float(t)
                a.presence_check(float(t))
            self.assertFalse(a.stop_requested)
            a.presence_check(710.0)
            a.presence_check(1011.0)                    # head still on a desk for 5 min: stopped
            self.assertTrue(a.stop_requested)


class CardSends(unittest.TestCase):
    """B2 (Dec 15): every card send blinked. The same picture is never sent twice."""

    def test_same_picture_not_sent(self):
        with tempfile.TemporaryDirectory() as td:
            os.environ["HANDREC_RUNTIME"] = td
            a = handrec.App(handrec.Assets(ASSETS), handrec.FakePanel(), td, voice=False,
                            settings=handrec.Settings(os.path.join(td, "s.json")), mode=handrec.FakeMode(),
                            tracker=lambda *_: None, tracker_on=True, is_installed=lambda t: False)
            st = dict(group=1, phase="starting", shot="ref", total=5, index=1)
            a.show_card(st)
            a.show_card(st)
            self.assertEqual(len([s for s in a.panel.sent if s.startswith("card ")]), 1)
            a.show_card(dict(st, index=2))
            self.assertEqual(len([s for s in a.panel.sent if s.startswith("card ")]), 2)


class SettingsOverride(unittest.TestCase):
    """B2 (Dec 15): `record --no-voice` was saved, so the next run had no sound."""

    def test_override_never_saved(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "s.json")
            s = handrec.Settings(p)
            s.override("voice", False)
            self.assertFalse(s["voice"])
            s.set("room", 3)
            self.assertTrue(json.load(open(p))["voice"])
            self.assertTrue(handrec.Settings(p)["voice"])
            s.set("voice", False)                       # a real choice in the menu is saved
            self.assertFalse(handrec.Settings(p)["voice"])


class SettingsNames(unittest.TestCase):
    """One folder, one prefix (Trolli, Dec 19; docs/SETTINGS.md): TT_ names win, old names and files still work."""

    def test_tt_names_first_old_still_read(self):
        from unittest import mock
        import gamemodes
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"TT_CONFIG": td}, clear=False):
                for k in ("HANDREC_CONFIG", "TT_HANDREC_CONFIG", "HANDREC_GAMES", "TT_HANDREC_GAMES"):
                    os.environ.pop(k, None)
                self.assertEqual(handrec.Settings().path, os.path.join(td, "handrec.json"))
                self.assertEqual(gamemodes.default_path(), os.path.join(td, "handrec-games.json"))
            with mock.patch.dict(os.environ, {"HANDREC_CONFIG": os.path.join(td, "old.json")}):
                os.environ.pop("TT_HANDREC_CONFIG", None)
                self.assertEqual(handrec.Settings().path, os.path.join(td, "old.json"))
                os.environ["TT_HANDREC_CONFIG"] = os.path.join(td, "new.json")
                self.assertEqual(handrec.Settings().path, os.path.join(td, "new.json"))

    def test_outbox_moves_once_from_the_old_place(self):
        from unittest import mock
        import compress
        with tempfile.TemporaryDirectory() as td:
            old = os.path.join(td, "handrec", "outbox")
            os.makedirs(old)
            open(os.path.join(old, "s1.json"), "w").write("{}")
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": td}):
                for k in ("TT_HANDREC_OUTBOX", "HANDREC_OUTBOX"):
                    os.environ.pop(k, None)
                new = compress.outbox_dir()
                self.assertEqual(new, os.path.join(td, "trolli-tools", "handrec", "outbox"))
                self.assertTrue(os.path.exists(os.path.join(new, "s1.json")))
                self.assertFalse(os.path.exists(old))
                self.assertEqual(compress.outbox_dir(), new)


class Kit(unittest.TestCase):
    def test_every_local_module_is_packed(self):
        """A module the app imports but package.sh leaves out crashes the tab on a clean kit (review.py, Dec 16)."""
        import ast
        pkg = open(os.path.join(HERE, "package.sh")).read()
        # every packed module, also lazy imports inside functions (Dec 19: ghost.py's "import anatomy" was missed)
        names = sorted(set(re.findall(r'"\$here"/(\w+\.py)', pkg)) - {"make_assets.py"})
        self.assertIn("ghost.py", names)
        for name in names:
            tree = ast.parse(open(os.path.join(HERE, name)).read())
            mods = {n.name.split(".")[0] for x in ast.walk(tree) if isinstance(x, ast.Import) for n in x.names}
            mods |= {x.module.split(".")[0] for x in ast.walk(tree) if isinstance(x, ast.ImportFrom) and x.module}
            for m in sorted(mods):
                if os.path.exists(os.path.join(HERE, m + ".py")):
                    self.assertIn(f'"$here"/{m}.py', pkg, f"{name} imports {m}")
                elif os.path.exists(os.path.join(os.path.dirname(HERE), m + ".py")):
                    self.assertIn(f'"$rec"/{m}.py', pkg, f"{name} imports {m}")


class EmptySession(unittest.TestCase):
    def test_has_frames(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for f in ("manifest.json", "status.json"):
                open(os.path.join(d, f), "w").write("{}")
            os.makedirs(os.path.join(d, "device"))
            self.assertFalse(handrec.has_frames(d))
            os.makedirs(os.path.join(d, "ref"))
            open(os.path.join(d, "ref", "frames.csv"), "w").write("x")
            self.assertTrue(handrec.has_frames(d))
