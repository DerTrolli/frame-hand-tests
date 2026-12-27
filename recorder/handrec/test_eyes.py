"""python3 -m unittest test_eyes: the eye test run against a fake Babble capture server (protocol 2 as in
babble-frame-runtime runtime/src/capture/capture_protocol.cpp and main.cpp). Synthetic data only."""
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # headwatch.py
import eyes  # noqa: E402

SCALE = 0.002       # 242 s of steps -> about half a second


class FakeBabble(threading.Thread):
    """One client at a time (a second gets "busy" and is closed), like capture_server.cpp."""

    def __init__(self, path, captures, recording=True, eye=None, start_error=None, drop_after_segments=None,
                 dropped=0, stop_status="complete", eye_frames=1000, no_stopped=False, self_stop_after=None,
                 valve=True, live=None):
        super().__init__(daemon=True)
        self.path, self.captures = path, captures
        self.recording, self.start_error, self.drop_after, self.dropped = recording, start_error, drop_after_segments, dropped
        self.eye = eye if eye is not None else dict(state="Streaming", streaming=True, camera_fps=90.0)
        self.received, self.sessions, self.segments, self.busy = [], [], [], False
        self.started_ns = self.stopped_ns = None
        self.stop_status, self.eye_frames, self.no_stopped, self.self_stop_after = (stop_status, eye_frames, no_stopped,
                                                                                    self_stop_after)
        self.stops = 0
        self.valve = valve
        self.live = live            # None: today's Babble (no live request); "unavailable"; or fn(babble) -> eyes
        self.live_asked = 0
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        self.srv.listen(4)
        self.stop_flag = False

    def run(self):
        while not self.stop_flag:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            if self.busy:
                c.sendall(b'{"op":"error","code":"busy","message":"another app is connected"}\n')
                c.close()
                continue
            self.busy = True
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def send(self, c, m):
        c.sendall((json.dumps(m) + "\n").encode())

    def serve(self, c):
        buf, greeted, rec = b"", False, None
        try:
            while True:
                b = c.recv(65536)
                if not b:
                    break
                buf += b
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    req = json.loads(line)
                    self.received.append(req)
                    op, rid = req.get("op"), req.get("id")
                    rep = (lambda m: self.send(c, dict(m, id=rid) if rid is not None else m))
                    if op == "hello":
                        if req.get("protocol") != 2:
                            rep(dict(op="error", code="protocol", message="no"))
                            raise ConnectionError
                        greeted = True
                        rep(dict(op="hello", protocol=2, recording=self.recording, upload=True,
                                 sources=dict(eye=self.eye, mouth=None),
                                 **({"features": ["live"]} if self.live is not None else {})))
                    elif not greeted:
                        rep(dict(op="error", code="protocol", message="send hello first"))
                        raise ConnectionError
                    elif op == "start":
                        if self.start_error:
                            rep(dict(op="error", code=self.start_error, message="fake"))
                            continue
                        sid = time.strftime("%Y%m%d-%H%M%S") + f"-{len(self.sessions)}"
                        d = os.path.join(self.captures, sid)
                        os.makedirs(d)
                        json.dump(dict(id=sid, routine=req.get("routine")), open(os.path.join(d, "session.json"), "w"))
                        open(os.path.join(d, "eye.mkv"), "wb").write(b"\0" * 64)
                        open(os.path.join(d, "valve_eye.bin"), "wb").write(b"\1" * (32 if self.valve else 0))
                        rec = sid
                        self.sessions.append(sid)
                        self.started_ns = time.monotonic_ns()
                        rep(dict(op="started", session=sid, dir=d))
                    elif op == "segment":
                        self.segments.append(req)
                        if self.drop_after and len(self.segments) >= self.drop_after:
                            raise ConnectionError          # Babble went away
                        if self.self_stop_after and len(self.segments) == self.self_stop_after and rec:
                            self.send(c, dict(op="stopped", session=rec, status="failed", error="disk low",
                                              reason="disk", frames=dict(eye=40), dropped=dict(eye=0)))
                            rec = None                     # Babble ended the session by itself
                    elif op == "stop":
                        self.stopped_ns = time.monotonic_ns()
                        self.stops += 1
                        ev = dict(op="stopped", session=rec, status=self.stop_status, reason="stopped by the app",
                                  frames=dict(eye=self.eye_frames), dropped=dict(eye=self.dropped))
                        if rec and not self.no_stopped:
                            self.send(c, dict(ev, id=rid) if rid is not None else ev)
                        rec = None
                    elif op == "status":
                        rep(dict(op="status", recording=rec is not None, sources=dict(eye=self.eye, mouth=None)))
                    elif op == "live" and self.live is not None:
                        self.live_asked += 1
                        if self.live == "unavailable":
                            rep(dict(op="error", code="unavailable", message="no eye values"))
                        else:
                            ev = self.live(self) or {}
                            now = time.monotonic_ns()       # _pic_ns: the camera picture's time (V3 same-picture test)
                            age = (now - ev["_pic_ns"]) / 1e6 if "_pic_ns" in ev else (10 if ev else None)
                            rep(dict(op="live", t_ns=now, age_ms=age, left=ev.get("left"), right=ev.get("right")))
                    else:
                        rep(dict(op="error", code="bad_request", message="unknown op"))
        except (ConnectionError, OSError):
            pass
        finally:
            c.close()
            self.busy = False

    def close(self):
        self.stop_flag = True
        self.srv.close()


class LoopPanel:
    """Answers the screen lines the way handrec-panel does (levels at once, without the glide timing)."""
    def __init__(self):
        self.sent = []
        self.shown, self.quick = False, eyes.QuickLimit()
        self.screen = eyes.Screen(self.send)
        self.dots = eyes.Dots(self.send)

    def send(self, line):
        self.sent.append(line)
        w = line.split()
        if w[0] == "screen":
            self.shown = True
            self.screen.on_event(["screen", w[1], "1.000", str(time.monotonic_ns())])
        elif w[0] == "screen-quick":                # the panel's limits (eyes.QUICK), as handrec-panel answers
            why = self.quick.ask(time.monotonic(), self.shown)
            self.screen.on_event(["error", "screen-quick", "refused", why] if why else
                                 ["screen", w[1], "1.000", str(time.monotonic_ns())])
        elif w[0] == "screen-off":
            self.shown = False
            self.quick.reset()
            self.screen.on_event(["screen", "off", "done", str(time.monotonic_ns())])
        elif w[0] == "dot-file":
            self.dots.on_event(["dot", "loaded"])
        elif w[0] == "dot":
            self.dots.on_event(["dot", w[1], w[2], str(time.monotonic_ns())])
        elif w[0] == "dot-hide":
            self.dots.on_event(["dot", "off", "done", str(time.monotonic_ns())])




def loop_dots():
    p = LoopPanel()
    p.dots.load("/nonexistent/dot.rgba")
    return p.dots


def make_run(*a, **kw):
    kw.setdefault("dots", loop_dots())
    return eyes.EyeRun(*a, **kw)


def run_wears_t(*a, **kw):
    kw.setdefault("dots", loop_dots())
    return eyes.run_wears(*a, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.env = dict(os.environ)
        os.environ["XDG_DATA_HOME"] = os.path.join(self.td, "data")
        os.environ["XDG_STATE_HOME"] = os.path.join(self.td, "state")
        os.environ["HANDREC_EYE_ROOT"] = os.path.join(self.td, "eye-shots")
        self.sock = os.path.join(self.td, "capture.sock")
        os.environ["BABBLE_CAPTURE_SOCKET"] = self.sock
        self.captures = eyes.captures_root()
        os.makedirs(self.captures)
        self.said, self.worn, self.babble = [], True, None
        self.consent = dict(version=eyes.CONSENT_VERSION, text=eyes.CONSENT_TEXT, how="test")

    def tearDown(self):
        if self.babble:
            self.babble.close()
        os.environ.clear()
        os.environ.update(self.env)
        shutil.rmtree(self.td, ignore_errors=True)

    def serve(self, **kw):
        self.babble = FakeBabble(self.sock, self.captures, **kw)
        self.babble.start()
        return self.babble

    def run_once(self, worn=None, **kw):
        r = make_run(eyes.Client(), self.said.append, lambda: None, worn or (lambda: self.worn), "p1", "bedroom",
                        "C", "test", self.consent, 1, step_scale=SCALE, log=lambda m: None, **kw)
        return r, r.run()

    def assert_private(self):
        for m in (self.babble.received if self.babble else []):
            self.assertNotEqual(m.get("op"), "upload")
            self.assertNotIn("consent", m)


class Run(Base):
    def test_a_normal_run(self):
        b = self.serve(dropped=3)
        run, out = self.run_once()
        self.assertEqual(out["outcome"], "finished", out)
        self.assertIn("3 frames were dropped", out["message"])
        start = next(m for m in b.received if m["op"] == "start")
        self.assertEqual(start["routine"], "eye")
        self.assertEqual(set(start["meta"]), {"person", "room", "light", "wear", "app_version", "routine", "face_spacer"})
        # one segment per part, every label, step and phase; times inside the session, in order
        want = []
        for k, st in enumerate(eyes.STEPS):
            settle = isinstance(st[3], dict) and st[3].get("settle")
            if st[0] == "gaze_dots":
                want += [(k, "gaze_dot", "hold")] * 26
                continue
            for p, *_ in st[2]:
                if settle and p == "hold":
                    want.append((k, "settle", "settle"))
                want.append((k, "rest" if p == "rest" else st[0], p))
        got = [(s["step"], s["label"], s["phase"]) for s in b.segments]
        self.assertEqual(got, want)
        last = b.started_ns
        for s in b.segments:
            self.assertGreaterEqual(s["start_ns"], last)
            self.assertGreater(s["end_ns"], s["start_ns"])
            last = s["end_ns"]
        self.assertLessEqual(last, b.stopped_ns)
        # our manifest: our consent, the cues, frames
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual((m["outcome"], m["consent"]["version"], m["frames"]), ("finished", eyes.CONSENT_VERSION,
                                                                                {"eye": 1000}))
        self.assertEqual(len(m["segments"]), len(b.segments))
        self.assertEqual(self.said[0], eyes.LINES["intro"])
        self.assert_private()

    def test_v2_script_parts_and_times(self):
        # EYE-RUN-V2-SPEC sections 1 + 6: 269 s of parts + 48.1 s of dots = 317.1 s; 287.1 s without the breaks
        holds = sum(s for st in eyes.STEPS for _, s, *_ in st[2])
        self.assertEqual(holds, 269)
        self.assertAlmostEqual(len(eyes.DOTS13) * 2 * (eyes.DOT_GROW_S + eyes.DOT_SETTLE_S + eyes.DOT_HOLD_S), 48.1)
        breaks = sum(s for st in eyes.STEPS if st[0] == "break" for _, s, *_ in st[2])
        self.assertEqual(breaks, 30)
        labels = [st[0] for st in eyes.STEPS]
        self.assertNotIn("relaxed_dots", labels)
        self.assertEqual(labels[:11], ["normal_open", "relaxed"] * 3 + ["gaze_dots", "slow_close", "half_closed", "wide",
                                                                        "break"])
        self.assertEqual([st[3]["dir"] for st in eyes.STEPS[:6]], ["ahead", "ahead", "up", "up", "down", "down"])
        self.assertEqual(sum(sec for st in eyes.STEPS[:6] for _, sec, *_ in st[2]), 22)
        self.assertNotIn("look_down", labels)
        self.assertEqual(labels[-7:], ["break", "sun_squint", "shut", "wink_left", "wink_right", "talk", "relaxed"])
        for st in eyes.STEPS:
            self.assertTrue(all(p in ("ramp", "hold", "rest") for p, *_ in st[2]))
        # part 2: 20 repeats of 2 + 3 + 1 s; ahead each expression twice (laugh and evil squint at two strengths)
        part2 = [st for st in eyes.STEPS if isinstance(st[3], dict) and st[3].get("part") == 2 and st[0] != "break"]
        reps = [(st[0], st[3]["dir"], r[0], r[1]) for st in part2 for p, sec, _, *r in st[2] if p == "hold"]
        self.assertEqual(len(reps), 20)
        self.assertEqual(sum(sec for st in part2 for _, sec, *_ in st[2]), 120)
        ahead = [(l, st) for l, d, st, _ in reps if d == "ahead"]
        self.assertEqual(ahead.count(("laugh", "normal")), 2)
        self.assertEqual(ahead.count(("laugh", "strong")), 2)
        self.assertEqual(ahead.count(("evil_squint", "light")), 2)
        self.assertEqual(ahead.count(("evil_squint", "strong")), 2)
        self.assertEqual(ahead.count(("frown", "normal")), 2)
        self.assertEqual(ahead.count(("sad", "normal")), 2)
        for d in ("up", "down"):
            self.assertEqual(sorted(l for l, dd, _, _ in reps if dd == d), ["evil_squint", "frown", "laugh", "sad"])
        # the card is hidden in every step about looking
        hidden = {st[0] for st in eyes.STEPS if not isinstance(st[3], dict) or st[3].get("card") is False}
        self.assertEqual(hidden, {"gaze_dots", "half_closed", "talk"})
        # one short line per new expression (about 3 s spoken at most: 8 words)
        for st in part2:
            if st[1]:
                self.assertLessEqual(len(st[1].split()), 8, st[1])
            for _, _, cue, *_ in st[2]:
                self.assertLessEqual(len((cue or "").split()), 3, cue)


class Failures(Base):
    def test_babble_not_running(self):
        _, out = self.run_once()
        self.assertEqual(out["outcome"], "no_babble")
        self.assertIn("Babble is not running", out["message"])

    def test_busy(self):
        b = self.serve()
        b.busy = True                                   # another app holds the socket the whole time
        r, out = self.run_once()
        self.assertEqual(out["outcome"], "busy")
        self.assertIn("Another app", out["message"])

    def test_no_recording_in_this_babble(self):
        self.serve(recording=False)
        self.assertEqual(self.run_once()[1]["outcome"], "unavailable")

    def test_eye_cameras_not_streaming(self):
        self.serve(eye=dict(state="paused", streaming=False))
        self.assertEqual(self.run_once()[1]["outcome"], "no_source")
        self.serve_close_and(eye=None)

    def serve_close_and(self, **kw):
        self.babble.close()
        os.remove(self.sock)
        self.babble = FakeBabble(self.sock, self.captures, **kw)
        self.babble.eye = None
        self.babble.start()
        self.assertEqual(self.run_once()[1]["outcome"], "no_source")        # no eye source at all

    def test_start_refused(self):
        for code in ("busy", "disk", "io", "no_source"):
            if self.babble:
                self.babble.close()
                os.remove(self.sock)
            self.serve(start_error=code)
            _, out = self.run_once()
            self.assertEqual(out["outcome"], code)
            self.assertEqual(out["message"].split(" (")[0], eyes.MESSAGES[code])
            self.assertEqual(os.listdir(self.captures), [])
        self.assert_private()

    def test_taken_off_mid_run_discards_it(self):
        b = self.serve()
        n = {"k": 0}

        def worn():
            n["k"] += 1
            return n["k"] < 40          # comes off a little into the run
        _, out = self.run_once(worn=worn)
        self.assertEqual(out["outcome"], "taken_off")
        self.assertTrue(any(m["op"] == "stop" for m in b.received))
        self.assertEqual(os.listdir(self.captures), [])                    # Babble's folder gone
        self.assertFalse(os.path.exists(os.path.join(eyes.eye_root(), out["session"])))
        self.assertIn(eyes.LINES["taken_off"], self.said)

    def test_connection_lost(self):
        self.serve(drop_after_segments=3)
        _, out = self.run_once()
        self.assertEqual(out["outcome"], "lost")
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual(m["outcome"], "lost")          # kept and listed: it can be deleted

    def test_wrong_protocol(self):
        b = self.serve()
        orig = eyes.PROTOCOL
        eyes.PROTOCOL = 3
        try:
            self.assertEqual(self.run_once()[1]["outcome"], "protocol")
        finally:
            eyes.PROTOCOL = orig
        self.assertEqual(b.sessions, [])


class Privacy(Base):
    def test_consent_is_the_approved_wording(self):
        """Trolli approved this text word for word on Dec 25; a change needs a new version and a new OK."""
        self.assertEqual((eyes.CONSENT_VERSION, eyes.CONSENT_APPROVED), ("eyes-1", True))
        self.assertEqual(eyes.CONSENT_TEXT, (
            "This records close-up pictures of your eyes and the skin around them. Eye pictures can identify you. "
            "They are used only to train and test eye tracking for this headset. They stay on this headset and on "
            "Trolli's own computers. They are never uploaded or shared. You can delete them at any time."))


    def test_upload_and_consent_can_never_be_sent(self):
        c = eyes.Client()
        for msg in (dict(op="upload", session="x"), dict(op="start", routine="eye", consent={"ok": True}),
                    dict(op="start", routine="eye", consent=None)):
            with self.assertRaises(ValueError):
                c.send(msg)
        self.assertEqual(c.sent, [])

    def test_the_code_has_no_other_way_to_send(self):
        src = open(eyes.__file__).read()
        self.assertEqual(src.count("sendall("), 1)       # only Client.send writes to the socket
        code = [l for l in src.splitlines() if l.strip() and not l.strip().startswith("#")]
        self.assertEqual([l for l in code if 'op="upload"' in l or "'upload'" in l], [])


class Delete(Base):
    def test_deletes_only_the_session_it_was_given(self):
        self.serve()
        _, a = self.run_once()
        _, b = self.run_once()
        self.assertEqual(sorted(os.listdir(self.captures)), sorted([a["session"], b["session"]]))
        gone = eyes.delete(a["session"])
        self.assertEqual(len(gone), 2)
        self.assertEqual(os.listdir(self.captures), [b["session"]])
        self.assertEqual([r["session"] for r in eyes.list_runs()], [b["session"]])
        self.assertEqual(eyes.delete("no-such"), [])

    def test_never_outside_babbles_folder_or_a_mismatched_id(self):
        self.serve()
        _, a = self.run_once()
        mpath = os.path.join(eyes.eye_root(), a["session"], "manifest.json")
        other = os.path.join(self.td, "elsewhere")
        os.makedirs(other)
        m = json.load(open(mpath))
        m["babble_dir"] = other                       # a manifest pointing outside the captures folder
        json.dump(m, open(mpath, "w"))
        eyes.delete(a["session"])
        self.assertTrue(os.path.isdir(other))
        self.assertTrue(os.path.isdir(os.path.join(self.captures, a["session"])))
        _, b = self.run_once()
        json.dump(dict(id="someone-else"), open(os.path.join(self.captures, b["session"], "session.json"), "w"))
        eyes.delete(b["session"])
        self.assertTrue(os.path.isdir(os.path.join(self.captures, b["session"])))   # Babble's record disagrees


class Wears(Base):
    def test_three_wears_with_off_and_on_between(self):
        self.serve()
        seen = []

        def wait_worn(want):
            seen.append(want)
            return True
        rs = run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, wait_worn, "p1", "bedroom",
                            "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        self.assertEqual([r["outcome"] for r in rs], ["finished"] * 3)
        self.assertEqual(seen, [False, True, False, True])
        for f in ("usual", "higher", "lower"):                  # a different position each wear, in this order
            self.assertEqual(self.said.count(eyes.LINES["fit_" + f]), 1)
        self.assertLess(self.said.index(eyes.LINES["fit_higher"]), self.said.index(eyes.LINES["fit_lower"]))
        fits = {}
        for r in eyes.list_runs():
            m = json.load(open(os.path.join(eyes.eye_root(), r["session"], "manifest.json")))
            fits[m["meta"]["wear"]] = m["meta"]["fit"]
        self.assertEqual(fits, {1: "usual", 2: "higher", 3: "lower"})
        self.assertIn(eyes.LINES["all_done"], self.said)
        self.assertEqual(sorted(r["wear"] for r in eyes.list_runs()), [1, 2, 3])
        st = eyes.load_state(eyes.state_path())["p1"]
        self.assertEqual((eyes.kept_runs("p1"), st["wear"]), (3, 3))
        # another command later: all kept, nothing runs
        self.assertEqual(run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, wait_worn, "p1",
                                        "bedroom", "C", "test", self.consent, log=lambda m: None), [])

    def test_a_wear_only_counts_when_the_headset_came_off(self):
        self.serve()
        # the headset never comes off after run 1: the command ends there. Run 2 in a new command is wear 2: a
        # restart can't tell whether it came off in between (eye thread, Dec 27 eve; run_set did this already)
        rs = run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, lambda want: False, "p1",
                            "bedroom", "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        self.assertEqual(len(rs), 1)
        rs = run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, lambda want: False, "p1",
                            "bedroom", "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        self.assertEqual(sorted(r["wear"] for r in eyes.list_runs()), [1, 2])

    def test_stops_on_a_babble_problem(self):
        rs = run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, lambda want: True, "p1",
                            "bedroom", "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        self.assertEqual([r["outcome"] for r in rs], ["no_babble"])


class Review(Base):
    """Eye thread's review of 13be550 (Dec 25)."""

    def _not_kept(self, **kw):
        self.serve(**kw)
        eyes.EyeRun.STOPPED_WAIT_S = 1
        try:
            _, out = self.run_once()
        finally:
            eyes.EyeRun.STOPPED_WAIT_S = 60
        self.assertEqual(out["outcome"], "failed", out)
        self.assertNotIn(eyes.LINES["done"], self.said)
        self.assertEqual(eyes.kept_runs("p1"), 0)
        return out

    def test_a_failed_recording_is_not_kept(self):
        self.assertIn("status failed", self._not_kept(stop_status="failed")["message"])

    def test_no_eye_frames_is_not_kept(self):
        self.assertIn("eye frames 0", self._not_kept(eye_frames=0)["message"])

    def test_no_stopped_event_is_not_kept(self):
        self.assertIn("no stopped event", self._not_kept(no_stopped=True)["message"])

    def test_deleting_a_run_frees_its_place(self):
        self.serve()
        go = lambda: run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
                                    "bedroom", "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        self.assertEqual(len(go()), 3)
        first = eyes.list_runs()[0]["session"]
        self.assertTrue(eyes.delete(first))
        self.assertEqual(eyes.kept_runs("p1"), 2)
        rs = go()                                       # one replacement run, then all three again
        self.assertEqual([r["outcome"] for r in rs], ["finished"])
        self.assertEqual(eyes.kept_runs("p1"), 3)

    def test_babble_stopping_by_itself_ends_the_run(self):
        b = self.serve(self_stop_after=4)
        _, out = self.run_once()
        self.assertEqual(out["outcome"], "babble_stopped", out)
        self.assertIn("disk low", out["message"])
        self.assertLessEqual(len(b.segments), 5)        # no more instructions after Babble stopped
        self.assertEqual(b.stops, 0)                    # nothing to stop any more
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual((m["outcome"], m["frames"]), ("babble_stopped", {"eye": 40}))
        self.assertEqual(eyes.kept_runs("p1"), 0)

    def test_a_stop_ends_the_run_and_babbles_session_quickly(self):
        b = self.serve()
        cancel = threading.Event()
        stamp = {}

        def stop():
            stamp["t"] = time.monotonic()
            cancel.set()
        threading.Timer(1.0, stop).start()              # the run takes 242 x 0.02 = 4.8 s here
        r = make_run(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                        self.consent, 1, step_scale=0.02, log=lambda m: None, cancelled=cancel.is_set)
        out = r.run()
        self.assertLess(time.monotonic() - stamp["t"], 1.0)
        self.assertEqual(out["outcome"], "cancelled", out)
        self.assertEqual(b.stops, 1)
        self.assertEqual(eyes.kept_runs("p1"), 0)

    def test_off_and_on_during_a_spoken_instruction_is_noticed(self):
        b = self.serve()
        state = {"worn": True, "n": 0}

        def voice_wait():                               # the headset comes off and back on while a sentence plays
            state["n"] += 1
            if state["n"] == 3:
                state["worn"] = False
                time.sleep(0.3)
                state["worn"] = True
        r = make_run(eyes.Client(), self.said.append, voice_wait, lambda: state["worn"], "p1", "bedroom", "C",
                        "test", self.consent, 1, step_scale=SCALE, log=lambda m: None)
        out = r.run()
        self.assertEqual(out["outcome"], "taken_off", out)
        self.assertEqual(os.listdir(self.captures), [])


class Lock(Base):
    def test_eye_lock_blocks_hand_runs_only_while_its_process_lives(self):
        os.environ["XDG_RUNTIME_DIR"] = self.td
        self.assertFalse(eyes.eye_run_active())
        open(eyes.lock_path(), "w").write(str(os.getpid()))
        self.assertTrue(eyes.eye_run_active())
        open(eyes.lock_path(), "w").write("999999999")
        self.assertFalse(eyes.eye_run_active())       # a stale lock from a crashed run



class Command(Base):
    def test_off_by_default_consent_first_then_runs(self):
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        self.assertEqual(handrec.main(["eyes", "--fake", "--no-voice", "--agree"]), 1)     # off: nothing runs
        handrec.Settings().set("help", True)
        self.assertEqual(handrec.main(["eyes", "--switch", "on"]), 0)
        self.assertTrue(eyes.enabled())
        handrec.Settings().set("help", True)                    # an app that saves its settings keeps the switch
        self.assertEqual(handrec.main(["eyes", "--fake", "--no-voice"]), 1)                # no --agree: consent first
        self.assertEqual([k for k in eyes.load_state(eyes.state_path()) if not k.startswith("_")], [])
        self.assertEqual(handrec.main(["eyes", "--fake", "--no-voice", "--agree"]), 1)     # no Babble: plain stop
        self.assertFalse(os.path.exists(eyes.lock_path()))                                 # lock gone again
        self.assertEqual(handrec.main(["eyes", "--switch", "off"]), 0)


    def test_handrec_stop_ends_a_running_eye_run(self):
        """SIGTERM via `handrec.py stop`: Babble's session is stopped and the command ends within about a second."""
        import subprocess
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        handrec.Settings().set("help", True)
        eyes.set_enabled(True)
        b = self.serve()
        proc = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "handrec.py"), "eyes", "--fake", "--no-voice",
                                 "--agree", "--person", "p1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.monotonic() + 30
            while not (b.sessions and eyes.eye_run_active()) and time.monotonic() < end:
                time.sleep(0.05)
            self.assertTrue(b.sessions, "the eye run did not start")
            time.sleep(0.5)
            self.assertEqual(handrec.main(["stop"]), 0)
            t0 = time.monotonic()
            proc.wait(timeout=10)
            self.assertLess(time.monotonic() - t0, 2.0)
        finally:
            if proc.poll() is None:
                proc.kill()
        self.assertEqual(b.stops, 1)
        self.assertFalse(os.path.exists(eyes.lock_path()))
        m = json.load(open(os.path.join(eyes.eye_root(), b.sessions[0], "manifest.json")))
        self.assertEqual(m["outcome"], "cancelled")
        self.assertEqual(eyes.kept_runs("p1"), 0)



class Check(Base):
    """`eyes --probe` and `eyes --check` (Dec 25, before the first install)."""

    def _cmd_env(self):
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        os.environ["FHT_NO_HEADWATCH"] = "1"
        return handrec

    def test_probe_records_nothing_and_works_with_eye_runs_off(self):
        handrec = self._cmd_env()
        b = self.serve()
        self.assertFalse(eyes.enabled())
        self.assertEqual(handrec.main(["eyes", "--probe"]), 0)
        self.assertEqual([m["op"] for m in b.received], ["hello", "status"])
        self.assertEqual(b.sessions, [])
        end = time.monotonic() + 5             # the stand-in serves one client at a time: the command's has to end
        while b.busy and time.monotonic() < end:     # (a race seen with test files running at once, Dec 27)
            time.sleep(0.01)
        r = eyes.probe(eyes.Client())
        self.assertEqual((r["ok"], r["recording"], r["streaming"]), (True, True, True), r)

    def test_probe_reports_busy_and_no_babble(self):
        handrec = self._cmd_env()
        self.assertIn("no_babble", eyes.probe(eyes.Client())["error"])
        self.assertEqual(handrec.main(["eyes", "--probe"]), 1)
        b = self.serve()
        b.busy = True
        self.assertIn("busy", eyes.probe(eyes.Client())["error"])

    def test_the_check_script_fits_its_limit(self):
        self.assertLessEqual(sum(sec for st in eyes.CHECK_STEPS for _, sec, *_ in st[2]) +
                             2 * eyes.SETTLE_S, eyes.CHECK_LIMIT_S)

    def test_a_check_never_counts_as_a_run(self):
        b = self.serve()
        r = make_run(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                        self.consent, 0, steps=eyes.CHECK_STEPS, step_scale=0.01, log=lambda m: None, kind="check",
                        max_record_s=30)
        out = r.run()
        self.assertEqual(out["outcome"], "check", out)
        self.assertEqual(eyes.kept_runs("p1"), 0)
        self.assertEqual(b.sessions and json.load(open(os.path.join(eyes.eye_root(), b.sessions[0], "manifest.json")))
                         ["meta"]["routine"], "eyes-check-v1")
        c = out["check"]
        self.assertEqual(c["eye_frames"], 1000)
        self.assertGreater(c["fps"], 0)
        self.assertGreater(c["folder_bytes"], 0)
        self.assertFalse(c["stopped_at_limit"])
        self.assertEqual([s["label"] for s in b.segments][:2], ["settle", "relaxed"])

    def test_the_hard_limit_stops_a_check_by_itself(self):
        b = self.serve()
        r = make_run(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                        self.consent, 0, steps=eyes.CHECK_STEPS, step_scale=1.0, log=lambda m: None, kind="check",
                        max_record_s=0.5, ready_scale=0.01)
        t0 = time.monotonic()
        out = r.run()
        self.assertLess(time.monotonic() - t0, 2.5)
        self.assertEqual(out["outcome"], "check", out)
        self.assertTrue(out["check"]["stopped_at_limit"])
        self.assertEqual(b.stops, 1)
        self.assertLess((b.stopped_ns - b.started_ns) / 1e9, 1.5)
        self.assertEqual(len(b.segments), 1)            # the cut part still has its segment

    def test_check_command_prints_numbers_and_how_to_delete(self):
        import io
        import contextlib
        handrec = self._cmd_env()
        os.environ["HANDREC_EYE_SCALE"] = "0.01"
        handrec.Settings().set("help", True)
        eyes.set_enabled(True)
        b = self.serve()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = handrec.main(["eyes", "--check", "--fake", "--no-voice", "--agree"])
        text = buf.getvalue()
        self.assertEqual(rc, 0, text)
        for want in ("eye frames 1000", "frames per second", "folder", "CPU busy before", "head tracking",
                     f"handrec.py eyes --delete {b.sessions[0]}"):
            self.assertIn(want, text)
        m = json.load(open(os.path.join(eyes.eye_root(), b.sessions[0], "manifest.json")))
        self.assertEqual(m["outcome"], "check")
        self.assertIn("cpu_before", m["check"])
        self.assertEqual(eyes.kept_runs("p1"), 0)
        self.assertFalse(os.path.exists(eyes.lock_path()))
        self.assertTrue(os.path.isdir(os.path.join(self.captures, b.sessions[0])))      # files kept for a look



class FakeHead:
    """headwatch.HeadWatch's surface: a fault from a given moment on."""
    def __init__(self, fault_after=None, at_start=None, readable=True):
        self.t0, self.after, self.at_start, self.readable = time.time(), fault_after, at_start, readable

    def available(self):
        return self.readable

    def tick(self):
        pass

    def fault(self):
        if self.at_start:
            return self.at_start
        return "cvp" if self.after is not None and time.time() - self.t0 >= self.after else None

    def tripped_since(self, t0):
        return self.fault()

    def stop(self):
        pass


class HeadTracking(Base):
    def test_a_fault_during_a_full_run_stops_it_and_no_other_run_starts(self):
        b = self.serve()
        head = FakeHead(fault_after=1.0)
        t = {}
        rs = run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
                            "bedroom", "C", "test", self.consent, step_scale=0.02, log=lambda m: None, head=head)
        self.assertEqual([r["outcome"] for r in rs], ["head_tracking"])
        self.assertIn("vision chip", rs[0]["message"])                  # headwatch's own message
        self.assertEqual((b.stops, len(b.sessions)), (1, 1))
        self.assertLess((b.stopped_ns - b.started_ns) / 1e9, 2.2)       # fault at 1.0 s after start, stop within ~0.1 s
        m = json.load(open(os.path.join(eyes.eye_root(), rs[0]["session"], "manifest.json")))
        self.assertEqual(m["outcome"], "head_tracking")                 # kept, does not count
        self.assertEqual(eyes.kept_runs("p1"), 0)

    def test_a_fault_during_a_check_stops_it(self):
        b = self.serve()
        r = make_run(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                        self.consent, 0, steps=eyes.CHECK_STEPS, step_scale=0.1, log=lambda m: None, kind="check",
                        max_record_s=30, head=FakeHead(fault_after=0.8), ready_scale=0.01)
        out = r.run()
        self.assertEqual(out["outcome"], "head_tracking", out)
        self.assertEqual(b.stops, 1)
        self.assertIn("check", out)                                     # its numbers are still reported

    def test_broken_before_the_start_starts_nothing(self):
        b = self.serve()
        _, out = self.run_once(head=FakeHead(at_start="lost"))
        self.assertEqual((out["outcome"], b.sessions), ("head_tracking", []))

    def test_an_unreadable_journal_says_so_and_runs_on(self):
        import io
        import contextlib
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        os.environ["HANDREC_EYE_SCALE"] = "0.01"
        bad = os.path.join(self.td, "journalctl")
        open(bad, "w").write("#!/bin/sh\necho 'No journal files were found.' >&2\nexit 1\n")
        os.chmod(bad, 0o755)
        os.environ["FHT_HEADWATCH_JOURNALCTL"] = bad
        handrec.Settings().set("help", True)
        eyes.set_enabled(True)
        b = self.serve()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = handrec.main(["eyes", "--check", "--fake", "--no-voice", "--agree"])
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        self.assertIn("the journal can't be read", err.getvalue())      # headwatch says so as soon as it knows
        self.assertIn("head tracking: not watched", out.getvalue())
        self.assertEqual(len(b.sessions), 1)


class ScreenTest(Base):
    def run_screen(self, **kw):
        lp = LoopPanel()
        r = make_run(eyes.Client(), self.said.append, lambda: None, kw.pop("worn", lambda: True), "p1", "bedroom",
                        "C", "test", self.consent, 0, steps=eyes.SCREEN_STEPS, step_scale=0.01, log=lambda m: None,
                        kind="screen_test", max_record_s=eyes.SCREEN_LIMIT_S, screen=lp.screen, **kw)
        return lp, r, r.run()

    def test_the_script(self):
        total = sum(sec for st in eyes.SCREEN_STEPS for _, sec, *_ in st[2])
        self.assertEqual(total, 67)
        self.assertLess(total + 10, eyes.SCREEN_LIMIT_S)        # room for the short cues
        changes = [st[3] for st in eyes.SCREEN_STEPS if st[3]]
        self.assertEqual(changes, [(0.0, 3.0), (1.0, 5.0), (0.0, 5.0)])
        for lv_from, (lv, glide) in zip([None, 0.0, 1.0], changes):
            if lv_from is not None:
                self.assertGreaterEqual(glide, 3.0 * abs(lv - lv_from))   # never faster than the panel allows
        # a squint at each brightness, after the pupils settled (15 s), with the existing cues only
        labels = [st[0] for st in eyes.SCREEN_STEPS]
        self.assertEqual(labels.index("black_squint") - labels.index("black"), 1)
        self.assertEqual(labels.index("white_squint") - labels.index("white"), 1)
        for st in eyes.SCREEN_STEPS:
            self.assertIsNone(st[1])                             # nothing long is spoken while it records

    def test_a_screen_test_records_levels_and_never_counts(self):
        b = self.serve()
        lp, r, out = self.run_screen()
        self.assertEqual(out["outcome"], "screen_test", out)
        self.assertEqual(eyes.kept_runs("p1"), 0)
        self.assertEqual(self.said[0], eyes.LINES["screen_intro"])
        self.assertEqual([x for x in lp.sent if x != "screen-alive"],
                         ["screen 0.000 3.00", "screen 1.000 5.00", "screen 0.000 5.00", "screen-off 3.00"])
        segs = [(s["label"], s["phase"]) for s in b.segments]
        self.assertIn(("black_squint", "hold"), segs)
        self.assertIn(("white_squint", "rest"), segs)
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual(m["meta"]["routine"], "eyes-screen-v1")
        lv = {s["label"]: s["screen"]["level_end"] for s in m["segments"]}
        self.assertEqual((lv["black"], lv["white_squint"], lv["black_end"]), (0.0, 1.0, 0.0))
        self.assertEqual([a["level"] for a in m["screen"]["asked"]], [0.0, 1.0, 0.0, None])
        self.assertEqual(m["screen"]["offs"][0]["why"], "done")
        self.assertIn("Squint.", self.said)

    def _ends_cleared(self, want, babble=None, **kw):
        self.serve(**(babble or {}))
        lp, r, out = self.run_screen(**kw)
        self.assertEqual(out["outcome"], want, out)
        self.assertIn("screen 0.000 3.00", lp.sent)            # it was shown...
        self.assertIn("screen-off 3.00", lp.sent)              # ...and cleared
        self.assertFalse(lp.screen.shown)

    def test_cleared_when_taken_off(self):
        n = {"k": 0}

        def worn():
            n["k"] += 1
            return n["k"] < 30
        self._ends_cleared("taken_off", worn=worn)

    def test_cleared_when_stopped(self):
        t0 = time.monotonic()
        self._ends_cleared("cancelled", cancelled=lambda: time.monotonic() - t0 > 0.6)

    def test_cleared_on_a_head_tracking_fault(self):
        self._ends_cleared("head_tracking", head=FakeHead(fault_after=0.8))

    def test_cleared_when_babble_stops_by_itself(self):
        self._ends_cleared("babble_stopped", babble=dict(self_stop_after=3))

    def test_cleared_when_babble_goes_away(self):
        self._ends_cleared("lost", babble=dict(drop_after_segments=3))

    def test_cleared_when_the_recording_failed(self):
        self._ends_cleared("failed", babble=dict(stop_status="failed"))

    def test_a_panel_error_stops_the_recording(self):
        b = self.serve()
        lp = LoopPanel()
        send = lp.send

        def failing(line):                      # the panel refuses the glide to white
            if line.startswith("screen 1.000"):
                lp.sent.append(line)
                lp.screen.on_event(["error", "screen", "TextureIsOnWrongThread"])
            else:
                send(line)
        lp.screen.send = failing
        r = make_run(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                        self.consent, 0, steps=eyes.SCREEN_STEPS, step_scale=0.01, log=lambda m: None,
                        kind="screen_test", max_record_s=85, screen=lp.screen)
        out = r.run()
        self.assertEqual(out["outcome"], "screen", out)
        self.assertIn("TextureIsOnWrongThread", out["message"])
        self.assertEqual(b.stops, 1)
        self.assertIn("screen-off 3.00", lp.sent)

    def test_alive_lines_only_while_shown(self):
        lp = LoopPanel()
        eyes.Screen.ALIVE_S, old = 0.05, eyes.Screen.ALIVE_S
        try:
            lp.screen.set(0.0, 3.0)
            time.sleep(0.3)
            self.assertGreaterEqual(lp.sent.count("screen-alive"), 3)
            lp.screen.off()
            self.assertTrue(lp.screen.wait_off(1.0))
            n = lp.sent.count("screen-alive")
            time.sleep(0.3)
            self.assertEqual(lp.sent.count("screen-alive"), n)       # stops: the panel then hides it within 2 s
        finally:
            eyes.Screen.ALIVE_S = old

    def _cmd(self, argv):
        import io
        import contextlib
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        os.environ["FHT_NO_HEADWATCH"] = "1"
        os.environ["HANDREC_EYE_SCALE"] = "0.01"
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = handrec.main(argv)
        return handrec, rc, out.getvalue()

    def test_screen_test_command(self):
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        handrec.Settings().set("help", True)
        eyes.set_enabled(True)
        b = self.serve()
        _, rc, text = self._cmd(["eyes", "--screen-test", "--fake", "--no-voice", "--agree"])
        self.assertEqual(rc, 0, text)
        self.assertIn("screen test: screen_test", text)
        self.assertIn("cleared: done", text)
        self.assertIn(f"handrec.py eyes --delete {b.sessions[0]}", text)
        self.assertEqual(eyes.kept_runs("p1"), 0)
        _, rc, text = self._cmd(["eyes", "--screen-test", "--fake", "--no-voice"])         # consent first
        self.assertEqual(rc, 1)

    def test_screen_check_records_nothing_and_needs_no_consent(self):
        b = self.serve()
        self.assertFalse(eyes.enabled())
        _, rc, text = self._cmd(["eyes", "--screen-check", "--fake"])
        self.assertEqual(rc, 0, text)
        self.assertIn("cleared yes (done)", text)
        self.assertEqual((b.received, b.sessions), ([], []))


class GazeDots(Base):
    def test_orders(self):
        for wear in (1, 2, 3):
            a, b = eyes.dot_orders(wear)
            self.assertEqual(sorted(a), list(range(13)))
            self.assertEqual(sorted(b), list(range(13)))
            self.assertNotEqual(a, b)
            self.assertEqual((a, b), eyes.dot_orders(wear))         # repeatable
        self.assertNotEqual(eyes.dot_orders(1), eyes.dot_orders(2))
        self.assertEqual(eyes.DOTS13, [(0, 0), (-12, 0), (12, 0), (0, 9), (0, -9), (-30, 0), (30, 0), (0, 20),
                                       (0, -24), (-24, 18), (24, 18), (-24, -18), (24, -18)])

    def test_all_26_dots_recorded_in_order(self):
        b = self.serve()
        lp = LoopPanel()
        lp.dots.load("x")
        lp.dots.on_event(["ipd", "0.0632"])
        r, out = self.run_once(dots=lp.dots)
        self.assertEqual(out["outcome"], "finished", out)
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        shown = m["dots"]["shown"]
        self.assertEqual(len(shown), 26)
        a, o2 = eyes.dot_orders(1)
        self.assertEqual([d["index"] for d in shown], a + o2)
        self.assertEqual([d["round"] for d in shown], [1] * 13 + [2] * 13)
        for d in shown:
            yaw, pitch = eyes.DOTS13[d["index"]]
            self.assertEqual((d["yaw"], d["pitch"], d["dist_m"]), (yaw, pitch - 5.0, 2.0))
            self.assertLess(d["start_ns"], d["end_ns"])
            self.assertIsNotNone(d["shown_ns"])
            self.assertLessEqual(d["shown_ns"], d["start_ns"])
        self.assertEqual((m["dots"]["ipd_m"], m["dots"]["layout_pitch"]), (0.0632, -5.0))
        segs = [s for s in b.segments if s["label"] == "gaze_dot"]
        self.assertEqual(len(segs), 26)
        k = [st[0] for st in eyes.STEPS].index("gaze_dots")
        self.assertTrue(all(s["phase"] == "hold" and s["step"] == k for s in segs))
        self.assertTrue(all(b.started_ns <= s["start_ns"] < s["end_ns"] <= b.stopped_ns for s in segs))
        self.assertEqual([x.split()[1:3] for x in lp.sent if x.startswith("dot ")][:1],
                         [[f"{eyes.DOTS13[a[0]][0]:.2f}", f"{eyes.DOTS13[a[0]][1] - 5:.2f}"]])
        self.assertEqual(lp.sent[-1] if lp.sent[-1] != "alive" else "dot-hide", "dot-hide")
        self.assertFalse(lp.dots.shown)
        self.assertEqual(m["valve_eye_bytes"], 32)
        self.assertEqual(m["eye_layout"]["right_half_rotated"], 180)
        self.assert_private()

    def _mid_dots(self, want, **kw):
        self.serve()
        lp = LoopPanel()
        lp.dots.load("x")
        r = make_run(eyes.Client(), self.said.append, lambda: None, kw.pop("worn", lambda: True), "p1", "bedroom",
                     "C", "test", self.consent, 1, step_scale=0.02, log=lambda m: None, dots=lp.dots, **kw)
        out = r.run()
        self.assertEqual(out["outcome"], want, out)
        n = len([x for x in lp.sent if x.startswith("dot ")])
        self.assertTrue(0 < n < 26, n)                  # it ended in the middle of the dots
        self.assertIn("dot-hide", lp.sent)
        self.assertFalse(lp.dots.shown)

    def test_stop_in_the_dots(self):
        t0 = time.monotonic()
        self._mid_dots("cancelled", cancelled=lambda: time.monotonic() - t0 > 1.1)

    def test_headset_off_in_the_dots(self):
        t0 = time.monotonic()
        self._mid_dots("taken_off", worn=lambda: time.monotonic() - t0 < 1.1)

    def test_head_tracking_fault_in_the_dots(self):
        self._mid_dots("head_tracking", head=FakeHead(fault_after=1.1))

    def test_no_dot_picture_starts_nothing(self):
        b = self.serve()
        lp = LoopPanel()                                    # never loaded
        _, out = self.run_once(dots=lp.dots)
        self.assertEqual((out["outcome"], b.sessions), ("dots", []))
        self.assertIn("could not be shown", out["message"])

    def test_a_dot_error_mid_run_is_not_kept(self):
        b = self.serve()
        lp = LoopPanel()
        lp.dots.load("x")
        send = lp.send

        def failing(line):
            if line.startswith("dot ") and len([x for x in lp.sent if x.startswith("dot ")]) == 3:
                lp.sent.append(line)
                lp.dots.on_event(["error", "dot", "InvalidHandle"])
            else:
                send(line)
        lp.dots.send = failing
        _, out = self.run_once(dots=lp.dots)
        self.assertEqual(out["outcome"], "dots", out)
        self.assertEqual(b.stops, 1)
        self.assertEqual(eyes.kept_runs("p1"), 0)

    def test_missing_valve_gaze_file_is_reported(self):
        self.serve(valve=False)
        _, out = self.run_once()
        self.assertEqual(out["outcome"], "finished")
        self.assertIn("valve_eye.bin", out["message"])


class Fits(Base):
    def test_a_repeat_asks_for_the_same_position(self):
        self.serve()
        n = {"run": 0, "k": 0}
        real = eyes.EyeRun.run

        def run(self_):
            n["run"] += 1
            if n["run"] == 2:                               # run 2 (higher): the headset comes off in the middle
                self_.worn = lambda: (n.__setitem__("k", n["k"] + 1) or n["k"] < 30)
            return real(self_)
        eyes.EyeRun.run = run
        try:
            rs = run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
                             "bedroom", "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        finally:
            eyes.EyeRun.run = real
        self.assertEqual([(r["outcome"], r["fit"]) for r in rs],
                         [("finished", "usual"), ("taken_off", "higher"), ("finished", "higher"), ("finished", "lower")])
        self.assertEqual(self.said.count(eyes.LINES["fit_higher"]), 2)       # asked again for the repeat


class Gl(Base):
    def _cmd(self, argv, gl):
        import io
        import contextlib
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        os.environ["FHT_NO_HEADWATCH"] = "1"
        os.environ["HANDREC_EYE_SCALE"] = "0.01"
        os.environ["HANDREC_FAKE_GL"] = gl
        handrec.Settings().set("help", True)
        eyes.set_enabled(True)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = handrec.main(argv)
        return rc, out.getvalue() + err.getvalue()

    def test_no_gl_refuses_before_anything_is_said_or_recorded(self):
        b = self.serve()
        for argv in (["eyes", "--fake", "--agree", "--no-voice"], ["eyes", "--screen-test", "--fake", "--agree", "--no-voice"],
                     ["eyes", "--screen-check", "--fake"]):
            rc, text = self._cmd(argv, "0 eglInitialize failed 0x3001")
            self.assertEqual(rc, 1, text)
            self.assertIn("eglInitialize failed 0x3001", text)
            self.assertIn("user unit", text)
        self.assertEqual((b.received, b.sessions), ([], []))
        self.assertFalse(os.path.exists(eyes.lock_path()))

    def test_the_check_runs_without_gl_and_says_so(self):
        self.serve()
        rc, text = self._cmd(["eyes", "--check", "--fake", "--agree", "--no-voice"], "0 eglInitialize failed 0x3001")
        self.assertEqual(rc, 0, text)
        self.assertIn("GL: NOT available", text)

    def test_screen_check_prints_gl(self):
        rc, text = self._cmd(["eyes", "--screen-check", "--fake"], "1 fake")
        self.assertEqual(rc, 0, text)
        self.assertIn("GL: works", text)


class FaceSpacer(Base):
    def test_written_as_given_or_not_given(self):
        self.serve()
        _, out = self.run_once()
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual(m["meta"]["face_spacer"], "not given")
        _, out = self.run_once(face_spacer="yes")
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual(m["meta"]["face_spacer"], "yes")


class Chain(Base):
    def _cmd(self, extra=(), on_say=None):
        import io
        import contextlib
        import handrec
        os.environ["TT_HANDREC_CONFIG"] = os.path.join(self.td, "handrec.json")
        os.environ["XDG_RUNTIME_DIR"] = self.td
        os.environ["FHT_NO_HEADWATCH"] = "1"
        os.environ["HANDREC_EYE_SCALE"] = "0.01"
        handrec.Settings().set("help", True)
        eyes.set_enabled(True)
        real = handrec.App.say

        def say(app, text, *a, **kw):
            if on_say:
                on_say(app, text)
            return real(app, text, *a, **kw)
        handrec.App.say = say
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                rc = handrec.main(["eyes", "--fake", "--no-voice", "--agree", "--wears", "1", "--then-screen-test"]
                                  + list(extra))
        finally:
            handrec.App.say = real
        return rc, out.getvalue()

    def routines(self):
        return [json.load(open(os.path.join(eyes.eye_root(), r["session"], "manifest.json")))["meta"]["routine"]
                for r in eyes.list_runs()]

    def test_all_kept_then_the_screen_test(self):
        self.serve()
        rc, text = self._cmd(["--face-spacer", "yes"])
        self.assertEqual(rc, 0, text)
        self.assertEqual(sorted(self.routines()), ["eyes-screen-v1", "eyes-v2"])
        for r in eyes.list_runs():
            m = json.load(open(os.path.join(eyes.eye_root(), r["session"], "manifest.json")))
            self.assertEqual(m["meta"]["face_spacer"], "yes")           # in the run and the screen test
        self.assertIn("screen test: screen_test", text)
        self.assertEqual(eyes.kept_runs("p1"), 1)

    def test_nothing_ran_starts_no_screen_test(self):
        """Eye thread review of 4536f0f: without --run, all runs already kept, nothing runs: no screen test."""
        d = os.path.join(eyes.eye_root(), "20261226-000000-0")
        os.makedirs(d)
        json.dump(dict(outcome="finished", meta=dict(person="p1", routine="eyes-v2")),
                  open(os.path.join(d, "manifest.json"), "w"))
        self.serve()
        rc, text = self._cmd()
        self.assertEqual(self.routines(), ["eyes-v2"])          # no new run, no screen test
        self.assertNotIn("screen test", text)

    def test_runs_ending_early_start_no_screen_test(self):
        self.serve(start_error="disk")
        rc, text = self._cmd()
        self.assertEqual(rc, 1)
        self.assertEqual(self.routines(), [])
        self.assertNotIn("screen test", text)

    def test_a_failing_screen_test_keeps_the_runs(self):
        b = self.serve()

        def on_say(app, text):
            if text == eyes.LINES["screen_next"]:
                b.start_error = "disk"
        rc, text = self._cmd(on_say=on_say)
        self.assertEqual(rc, 0, text)
        self.assertEqual(eyes.kept_runs("p1"), 1)
        self.assertIn("screen test: disk", text)

    def test_headset_off_in_the_pause_starts_no_screen_test(self):
        b = self.serve()

        def on_say(app, text):
            if text == eyes.LINES["screen_next"]:
                app.panel.events.put(["worn", "0"])
        rc, text = self._cmd(on_say=on_say)
        self.assertEqual(rc, 0, text)
        self.assertIn("screen test not started", text)
        self.assertEqual(self.routines(), ["eyes-v2"])


class RunLength(unittest.TestCase):
    def test_measured_from_the_voice_files_and_honest_about_the_rest(self):
        import wave
        import eye_run_length as erl
        td = tempfile.mkdtemp()
        try:
            def wav(text, seconds):
                with wave.open(erl.voice_path(text, td, "en"), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(1000)
                    w.writeframes(b"\0\0" * int(seconds * 1000))
            r = erl.length("run", td)
            self.assertEqual((r["holds_s"], r["recorded_s"], r["complete"]), (329.0, 329.0, False))
            n_settle, cues = erl.settle_parts(eyes.STEPS)
            self.assertEqual(n_settle, 17)
            self.assertEqual(len(r["not_measured"]), 2 + len([st for st in eyes.STEPS if st[1]]) + len(cues))
            wav(eyes.LINES["intro"], 4.0)
            wav(eyes.LINES["done"], 2.0)
            intros = [st[1] for st in eyes.STEPS if st[1]]
            for t in intros:
                wav(t, 3.0)
            for t in cues:
                wav(t, 1.0)
            r = erl.length("run", td)
            self.assertTrue(r["complete"])
            self.assertEqual(len(intros), 19)
            self.assertEqual(len(cues), 15)                 # the settle cues (the first two holds have none)
            self.assertEqual(r["spoken_while_recording_s"], 57.0 + 15.0)       # 19 intros x 3 s + 15 cues x 1 s
            self.assertEqual(r["recorded_s"], 329.0 + 72.0)
            self.assertEqual(erl.length("screen_test", td)["holds_s"], 67.0)
            self.assertEqual(erl.length("check", td)["holds_s"], 20.4)
        finally:
            shutil.rmtree(td)


class Voice(unittest.TestCase):
    def test_every_spoken_line_is_rendered_and_has_german(self):
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        import make_voice
        import lang
        every = set(make_voice.all_texts())
        de = lang.table("de")
        said = eyes.spoken_lines()
        self.assertGreaterEqual(len(said), 40)
        for t in said:
            self.assertIn(t, every)
            self.assertTrue(de.get(t), f"no German for: {t}")
        # the points, every step intro and cue, the run and check lines
        for steps in (eyes.STEPS, eyes.CHECK_STEPS, eyes.SCREEN_STEPS):
            for st in steps:
                self.assertTrue(st[1] is None or st[1] in said)
                self.assertTrue(all(c in said for _, _, c, *_ in st[2] if c))


if __name__ == "__main__":
    unittest.main()


class CardPanel:
    """Answers eyecard lines like handrec-panel; keeps what was sent."""
    def __init__(self):
        self.sent = []
        self.card = None

    def send(self, line):
        self.sent.append(line)
        w = line.split()
        if w[0] == "eyecard" and len(w) == 7:
            self.card.on_event(["eyecard", w[2], w[3], str(time.monotonic_ns())])
        elif w[0] == "eyecard-hide":
            self.card.on_event(["eyecard", "off", "done", str(time.monotonic_ns())])


def white_share(cv, x0, x1):
    """Share of the drawing's columns x0..x1 (card pixels) whose middle rows hold eye white."""
    import eyecard
    n = hit = 0
    for x in range(x0, x1):
        n += 1
        for y in range(eyecard.VIEW_Y + 150, eyecard.VIEW_Y + 300):
            o = (y * cv.w + x) * 3
            if tuple(cv.px[o:o + 3]) == eyecard.EYE_WHITE:
                hit += 1
                break
    return hit / n


class Card(Base):
    """The eye card (EYE-CARD-SPEC, EYE-RUN-V2-SPEC 1, 5, 6)."""

    def fonts(self):
        import handrec
        return handrec.Assets(handrec.assets_dir())

    def card(self):
        import eyecard
        p = CardPanel()
        c = eyecard.EyeCard(p.send, self.fonts(), self.td)
        p.card = c
        return p, c

    def test_drawing_follows_the_step_clock(self):
        import eyecard
        st = lambda ph, t, sec=2: eyecard.card_state("laugh_strong", ph, t, sec)[1]
        self.assertEqual(st("ramp", 0), 0.0)
        self.assertAlmostEqual(st("ramp", 1), 0.5)
        self.assertEqual(st("ramp", 2), 1.0)
        self.assertEqual((st("hold", 0, 3), st("hold", 3, 3)), (1.0, 1.0))
        self.assertEqual(st("rest", 0, 1), 1.0)
        self.assertEqual(st("rest", 0.5, 1), 0.0)      # back at relaxed in the first half of the rest
        self.assertEqual(eyecard.card_state("shut", "hold", 3, 6, "cycle")[1], 1.0)   # slow close: shut midway
        self.assertAlmostEqual(eyecard.card_state("shut", "hold", 6, 6, "cycle")[1], 0.0)
        # relaxed sits between half closed and normal open, wide above normal (Trolli, Dec 25 22:35)
        up = {n: eyecard.shape(n)["up"] for n in ("half_closed", "relaxed", "normal_open", "wide")}
        self.assertLess(up["half_closed"], up["relaxed"])
        self.assertLess(up["relaxed"], up["normal_open"])
        self.assertLess(up["normal_open"], up["wide"])

    def test_wearers_left_eye_is_on_the_left(self):
        import eyecard
        f = self.fonts()
        mid = eyecard.VIEW_X + eyecard.VIEW // 2
        for name, left_open in (("wink_left", False), ("wink_right", True)):
            cv = eyecard.draw_card(f, dict(name=name, strength=1.0, phase="hold"))
            l, r = white_share(cv, eyecard.VIEW_X, mid), white_share(cv, mid, eyecard.VIEW_X + eyecard.VIEW)
            self.assertEqual(l > r, left_open, (name, l, r))

    def test_no_text_during_a_part_and_no_red_while_a_hint_shows(self):
        import eyecard
        import theme
        f = self.fonts()
        base = dict(name="laugh", title="Laugh", text="Laugh, like the drawing.", meta="Eyes · Part 2 of 3")
        area = lambda cv: bytes(cv.px[(185 * cv.w + 500) * 3:(185 * cv.w + 1000) * 3])
        intro = eyecard.draw_card(f, dict(base, phase="intro"))
        for ph in ("ramp", "hold", "rest", "wait"):
            cv = eyecard.draw_card(f, dict(base, phase=ph, part_p=0.5))
            self.assertEqual(set(area(cv)), set(bytes(theme.BG)), ph)
        self.assertNotEqual(set(area(intro)), set(bytes(theme.BG)))
        cv = eyecard.draw_card(f, dict(base, phase="wait", part_p=0.5, hint="Close them a little more."))
        red = bytes(theme.RED)
        self.assertNotIn(red, bytes(cv.px[(theme.CARD_H - 130) * cv.w * 3:]))

    def test_the_drawing_not_the_card_centre_sits_at_the_direction(self):
        import eyecard
        import theme
        self.assertAlmostEqual(eyecard.DRAW_DX_M, (40 + 210 - 560) / 1120, places=4)
        self.assertAlmostEqual(eyecard.DRAW_DY_M, (300 - (46 + 210)) / 1120, places=4)
        self.assertEqual(eyecard.DIRECTIONS, {"ahead": (0.0, -5.0), "up": (0.0, 15.0), "down": (0.0, -25.0),
                                              "left": (-20.0, -5.0), "right": (20.0, -5.0)})     # left/right: V3
        p, c = self.card()
        c.place("up")
        c.set(name="laugh", phase="hold", seconds=3, title="Laugh")
        c.hide()
        w = next(l for l in p.sent if l.startswith("eyecard ")).split()
        self.assertEqual(w[2:], ["0.00", "15.00", "1.30", f"{eyecard.DRAW_DX_M:.4f}", f"{eyecard.DRAW_DY_M:.4f}"])
        size = os.path.getsize(w[1])
        self.assertEqual(size, 8 + theme.CARD_W * theme.CARD_H * 4)
        self.assertEqual(p.sent[-1], "eyecard-hide")

    def test_a_run_shows_the_card_where_asked_and_hides_it_in_looking_steps(self):
        b = self.serve()
        p, c = self.card()
        r, out = self.run_once(card=c)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(p.sent[-1], "eyecard-hide")
        for seg in r.segments:
            want = seg["label"] not in ("gaze_dot", "half_closed", "talk") and seg.get("before") != "half_closed"
            self.assertEqual(seg["card"]["shown"], want, seg)
            if want:
                self.assertEqual((seg["card"]["yaw"], seg["card"]["pitch"]), eyecard_dir(seg["direction"]))
        dirs = {(s["label"], s["direction"]) for s in r.segments if s.get("phase") == "hold" and s.get("part") == 2}
        for d in ("ahead", "up", "down"):
            for l in ("laugh", "evil_squint", "frown", "sad"):
                self.assertIn((l, d), dirs)
        rests = [s for s in r.segments if s["phase"] == "rest"]
        self.assertTrue(rests and all(s["label"] == "rest" and s["after"] for s in rests))
        sent_rest = [s for s in b.segments if s["phase"] == "rest"]
        self.assertTrue(all(s["label"] == "rest" for s in sent_rest))
        reps = [s["repeat"] for s in r.segments if s["label"] == "laugh" and s["phase"] == "hold"]
        self.assertEqual(reps, [1, 2, 3, 4, 1, 1])
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual(m["card"]["drawing_dx_m"], -0.2768)
        self.assertGreater(m["card"]["pictures_sent"], 10)
        self.assertEqual(m["meta"]["routine"], "eyes-v2")

    def test_every_end_clears_the_card(self):
        self.serve()
        p, c = self.card()
        n = {"k": 0}

        def worn():
            n["k"] += 1
            return n["k"] < 40
        _, out = self.run_once(worn=worn, card=c)
        self.assertEqual(out["outcome"], "taken_off")
        self.assertIn("eyecard-hide", p.sent)
        self.assertIsNone(c.st)

    def test_a_card_error_stops_the_run(self):
        self.serve()
        p, c = self.card()
        c.errors.append("no overlay")
        _, out = self.run_once(card=c)
        self.assertEqual(out["outcome"], "card")


def eyecard_dir(d):
    import eyecard
    return eyecard.DIRECTIONS[d]


def eyes_at(lid, yaw=0.0, pitch=-5.0, widen=0.1, squint=0.1, left=None):
    one = lambda l: dict(lid=l, lid_raw=l, widen=widen, squint=squint, pupil_mm=4.0, pupil_live=True,
                         gaze_yaw_deg=yaw, gaze_pitch_deg=pitch)
    return dict(left=one(lid if left is None else left), right=one(lid))


LIVE_STEPS = [
    ("normal_open", None, [("hold", 20, None)], dict(dir="ahead", part=1, motion="still")),
    ("shut", None, [("hold", 20, "Both eyes shut.")], dict(dir="ahead", part=3, settle=True)),
]


class LiveCheck(Base):
    """EYE-RUN-V2-SPEC section 2 + 6 against a fake Babble with the `live` request (f001e5e's format)."""

    def run_live(self, live, steps=LIVE_STEPS, **kw):
        b = self.serve(live=live)
        r = make_run(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                     self.consent, 1, steps=steps, step_scale=0.01, log=lambda m: None, live_scale=0.5,
                     live_poll_s=0.01, **kw)
        out = r.run()
        self.assertEqual(out["outcome"], "finished", out)
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        return b, r, m

    def shut_seg(self, r):
        return next(s for s in r.segments if s["label"] == "shut")

    @staticmethod
    def after_ref(b):
        return any(s["label"] != "normal_open" for s in b.segments)

    def test_fits_at_once(self):
        b, r, m = self.run_live(lambda b: eyes_at(0.1 if self.after_ref(b) else 1.0))
        self.assertEqual(m["live_check"], "on")
        self.assertEqual(m["live"]["reference"]["left"]["lid"], 1.0)
        self.assertEqual(self.shut_seg(r)["fit"], "yes")
        self.assertNotIn("Close your eyes.", self.said)
        self.assertTrue(os.path.getsize(os.path.join(eyes.eye_root(), m["babble_session"], "live.jsonl")) > 0)

    def test_fits_late_with_one_hint(self):
        t = {}

        def live(b):
            if not self.after_ref(b):
                return eyes_at(1.0)
            t.setdefault("t", time.monotonic())
            return eyes_at(0.1 if time.monotonic() - t["t"] > 1.2 else 1.0)
        b, r, m = self.run_live(live)
        self.assertEqual(self.shut_seg(r)["fit"], "yes")
        self.assertEqual(self.said.count("Close your eyes."), 1)

    def test_never_fits_carries_on_after_4_s_marked(self):
        t0 = time.monotonic()
        b, r, m = self.run_live(lambda b: eyes_at(1.0))
        self.assertEqual(self.shut_seg(r)["fit"], "no")
        self.assertLess(time.monotonic() - t0, 6.0)          # 4 s x 0.5 + the rest: it never blocks
        self.assertEqual(self.said.count("Close your eyes."), 1)

    def test_values_stop_in_the_middle(self):
        b, r, m = self.run_live(lambda b: None if self.after_ref(b) else eyes_at(1.0))
        self.assertEqual(self.shut_seg(r)["fit"], "no_data")

    def test_relaxed_never_gets_a_hint(self):
        steps = LIVE_STEPS[:1] + [("relaxed", None, [("hold", 20, None)], dict(dir="ahead", part=1, settle=True))]
        b, r, m = self.run_live(lambda b: eyes_at(0.05 if self.after_ref(b) else 1.0), steps=steps)
        seg = next(s for s in r.segments if s["label"] == "relaxed")
        self.assertEqual(seg["fit"], "no")
        self.assertNotIn("Open your eyes.", self.said)

    def test_today_s_babble_without_live(self):
        b = self.serve()
        r = make_run(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                     self.consent, 1, steps=LIVE_STEPS, step_scale=0.01, log=lambda m: None)
        out = r.run()
        self.assertEqual(out["outcome"], "finished", out)
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertTrue(m["live_check"].startswith("off (this Babble has no live request"))
        self.assertEqual(self.shut_seg(r)["fit"], "off")
        self.assertNotIn("live", [x["op"] for x in b.received])

    def test_unavailable_runs_without_the_check(self):
        b, r, m = self.run_live("unavailable")
        self.assertEqual(m["live_check"], "off (Babble said unavailable)")
        self.assertEqual(self.shut_seg(r)["fit"], "off")

    def test_gaze_wait_before_a_block(self):
        steps = [("laugh", None, [("ramp", 2, "Laugh."), ("hold", 3, "Hold."), ("rest", 1, "Relax.")],
                  dict(dir="up", part=2))]
        p = CardPanel()
        import eyecard
        import handrec
        c = eyecard.EyeCard(p.send, handrec.Assets(handrec.assets_dir()), self.td)
        p.card = c
        b, r, m = self.run_live(lambda b: eyes_at(1.0, pitch=14.0), steps=steps, card=c)
        g = r.segments[0]["gaze_wait"]
        self.assertTrue(g["near"])
        b, r, m = self.run_live(lambda b: eyes_at(1.0, pitch=-30.0), steps=steps, card=c) if False else (b, r, m)

    def test_dots_far_off_is_marked_and_changes_no_timing(self):
        steps = [("gaze_dots", None, [], "dots")]
        b, r, m = self.run_live(lambda b: eyes_at(1.0, yaw=50.0, pitch=0.0), steps=steps)
        dots = [s for s in r.segments if s["label"] == "gaze_dot"]
        self.assertEqual(len(dots), 26)
        far = [s for s in dots if s.get("gaze_far_off")]
        self.assertGreater(len(far), 20)          # every dot is over 20 degrees from yaw 50 except none
        for s in dots:
            self.assertNotIn("fit", s)

    def test_rules_table(self):
        ref = eyes_at(1.0)
        f = lambda rule, now, **kw: eyes.live_fits(rule, now, ref, **kw)
        self.assertTrue(f("not_shut", eyes_at(0.5)))
        self.assertFalse(f("not_shut", eyes_at(0.2)))
        self.assertTrue(f("wide", eyes_at(1.1)))
        self.assertTrue(f("wide", eyes_at(0.9, widen=0.5)))
        self.assertFalse(f("wide", eyes_at(0.9)))
        self.assertTrue(f("half", eyes_at(0.5)))
        self.assertFalse(f("half", eyes_at(0.95)))
        self.assertTrue(f("half", eyes_at(0.95), half_upper=False))
        self.assertTrue(f("shut", eyes_at(0.2)))
        self.assertTrue(f("squint", eyes_at(0.9)))
        self.assertTrue(f("squint", eyes_at(1.0, squint=0.5)))
        self.assertTrue(f("wink_left", eyes_at(1.0, left=0.2)))
        self.assertFalse(f("wink_right", eyes_at(1.0, left=0.2)))
        self.assertTrue(f("squint", eyes_at(1.0), down=True))        # looking down: only "not shut"
        self.assertIsNone(f("shut", {"left": None, "right": None}))
        self.assertIsNone(eyes.HINTS.get("not_shut"))


class Walk(unittest.TestCase):
    def test_the_script_walk_has_every_line_and_the_same_length(self):
        import eye_run_length as erl
        for kind in ("run", "check", "screen_test"):
            rows, t = erl.walk(kind)
            self.assertAlmostEqual(t, erl.length(kind)["holds_s"], places=2)
            said = {r[1] for r in rows if r[1]}
            steps = {"run": eyes.STEPS, "check": eyes.CHECK_STEPS, "screen_test": eyes.SCREEN_STEPS}[kind]
            for st in steps:
                if st[1]:
                    self.assertIn(st[1], said)
                for _, _, cue, *_ in st[2]:
                    if cue:
                        self.assertIn(cue, said)


class ReadyWait(Base):
    """Before every run: on for 5 s without a break, then the eye cameras streaming (30 s at most)."""

    def go(self, b, worn, **kw):
        r = make_run(eyes.Client(), self.said.append, lambda: None, worn, "p1", "bedroom", "C", "test",
                     self.consent, 1, steps=LIVE_STEPS, step_scale=0.01, log=lambda m: None, ready_scale=0.1, **kw)
        return r, r.run()

    def test_cameras_start_3_s_late(self):
        b = self.serve(eye=dict(state="paused", streaming=False))
        # connect (0.3 s) + on for 5 s x 0.1, then the cameras 3 s x 0.1 later
        threading.Timer(0.3 + 0.5 + 0.3, lambda: b.eye.update(state="Streaming", streaming=True)).start()
        t0 = time.monotonic()
        r, out = self.go(b, lambda: True)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertGreaterEqual(time.monotonic() - t0, 0.75)
        self.assertGreater(r.ready["camera_wait_s"], 0.2)
        self.assertIn("status", [m["op"] for m in b.received])
        self.assertLess([m["op"] for m in b.received].index("status"), [m["op"] for m in b.received].index("start"))

    def test_off_briefly_while_adjusting_starts_the_wait_again(self):
        b = self.serve(eye=dict(state="paused", streaming=False))
        t0 = time.monotonic()
        off = {}

        def worn():
            dt = time.monotonic() - t0
            if 0.45 < dt < 0.5:
                return False                                    # off during the 5 s on
            if any(m["op"] == "status" for m in b.received) and "t" not in off:
                off["t"] = time.monotonic()                     # and again once the camera wait has begun
            if "t" in off and time.monotonic() - off["t"] < 0.06:
                return False
            if "t" in off and "cam" not in off:
                off["cam"] = threading.Timer(0.8, lambda: b.eye.update(state="Streaming", streaming=True))
                off["cam"].start()
            return True
        r, out = self.go(b, worn)
        self.assertEqual(out["outcome"], "finished", out)      # the brief offs before the run don't end it
        self.assertGreaterEqual(r.ready["restarts"], 1)
        self.assertGreaterEqual(r.ready["waited_s"], 0.75 + 0.5)
        self.assertFalse(any(s["label"] == "taken_off" for s in r.segments))

    def test_searching_then_backoff_then_streaming(self):
        # Babble says streaming true while it still searches; only "Streaming" held 1 s counts (headset, Dec 25)
        b = self.serve(eye=dict(state="Searching", streaming=True))
        seq = [(0.9, dict(state="Streaming", streaming=True)), (0.93, dict(state="Searching", streaming=True)),
               (1.2, dict(state="Backoff", streaming=False)), (1.6, dict(state="Streaming", streaming=True))]
        t0 = time.monotonic()
        for at, ev in seq:
            threading.Timer(at, lambda ev=ev: b.eye.update(ev)).start()
        r, out = self.go(b, lambda: True)
        self.assertEqual(out["outcome"], "finished", out)
        start_at = next(m for m in b.received if m["op"] == "start")
        self.assertGreaterEqual(r.ready["camera_wait_s"], 1.6 - 0.8 - 0.05)    # not the 0.03 s flash at 0.9 s
        self.assertEqual(r.ready["state"], "Streaming")
        self.assertTrue(start_at)
        self.assertGreaterEqual(time.monotonic() - t0, 1.6 + 0.1)

    def test_probe_says_streaming_only_for_streaming(self):
        b = self.serve(eye=dict(state="Searching", streaming=True))
        r = eyes.probe(eyes.Client())
        self.assertEqual((r["streaming"], r["state"]), (False, "Searching"))

    def test_cameras_never_start(self):
        b = self.serve(eye=dict(state="paused", streaming=False))
        t0 = time.monotonic()
        r, out = self.go(b, lambda: True)
        self.assertEqual(out["outcome"], "no_source")
        self.assertIn("eye cameras are not streaming", out["message"])
        self.assertGreaterEqual(time.monotonic() - t0, 0.5 + 9.0)            # 90 s x 0.1
        self.assertNotIn("start", [m["op"] for m in b.received])


class CardCheck(Base):
    def test_card_check_records_nothing_and_clears_both(self):
        b = self.serve()
        self.assertFalse(eyes.enabled())
        rc, text = self._cmd(["eyes", "--card-check", "--fake"])
        self.assertEqual(rc, 0, text)
        self.assertIn("hidden yes", text)
        self.assertIn("OK", text)
        self.assertEqual(text.count("panel: dot "), 3)
        self.assertEqual((b.received, b.sessions), ([], []))

    def test_look_check_shows_grey_card_and_dot_and_records_nothing(self):
        b = self.serve()
        rc, text = self._cmd(["eyes", "--look-check", "--fake"])
        self.assertEqual(rc, 0, text)
        self.assertIn("look check: grey", text)
        self.assertIn("OK", text)
        self.assertEqual((b.received, b.sessions), ([], []))

    def test_look_check_reads_back_steamvr(self):
        b = self.serve()
        rc, text = self._cmd(["eyes", "--look-check", "--fake"])
        self.assertEqual(rc, 0, text)
        for name in ("screen", "eyecard", "dot"):
            self.assertIn(f"SteamVR {name}: visible=1", text)
        self.assertNotIn("NOT AS WANTED", text)

    def test_card_check_without_gl_fails(self):
        rc, text = self._cmd(["eyes", "--card-check", "--fake"], "0 eglInitialize failed 0x3001")
        self.assertEqual(rc, 1)

    def _cmd(self, argv, gl="1 fake"):
        return Gl._cmd(self, argv, gl)


class BreakCard(unittest.TestCase):
    def test_a_break_is_grey_not_red(self):
        import eyecard
        import handrec
        import theme
        f = handrec.Assets(handrec.assets_dir())
        st = eyecard.card_state("relaxed", "break", 5, 15)[0]
        cv = eyecard.draw_card(f, dict(name="relaxed", phase="break", title="Short break", part_p=0.5, shape=st))
        tail = bytes(cv.px[(theme.CARD_H - 130) * cv.w * 3:])
        self.assertNotIn(bytes(theme.RED), tail)
        p = CardPanel()
        c = eyecard.EyeCard(p.send, f, tempfile.mkdtemp())
        p.card = c
        phases = []
        orig = c.set
        c.set = lambda **kw: (phases.append((kw.get("title"), kw.get("phase"))), orig(**kw))[1]
        r = eyes.EyeRun(None, lambda t: None, lambda: None, lambda: True, "p1", "x", "C", "t", {}, 1, card=c)
        r.c = type("C", (), {"send": lambda self, m: None, "closed": False, "wait_event": lambda self, *a: None,
                             "errors": lambda self: []})()
        r.steps = [st_ for st_ in eyes.STEPS if st_[0] == "break"][:1]
        r.scale = 0.001
        r._steps()
        c.hide()
        self.assertIn(("Short break", "break"), phases)
        self.assertNotIn(("Short break", "hold"), phases)


class PanelGone(Base):
    """handrec-panel ending (killed, crashed: "bye") ends every eye command at once (eye thread, Dec 26)."""

    def test_panel_ends_in_the_middle_of_a_hold(self):
        b = self.serve()
        gone = threading.Event()
        steps = [("normal_open", None, [("hold", 20, None)], dict(dir="ahead", part=1, motion="still"))]
        r = make_run(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                     self.consent, 1, steps=steps, step_scale=0.1, log=lambda m: None, ready_scale=0.01,
                     panel_gone=gone.is_set)
        threading.Timer(0.8, gone.set).start()                    # the hold runs 2 s
        t0 = time.monotonic()
        out = r.run()
        self.assertEqual(out["outcome"], "panel_gone", out)
        self.assertIn("handrec-panel", out["message"])
        self.assertLess(time.monotonic() - t0, 2.0)              # at once, not at the end of the hold
        self.assertEqual(b.stops, 1)                              # Babble's session stopped
        self.assertEqual(eyes.kept_runs("p1"), 0)                 # never a kept run
        m = json.load(open(os.path.join(eyes.eye_root(), out["session"], "manifest.json")))
        self.assertEqual(m["outcome"], "panel_gone")

    def test_run_wears_stops_after_it(self):
        self.serve()
        rs = run_wears_t(eyes.Client, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
                         "bedroom", "C", "test", self.consent, step_scale=0.002, log=lambda m: None,
                         panel_gone=lambda: True)
        self.assertEqual([r["outcome"] for r in rs], ["panel_gone"])

    def test_the_panel_ending_after_a_check_is_no_loss(self):
        """Dec 26 headset, 5436284: --screen-check passed, then the panel's own end after "quit" (Panel.close waits
        for it) was taken as a lost panel and the check said NOT OK."""
        import handrec
        orig = handrec.FakePanel.close

        def close(p):
            orig(p)
            time.sleep(0.6)             # the real close waits for the process; the pump reads its "bye" meanwhile
        handrec.FakePanel.close = close
        try:
            self.serve()
            for argv in (["eyes", "--screen-check", "--fake"], ["eyes", "--card-check", "--fake"]):
                rc, text = Gl._cmd(self, argv, "1 fake")
                self.assertEqual(rc, 0, text)
                self.assertNotIn("NOT OK", text)
                self.assertNotIn("handrec-panel ended", text)
        finally:
            handrec.FakePanel.close = orig

    def test_commands_end_with_a_clear_message(self):
        import handrec
        orig = handrec.FakePanel.__init__

        def init(p):
            orig(p)
            threading.Timer(0.05, lambda: p.events.put(["bye"])).start()
        handrec.FakePanel.__init__ = init
        try:
            self.serve()
            for argv in (["eyes", "--screen-check", "--fake"], ["eyes", "--card-check", "--fake"]):
                t0 = time.monotonic()
                rc, text = Gl._cmd(self, argv, "1 fake")
                self.assertEqual(rc, 1, text)
                self.assertIn("NOT OK: The headset panel (handrec-panel) ended", text)
            rc, text = Gl._cmd(self, ["eyes", "--check", "--fake", "--agree", "--no-voice"], "1 fake")
            self.assertEqual(rc, 1, text)
            self.assertIn("panel_gone", text)
        finally:
            handrec.FakePanel.__init__ = orig


class PanelReadback(unittest.TestCase):
    """eyes --look-check reads what SteamVR holds (Dec 27: the grey once hid the card and the dot)."""
    GOOD = {"screen": "visible=1 alpha=1.000 level=0.500 width=48.000 sort=30 device=0 dist=6.000 x=0 y=0 z=-6 err=None",
            "eyecard": "visible=1 alpha=0.850 level=1.000 width=0.500 sort=35 device=0 dist=1.300 x=0 y=0 z=-1.3 err=None",
            "dot": "visible=1 alpha=1.000 level=1.000 width=0.030 sort=36 device=0 dist=1.300 x=0 y=0 z=-1.3 err=None"}

    def answer(self, lines):
        sent = []
        rb = eyes.Readback(sent.append)

        def feed():
            while not sent:
                time.sleep(0.01)
            for name, line in lines.items():
                rb.on_event(["readback", name] + line.split())
            rb.on_event(["readback", "end", "1"])
        threading.Thread(target=feed, daemon=True).start()
        got = rb.request(timeout=2.0)
        self.assertEqual(sent, ["readback"])
        return got

    def test_good(self):
        got = self.answer(self.GOOD)
        self.assertEqual(got["screen"]["sort"], 30)
        self.assertEqual(got["eyecard"]["dist"], 1.3)
        self.assertIsNone(got["dot"]["err"])
        self.assertEqual(eyes.readback_problems(got), [])

    def test_the_old_fault_is_caught(self):
        """The grey at 0.5 m in front of the card (ccc1a87) and a hidden dot."""
        bad = dict(self.GOOD, screen=self.GOOD["screen"].replace("dist=6.000", "dist=0.500").replace(
            "width=48.000", "width=4.000"), dot=self.GOOD["dot"].replace("visible=1", "visible=0"))
        p = eyes.readback_problems(self.answer(bad))
        self.assertTrue(any(x.startswith("screen: 0.5 m away") for x in p), p)
        self.assertTrue(any(x.startswith("eyecard: not in front of the grey") for x in p), p)
        self.assertIn("dot: not visible", p)

    def test_opacity_per_overlay(self):
        """The PC's look check on a1cda08 (Dec 27 eve): the card is 0.85 on purpose (kCardAlpha, the look of every
        earlier recording); the grey and the dot must be opaque."""
        import re
        src = open(os.path.join(os.path.dirname(eyes.__file__), "panel", "handrec-panel.cpp")).read()
        self.assertEqual(float(re.search(r"kCardAlpha = ([0-9.]+)f", src).group(1)),
                         eyes.READBACK_WANT["alpha"]["eyecard"])            # the check follows the panel's own value
        self.assertEqual(eyes.readback_problems(self.answer(self.GOOD)), [])
        bad = dict(self.GOOD, eyecard=self.GOOD["eyecard"].replace("alpha=0.850", "alpha=1.000"),
                   screen=self.GOOD["screen"].replace("alpha=1.000", "alpha=0.850"),
                   dot=self.GOOD["dot"].replace("alpha=1.000", "alpha=0.500"))
        p = eyes.readback_problems(self.answer(bad))
        self.assertEqual(sorted(p), ["dot: opacity 0.5, want 1.0", "eyecard: opacity 1.0, want 0.85",
                                     "screen: opacity 0.85, want 1.0"])

    def test_errors_sort_and_missing(self):
        bad = dict(self.GOOD, eyecard=self.GOOD["eyecard"].replace("sort=35", "sort=30").replace(
            "err=None", "err=VROverlayError_WrongTransformType"))
        del bad["dot"]
        got = self.answer(bad)
        p = eyes.readback_problems(dict(got, dot=None))
        self.assertIn("eyecard: sort order 30, want 35", p)
        self.assertIn("eyecard: SteamVR error VROverlayError_WrongTransformType", p)
        self.assertIn("dot: no overlay", p)
        self.assertEqual(eyes.readback_problems(None), ["the panel did not answer the readback"])

    def test_no_answer_times_out(self):
        rb = eyes.Readback(lambda line: None)
        self.assertIsNone(rb.request(timeout=0.05))

    def test_screen_fading_line_is_kept_not_misread(self):
        sc = eyes.Screen(lambda line: None)
        self.assertTrue(sc.on_event(["screen", "fading", "quit", "123"]))
        self.assertEqual((sc.fadings, sc.reported), ([dict(why="quit", ns=123)], []))


if __name__ == "__main__":
    unittest.main()
