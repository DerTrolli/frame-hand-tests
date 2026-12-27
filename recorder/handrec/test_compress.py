"""python3 -m unittest test_compress (no ffmpeg needed: a stand-in encoder)."""
import json
import os
import sys
import tempfile
import textwrap
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compress  # noqa: E402

FAKE = textwrap.dedent('''
    import json, os, sys, time
    s = sys.argv[1]
    open(os.path.join(os.path.dirname(s), "argv.txt"), "a").write(" ".join(sys.argv[1:]) + "\\n")
    takes = sorted(r for r, _, fs in os.walk(s) if "frames.csv" in fs)
    if os.environ.get("FAKE_SILENT"):           # a stuck encoder: no line at all
        time.sleep(60)
    rc = int(os.environ.get("FAKE_RC", "0"))
    fail = os.path.join(os.path.dirname(s), "fail_left")     # fail this many runs, then work
    if os.path.exists(fail):
        n = int(open(fail).read())
        if n > 0:
            open(fail, "w").write(str(n - 1))
            rc = 1
    for k, t in enumerate(takes):
        print(f"PROGRESS {k} {len(takes)} {t}", flush=True)
        time.sleep(float(os.environ.get("FAKE_SLEEP", "0.05")))
        if rc:
            continue
        json.dump({"codec": "av1_crf35", "cameras": {"0": {"bytes": 1}}}, open(os.path.join(t, "compressed.json"), "w"))
        if "--keep-raw" not in sys.argv:
            for f in os.listdir(t):
                if f.endswith(".kept.raw"):
                    os.remove(os.path.join(t, f))
    print(f"PROGRESS {len(takes)} {len(takes)} done", flush=True)
    sys.exit(rc)
''')


def make_session(root, name, takes=2):
    s = os.path.join(root, name)
    for k in range(takes):
        t = os.path.join(s, f"t{k}")
        os.makedirs(t)
        open(os.path.join(t, "frames.csv"), "w").write("node,width,height,file_offset\n0,4,4,0\n")
        open(os.path.join(t, "cam0.kept.raw"), "wb").write(b"\0" * 16)      # a thinned take (Dec 22 format)
        json.dump({"stride": 3, "cameras": {"0": {"frames": 1, "kept": [0], "width": 4, "height": 4}}},
                  open(os.path.join(t, "thinned.json"), "w"))
    return s


class Compress(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.td.name, "shots")
        self.ob = os.path.join(self.td.name, "outbox")
        self.enc = os.path.join(self.td.name, "fake_encode.py")
        open(self.enc, "w").write(FAKE)
        self.mode = "full"
        self.comps = []

    def tearDown(self):
        for c in self.comps:            # stop the workers before their folders go away
            c.close()
            c.join(5)
        for k in ("FAKE_SLEEP", "FAKE_RC", "FAKE_SILENT"):
            os.environ.pop(k, None)
        self.td.cleanup()

    def comp(self, **kw):
        c = compress.Compressor(mode=lambda: self.mode, encoder=self.enc, outbox=self.ob, poll_s=0.05, **kw)
        c.start()
        self.comps.append(c)
        return c

    def wait(self, cond, s=10):
        t0 = time.time()
        while not cond() and time.time() - t0 < s:
            time.sleep(0.05)
        self.assertTrue(cond())

    def test_needs_compress(self):
        s = make_session(self.root, "a")
        self.assertTrue(compress.needs_compress(s))
        for t in ("t0", "t1"):
            json.dump({"cameras": {"0": {}}}, open(os.path.join(s, t, "compressed.json"), "w"))
        # encoded, but the power went before the raw file was deleted: still to do (encode_session skips the camera
        # and removes the file)
        self.assertTrue(compress.needs_compress(s))
        for t in ("t0", "t1"):
            os.remove(os.path.join(s, t, "cam0.kept.raw"))
        self.assertFalse(compress.needs_compress(s))

    def test_a_failed_session_is_tried_again_in_the_same_app_run(self):
        """Dec 23: one failure (a suspend in the middle, a busy encoder) used to wait for the next app start."""
        s = make_session(self.root, "a")
        open(os.path.join(self.root, "fail_left"), "w").write("1")
        c = compress.Compressor(mode=lambda: self.mode, encoder=self.enc, outbox=self.ob, poll_s=0.05)
        c.RETRY_S = 0.3
        c.start()
        self.comps.append(c)
        c.add(s, released=True)
        self.wait(lambda: s in c.finished)
        self.assertEqual(c.tries[s], 1)
        self.assertFalse(compress.needs_compress(s))

    def test_retries_stop_after_max_tries(self):
        os.environ["FAKE_RC"] = "1"
        s = make_session(self.root, "a")
        c = compress.Compressor(mode=lambda: self.mode, encoder=self.enc, outbox=self.ob, poll_s=0.05)
        c.RETRY_S = 0.1
        c.start()
        self.comps.append(c)
        c.add(s)
        self.wait(lambda: c.tries.get(s) == c.MAX_TRIES)
        time.sleep(0.5)
        self.assertEqual(c.tries[s], c.MAX_TRIES)
        self.assertFalse(c.busy)
        self.assertTrue(os.path.isfile(os.path.join(s, "t0", "cam0.kept.raw")))     # frames kept

    def test_a_silent_encoder_is_stopped_but_not_while_paused(self):
        os.environ["FAKE_SILENT"] = "1"
        s = make_session(self.root, "a")
        c = compress.Compressor(mode=lambda: self.mode, encoder=self.enc, outbox=self.ob, poll_s=0.05)
        c.STUCK_S, c.RETRY_S = 1.0, 60
        c.start()
        self.comps.append(c)
        self.mode = "light"                 # picked up: paused time does not count
        c.add(s)
        self.mode = "full"
        self.wait(lambda: c.proc is not None)
        self.mode = "light"
        time.sleep(2.0)
        self.assertTrue(c.proc is not None and c.paused)
        self.mode = "full"
        self.wait(lambda: s in c.failed, 10)
        self.assertTrue(os.path.isfile(os.path.join(s, "t0", "cam0.kept.raw")))

    def test_wants_awake_only_while_set_down_with_work(self):
        os.environ["FAKE_SLEEP"] = "0.5"
        s = make_session(self.root, "a", takes=3)
        c = self.comp()
        self.assertFalse(c.wants_awake())
        c.add(s)
        self.wait(lambda: c.proc is not None)
        self.assertTrue(c.wants_awake())
        self.mode = "light"
        self.assertFalse(c.wants_awake())
        self.mode = "full"
        self.wait(lambda: s in c.finished)
        self.assertFalse(c.wants_awake())

    def test_hardware_hevc_kept_frames_go_after_the_check_and_set_down_settings(self):
        """Dec 22 (Trolli): thinned + compressed is the format; kept.raw goes once every frame passed its check."""
        s = make_session(self.root, "a")
        c = self.comp()
        c.add(s)
        self.wait(lambda: s in c.finished)
        argv = open(os.path.join(self.root, "argv.txt")).read()
        self.assertNotIn("--keep-raw", argv)
        self.assertIn("--codec hevc_hw_qp26", argv)
        self.assertIn("--threads 4", argv)
        self.assertIn("--cpus 0-3", argv)
        self.assertIn("--timeout-per-frame 0", argv)

    def test_outbox_only_after_the_visit_is_over(self):
        s = make_session(self.root, "a")
        c = self.comp()
        c.add(s)
        self.wait(lambda: s in c.finished)
        self.assertEqual(compress.outbox_list(self.ob, stale_s=0)["ready"], [])   # "Delete my recording" still possible
        c.release([s])
        ready = compress.outbox_list(self.ob, stale_s=0)["ready"]
        self.assertEqual([r["name"] for r in ready], ["a"])
        compress.outbox_mark_sent("a", self.ob)
        self.assertEqual(compress.outbox_list(self.ob, stale_s=0)["ready"], [])
        with self.assertRaises(ValueError):
            compress.outbox_mark_sent("../x", self.ob)

    def test_no_pull_while_it_may_be_worn(self):
        self.mode = "light"
        c = self.comp()
        self.wait(lambda: os.path.exists(os.path.join(self.ob, "state.json")))
        self.assertFalse(compress.outbox_list(self.ob)["may_send"])
        self.mode = "full"
        time.sleep(0.2)
        self.assertTrue(compress.outbox_list(self.ob)["may_send"])
        c.close()

    def test_paused_while_a_take_records(self):
        os.environ["FAKE_SLEEP"] = "0.6"
        s = make_session(self.root, "a", takes=3)
        c = self.comp()
        c.add(s)
        self.wait(lambda: c.proc is not None)
        self.mode = "hold"
        self.wait(lambda: c.paused)
        self.assertIn("set down", c.text())
        time.sleep(1.0)
        self.assertNotIn(s, c.finished)          # stopped, not done
        self.mode = "full"
        self.wait(lambda: s in c.finished, 15)

    def test_hold_really_stops_the_cpu_load_of_the_encoder_and_its_children(self):
        """C9 desk check: ffmpeg used 111% of a core while a group recorded. A held encoder (and the ffmpeg it runs, a
        child process) must use no CPU at all; measured from /proc, not from our own flag."""
        if not os.path.isdir("/proc/self/task"):
            self.skipTest("needs /proc")
        burn = os.path.join(self.td.name, "burn.py")
        pidf = os.path.join(self.td.name, "child.pid")
        open(burn, "w").write(textwrap.dedent(f'''
            import os, subprocess, sys, time
            c = subprocess.Popen([sys.executable, "-c", "while True: pass"])     # stands in for ffmpeg
            open({pidf!r}, "w").write(str(c.pid))
            while True:
                time.sleep(0.05)
        '''))
        c = self.comp()
        c.encoder = burn
        c.add(make_session(self.root, "a"))
        self.wait(lambda: os.path.exists(pidf) and open(pidf).read().strip())
        child = open(pidf).read().strip()

        def cpu_s(dt=0.5):
            def ticks():
                f = open(f"/proc/{child}/stat").read().rsplit(")", 1)[1].split()
                return int(f[11]) + int(f[12])
            a = ticks()
            time.sleep(dt)
            return (ticks() - a) / os.sysconf("SC_CLK_TCK") / dt
        self.assertGreater(cpu_s(), 0.3)                 # it really burns before
        self.mode = "hold"
        self.wait(lambda: c.paused)
        time.sleep(0.2)
        self.assertLess(cpu_s(1.0), 0.02)                # and nothing while held
        self.mode = "full"
        self.wait(lambda: not c.paused)
        self.assertGreater(cpu_s(), 0.3)                 # and goes on afterwards
        c.close()
        c._signal(__import__("signal").SIGKILL)

    def test_nothing_starts_while_holding(self):
        s = make_session(self.root, "a")
        self.mode = "hold"
        c = self.comp()
        c.add(s)
        time.sleep(0.4)
        self.assertIsNone(c.proc)
        self.mode = "full"
        self.wait(lambda: s in c.finished)
        self.assertIn("--threads 4", open(os.path.join(self.root, "argv.txt")).read())

    def test_never_encodes_while_the_headset_may_be_worn(self):
        """Dec 17 18:01: one AV1 thread (112-134% CPU) started while Trolli still wore the headset; 20 s later SteamVR
        head tracking fell back to IMU only and passthrough went black. Maybe worn = nothing starts, and a running
        encoder is paused the moment the headset is put on again."""
        os.environ["FAKE_SLEEP"] = "0.6"
        s = make_session(self.root, "a", takes=3)
        self.mode = "light"
        c = self.comp()
        c.add(s)
        time.sleep(0.4)
        self.assertIsNone(c.proc)
        self.assertIn("set down", c.text())
        self.mode = "full"
        self.wait(lambda: c.proc is not None)
        self.mode = "light"                       # put on again
        self.wait(lambda: c.paused)
        time.sleep(1.0)
        self.assertNotIn(s, c.finished)
        self.mode = "full"
        self.wait(lambda: s in c.finished, 15)

    def test_failed_session_never_goes_out(self):
        os.environ["FAKE_RC"] = "1"
        s = make_session(self.root, "a")
        c = self.comp()
        c.add(s, released=True)
        self.wait(lambda: s in c.failed)
        self.assertEqual(compress.outbox_list(self.ob, stale_s=0)["ready"], [])

    def test_cancel_before_delete(self):
        os.environ["FAKE_SLEEP"] = "1.0"
        s = make_session(self.root, "a", takes=3)
        c = self.comp()
        c.add(s, released=True)
        self.wait(lambda: c.proc is not None)
        c.cancel(s)
        self.wait(lambda: not c.busy, 15)
        self.assertNotIn(s, c.finished)
        self.assertEqual(compress.outbox_list(self.ob, stale_s=0)["ready"], [])

    def test_full_raw_sessions_are_left_for_the_pc(self):
        """Older sessions and the test set keep every frame raw: the headset never encodes them."""
        s = make_session(self.root, "old")
        for t in ("t0", "t1"):
            os.rename(os.path.join(s, t, "cam0.kept.raw"), os.path.join(s, t, "cam0.raw"))
            os.remove(os.path.join(s, t, "thinned.json"))
        self.assertFalse(compress.needs_compress(s))
        c = self.comp()
        c.add(s)
        c.add_pending(self.root)
        self.assertFalse(c.busy)

    def test_pending_from_an_earlier_run(self):
        a = make_session(self.root, "a")
        b = make_session(self.root, "b")
        for t in ("t0", "t1"):
            json.dump({"cameras": {"0": {}}}, open(os.path.join(b, t, "compressed.json"), "w"))
            os.remove(os.path.join(b, t, "cam0.kept.raw"))
        c = self.comp()
        c.add_pending(self.root)
        self.wait(lambda: a in c.finished)
        names = sorted(r["name"] for r in compress.outbox_list(self.ob, stale_s=0)["ready"])
        self.assertEqual(names, ["a", "b"])        # earlier visits are over


class Hold(unittest.TestCase):
    """Dec 23 headset test: a logind sleep inhibitor started with systemd-run --user held off Steam's suspend with the
    display in standby. The screens must stay off (Trolli); time cap and battery limit (coordinator)."""

    def setUp(self):
        self.cmds, self.t, self.batt, self.rc = [], 0.0, (80, False), 0
        self.h = compress.SleepHold(run=self.fake_run, clock=lambda: self.t, battery=lambda: self.batt, log=lambda m: None)

    def fake_run(self, cmd, **kw):
        self.cmds.append(cmd)
        rc = self.rc if cmd[0] == "systemd-run" else 0
        return compress.subprocess.CompletedProcess(cmd, rc, "", "Interactive authentication required." if rc else "")

    def starts(self):
        return [c for c in self.cmds if c[0] == "systemd-run"]

    def test_held_only_while_it_encodes_and_never_touches_the_screens(self):
        self.assertIsNone(self.h.update(False))
        self.assertEqual(self.h.update(True), "on")
        c = self.starts()[0]
        self.assertIn("--user", c)
        self.assertIn("RuntimeMaxSec=1800", c)                  # ends by itself even if the app dies
        i = c.index("systemd-inhibit")
        self.assertEqual(c[i + 1:i + 3], ["--what=sleep", "--mode=block"])
        self.assertIsNone(self.h.update(True))
        self.t = 100
        self.assertEqual(self.h.update(False), "off")
        self.assertEqual(self.cmds[-1], ["systemctl", "--user", "stop", compress.HOLD_UNIT])
        self.assertFalse(any("keepawake" in " ".join(c) or "turnOffScreens" in " ".join(c) for c in self.cmds))

    def test_time_cap_per_hold_and_per_app_run(self):
        self.h.update(True)
        self.t = compress.HOLD_MAX_S
        self.assertEqual(self.h.update(True), "off")            # cap reached while still encoding: let it sleep
        self.assertEqual(self.h.update(True), "on")             # the rest of this app run's allowance
        self.assertIn(f"RuntimeMaxSec={compress.HOLD_TOTAL_S - compress.HOLD_MAX_S}", self.starts()[-1])
        self.t += compress.HOLD_TOTAL_S
        self.assertEqual(self.h.update(True), "off")
        self.assertIsNone(self.h.update(True))                  # used up: no more holds in this app run
        self.assertEqual(len(self.starts()), 2)

    def test_battery_limit(self):
        self.batt = (compress.BATTERY_MIN - 1, False)
        self.assertIsNone(self.h.update(True))
        self.assertEqual(self.starts(), [])
        self.batt = (compress.BATTERY_MIN - 1, True)            # on the charger: fine
        self.assertEqual(self.h.update(True), "on")
        self.batt = (compress.BATTERY_MIN - 1, False)           # unplugged while held: released
        self.t = 10
        self.assertEqual(self.h.update(True), "off")
        self.batt = (None, False)                               # no battery found: the time cap still applies
        self.assertEqual(self.h.update(True), "on")

    def test_a_refused_hold_is_not_asked_again_at_once(self):
        self.rc = 1
        self.assertIsNone(self.h.update(True))
        self.assertIsNone(self.h.update(True))
        self.assertEqual(len(self.starts()), 1)
        self.rc, self.t = 0, compress.HOLD_RETRY_S + 1
        self.assertEqual(self.h.update(True), "on")

    def test_steam_suspend_seen_in_the_journal(self):
        def run(out, rc):
            return lambda cmd, **kw: compress.subprocess.CompletedProcess(cmd, rc, out, "")
        line = "CSleepController::BeginSuspend: suspend imminent in 30s"
        self.assertTrue(compress.steam_suspend_refused(100, run=run(line + "\n", 0)))
        self.assertFalse(compress.steam_suspend_refused(100, run=run("", 1)))
        self.assertIsNone(compress.steam_suspend_refused(100, run=run("", 2)))     # no journal: caller decides

    def test_battery_reads_sysfs(self):
        with tempfile.TemporaryDirectory() as d:
            for n, files in (("battery", dict(type="Battery", capacity="57", status="Discharging")),
                             ("usb", dict(type="USB", online="0"))):
                os.makedirs(os.path.join(d, n))
                for k, v in files.items():
                    open(os.path.join(d, n, k), "w").write(v + "\n")
            self.assertEqual(compress.battery(d), (57, False))
            open(os.path.join(d, "usb", "online"), "w").write("1\n")
            self.assertEqual(compress.battery(d), (57, True))
        self.assertEqual(compress.battery("/nonexistent"), (None, False))


if __name__ == "__main__":
    unittest.main()
