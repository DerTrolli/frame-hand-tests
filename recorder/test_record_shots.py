#!/usr/bin/env python3
"""record_shots.py: the checks on synthetic pictures, and a whole session against the fake camera feed."""
import io, json, os, queue, subprocess, sys, tempfile, time, types, unittest, zlib
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import record_shots as rs  # noqa: E402
from test_record_poses import FakeXR  # noqa: E402

W, H = 320, 240


def picture(base=60, blobs=()):
    img = bytearray([base]) * (W * H)
    for x0, y0, x1, y1, v in blobs:
        for y in range(y0, y1):
            img[y * W + x0:y * W + x1] = bytes([v]) * (x1 - x0)
    return bytes(img)


def grids(blobs_by_node, base=60):
    return rs.clip_grids({n: (W, H, [picture(base, b)]) for n, b in blobs_by_node.items()})


RIGHT, LEFT = [(200, 80, 280, 180, 200)], [(40, 80, 120, 180, 200)]
REF = grids({"0": [], "1": []})
TPL = {"right": rs.activity(grids({"0": RIGHT, "1": RIGHT}), REF), "left": rs.activity(grids({"0": LEFT, "1": LEFT}), REF)}
COUNTS = {"0": 300, "1": 450}


def shot(i):
    return next(s for s in rs.SHOTS if s["id"] == i)


def result(checks):
    return {c[0]: c[1] for c in checks}


class Checks(unittest.TestCase):
    def test_sheet_and_shots(self):
        ids = [s["id"] for s in rs.SHOTS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids[0], "ref")
        self.assertTrue(set(rs.FIRST_SET) <= set(ids))
        sheet = rs.sheet_markdown().splitlines()
        self.assertEqual(len(sheet), 2 + len(rs.LIGHTS))
        self.assertEqual(len({line.count("|") for line in sheet}), 1)

    def test_right_hand_passes(self):
        r = result(rs.check_shot(shot("r_back"), COUNTS, grids({"0": RIGHT, "1": RIGHT}), REF, TPL, 0, "C"))
        self.assertEqual(r, {"cameras": True, "infrared": None, "light": True, "hand seen": True, "side": True})

    def test_wrong_hand_is_flagged(self):
        r = result(rs.check_shot(shot("r_back"), COUNTS, grids({"0": LEFT, "1": LEFT}), REF, TPL, 0, "C"))
        self.assertIs(r["side"], False)

    def test_no_hand_is_flagged(self):
        r = result(rs.check_shot(shot("l_palm"), COUNTS, grids({"0": [], "1": []}), REF, TPL, 0, "C"))
        self.assertIs(r["hand seen"], False)

    def test_small_hand_is_flagged(self):
        tiny = [(200, 80, 215, 100, 200)]
        r = result(rs.check_shot(shot("r_palm"), COUNTS, grids({"0": tiny, "1": tiny}), REF, {}, 0, "C"))
        self.assertIs(r["hand seen"], False)

    def test_low_takes_never_fail_on_hand_size(self):
        """Lap and hanging hands are small and at the edge (research thread, Dec 16): information only."""
        for i in ("both_lap_rest_1", "both_hang"):
            r = result(rs.check_shot(shot(i), COUNTS, grids({"0": [], "1": []}), REF, TPL, 0, "C", seen={"0": 0.0}))
            self.assertIsNone(r["hand seen"], i)
        r = result(rs.check_shot(shot("stand_palms_1"), COUNTS, grids({"0": [], "1": []}), REF, TPL, 0, "C",
                                 seen={"0": 0.0}))
        self.assertIs(r["hand seen"], False)

    def test_hand_in_no_hands_shot(self):
        r = result(rs.check_shot(dict(rs.REF, id="none2"), COUNTS, grids({"0": RIGHT, "1": RIGHT}), REF, TPL, 0, "C"))
        self.assertIs(r["no hands"], False)

    def test_light_changed(self):
        r = result(rs.check_shot(shot("r_palm"), COUNTS, grids({"0": RIGHT, "1": RIGHT}, base=20), REF, TPL, 0, "C"))
        self.assertTrue(r.get("light") is False or r.get("view") is False)

    def test_infrared_expectation(self):
        for ir, light in ((0, "D"), (900, "D"), (900, "A"), (1279, "C")):    # information only (B3)
            self.assertIsNone(result(rs.check_shot(rs.REF, COUNTS, REF, None, {}, ir, light))["infrared"])

    def test_missing_camera(self):
        self.assertIs(result(rs.check_shot(rs.REF, {"0": 300, "1": 40}, REF, None, {}, None, "C"))["cameras"], False)
        self.assertIs(result(rs.check_shot(rs.REF, {"0": 180, "1": 270}, REF, None, {}, None, "C"))["cameras"], True)
        self.assertIs(result(rs.check_shot(rs.REF, {"0": 180, "1": 270}, REF, None, {}, None, "C", expect_cameras=4))["cameras"], False)

    def test_lit15_rate(self):
        """B3 (Dec 15): lit15 keeps 15 frames a second per camera by design; that is not a camera problem."""
        n = int(15 * rs.REF["seconds"])
        self.assertIs(result(rs.check_shot(rs.REF, {"0": n, "1": n}, REF, None, {}, None, "C"))["cameras"], False)
        self.assertIs(result(rs.check_shot(rs.REF, {"0": n, "1": n}, REF, None, {}, None, "C", min_fps=12))["cameras"], True)

    def test_preview_png(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "preview", "x.png")
            rs.write_preview(p, {"0": (W, H, [picture(60, RIGHT)]), "1": (W, H, [picture(60, LEFT)])})
            d = open(p, "rb").read()
            self.assertEqual(d[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(int.from_bytes(d[16:20], "big"), 2 * W // 4)
            self.assertEqual(int.from_bytes(d[20:24], "big"), H // 4)


    def test_zoom_centres_on_the_hand(self):
        with tempfile.TemporaryDirectory() as td:
            big = lambda blobs: bytes(bytearray(b"".join(  # noqa: E731
                bytes([200 if any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1 in blobs) else 60 for x in range(0, 960, 1)])
                for y in range(720))))
            blob = [(700, 100, 800, 220)]
            fr = {"0": (960, 720, [big(blob)])}
            ref = rs.clip_grids({"0": (960, 720, [big([])])})
            p = os.path.join(td, "preview", "z.png")
            self.assertTrue(rs.write_zoom(p, fr, rs.clip_grids(fr), ref))
            with open(p, "rb") as f:
                d = f.read()
            self.assertEqual((int.from_bytes(d[16:20], "big"), int.from_bytes(d[20:24], "big")), (448, 448))
            raw = zlib.decompress(d[d.index(b"IDAT") + 4:-16])
            bright = raw.count(bytes([200]))
            self.assertTrue(448 * 448 * 0.08 < bright < 448 * 448 * 0.6, bright)   # the blob fills a good part, not all
            self.assertFalse(rs.write_zoom(p + "2", fr, ref, ref))


class EndToEnd(unittest.TestCase):
    def test_session_with_send(self):
        with tempfile.TemporaryDirectory() as td:
            sock, out = os.path.join(td, "camtap.sock"), os.path.join(td, "s")
            fake = FakeXR(sock)
            fake.start()
            env = dict(os.environ, FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1", FHT_IR_LED=os.path.join(td, "none"))
            me = os.path.join(HERE, "record_shots.py")
            p = subprocess.Popen([sys.executable, me, "run", "--light", "C", "--only", "ref,r_palm,l_palm", "--out", out,
                                  "--quiet", "--no-stdin"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                for _ in range(100):
                    if os.path.exists(os.path.join(out, "status.json")):
                        break
                    time.sleep(0.1)

                def send(cmd):
                    r = subprocess.run([sys.executable, me, "send", cmd, "--session", out], capture_output=True, text=True, timeout=90)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    return r.stdout

                self.assertIn("ref", json.load(open(os.path.join(out, "status.json")))["text"])
                self.assertIn("does not fit", send("keep"))          # nothing recorded yet
                self.assertIn("keep or retake", send("go"))
                self.assertIn("r_palm", send("keep"))
                send("go")
                self.assertIn("r_palm", send("retake"))               # same shot again
                send("go")
                self.assertIn("l_palm", send("keep"))
                self.assertIn("All shots done", send("skip"))
                subprocess.run([sys.executable, me, "send", "quit", "--session", out, "--wait", "30"], capture_output=True)
                self.assertEqual(p.wait(timeout=60), 0)
            finally:
                fake.stop = True
                if p.poll() is None:
                    p.kill()
            man = json.load(open(os.path.join(out, "manifest.json")))
            self.assertEqual([x["id"] for x in man["poses"]], ["ref", "r_palm"])
            self.assertEqual(man["light"], "C")
            self.assertEqual(man["retakes"], 1)
            self.assertEqual(man["poses"][1]["extra"]["hands"], {"right": "cameras"})
            self.assertTrue(os.path.exists(os.path.join(out, "preview", "r_palm.png")))
            self.assertTrue(os.path.exists(os.path.join(out, "r_palm", "cam0.raw.z")))
            self.assertFalse(os.path.exists(os.path.join(out, "l_palm")))
            self.assertEqual([(x["id"], x["why"]) for x in man["rejected"]], [("r_palm", "retake")])
            self.assertTrue(os.path.exists(os.path.join(out, "rejected", "r_palm_take1", "cam0.raw.z")))
            self.assertEqual(json.load(open(os.path.join(out, "status.json")))["phase"], "ended")
            r = subprocess.run([sys.executable, me, "previews", "--session", out], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("r_palm:", r.stdout)

    def test_no_compress_keeps_raw(self):
        with tempfile.TemporaryDirectory() as td:
            sock, out = os.path.join(td, "camtap.sock"), os.path.join(td, "s")
            fake = FakeXR(sock)
            fake.start()
            env = dict(os.environ, FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1", FHT_IR_LED=os.path.join(td, "none"))
            me = os.path.join(HERE, "record_shots.py")
            p = subprocess.Popen([sys.executable, me, "run", "--light", "C", "--only", "ref", "--out", out, "--quiet",
                                  "--no-stdin", "--no-compress"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            try:
                for _ in range(100):
                    if os.path.exists(os.path.join(out, "status.json")):
                        break
                    time.sleep(0.1)
                for cmd in ("go", "keep"):
                    subprocess.run([sys.executable, me, "send", cmd, "--session", out], capture_output=True, timeout=90)
                subprocess.run([sys.executable, me, "send", "quit", "--session", out, "--wait", "30"], capture_output=True)
                self.assertEqual(p.wait(timeout=60), 0)
            finally:
                fake.stop = True
                if p.poll() is None:
                    p.kill()
            self.assertTrue(os.path.exists(os.path.join(out, "ref", "cam0.raw")))
            self.assertFalse(os.path.exists(os.path.join(out, "ref", "cam0.raw.z")))
            self.assertTrue(rs.clip_frames(os.path.join(out, "ref")))


class Busy(unittest.TestCase):
    def test_busy_apps_ignores_steamvr_and_counts_others(self):
        with tempfile.TemporaryDirectory() as td:
            ticks = {"1": ["vrcompositor", 0], "2": ["firefox", 0], "3": ["Isolated Web Co", 0], "4": ["sleepy", 0],
                     "5": ["XRServiceLoopTh", 0], "6": ["ffmpeg", 0],
                     "7": ["eyetracking", 0]}

            def write():
                for pid, (name, t) in ticks.items():
                    os.makedirs(os.path.join(td, pid), exist_ok=True)
                    rest = " ".join(["S"] + ["0"] * 10 + [str(t), "0"] + ["0"] * 30)
                    open(os.path.join(td, pid, "stat"), "w").write(f"{pid} ({name}) {rest}")
            write()
            open(os.path.join(td, "6", "cmdline"), "wb").write(b"ffmpeg\0-i\0/home/x/hand-shots/s1/cam0.raw\0")
            hz = os.sysconf("SC_CLK_TCK")

            def advance(_):
                ticks["1"][1] += hz          # 100% but SteamVR
                ticks["5"][1] += hz // 2     # SteamVR's XRService main thread name (Dec 15 dry run)
                ticks["2"][1] += hz // 2     # 50%
                ticks["3"][1] += hz // 4     # 25%
                ticks["4"][1] += 1           # ~1%
                ticks["6"][1] += hz          # our own compressor (C9 desk check: false busy warning)
                ticks["7"][1] += hz // 6     # SteamVR eye tracking ~15% (Dec 17: false busy warnings)
                write()
            got = dict(rs.busy_apps(1.0, 15.0, proc=td, sleep=advance))
            self.assertEqual(set(got), {"firefox", "Isolated Web Co"})
            self.assertEqual(got["firefox"], 50)
            # the default limit (Dec 20, Trolli: a YouTube tab at ~50 % is his normal): none of these
            for t in ticks.values():
                t[1] = 0
            write()
            got = dict(rs.busy_apps(1.0, proc=td, sleep=advance))
            self.assertEqual(set(got), set())


class Ready(unittest.TestCase):
    """--start hand: the countdown waits for the pose to be held up and still."""

    def session(self, pictures):
        class Recv:
            nodes = {0: {}, 1: {}}

            def __init__(self):
                self.k = 0

            def snapshot(self, node):
                img = pictures[min(self.k // 2, len(pictures) - 1)]
                self.k += 1
                return W, H, img
        with tempfile.TemporaryDirectory() as td:
            sess = rs.Session(td, "C", [shot("r_palm")], Recv(), None, {}, quiet=True)
            sess.ref = REF
            sess.watch = ["0", "1"]
            t = [0.0]
            r = sess.wait_ready(shot("r_palm"), sleep=lambda d: t.__setitem__(0, t[0] + d), clock=lambda: t[0])
            return r, t[0]

    def test_starts_when_the_hand_is_held_still(self):
        none, hand = picture(), picture(60, RIGHT)
        r, waited = self.session([none] * 6 + [hand] * 10)
        self.assertEqual(r, "ready")
        self.assertTrue(1.5 <= waited <= 3.0, waited)

    def test_moving_hand_does_not_start(self):
        a, b = picture(60, RIGHT), picture(60, LEFT)
        r, waited = self.session([a, b] * 200)
        self.assertEqual(r, "timeout")
        self.assertGreaterEqual(waited, rs.READY_TIMEOUT_S)



class VoiceCommands(unittest.TestCase):
    """Say yes to start a take (Trolli, B3). Fake recognizer and audio: no Vosk, no microphone."""

    def listener(self, phrases):
        import io
        import voicecmd
        chunks = iter(phrases)
        lis = voicecmd.Listener(recognizer=lambda d: next(chunks, None), audio=io.BytesIO(b"x" * 4000 * len(phrases)))
        return lis

    def test_pick(self):
        import voicecmd
        self.assertEqual(voicecmd.pick("[unk] yes"), "yes")
        self.assertIsNone(voicecmd.pick("[unk]"))
        self.assertIsNone(voicecmd.pick(""))

    def test_words_only_count_while_asking_and_not_while_speaking(self):
        import voicecmd
        lis = voicecmd.Listener(recognizer=lambda d: None, audio=None)
        lis.open = False
        lis.heard.put("yes")
        lis.ask()                                  # old words are dropped
        self.assertIsNone(lis.wait(0.01))
        lis.speaking(True)
        self.assertGreater(lis.quiet_until, 1e12)
        lis.speaking(False)
        self.assertLess(lis.quiet_until, time.monotonic() + 1.0)

    def test_own_prompt_never_counts(self):
        """Our "Ready? Say yes" must not start the take: words heard while we speak are dropped, then a clean start."""
        import voicecmd
        resets = []
        said = iter([None, "yes", None, None, "yes"])         # "yes" twice: once in our prompt, once from the person

        class Audio:
            n = 0
            def read(self, k):
                Audio.n += 1
                if Audio.n == 3:
                    lis.quiet_until = 0.0                     # our sentence ended
                return b"x" if Audio.n <= 5 else b""
        lis = voicecmd.Listener(recognizer=lambda d: next(said, None), audio=Audio())
        lis.reset = lambda: resets.append(1)
        lis.ask()
        lis.speaking(True)
        lis._run()
        self.assertEqual(len(resets), 1)
        self.assertEqual(lis.wait(0.01), "yes")
        self.assertIsNone(lis.wait(0.01))                     # only the person's one

    def test_next_skips_the_intro_only_while_it_runs(self):
        """Trolli, Dec 17: "next" was not accepted during the brief. It counts at any time while on_next is set (the
        brief and practice), from a finished phrase or a clear partial, and not at all otherwise."""
        import voicecmd
        skips = []
        lis = voicecmd.Listener(recognizer=lambda d: None, audio=None)
        lis.inject("next")                          # no brief running: an ordinary word, nobody asked
        self.assertEqual(skips, [])
        lis.on_next = lambda: skips.append(1)
        lis.speaking(True)                          # our voice plays: still counts
        self.assertEqual(lis.clear_word("next", ""), "next")
        lis.inject("next")
        self.assertEqual(skips, [1])
        lis.on_next = None
        self.assertIsNone(lis.clear_word("next", ""))

    def test_next_during_the_brief_skips_brief_and_practice(self):
        sess = rs.Session(tempfile.mkdtemp(), "C", [shot("r_palm")], None, None, {}, quiet=True)
        said = []
        sess.status = lambda *a, **k: None
        sess.silent = said.append

        class Lis:
            on_stop = on_pause = on_next = None
        rs.wire_voice(sess, Lis(), queue.Queue())
        sess.phase = "practice"
        sess.on_skip()
        self.assertTrue(sess.skip_intro)
        t0 = time.time()
        self.assertTrue(sess.practice())
        self.assertLess(time.time() - t0, 0.5)
        self.assertEqual(said, [])                  # not one practice line after "next"
        sess.phase = "asking"
        sess.skip_intro = False
        sess.on_skip()                              # a take's "next" is not for the intro
        self.assertFalse(sess.skip_intro)

    def test_next_is_heard_while_the_brief_plays(self):
        """Dec 17 on the headset: "next" said ~20 times during the brief was ignored, because the brief said "beep
        means next" and our own sentence blocked every any-time word. Now only the words a sentence says wait."""
        import voicecmd
        self.assertNotIn("next", rs.spoken_commands(rs.BRIEF_MAIN))
        for line in [*rs.BRIEF_LINES, rs.ANYTIME_HINT] + [p[0] for p in rs.PRACTICE]:
            skips = []

            class Audio:
                n = 0
                def read(self, k):
                    Audio.n += 1
                    return b"x" if Audio.n <= 2 else b""
            lis = voicecmd.Listener(recognizer=lambda d: ("next", ""), audio=Audio())
            lis.on_next = lambda: skips.append(1)
            lis.speaking(True, guard=rs.spoken_commands(line))
            lis._run()
            self.assertTrue(skips, line)
        lis = voicecmd.Listener(recognizer=lambda d: ("next", ""), audio=io.BytesIO(b"x" * 8000))
        skips = []
        lis.on_next = lambda: skips.append(1)
        lis.speaking(True, guard=rs.spoken_commands(rs.SKIP_HINT))     # our own "say next": not the person
        lis._run()
        self.assertEqual(skips, [])

    def test_german_voice_never_stops_itself(self):
        """Trolli, Dec 19: with German, the app's own voice was heard as "stopp" during the brief every time. While a
        German line plays (and a short tail), stop and pause wait; "weiter" (next) still skips the brief."""
        import voicecmd
        old = os.environ.get("HANDREC_LANG")
        os.environ["HANDREC_LANG"] = "de"
        try:
            sess = rs.Session(tempfile.mkdtemp(), "C", [shot("r_palm")], None, None, {}, quiet=True)
            got = []

            class Lis:
                def speaking(self, on, guard=False):
                    got.append((on, guard))
            sess.listener = Lis()
            orig = rs.rp.speak
            rs.rp.speak = lambda text: None
            try:
                sess.speak(rs.BRIEF_MAIN)
            finally:
                rs.rp.speak = orig
            self.assertTrue(got and {"stop", "pause"} <= set(got[0][1]) and "next" not in got[0][1], got)
            for word, want in (("stopp", []), ("weiter", [1])):
                hits = []
                lis = voicecmd.Listener(recognizer=lambda d, w=word: (w, ""), audio=io.BytesIO(b"x" * 4000))
                lis.on_stop = lis.on_pause = lambda: hits.append(1)
                lis.on_next = lambda: hits.append(1)
                lis.speaking(True, guard=got[0][1])
                lis._run()
                self.assertEqual(hits, want, word)
            lis = voicecmd.Listener(recognizer=lambda d: ("stopp", ""), audio=io.BytesIO(b""))
            lis.speaking(True, guard=got[0][1])
            lis.speaking(False, guard=got[0][1])
            self.assertGreater(lis.guard_until - time.monotonic(), voicecmd.ECHO_S)    # the tail is longer
        finally:
            if old is None:
                os.environ.pop("HANDREC_LANG", None)
            else:
                os.environ["HANDREC_LANG"] = old

    def test_brief_skipped_by_next_from_the_fifo_and_the_voice_comes_back(self):
        """Dec 17: after "next" skipped the practice, no voice line played for the rest of the run (the skip used
        stop's mute). A simulated brief with "next" written to HANDREC_HEAR_FIFO; later prompts must not be muted."""
        import contextlib
        import voicecmd
        td = tempfile.mkdtemp()
        fifo = os.path.join(td, "hear")
        os.environ["HANDREC_HEAR_FIFO"] = fifo
        try:
            lis = voicecmd.Listener()
            self.assertIsNone(lis.start())
            sess = rs.Session(td, "C", [shot("r_palm")], None, None, {}, quiet=False)
            sess.status = lambda *a, **k: None
            rs.wire_voice(sess, lis, queue.Queue())
            orig = rs.rp.speak
            said = []

            def speak(text):
                said.append(text)
                if text == rs.BRIEF_LINES[0]:           # the person says "next" while the brief plays
                    with open(fifo, "w") as f:
                        f.write("next\n")
                    t0 = time.time()
                    while not sess.skip_intro and time.time() - t0 < 5:
                        time.sleep(0.02)
                return orig(text)
            rs.rp.speak = speak
            err = io.StringIO()
            try:
                with contextlib.redirect_stderr(err):
                    rs.run_brief(sess)
                    sess.speak("Hands behind you, out of view. Say yes when you're ready.")
            finally:
                rs.rp.speak = orig
                lis.stop_ev.set()
            log = err.getvalue()
            self.assertTrue(sess.skip_intro, log)
            self.assertIn("heard: next", log)
            self.assertNotIn(rs.ANYTIME_HINT, said)             # the rest of the brief is skipped
            self.assertNotIn(rs.BRIEF_LINES[1], said)
            self.assertFalse(any(p[0] in said for p in rs.PRACTICE))   # and the practice
            self.assertIn("say: Hands behind you, out of view", log)
            self.assertNotIn("(muted)", log)                  # every later line is really spoken
            self.assertIsNone(lis.on_next)                    # "next" is an ordinary word again
        finally:
            os.environ.pop("HANDREC_HEAR_FIFO", None)
            rs.rp.unmute()

    def test_stop_works_any_time(self):
        """B5: "stop" was ignored while the voice played. It counts at any time, also from a partial phrase."""
        import voicecmd
        stops = []

        class Audio:
            n = 0
            def read(self, k):
                Audio.n += 1
                return b"x" if Audio.n <= 2 * voicecmd.Listener.PARTIAL_RUN else b""
        lis = voicecmd.Listener(recognizer=lambda d: (None, "stop"), audio=Audio())
        lis.on_stop = lambda: stops.append(1)
        lis.speaking(True)                 # our voice plays, nobody asked: "stop" still counts
        lis._run()
        self.assertEqual(len(stops), 1)    # a clear "stop" (half a second of partials) counts once per word
        self.assertTrue(lis.heard.empty())

    def test_session_asks_and_acts(self):
        class Lis:
            def __init__(self, words):
                self.words = list(words)
            def ask(self):
                pass
            def close_ask(self):
                pass
            def speaking(self, on):
                pass
            def wait(self, timeout):
                return self.words.pop(0) if self.words else None
        s = object.__new__(rs.Session)
        s.shots, s.i, s.manifest, s.quiet, s.abort = [dict(id="a", text="x")], 0, {}, True, False
        s.status = lambda *a, **k: None
        s.speak = lambda t: True
        s.ASK_WAIT_S = 0.0
        for words, want in ((["yes"], "go"), ([None, "next"], "next"), (["stop"], "stop"), ([], "stop"),
                            (["again"], "again")):
            s.listener = Lis(words)
            self.assertEqual(s.ask_ready(), want)


class IrLogTest(unittest.TestCase):
    """Trolli, Dec 19: the headset's IR light switches on and off by itself in dim window light. The LED's sysfs
    brightness never shows it (1279 all day); XRService's journal lines do, so ir.csv and ir_light come from those."""

    LINES = [  # journalctl -o json, as XRService writes them (Dec 19 probe)
        dict(MESSAGE="SLAMConsole: [IREmitters] IR emitters mode changed to Auto", __REALTIME_TIMESTAMP="1000",
             __MONOTONIC_TIMESTAMP="1", _BOOT_ID="old"),
        dict(MESSAGE="SLAMConsole: [IREmitters] IR Emitters Turned On", __REALTIME_TIMESTAMP="2000",
             __MONOTONIC_TIMESTAMP="10000000", _BOOT_ID="b"),
        dict(MESSAGE="something else", __REALTIME_TIMESTAMP="2500", __MONOTONIC_TIMESTAMP="15000000", _BOOT_ID="b"),
        dict(MESSAGE="SLAMConsole: [IREmitters] IR Emitters Turned Off", __REALTIME_TIMESTAMP="3000",
             __MONOTONIC_TIMESTAMP="20000000", _BOOT_ID="b"),
        dict(MESSAGE="SLAMConsole: [IREmitters] IR Emitters Turned On", __REALTIME_TIMESTAMP="4000",
             __MONOTONIC_TIMESTAMP="26000000", _BOOT_ID="b"),
    ]

    def fake_run(self, rc=0, err="", grep_ok=True):
        calls = []

        def run(args, **kw):
            calls.append(args)
            if "--grep" in args and not grep_ok:
                return types.SimpleNamespace(returncode=1, stdout="", stderr="Compiled without pattern matching support (grep)")
            return types.SimpleNamespace(returncode=rc, stdout="\n".join(json.dumps(l) for l in self.LINES), stderr=err)
        return run, calls

    def test_journal_lines_and_boots(self):
        run, calls = self.fake_run()
        with mock.patch.object(rs, "boot_id", return_value="b"):
            ev = rs.ir_journal(100, 200, run=run)
        self.assertEqual(ev, [(1000, None, "mode Auto"), (2000, 10000000, "on"), (3000, 20000000, "off"),
                              (4000, 26000000, "on")])
        self.assertIn("SYSLOG_IDENTIFIER=XRService", calls[0])
        self.assertIn("@100", calls[0])
        run, calls = self.fake_run(grep_ok=False)        # journalctl without pcre2: filter here instead
        with mock.patch.object(rs, "boot_id", return_value="b"):
            self.assertEqual(len(rs.ir_journal(100, 200, run=run)), 4)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("--grep", calls[1])
        run, _ = self.fake_run(rc=1, err="Failed to open journal: permission denied")
        self.assertIsNone(rs.ir_journal(100, 200, run=run))

    def test_spans_per_take(self):
        ev = [(2000, 10_000_000, "on"), (3000, 20_000_000, "off"), (4000, 26_000_000, "on")]
        s = 1_000_000_000
        self.assertEqual(rs.ir_spans(ev, 12 * s, 18 * s), dict(at_start="on", on_s=6.0, off_s=0.0, changes=0))
        self.assertEqual(rs.ir_spans(ev, 15 * s, 30 * s), dict(at_start="on", on_s=9.0, off_s=6.0, changes=2))
        self.assertEqual(rs.ir_spans(ev, 21 * s, 24 * s), dict(at_start="off", on_s=0.0, off_s=3.0, changes=0))
        self.assertIsNone(rs.ir_spans(ev, 1 * s, 5 * s))      # nothing known before or in the take

    def test_close_writes_csv_and_manifest(self):
        td = tempfile.mkdtemp()
        ev = [(1000, None, "mode Auto"), (2000, 10_000_000, "on"), (3000, 20_000_000, "off")]
        log = rs.IrLog(td, journal=lambda a, b: ev, clock=lambda: 50_000).start()
        man = dict(poses=[dict(id="a", start_timestamp_ns=12 * 10**9, end_timestamp_ns=22 * 10**9), dict(id="b")],
                   rejected=[dict(id="c", start_timestamp_ns=21 * 10**9, end_timestamp_ns=23 * 10**9)])
        self.assertEqual(log.close(man, now=60_000), 2)
        rows = open(os.path.join(td, "ir.csv")).read().splitlines()
        self.assertEqual(rows, ["monotonic_ns,realtime_us,ir_light", ",1000,mode Auto", "10000000000,2000,on",
                                "20000000000,3000,off"])
        self.assertEqual(man["poses"][0]["ir_light"], dict(at_start="on", on_s=8.0, off_s=2.0, changes=1))
        self.assertNotIn("ir_light", man["poses"][1])
        self.assertEqual(man["rejected"][0]["ir_light"]["off_s"], 2.0)
        td3 = tempfile.mkdtemp()                              # backfill of an old session from a journal export
        json.dump(dict(poses=[dict(id="a", start_timestamp_ns=12 * 10**9, end_timestamp_ns=22 * 10**9)]),
                  open(os.path.join(td3, "manifest.json"), "w"))
        jf = os.path.join(td3, "j.json")
        open(jf, "w").write("\n".join(json.dumps(l) for l in self.LINES))
        import ir_backfill
        with mock.patch("sys.stdout", io.StringIO()):
            ir_backfill.main(["--journal", jf, td3])
        got = json.load(open(os.path.join(td3, "manifest.json")))["poses"][0]["ir_light"]
        self.assertEqual(got, dict(at_start="on", on_s=8.0, off_s=2.0, changes=1))
        td2 = tempfile.mkdtemp()                              # no journal (PC, tests): no file, manifest untouched
        self.assertIsNone(rs.IrLog(td2, journal=lambda a, b: None).close(dict(poses=[])))
        self.assertFalse(os.path.exists(os.path.join(td2, "ir.csv")))

if __name__ == "__main__":
    unittest.main()


class Pieces(unittest.TestCase):
    """Takes are cut into pieces, one file each (user, Dec 15 21:45 CET): short files, a pause in the writing."""

    def test_every_staged_clip_is_short(self):
        for s in rs.SHOTS:
            if s.get("script"):
                self.assertLessEqual(rs.real_seconds(s["script"]), rs.PIECE_MAX_S, s["id"])

    def test_pieces_chain_and_only_the_first_has_the_hands_in_start(self):
        for tid, ids in rs.PARTS.items():
            ss = [shot(i) for i in ids]
            self.assertFalse(rs.continues(ss[0]), tid)
            first = rs.script_texts(ss[0]["script"])[0]
            self.assertTrue("hand in" in first or first.endswith("Hold still."), tid)   # lap/belly/hang starts too
            self.assertTrue(ss[0]["text"], tid)                      # the setup is said before piece 1
            for a, b in zip(ss, ss[1:]):
                if rs.needs_rest(a):        # after a tiring part: hands down, rest, start again first hand alone
                    self.assertFalse(rs.continues(b), b["id"])
                    self.assertFalse(rs.more_follow(a), a["id"])
                    self.assertTrue(b["text"].startswith("Next part."), b["id"])
                    self.assertIn("hand in", rs.script_texts(b["script"])[0], b["id"])
                    self.assertIn("count", [x[0] for x in b["script"]])
                    continue
                self.assertEqual(b["extra"]["continues"], a["id"])
                self.assertTrue(rs.more_follow(a), a["id"])
                self.assertEqual(b["text"], "")                       # later pieces start at once
                self.assertNotIn("count", [x[0] for x in b["script"]])
                self.assertEqual(b["start_targets"], a["targets"][-1])  # the dots start where the hands are
            self.assertFalse(rs.more_follow(ss[-1]))

    def test_group_ids_expand_pieces(self):
        ids = rs.group_ids("1", "p1")
        self.assertEqual(ids[0], "ref")
        self.assertIn("quick_palms_1", ids)
        self.assertIn("quick_palms_2", ids)
        self.assertLess(ids.index("quick_palms_1"), ids.index("quick_palms_2"))
        self.assertIn("both_cross_left_first_1", rs.group_ids("3", "p2"))   # even person: left first

    def test_two_hand_targets_name_both_hands_after_the_start(self):
        s = shot("quick_palms_1")
        self.assertEqual(set(s["targets"][0]), {"right"})
        self.assertEqual(set(s["targets"][1]), {"left", "right"})


class B7Feedback(unittest.TestCase):
    def test_crossing_uncrosses_before_the_other_hand_goes_on_top(self):
        for tid in ("both_cross_right_first", "both_cross_left_first"):
          tops = []
          for sid in rs.PARTS[tid]:
            sh = next(s for s in rs.SHOTS if s["id"] == sid)
            texts = [c["text"] for c in sh["cues"]]
            self.assertFalse(any("switch" in t.lower() or "lower" in t.lower() for t in texts), sid)
            self.assertTrue(rs.needs_rest(sh), sid)                  # crossing is tiring: a rest follows
            for t, tg in zip(texts, sh["targets"]):
                if "higher" in t:
                    top = min(tg, key=lambda h: tg[h][1])
                    self.assertIn(top.capitalize() + " hand higher", t)
                    self.assertTrue(tg[top][0] > 0.5 if top == "left" else tg[top][0] < 0.5)   # on the other side
                    tops.append(top)
                    self.assertIn("Uncross", texts[texts.index(t) + 1])
          self.assertEqual(len(set(tops)), 2, tid)        # each hand on top

    def test_dot_size_follows_distance(self):
        sh = {s["id"]: s for s in rs.SHOTS}
        far = sh["quick_palms_2"]["targets"][0]
        self.assertTrue(all(v[2] < 1 for v in far.values()))
        near = [tg for c, tg in zip(sh["both_top_near_2"]["cues"], sh["both_top_near_2"]["targets"])
                if "close to your face" in c["text"].lower()][0]
        self.assertGreaterEqual(max(v[2] for v in near.values()), 2.0)
        back = [tg for c, tg in zip(sh["both_sweep_beyond_1"]["cues"], sh["both_sweep_beyond_1"]["targets"])
                if "forearm away" in c["text"].lower() and "back" in c["text"].lower()][0]
        self.assertTrue(all(len(v) == 2 for v in back.values()))     # normal distance = plain (x, y)


class CameraLoss(unittest.TestCase):
    """Dec 15: SteamVR standby switched the cameras off and the run went on without a word."""

    class Recv:
        def __init__(self):
            import threading
            self.closed = threading.Event()
            self.last_frame_t = time.monotonic()
            self.img = picture(60)
            self.recent = {0: [0], 1: [0]}

        def snapshot(self, node):
            return W, H, self.img

    def session(self, recv):
        td = tempfile.mkdtemp()
        sess = rs.Session(td, "C", [shot("quick_palms_1"), shot("quick_palms_2"), shot("quick_backs_1")], recv, None,
                          {}, quiet=True)
        sess.watch = ["0", "1"]
        return sess

    def test_frames_stop(self):
        recv = self.Recv()
        sess = self.session(recv)
        self.assertIsNone(sess.cams_problem())
        recv.last_frame_t = time.monotonic() - 5
        self.assertEqual(sess.cams_problem(), "no frames")

    def test_black_frames_are_no_alarm(self):
        """B4 (Dec 16): the "dark" check raised camera alarms while the cameras streamed; only missing frames count."""
        recv = self.Recv()
        recv.img = bytes(W * H)
        sess = self.session(recv)
        for _ in range(5):
            self.assertIsNone(sess.cams_problem())

    def test_wait_says_it_and_skips_the_rest_of_a_cut_take(self):
        recv = self.Recv()
        sess = self.session(recv)
        sess.i = 1                                  # lost during the second piece of a take
        recv.last_frame_t = time.monotonic() - 5
        said = []
        sess.say = said.append

        def sleep(_):
            recv.last_frame_t = time.monotonic()    # the cameras come back
        self.assertTrue(sess.wait_cameras(limit=5, sleep=sleep))
        self.assertEqual(said[0], rs.CAMERA_LOST)
        self.assertEqual(said[-1], rs.CAMERA_BACK)
        self.assertEqual(sess.shots[sess.i]["id"], "quick_backs_1")
        self.assertEqual(sess.manifest["skipped"], [dict(id="quick_palms_2", why="camera")])
        st = json.load(open(os.path.join(sess.sdir, "status.json")))
        self.assertEqual(st["phase"], "camera_lost")

    def test_gives_up(self):
        recv = self.Recv()
        sess = self.session(recv)
        recv.last_frame_t = time.monotonic() - 5
        sess.say = lambda t: None
        self.assertFalse(sess.wait_cameras(limit=0.2, sleep=lambda d: time.sleep(0.05)))
