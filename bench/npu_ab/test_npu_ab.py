#!/usr/bin/env python3
"""Tests for npu_ab.sh (with fake systemctl/journalctl/player, nothing real is touched) and npu_ab_report.py.
Run: python3 bench/npu_ab/test_npu_ab.py"""
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import warnings

warnings.simplefilter("ignore", ResourceWarning)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import npu_ab_report as rep  # noqa: E402

SH = os.path.join(HERE, "npu_ab.sh")

FAKE_JOURNAL = r"""#!/usr/bin/env bash
# fake journalctl: lines for whatever tracker + backbone is installed now
CONF="$HOME/.config/frame-hand-tracking/handtracking.conf"
arm=$(head -c 1 "$HOME/.local/share/frame-hand-tracking/bin/fht-trackerd.arm" 2>/dev/null || echo O)
bb=$(grep -E '^umetrack_backbone' "$CONF" | sed 's/.*= *//')
case "$arm$bb" in
  Ancnn_int8|Oncnn_int8) where="ncnn (ncnn_int8)";;
  *cdsp_hmx) where="CDSP HMX (cdsp_hmx)";;
  *) where="ncnn ($bb)";;
esac
fail=$(cat "$HOME/fail_arm" 2>/dev/null || true)
if [[ "$*" == *short-unix* ]]; then
  cat "$HOME/journal.txt" 2>/dev/null
  exit 0
fi
# like the real journal: with $HOME/old_line, the OLD tracker's 10 s line falls in the same second as the restart,
# and on the first look after the restart the new tracker has printed nothing yet (Dec 23 17:28 failure)
n=$(( $(cat "$HOME/jcalls" 2>/dev/null || echo 0) + 1 )); echo $n > "$HOME/jcalls"
[ -f "$HOME/old_line" ] && echo "fht-trackerd: 240 frames/s in (120 scene, 120 dark), 30.0 sets/s tracked, backend 7.9 ms avg / 12.0 max"
echo "Started UmeFrame daemon (camera frames -> hand tracking -> SteamVR drivers)."
[ -f "$HOME/old_line" ] && [ "$n" -le 2 ] && exit 0
tenv=$(cat "$HOME/tracker_env" 2>/dev/null || true)
if [[ "$tenv" == *FHT_TEST_CDSP_FAIL_LOAD=1* ]]; then
  echo "fht-trackerd: umetrack: cdsp_hmx unavailable (cdsp_hmx: test failure (FHT_TEST_CDSP_FAIL_LOAD)); falling back to ncnn_fp16"
  where="ncnn (ncnn_fp16)"
fi
if [[ "$tenv" == *FHT_TEST_CDSP_FAIL_RUNS=* ]] && [ ! -f "$HOME/no_hand" ]; then
  echo "fht-trackerd: cdsp_hmx: 3 consecutive failures (cdsp_hmx: test failure (FHT_TEST_CDSP_FAIL_RUNS)); falling back to CPU ncnn_fp16"
  echo "fht-trackerd: 240 frames/s in (120 scene, 120 dark), 30.0 sets/s tracked, backend 9.0 ms avg / 14.0 max"
fi
if [ "$fail" = "$arm" ]; then echo "fht-trackerd: cdsp_hmx unavailable (CDSP is running stock firmware); using ncnn_fp16"; fi
echo "fht-trackerd: umetrack: image backbone in $where, the rest in ONNX Runtime"
echo "fht-trackerd: 30 frames/s in (30 scene, 0 dark), 29.0 sets/s tracked, backend 9.0 ms avg / 14.0 max, 0 sets skipped (busy), sets full/partial 1/0, 4 image buffers"
[ "$arm" = C ] && echo "fht-trackerd: cdsp_hmx: 290 runs, 7.10 ms mean, 0 failed (last 10 s)"
[ "$arm" = N ] || echo "fht-trackerd: backend spread: p50 8.25 ms, p95 12.50 ms over 290 sets; hands in packets: left 90%, right 88% of 900 packets"
echo "fht-trackerd: battery: 9.60 W avg (9.10 to 10.20), Discharging; tracker CPU 36% of one core"
"""


def elf(path, tag):
    b = bytearray(64)
    b[0:4] = b"\x7fELF"
    b[18] = 0xB7
    with open(path, "wb") as f:
        f.write(bytes(b))


class Env:
    def __init__(self):
        self.d = tempfile.mkdtemp()
        self.home = os.path.join(self.d, "home")
        self.bin = os.path.join(self.home, ".local/share/frame-hand-tracking/bin")
        self.conf = os.path.join(self.home, ".config/frame-hand-tracking/handtracking.conf")
        self.ab = os.path.join(self.home, "npu-ab")
        self.fake = os.path.join(self.d, "fake")
        for p in (self.bin, os.path.dirname(self.conf), os.path.join(self.ab, "cues"), self.fake,
                  os.path.join(self.d, "power/BAT0")):
            os.makedirs(p, exist_ok=True)
        with open(self.conf, "w") as f:
            f.write("enabled = 1\numetrack_backbone = cdsp_hmx\ntrolli_finder = replace\n")
        elf(os.path.join(self.bin, "fht-trackerd"), "O")
        for x in "ABC":
            elf(os.path.join(self.ab, f"fht-trackerd.{x}"), x)
        for c in ("rest", "up", "open", "close", "done"):
            open(os.path.join(self.ab, "cues", c + ".wav"), "wb").close()
        with open(os.path.join(self.d, "power/BAT0/type"), "w") as f:
            f.write("Battery\n")
        self.battery("Discharging")
        # systemctl: on "restart", note which arm's tracker is installed (each arm's file differs in length)
        self.script("systemctl", r"""#!/usr/bin/env bash
B="$HOME/.local/share/frame-hand-tracking/bin"
if [ "$2" = restart ]; then
  t=O
  for x in A B C D; do cmp -s "$B/fht-trackerd" "$HOME/npu-ab/fht-trackerd.$x" && t=$x; done
  echo $t > "$B/fht-trackerd.arm"
  cp "$HOME/uenv" "$HOME/tracker_env" 2>/dev/null || : > "$HOME/tracker_env"
  echo "$t $(cat "$HOME/tracker_env")" | sed 's/ $//' >> "$HOME/env.log"
  echo "restart $t" >> "$HOME/systemctl.log"
  echo 0 > "$HOME/jcalls"
fi
case "$*" in *is-active*) echo active;; esac
if [ "$2" = set-environment ]; then echo "$3" >> "$HOME/uenv"; fi
if [ "$2" = unset-environment ]; then grep -v "^$3=" "$HOME/uenv" > "$HOME/uenv.t" 2>/dev/null; mv "$HOME/uenv.t" "$HOME/uenv"; fi
exit 0
""")
        self.script("journalctl", FAKE_JOURNAL)
        self.script("player", "#!/usr/bin/env bash\necho \"$1\" >> \"$HOME/played.log\"\n")
        self.script("nosleep", "#!/usr/bin/env bash\nexit 0\n")

    def script(self, name, body):
        p = os.path.join(self.fake, name)
        with open(p, "w") as f:
            f.write(body)
        os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)

    def battery(self, s):
        with open(os.path.join(self.d, "power/BAT0/status"), "w") as f:
            f.write(s + "\n")

    def run(self, *args, ok=True):
        env = dict(os.environ, HOME=self.home, NPU_AB_SYSTEMCTL=os.path.join(self.fake, "systemctl"),
                   NPU_AB_JOURNALCTL=os.path.join(self.fake, "journalctl"), NPU_AB_PLAYER=os.path.join(self.fake, "player"),
                   NPU_AB_POWER=os.path.join(self.d, "power"), NPU_AB_SLEEP=os.path.join(self.fake, "nosleep"),
                   XDG_RUNTIME_DIR=self.d)
        p = subprocess.run(["bash", SH, *args], env=env, capture_output=True, text=True, timeout=60)
        if ok and p.returncode != 0:
            raise AssertionError(f"{args} failed:\n{p.stdout}\n{p.stderr}")
        return p

    def backbone(self):
        return [l for l in open(self.conf) if l.startswith("umetrack_backbone")][0].split("=")[1].strip()

    def tracker_tag(self):
        data = open(os.path.join(self.bin, "fht-trackerd"), "rb").read()
        for x in "ABCD":
            f = os.path.join(self.ab, f"fht-trackerd.{x}")
            if os.path.exists(f) and open(f, "rb").read() == data:
                return x
        return "O"


class ShellTests(unittest.TestCase):
    def setUp(self):
        self.e = Env()
        for i, x in enumerate("ABC"):  # arms differ in length, so the fake systemctl can tell them apart
            with open(os.path.join(self.e.ab, f"fht-trackerd.{x}"), "ab") as f:
                f.write(b"\0" * (i + 1))

    def tearDown(self):
        shutil.rmtree(self.e.d, ignore_errors=True)

    def test_prep_backs_up_once(self):
        p = self.e.run("prep")
        self.assertIn("prep OK", p.stdout)
        bk = os.path.join(self.e.ab, "backup", "fht-trackerd")
        self.assertTrue(os.path.isfile(bk))
        self.e.run("arm", "A")
        p = self.e.run("prep")  # a second prep keeps the first backup (the original tracker)
        self.assertIn("not overwritten", p.stdout)
        self.assertEqual(open(bk, "rb").read()[:64], open(os.path.join(self.e.ab, "fht-trackerd.A"), "rb").read()[:64])
        self.assertEqual(len(open(bk, "rb").read()), 64)  # still the original (64 bytes, arms are longer)

    def test_new_backup_after_an_install(self):
        self.e.run("prep")
        bk = os.path.join(self.e.ab, "backup", "fht-trackerd")
        # a new daily build gets installed (different file), then the backup is refreshed to it
        with open(os.path.join(self.e.bin, "fht-trackerd"), "ab") as f:
            f.write(b"new")
        new = open(os.path.join(self.e.bin, "fht-trackerd"), "rb").read()
        self.assertIn("not overwritten", self.e.run("prep").stdout)
        self.assertNotEqual(open(bk, "rb").read(), new)
        p = self.e.run("prep", "--new-backup")
        self.assertIn("old backup kept as", p.stdout)
        self.assertEqual(open(bk, "rb").read(), new)
        self.assertEqual(len([d for d in os.listdir(self.e.ab) if d.startswith("backup.")]), 1)
        self.e.run("arm", "C")
        self.e.run("restore")
        self.assertEqual(open(os.path.join(self.e.bin, "fht-trackerd"), "rb").read(), new)
        # refused while a test arm is the running tracker
        self.e.run("arm", "B")
        p = self.e.run("prep", "--new-backup", ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("arm B is installed", p.stderr)
        self.assertEqual(open(bk, "rb").read(), new)
        self.assertNotEqual(self.e.run("prep", "--bogus", ok=False).returncode, 0)

    def test_prep_refuses_non_arm64(self):
        with open(os.path.join(self.e.ab, "fht-trackerd.B"), "wb") as f:
            f.write(b"\0" * 64)
        self.assertNotEqual(self.e.run("prep", ok=False).returncode, 0)

    def test_arm_switches_binary_and_only_the_backbone_line(self):
        self.e.run("prep")
        p = self.e.run("arm", "A")
        self.assertEqual((self.e.tracker_tag(), self.e.backbone()), ("A", "ncnn_int8"))
        self.assertIn("image backbone in ncnn", p.stdout)
        self.e.run("arm", "C")
        self.assertEqual((self.e.tracker_tag(), self.e.backbone()), ("C", "cdsp_hmx"))
        self.assertIn("trolli_finder = replace", open(self.e.conf).read())
        self.e.run("restore")
        self.assertEqual(self.e.tracker_tag(), "O")
        self.assertEqual(open(self.e.conf).read(), "enabled = 1\numetrack_backbone = cdsp_hmx\ntrolli_finder = replace\n")
        self.assertNotEqual(self.e.run("arm", "D", ok=False).returncode, 0)

    def test_arm_needs_prep(self):
        self.assertNotEqual(self.e.run("arm", "A", ok=False).returncode, 0)

    def test_check_passes_and_restores(self):
        self.e.run("prep")
        p = self.e.run("check")
        self.assertIn("check OK", p.stdout)
        self.assertEqual(self.e.tracker_tag(), "O")
        self.assertEqual(self.e.backbone(), "cdsp_hmx")

    def test_check_catches_npu_fallback(self):
        self.e.run("prep")
        with open(os.path.join(self.e.home, "fail_arm"), "w") as f:
            f.write("B")
        p = self.e.run("check", ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("arm B: FAIL NPU fell back", p.stdout)
        self.assertEqual(self.e.tracker_tag(), "O")  # put back even on failure

    def test_run_needs_battery_and_restores(self):
        self.e.run("prep")
        self.e.battery("Charging")
        p = self.e.run("run", "AB", "--hands-s", "30", ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("unplug", p.stderr)
        self.e.battery("Discharging")
        p = self.e.run("run", "ABC", "--hands-s", "30", "--rest-s", "15")
        marks = open(os.path.join(self.e.ab, "marks.tsv")).read().splitlines()
        self.assertEqual([m.split("\t")[1] for m in marks[1:]], ["A", "B", "C"])
        self.assertEqual(self.e.tracker_tag(), "O")
        played = open(os.path.join(self.e.home, "played.log")).read().split()
        names = [os.path.basename(x)[:-4] for x in played]
        # 30 s hands, pace 3: open/close at seconds 2, 5, ..., 29 = 10 cues, identical in every part
        part = ["up"] + ["open", "close"] * 5
        self.assertEqual(names, ["rest"] + part + ["rest"] + part + ["rest"] + part + ["done"])
        self.assertIn("collected:", p.stdout)
        log = open(os.path.join(self.e.home, "systemctl.log")).read().split("\n")
        self.assertEqual([l.split()[1] for l in log if l], ["A", "B", "C", "O"])

    def test_stopped_part_is_marked_cut(self):
        self.e.run("prep")
        self.e.battery("Discharging")
        # "sleep" that presses stop once the second part's "hold up" has played
        self.e.script("nosleep", "#!/usr/bin/env bash\n"
                      "[ \"$(grep -c up.wav \"$HOME/played.log\" 2>/dev/null)\" -ge 2 ] && touch \"$HOME/npu-ab/STOP\"\nexit 0\n")
        p = self.e.run("run", "ABC", "--hands-s", "30", "--rest-s", "15")
        rows = [m.split("\t") for m in open(os.path.join(self.e.ab, "marks.tsv")).read().splitlines()]
        self.assertEqual(rows[0][5:], ["planned_s", "full"])
        self.assertEqual([(r[1], r[5], r[6]) for r in rows[1:]], [("A", "30", "1"), ("B", "30", "0")])
        self.assertIn("arm B CUT OFF", p.stdout)
        self.assertEqual(self.e.tracker_tag(), "O")
        open(os.path.join(self.e.ab, "journal.txt"), "w").close()
        marks, _ = rep.read_result(self.e.ab)
        keep, out = rep.split_cut(marks)
        self.assertEqual(([m["run"] for m in keep], [m["run"] for m, _ in out]), ([1], [2]))

    def test_old_trackers_line_is_not_taken_for_the_new_one(self):
        # Dec 23 17:28: "arm A didn't start" 2 s after the switch. The old tracker's 10 s line in the restart's second
        # passed the health check at once, then the backbone line wasn't there yet and grep's "no match" failed the arm.
        self.e.run("prep")
        open(os.path.join(self.e.home, "old_line"), "w").close()
        p = self.e.run("arm", "A")
        self.assertIn("arm A running", p.stdout)
        self.assertIn("image backbone in ncnn", p.stdout)
        self.assertGreaterEqual(int(open(os.path.join(self.e.home, "jcalls")).read()), 2)

    def add_d(self):
        elf(os.path.join(self.e.ab, "fht-trackerd.D"), "D")
        with open(os.path.join(self.e.ab, "fht-trackerd.D"), "ab") as f:
            f.write(b"\0" * 4)

    def test_fallback_needs_arm_d(self):
        self.e.run("prep")
        p = self.e.run("fallback", "load", ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("needs arm D", p.stderr)

    def test_fallback_load_and_run(self):
        self.add_d()
        self.e.run("prep")
        p = self.e.run("fallback", "load")
        self.assertIn("fallback load OK", p.stdout)
        p = self.e.run("fallback", "run")
        self.assertIn("hold one hand", p.stdout)
        self.assertIn("fallback run OK", p.stdout)
        # the switch was seen by one start only: the user environment is clean again, and the old tracker is back
        self.assertEqual(open(os.path.join(self.e.home, "uenv")).read().strip(), "")
        self.assertEqual((self.e.tracker_tag(), self.e.backbone()), ("O", "cdsp_hmx"))
        # each test start of D saw its switch, and the restarts after it saw none
        envlog = open(os.path.join(self.e.home, "env.log")).read().splitlines()
        self.assertEqual(envlog, ["D FHT_TEST_CDSP_FAIL_LOAD=1", "O", "D FHT_TEST_CDSP_FAIL_RUNS=1000000", "O"])

    def test_fallback_run_fails_without_a_hand(self):
        self.add_d()
        self.e.run("prep")
        open(os.path.join(self.e.home, "no_hand"), "w").close()
        p = self.e.run("fallback", "run", ok=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("was a hand in view", p.stdout)
        self.assertEqual(self.e.tracker_tag(), "O")

    def test_check_and_run_take_arm_d(self):
        self.add_d()
        self.e.run("prep")
        p = self.e.run("check", "CD")
        self.assertIn("check OK", p.stdout)
        p = self.e.run("run", "CDDC", "--hands-s", "30", "--rest-s", "15")
        marks = open(os.path.join(self.e.ab, "marks.tsv")).read().splitlines()
        self.assertEqual([m.split("\t")[1] for m in marks[1:]], ["C", "D", "D", "C"])
        self.assertNotEqual(self.e.run("run", "CE", ok=False).returncode, 0)

    def test_run_rejects_bad_order(self):
        self.e.run("prep")
        self.assertNotEqual(self.e.run("run", "ABX", ok=False).returncode, 0)
        self.assertNotEqual(self.e.run("run", "AB", "--hands-s", "5", ok=False).returncode, 0)
        self.assertNotEqual(self.e.run("run", "AB", "--pace-s", "1", ok=False).returncode, 0)


JOURNAL = """\
995.0 frame fht-trackerd[1]: fht-trackerd: umetrack: image backbone in ncnn (ncnn_int8), the rest in ONNX Runtime
1005.0 frame fht-trackerd[1]: fht-trackerd: battery: 10.60 W avg (10.10 to 11.00), Discharging; tracker CPU 81% of one core
1010.0 frame fht-trackerd[1]: fht-trackerd: 30 frames/s in (30 scene, 0 dark), 29.0 sets/s tracked, backend 12.0 ms avg / 18.0 max, 0 sets skipped (busy), sets full/partial 1/0, 4 image buffers
1010.1 frame fht-trackerd[1]: fht-trackerd: backend spread: p50 11.25 ms, p95 14.00 ms over 290 sets; hands in packets: left 95%, right 90% of 900 packets
1010.2 frame fht-trackerd[1]: fht-trackerd: battery: -10.64 W avg (-11.00 to -10.10), Discharging; tracker CPU 80% of one core
1015.0 frame fht-trackerd[1]: fht-trackerd: dropout watch: left hand was missing from the packets for 450 ms
1020.0 frame fht-trackerd[1]: fht-trackerd: 30 frames/s in (30 scene, 0 dark), 29.0 sets/s tracked, backend 12.4 ms avg / 19.0 max, 0 sets skipped (busy), sets full/partial 1/0, 4 image buffers
1020.1 frame fht-trackerd[1]: fht-trackerd: backend spread: p50 11.50 ms, p95 14.50 ms over 290 sets; hands in packets: left 93%, right 92% of 900 packets
1020.2 frame fht-trackerd[1]: fht-trackerd: battery: 10.70 W avg (10.10 to 11.00), Discharging; tracker CPU 82% of one core
1035.0 frame fht-trackerd[1]: fht-trackerd: battery: 12.00 W avg (10.10 to 13.00), Discharging; tracker CPU 99% of one core
2010.05 frame fht-trackerd[2]: fht-trackerd: 240 frames/s in (120 scene, 120 dark), 30.0 sets/s tracked, backend 8.0 ms avg / 11.0 max, 0 sets skipped (busy), sets full/partial 1/0, 12 image buffers
2010.0 frame fht-trackerd[2]: fht-trackerd: cdsp_hmx: 290 runs, 7.10 ms mean, 1 failed (last 10 s)
2010.1 frame fht-trackerd[2]: fht-trackerd: backend spread: p50 8.00 ms, p95 10.00 ms over 290 sets; hands in packets: left 94%, right 91% of 900 packets
2010.2 frame fht-trackerd[2]: fht-trackerd: battery: 9.60 W avg (9.10 to 10.20), Discharging; tracker CPU 36% of one core
2012.0 frame fht-trackerd[2]: fht-trackerd: umetrack: CDSP HMX call timed out
"""
MARKS = "run\tarm\tstart_unix\tend_unix\tbattery\n1\tA\t1000.0\t1030.0\tDischarging\n2\tC\t2000.0\t2030.0\tDischarging\n"


class ReportTests(unittest.TestCase):
    def test_windows_and_report(self):
        d = tempfile.mkdtemp()
        try:
            r = os.path.join(d, "result-x")
            os.makedirs(r)
            open(os.path.join(r, "journal.txt"), "w").write(JOURNAL)
            open(os.path.join(r, "marks.tsv"), "w").write(MARKS)
            with tarfile.open(r + ".tar.gz", "w:gz") as t:
                t.add(r, arcname="result-x")
            for src in (r, r + ".tar.gz"):
                marks, lines = rep.read_result(src)
                self.assertEqual(len(marks), 2)
                wa = rep.windows(marks[0], lines)
                # 1005.0 is before start+10 (its 10 s began before the window); 1035 is after the end
                self.assertEqual(wa["watts"], [10.64, 10.70])
                self.assertEqual(wa["cpu"], [80, 82])
                self.assertEqual(wa["p95"], [14.0, 14.5])
                self.assertEqual(wa["backend_avg"], [12.0, 12.4])
                self.assertEqual((wa["drops"], wa["drop_ms"]), (1, [450]))
                self.assertEqual(wa["left"], [95, 93])
                wc = rep.windows(marks[1], lines)
                self.assertEqual((wc["npu_runs"], wc["npu_fail"], wc["npu_errors"]), (290, 1, 1))
                md, _ = rep.report(marks, lines)
                self.assertIn("| A: 1.2, ncnn_int8 (CPU) | 2 | 29.0 | 10.67", md)
                self.assertIn("1 of 290 / 1", md)
                self.assertIn("only 1 full 10 s windows", md)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_cut_parts_never_count(self):
        lines = [(t, "fht-trackerd: 240 frames/s in (120 scene, 120 dark), 30.0 sets/s tracked, backend 8.0 ms avg / 11.0 max")
                 for t in (1015.0, 1025.0, 2015.0, 3015.0, 3025.0)]
        # old marks (no planned/full columns): a part far shorter than the longest one is cut
        old = [dict(run=1, arm="A", start=1000.0, end=1075.0, battery="Discharging"),
               dict(run=2, arm="C", start=2000.0, end=2016.0, battery="Discharging"),
               dict(run=3, arm="B", start=3000.0, end=3075.0, battery="Discharging")]
        keep, out = rep.split_cut(old)
        self.assertEqual([m["run"] for m in keep], [1, 3])
        self.assertIn("cut off at 16 s", out[0][1])
        md, info = rep.report(old, lines)
        self.assertEqual(info["left_out"], [2])
        self.assertNotIn("| C:", md)
        # new marks: the full column decides, whatever the length
        new = [dict(old[0], planned=75.0, full=True), dict(old[2], planned=75.0, full=False)]
        keep, out = rep.split_cut(new)
        self.assertEqual(([m["run"] for m in keep], out[0][1]), ([1], "cut off at 75 s of 75 s"))
        keep, out = rep.split_cut(old, skip={3})
        self.assertEqual([m["run"] for m in keep], [1])

    def test_cable_warning(self):
        lines = [(1012.0, "fht-trackerd: battery: 3.00 W avg (2.0 to 4.0), Charging (on a cable this is charger minus draw, not the draw); tracker CPU 50% of one core")]
        marks = [dict(run=1, arm="A", start=1000.0, end=1030.0, battery="Charging")]
        w = rep.windows(marks[0], lines)
        self.assertEqual((w["watts"], w["cpu"], w["status"]), ([3.0], [50], {"Charging"}))
        md, _ = rep.report(marks, lines)
        self.assertIn("not the real draw on a cable", md)

    def test_regexes_match_the_tracker_source_formats(self):
        # the same text the tracker prints (trackerd.cpp / cpu_watch.h / split_net.cpp), as rendered by printf
        self.assertTrue(rep.RE_BACKEND.search("30 frames/s in (30 scene, 0 dark), 28.9 sets/s tracked, backend 9.1 ms avg / 15.2 max, 0 sets skipped (busy)"))
        self.assertTrue(rep.RE_SPREAD.search("backend spread: p50 0.25 ms, p95 100.00 ms over 2 sets; hands in packets: no packets"))
        self.assertTrue(rep.RE_DROP.search("dropout watch: no hand packets sent for 250 ms (tracker busy or no camera sets)"))
        self.assertTrue(rep.RE_NPU_ERR.search("fht-trackerd: cdsp_hmx failed 3 times in a row (x); switching this backbone to ncnn_fp16"))
        # upstream PR 14 since 8b1bfcb (Dec 24): its own fallback lines
        self.assertTrue(rep.RE_NPU_ERR.search("fht-trackerd: cdsp_hmx: 3 consecutive failures (x); falling back to CPU ncnn_fp16"))
        self.assertTrue(rep.RE_NPU_ERR.search("fht-trackerd: umetrack: cdsp_hmx unavailable (x); falling back to ncnn_fp16"))
        self.assertFalse(rep.RE_NPU_ERR.search("fht-trackerd: cdsp_hmx: 290 runs, 7.10 ms mean, 0 failed (last 10 s)"))


if __name__ == "__main__":
    unittest.main()
