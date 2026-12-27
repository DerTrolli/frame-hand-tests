#!/usr/bin/env python3
"""headwatch.py: the rules on real XRService log lines from the Steam Frame (tests/headwatch/*.log), the journal
reader against a fake journalctl, and record_shots.py ending a run when head tracking breaks (Dec 17)."""
import json, os, subprocess, sys, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import headwatch as hw  # noqa: E402
import record_shots as rs  # noqa: E402
from test_record_poses import FakeXR  # noqa: E402

LOGS = os.path.join(HERE, "tests", "headwatch")
FAKE = os.path.join(LOGS, "fake_journalctl.py")


def replay(name):
    """Feeds a log through Health like the watcher would; returns [(epoch, fault)] each time the fault changes."""
    h, last, out = hw.Health(), None, []
    for line in open(os.path.join(LOGS, name)):
        if line.startswith("#"):
            continue
        t, msg = hw.parse_short_unix(line.rstrip("\n"))
        f = h.fault(t)                  # time passes up to this line: an IMU-only stretch can turn into "lost"
        if f != last:
            out.append((t, f))
            last = f
        k = hw.classify(msg)
        if k:
            h.feed(k, t)
        f = h.fault(t)
        if f != last:
            out.append((t, f))
            last = f
    return out


class Classify(unittest.TestCase):
    def test_real_lines(self):
        cases = {
            "[CVP] Timed out after waiting for a response to a packet for more than 500 ms (unit: 0, "
            "expectedResponsePacketType: 67244035, expectedConfigOperationId: 0, size: 392)": "cvp_timeout",
            "[CVP] System initialization done!": "xr_start",
            "SLAMConsole: [IMUFallback] Enabled, type: DIPr": "fallback_on",
            "SLAMConsole: [IMUFallback] Disabled": "fallback_off",
            "[DCU] [IMUFallback] Disabled with latest prediction:": None,       # the same event twice: one counts
            "Keyframe processing queue is full (1 keyframes), drop keyframe 36976483756452": "kf_full",
            "[UserPresence] Received onLeaveStandby from SteamVR. Setting UserPresenceDetected to 1.": "wake",
            "[UserPresence] Received onEnterStandby from SteamVR. Setting UserPresenceDetected to 0.": "sleep",
            "[CVPWrapper] 320000 CVP operations completed, average wait time for last 20000 packets 0.35ms": None,
            "Frame type mismatch between cameras 0 and 2. Camera upper_left will be replaced with a dummy frame.": None,
        }
        for line, kind in cases.items():
            self.assertEqual(hw.classify(line), kind, line)

    def test_every_rule_is_in_the_journal_pattern(self):
        """journalctl -g filters with PATTERN: a line a rule wants must get through it."""
        import re
        rx = re.compile(hw.PATTERN)
        for line in ("[CVP] Timed out after", "[CVP] System initialization done!", "SLAMConsole: [IMUFallback] Enabled, type: DIPr",
                     "SLAMConsole: [IMUFallback] Disabled", "Keyframe processing queue is full (1 keyframes)",
                     "[UserPresence] Received onLeaveStandby from SteamVR.", "[UserPresence] Received onEnterStandby from SteamVR."):
            self.assertTrue(rx.search(line), line)
            self.assertIsNotNone(hw.classify(line), line)

    def test_parse_short_unix(self):
        self.assertEqual(hw.parse_short_unix("1797538612.123456 frame XRService[2030]: [CVP] Timed out"),
                         (1797538612.123456, "[CVP] Timed out"))
        self.assertEqual(hw.parse_short_unix("-- No entries --"), (None, "-- No entries --"))


class RealLogs(unittest.TestCase):
    """What each recorded incident would have done (times are the Frame's, CET)."""

    def test_dec17_cvp_hang_trips_at_the_timeout(self):
        trips = replay("cvp-dec17.log")
        self.assertEqual([f for _, f in trips], ["cvp"])
        # 20:33:30 CET (19:33:30 UTC), ten minutes before tracking fell to IMU only at 20:44:07
        self.assertEqual(time.strftime("%H:%M:%S", time.gmtime(trips[0][0])), "19:33:30")

    def test_dec17_cvp_hang_ignores_the_wake_and_the_dark_blip(self):
        """20:16:52 wake-up and the 1 s IMU-only moment at 20:20:38 CET (dark room) are not faults."""
        h, seen = hw.Health(), []
        for line in open(os.path.join(LOGS, "cvp-dec17.log")):
            if line[:1].isdigit():
                t, msg = hw.parse_short_unix(line)
                if hw.classify(msg):
                    h.feed(hw.classify(msg), t)
                seen.append((t, h.fault(t)))
        early = [f for t, f in seen if time.strftime("%H:%M:%S", time.gmtime(t)) < "19:33:30"]
        self.assertEqual(set(early), {None})
        self.assertEqual(len(h.blips), 1)               # the dark blip was seen, and was not enough to stop

    def test_dec15_cvp_hang_then_restart_clears(self):
        self.assertEqual([f for _, f in replay("cvp-dec15.log")], ["cvp", None])    # None: the new XRService

    def test_dec17_1802_real_loss_after_the_wake_up_moment(self):
        """17:42:40 (3 s after waking) is not a fault; 18:02:03 CET (AV1 encode at 112-134% CPU) is."""
        trips = replay("lost-dec17-1802.log")
        self.assertEqual(trips[0][1], "lost")
        self.assertEqual(time.strftime("%H:%M", time.gmtime(trips[0][0])), "17:02")

    def test_dec17_1902_wake_up_is_no_fault(self):
        self.assertEqual(replay("wake-dec17-1902.log"), [])

    def test_four_days_of_logs(self):
        """Dec 14-17 in full: the two CVP hangs, and only real losses (not the dozens of wake-ups)."""
        trips = replay("all-dec14-17.log")
        cvp = [t for t, f in trips if f == "cvp"]
        lost = [t for t, f in trips if f == "lost"]
        self.assertEqual(len(cvp), 2)
        self.assertEqual(len(lost), 3)          # Dec 15 00:02, Dec 15 23:00, Dec 17 18:02: all three real
        self.assertNotIn("unstable", [f for _, f in trips])
        self.assertNotIn("backlog", [f for _, f in trips])


class Rules(unittest.TestCase):
    def test_cvp_latches_until_xrservice_restarts(self):
        h = hw.Health()
        h.feed("cvp_timeout", 10)
        self.assertEqual(h.fault(1000), "cvp")
        h.feed("fallback_off", 1001)
        self.assertEqual(h.fault(1002), "cvp")
        h.feed("xr_start", 1003)
        self.assertIsNone(h.fault(1004))

    def test_lost_needs_more_than_the_grace(self):
        h = hw.Health()
        h.feed("fallback_on", 100)
        self.assertIsNone(h.fault(100 + hw.Health.GRACE_S))
        self.assertEqual(h.fault(100 + hw.Health.GRACE_S + 0.1), "lost")
        h.feed("fallback_off", 110)
        self.assertIsNone(h.fault(111))             # lost clears when tracking is back
        self.assertEqual(h.tripped, [(100 + hw.Health.GRACE_S + 0.1, "lost")])

    def test_wake_up_and_standby_are_ignored(self):
        h = hw.Health()
        h.feed("wake", 50)
        h.feed("fallback_on", 53)
        self.assertIsNone(h.fault(70))
        h.feed("sleep", 80)
        h.feed("fallback_on", 80)
        self.assertIsNone(h.fault(500))
        h.feed("kf_full", 501)
        h.feed("kf_full", 502)
        h.feed("kf_full", 503)
        self.assertIsNone(h.fault(504))

    def test_loss_starting_in_the_wake_window_still_counts(self):
        """XRService logs "Enabled" once: a loss that begins 3 s after waking and never ends must still trip
        (review, Dec 18: it was dropped for good)."""
        h = hw.Health()
        h.feed("wake", 50)
        h.feed("fallback_on", 53)
        self.assertIsNone(h.fault(50 + hw.Health.WAKE_S + hw.Health.GRACE_S))
        self.assertEqual(h.fault(50 + hw.Health.WAKE_S + hw.Health.GRACE_S + 0.1), "lost")

    def test_same_after_a_new_xrservice(self):
        h = hw.Health()
        h.feed("xr_start", 10)
        h.feed("fallback_on", 11)
        self.assertEqual(h.fault(10 + hw.Health.WAKE_S + hw.Health.GRACE_S + 1), "lost")

    def test_wake_up_moment_is_not_a_blip(self):
        h = hw.Health()
        for w in (100, 300, 500):
            h.feed("wake", w)
            h.feed("fallback_on", w + 2)
            h.feed("fallback_off", w + 3)
        self.assertEqual(len(h.blips), 0)
        self.assertIsNone(h.fault(600))

    def test_three_blips_are_unstable(self):
        h = hw.Health()
        for t in (100, 140, 180):
            h.feed("fallback_on", t)
            h.feed("fallback_off", t + 1)
        self.assertEqual(h.fault(200), "unstable")

    def test_blips_far_apart_are_fine(self):
        h = hw.Health()
        for t in (100, 300, 500):
            h.feed("fallback_on", t)
            h.feed("fallback_off", t + 1)
        self.assertIsNone(h.fault(600))

    def test_keyframe_backlog(self):
        h = hw.Health()
        h.feed("kf_full", 1)
        h.feed("kf_full", 20)
        h.feed("kf_full", 40)
        self.assertIsNone(h.fault(41))              # one now and then: no
        h.feed("kf_full", 41)
        h.feed("kf_full", 42)
        self.assertEqual(h.fault(43), "backlog")


def watch(follow=None, backlog=None, env=None, since=1.0, clock=time.time):
    env = dict(env or {})
    if follow is not None:
        env["FAKE_JOURNAL_FOLLOW"] = follow
    if backlog is not None:
        env["FAKE_JOURNAL_BACKLOG"] = backlog
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        logs = []
        faults = []
        w = hw.HeadWatch(journalctl=FAKE, since=since, log=logs.append, on_fault=faults.append, clock=clock).start()
        w.ready.wait(10)
        return w, logs, faults
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


class WaitCameras(unittest.TestCase):
    def test_head_fault_ends_the_camera_wait_at_once(self):
        class Recv:
            closed = threading.Event()
            last_frame_t = time.monotonic() - 10
        class Head:
            def fault(self):
                return "cvp"
            def tripped_since(self, t0):
                return "cvp"
        sess = rs.Session(tempfile.mkdtemp(), "C", [rs.SHOTS[0]], Recv(), None, {}, quiet=True)
        sess.say = lambda t: None
        sess.head = Head()
        t = time.time()
        self.assertFalse(sess.wait_cameras(limit=30, sleep=lambda d: time.sleep(0.01)))
        self.assertLess(time.time() - t, 2)


class Journal(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()

    def write(self, name, text):
        p = os.path.join(self.td, name)
        open(p, "w").write(text)
        return p

    def test_backlog_since_xrservice_start_counts(self):
        """A CVP timeout an hour ago still blocks: nothing in that XRService works any more."""
        w, logs, faults = watch(backlog=os.path.join(LOGS, "cvp-dec17.log"))
        try:
            self.assertTrue(w.available())
            self.assertEqual(w.fault(), "cvp")
            self.assertEqual(faults, ["cvp"])
        finally:
            w.stop()

    def test_follow_trips_live_and_calls_back_once(self):
        follow = self.write("f", "+0.3 SLAMConsole: [IMUFallback] Disabled\n+0.5 [CVP] Timed out after waiting\n"
                                 "+0.6 [CVP] Timed out after waiting\n")
        w, logs, faults = watch(follow=follow)
        try:
            for _ in range(50):
                if w.fault():
                    break
                time.sleep(0.05)
            time.sleep(0.3)
            self.assertEqual(w.fault(), "cvp")
            self.assertEqual(faults, ["cvp"])
            self.assertIn("cvp", json.dumps(w.summary()))
        finally:
            w.stop()

    def test_lost_by_time_alone(self):
        follow = self.write("f", "+0.1 SLAMConsole: [IMUFallback] Enabled, type: DIPr\n")
        now = [time.time()]
        w, logs, faults = watch(follow=follow, clock=lambda: now[0])
        try:
            time.sleep(0.5)
            self.assertIsNone(w.fault())
            now[0] += hw.Health.GRACE_S + 5
            w.tick()
            self.assertEqual(w.fault(), "lost")
            self.assertEqual(faults, ["lost"])
        finally:
            w.stop()

    def test_journalctl_without_pattern_matching(self):
        calls = self.write("calls", "")
        follow = self.write("f", "+0.2 [CVP] Timed out after waiting\n")
        w, logs, faults = watch(follow=follow, backlog=os.path.join(LOGS, "wake-dec17-1902.log"),
                                env=dict(FAKE_JOURNAL_NO_GREP="1", FAKE_JOURNAL_CALLS=calls))
        try:
            for _ in range(60):
                if w.fault():
                    break
                time.sleep(0.05)
            self.assertEqual(w.fault(), "cvp")
            lines = open(calls).read().splitlines()
            self.assertTrue(any("-g" not in l.split() and "-f" in l.split() for l in lines), lines)
            self.assertTrue(any("-g" not in l.split() and "-f" not in l.split() for l in lines), lines)
        finally:
            w.stop()

    def test_no_journalctl_never_blocks(self):
        w = hw.HeadWatch(journalctl="/nonexistent/journalctl", since=1.0).start()
        self.assertTrue(w.ready.wait(2))
        self.assertFalse(w.available())
        self.assertIsNone(w.fault())
        w.stop()

    def test_stop_ends_the_follower(self):
        w, _, _ = watch(follow=self.write("f", ""))
        proc = w.proc
        w.stop()
        self.assertIsNotNone(proc.poll())


class Recorder(unittest.TestCase):
    """record_shots.py run --auto with the fake camera feed and a fake journal."""

    def run_rec(self, td, env, only="ref,r_palm,l_palm"):
        sock, out = os.path.join(td, "camtap.sock"), os.path.join(td, "s")
        fake = FakeXR(sock)
        fake.start()
        e = dict(os.environ, FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1", FHT_IR_LED=os.path.join(td, "none"),
                 FHT_TEST_SECONDS="1", FHT_HEADWATCH_JOURNALCTL=FAKE, FHT_HEADWATCH_SINCE="1")
        e.update(env)
        try:
            p = subprocess.run([sys.executable, os.path.join(HERE, "record_shots.py"), "run", "--light", "C", "--only",
                                only, "--out", out, "--quiet", "--no-stdin", "--auto", "--start", "timer",
                                "--pause", "0.2"], env=e, capture_output=True, text=True, timeout=300)
        finally:
            fake.stop = True
        return p, out

    def test_fault_mid_run_stops_and_keeps_the_finished_takes(self):
        with tempfile.TemporaryDirectory() as td:
            follow = os.path.join(td, "follow")
            # the fault comes once the ref take is in the manifest (a fixed +3.5 s raced it on a slow CI runner)
            man_path = os.path.join(td, "s", "manifest.json")
            open(follow, "w").write(f'?{man_path}|"id": "ref"|[CVP] Timed out after waiting for a response to a packet\n')
            p, out = self.run_rec(td, dict(FAKE_JOURNAL_FOLLOW=follow))
            self.assertEqual(p.returncode, 4, p.stdout[-2000:] + p.stderr[-2000:])
            man = json.load(open(os.path.join(out, "manifest.json")))
            self.assertEqual(man["outcome"], "head tracking")
            self.assertIn("ref", [x["id"] for x in man["poses"]])          # finished takes stay
            self.assertLess(len(man["poses"]), 3)                            # the run did not go on
            self.assertEqual(man["head_tracking"]["fault"], "cvp")
            self.assertIn(rs.HEAD_LOST, p.stderr + p.stdout)
            for r in man.get("rejected", []):                                # a cut take is set aside, not lost
                self.assertEqual(r["why"], "camera: head tracking")

    def test_loss_that_recovers_still_ends_the_run(self):
        """6 s on IMU only, back before the next check: the person saw the world freeze, so the run ends anyway."""
        with tempfile.TemporaryDirectory() as td:
            follow = os.path.join(td, "follow")
            open(follow, "w").write("+3.0 SLAMConsole: [IMUFallback] Enabled, type: DIPr\n"
                                    "+9.5 SLAMConsole: [IMUFallback] Disabled\n")
            p, out = self.run_rec(td, dict(FAKE_JOURNAL_FOLLOW=follow), only="ref,r_palm,l_palm,r_back,l_back")
            self.assertEqual(p.returncode, 4, p.stdout[-2000:] + p.stderr[-2000:])
            man = json.load(open(os.path.join(out, "manifest.json")))
            self.assertEqual(man["outcome"], "head tracking")
            self.assertEqual([f for _, f in man["head_tracking"]["tripped"]], ["lost"])

    def test_broken_xrservice_records_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            p, out = self.run_rec(td, dict(FAKE_JOURNAL_BACKLOG=os.path.join(LOGS, "cvp-dec15.log").replace(
                "cvp-dec15", "cvp-dec17")))
            self.assertEqual(p.returncode, 4, p.stderr[-2000:])
            self.assertIn("ERROR: head tracking", p.stderr)
            self.assertFalse(os.path.exists(out))                            # no empty session folder

    def test_healthy_run_is_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            p, out = self.run_rec(td, dict(FAKE_JOURNAL_BACKLOG=os.path.join(LOGS, "wake-dec17-1902.log")), only="ref,r_palm")
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            man = json.load(open(os.path.join(out, "manifest.json")))
            self.assertEqual(man["outcome"], "finished")
            self.assertIsNone(man["head_tracking"]["fault"])
            self.assertTrue(man["head_tracking"]["available"])

    def test_no_headwatch_flag(self):
        with tempfile.TemporaryDirectory() as td:
            p, out = self.run_rec(td, dict(FAKE_JOURNAL_BACKLOG=os.path.join(LOGS, "cvp-dec17.log"),
                                           FHT_NO_HEADWATCH="1"), only="ref")
            self.assertEqual(p.returncode, 0, p.stderr[-2000:])
            self.assertNotIn("head_tracking", json.load(open(os.path.join(out, "manifest.json"))))


class Phrases(unittest.TestCase):
    def test_new_sentences_get_a_voice(self):
        self.assertIn(rs.HEAD_LOST, rs.PHRASES)


if __name__ == "__main__":
    unittest.main()
