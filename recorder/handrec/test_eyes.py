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
                 dropped=0, stop_status="complete", eye_frames=1000, no_stopped=False, self_stop_after=None):
        super().__init__(daemon=True)
        self.path, self.captures = path, captures
        self.recording, self.start_error, self.drop_after, self.dropped = recording, start_error, drop_after_segments, dropped
        self.eye = eye if eye is not None else dict(state="streaming", streaming=True, camera_fps=90.0)
        self.received, self.sessions, self.segments, self.busy = [], [], [], False
        self.started_ns = self.stopped_ns = None
        self.stop_status, self.eye_frames, self.no_stopped, self.self_stop_after = (stop_status, eye_frames, no_stopped,
                                                                                    self_stop_after)
        self.stops = 0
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
                                 sources=dict(eye=self.eye, mouth=None)))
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
                        rep(dict(op="status", recording=rec is not None))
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
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, worn or (lambda: self.worn), "p1", "bedroom",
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
        self.assertEqual(set(start["meta"]), {"person", "room", "light", "wear", "app_version", "routine"})
        # one segment per part, every label, step and phase; times inside the session, in order
        want = [(k, label, p) for k, (label, _, parts) in enumerate(eyes.STEPS) for p, _, _ in parts]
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

    def test_the_script_is_242_seconds(self):
        self.assertEqual(sum(s for _, _, parts in eyes.STEPS for _, s, _ in parts), 242)
        self.assertEqual([l for l, _, _ in eyes.STEPS],
                         ["relaxed_dots", "talk", "slow_close", "look_down", "half_dots", "wide", "laugh",
                          "evil_squint", "sun_squint", "sad", "shut_wink", "relaxed_end"])
        for _, _, parts in eyes.STEPS:
            self.assertTrue(all(p in ("ramp", "hold", "rest") for p, _, _ in parts))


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
        rs = eyes.run_wears(eyes.Client, self.said.append, lambda: None, lambda: True, wait_worn, "p1", "bedroom",
                            "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        self.assertEqual([r["outcome"] for r in rs], ["finished"] * 3)
        self.assertEqual(seen, [False, True, False, True])
        self.assertEqual(self.said.count(eyes.LINES["off_on"]), 2)
        self.assertIn(eyes.LINES["all_done"], self.said)
        self.assertEqual(sorted(r["wear"] for r in eyes.list_runs()), [1, 2, 3])
        st = eyes.load_state(eyes.state_path())["p1"]
        self.assertEqual((eyes.kept_runs("p1"), st["wear"]), (3, 3))
        # another command later: all kept, nothing runs
        self.assertEqual(eyes.run_wears(eyes.Client, self.said.append, lambda: None, lambda: True, wait_worn, "p1",
                                        "bedroom", "C", "test", self.consent, log=lambda m: None), [])

    def test_a_wear_only_counts_when_the_headset_came_off(self):
        self.serve()
        # the headset never comes off after run 1: the command ends, run 2 later is still wear 1... only once
        rs = eyes.run_wears(eyes.Client, self.said.append, lambda: None, lambda: True, lambda want: False, "p1",
                            "bedroom", "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        self.assertEqual(len(rs), 1)
        rs = eyes.run_wears(eyes.Client, self.said.append, lambda: None, lambda: True, lambda want: False, "p1",
                            "bedroom", "C", "test", self.consent, step_scale=SCALE, log=lambda m: None)
        self.assertEqual(sorted(r["wear"] for r in eyes.list_runs()), [1, 1])

    def test_stops_on_a_babble_problem(self):
        rs = eyes.run_wears(eyes.Client, self.said.append, lambda: None, lambda: True, lambda want: True, "p1",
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
        go = lambda: eyes.run_wears(eyes.Client, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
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
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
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
        r = eyes.EyeRun(eyes.Client(), self.said.append, voice_wait, lambda: state["worn"], "p1", "bedroom", "C",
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
        r = eyes.probe(eyes.Client())
        self.assertEqual((r["ok"], r["recording"], r["streaming"]), (True, True, True))

    def test_probe_reports_busy_and_no_babble(self):
        handrec = self._cmd_env()
        self.assertIn("no_babble", eyes.probe(eyes.Client())["error"])
        self.assertEqual(handrec.main(["eyes", "--probe"]), 1)
        b = self.serve()
        b.busy = True
        self.assertIn("busy", eyes.probe(eyes.Client())["error"])

    def test_the_check_script_fits_its_limit(self):
        self.assertLessEqual(sum(sec for _, _, g in eyes.CHECK_STEPS for _, sec, _ in g), eyes.CHECK_LIMIT_S)

    def test_a_check_never_counts_as_a_run(self):
        b = self.serve()
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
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
        self.assertEqual([s["label"] for s in b.segments][:1], ["relaxed"])

    def test_the_hard_limit_stops_a_check_by_itself(self):
        b = self.serve()
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                        self.consent, 0, steps=eyes.CHECK_STEPS, step_scale=1.0, log=lambda m: None, kind="check",
                        max_record_s=0.5)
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
        rs = eyes.run_wears(eyes.Client, self.said.append, lambda: None, lambda: True, lambda w: True, "p1",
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
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
                        self.consent, 0, steps=eyes.CHECK_STEPS, step_scale=0.1, log=lambda m: None, kind="check",
                        max_record_s=30, head=FakeHead(fault_after=0.8))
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


class LoopPanel:
    """Answers the screen lines the way handrec-panel does (levels at once, without the glide timing)."""
    def __init__(self):
        self.sent = []
        self.screen = eyes.Screen(self.send)

    def send(self, line):
        self.sent.append(line)
        w = line.split()
        if w[0] == "screen":
            self.screen.on_event(["screen", w[1], "1.000", str(time.monotonic_ns())])
        elif w[0] == "screen-off":
            self.screen.on_event(["screen", "off", "done", str(time.monotonic_ns())])


class ScreenTest(Base):
    def run_screen(self, **kw):
        lp = LoopPanel()
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, kw.pop("worn", lambda: True), "p1", "bedroom",
                        "C", "test", self.consent, 0, steps=eyes.SCREEN_STEPS, step_scale=0.01, log=lambda m: None,
                        kind="screen_test", max_record_s=eyes.SCREEN_LIMIT_S, screen=lp.screen, **kw)
        return lp, r, r.run()

    def test_the_script(self):
        total = sum(sec for st in eyes.SCREEN_STEPS for _, sec, _ in st[2])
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
        r = eyes.EyeRun(eyes.Client(), self.said.append, lambda: None, lambda: True, "p1", "bedroom", "C", "test",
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
        for steps in (eyes.STEPS, eyes.CHECK_STEPS):
            for _, intro, parts in steps:
                self.assertIn(intro, said)
                self.assertTrue(all(c in said for _, _, c in parts if c))


if __name__ == "__main__":
    unittest.main()
