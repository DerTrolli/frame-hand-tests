"""python3 -m unittest test_livehw  (needs ffmpeg with libx264; the hardware encoder is replaced by libx264 through FHT_LIVE_ENCODER_ARGS)"""
import csv
import json
import mmap
import os
import shutil
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "train"))
import livehw  # noqa: E402
import record_poses as rp  # noqa: E402

HAVE = shutil.which("ffmpeg") and shutil.which("ffprobe")
W, H, ST = 100, 50, 128                      # width not x128, stride x128, height not x32: both paddings are used


def frame_bytes(k, w=W, h=H):
    """Full-range content (0..255 ramp that moves with k): a squeeze to 16..235 anywhere would show."""
    return bytes(((x * 255 // (w - 1)) + y * 3 + k * 5) % 256 for y in range(h) for x in range(w))


def camera_buffer(k, w=W, h=H, st=ST):
    """What the camtap gives: NV12 with stride st: Y rows (garbage in the padding), then a chroma plane."""
    y = frame_bytes(k, w, h)
    rows = b"".join(y[r * w:(r + 1) * w] + b"\xee" * (st - w) for r in range(h))
    return rows + b"\x55" * (st * h // 2)


class Fake:
    def __init__(self, data):
        self.f = tempfile.TemporaryFile()
        self.f.write(data)
        self.f.flush()
        self.mm = mmap.mmap(self.f.fileno(), len(data), prot=mmap.PROT_READ)


@unittest.skipUnless(HAVE, "needs ffmpeg and ffprobe")
class Live(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["FHT_LIVE_ENCODER_ARGS"] = "-c:v libx264 -qp 8 -g 10"
        os.environ["FHT_LIVE_QUEUE"] = "500"
        self.old = livehw.MIN_PSNR
        self.grace = livehw.STARTUP_GRACE_S
        livehw.STARTUP_GRACE_S = 0                     # drops count as real ones unless a test tests the start-up grace

    def tearDown(self):
        livehw.STARTUP_GRACE_S = self.grace
        os.environ.pop("FHT_LIVE_ENCODER_ARGS", None)
        os.environ.pop("FHT_LIVE_QUEUE", None)
        shutil.rmtree(self.tmp)

    def run_take(self, n=24, nodes=(0, 3)):
        t = livehw.LiveTake(self.tmp, bitrate="16M")
        counts = {}
        for k in range(n):
            for node in nodes:
                fk = Fake(camera_buffer(k))
                if t.submit(node, W, H, ST, 0, fk.mm):
                    counts[node] = counts.get(node, 0) + 1
        return t, t.finish(counts), counts

    def test_take_is_encoded_checked_and_read_back_unscaled(self):
        t, res, counts = self.run_take()
        self.assertTrue(res["ok"], res["reason"])
        info = json.load(open(os.path.join(self.tmp, "compressed.json")))
        self.assertEqual(info["codec"], "h264_live_b16")
        cam = info["cameras"]["0"]
        self.assertEqual((cam["frames"], cam["width"], cam["height"], cam["y_range"], cam["coded"]), (24, W, H, "as_is", [128, 64]))
        self.assertIn(cam["packets"], (24, 25))
        self.assertFalse([f for f in os.listdir(self.tmp) if f.endswith((".part", ".err"))])
        import autolabel
        data = autolabel.decode_compressed(self.tmp, "0")
        self.assertEqual(len(data), 24 * W * H)                    # a sentinel frame is cut off
        for k in (0, 11, 23):
            want, got = frame_bytes(k), data[k * W * H:(k + 1) * W * H]
            self.assertGreater(livehw.psnr(want, got), 40, k)       # no range squeeze: values 0..255 come back
            self.assertEqual(min(got) < 16 and max(got) > 240, True)
        self.assertEqual(sorted(res["samples"]), [0, 3])

    def test_receiver_writes_the_same_frames_csv_as_raw_and_no_raw_files(self):
        sock = os.path.join(self.tmp, "s.sock")
        r = rp.Receiver(sock)
        r.live_cfg = dict(bitrate="16M")
        d = os.path.join(self.tmp, "take")
        try:
            for k in range(12):
                r.bufs[(0, k)] = rp.Buf(0, W, H, 0, ST, 0, Fake(camera_buffer(k)).mm)
            r.start_recording(d)
            for k in range(12):
                r._on_frame((0, 0, 0, k, 100 + k, 0, 1000 * k))     # node, index, seq, ts at m[2], m[3], m[4], m[6]
            res = r.stop_recording()
        finally:
            r.close()
        self.assertTrue(res["live"]["ok"], res["live"]["reason"])
        self.assertEqual(res["counts"], {"0": 12})
        self.assertEqual(sorted(os.listdir(d)), ["cam0.h264_live_b16.h264", "compressed.json", "frames.csv"])
        rows = list(csv.DictReader(open(os.path.join(d, "frames.csv"))))
        self.assertEqual([int(x["file_offset"]) for x in rows], [k * W * H for k in range(12)])   # same rule as a raw file
        self.assertEqual([int(x["timestamp_ns"]) for x in rows], [1000 * k for k in range(12)])
        self.assertEqual([int(x["seq"]) for x in rows], [100 + k for k in range(12)])

    def test_failed_encoder_fails_the_take_and_two_failures_switch_to_raw(self):
        os.environ["FHT_LIVE_ENCODER_ARGS"] = "-c:v no_such_encoder"
        sock = os.path.join(self.tmp, "s.sock")
        r = rp.Receiver(sock)
        r.live_cfg = dict(bitrate="16M")
        try:
            for k in range(6):
                r.bufs[(0, k)] = rp.Buf(0, W, H, 0, ST, 0, Fake(camera_buffer(k)).mm)
            for take in ("t1", "t2"):
                d = os.path.join(self.tmp, take)
                r.start_recording(d)
                for k in range(6):
                    r._on_frame((0, 0, 0, k, k, 0, k))
                res = r.stop_recording()
                self.assertFalse(res["live"]["ok"])
                self.assertFalse(os.path.exists(os.path.join(d, "compressed.json")))
                self.assertEqual(os.listdir(d), ["frames.csv"] if res["counts"] else ["frames.csv"])
            self.assertTrue(r.live_disabled)
            d = os.path.join(self.tmp, "t3")
            r.start_recording(d)
            for k in range(6):
                r._on_frame((0, 0, 0, k, k, 0, k))
            res = r.stop_recording()
            self.assertNotIn("live", res)
            self.assertTrue(os.path.exists(os.path.join(d, "cam0.raw")))     # back to raw
        finally:
            r.close()

    def test_too_many_dropped_frames_fail_the_take(self):
        t = livehw.LiveTake(self.tmp, bitrate="16M")
        for k in range(10):
            t.submit(0, W, H, ST, 0, Fake(camera_buffer(k)).mm)
        t.cams[0].dropped = 5
        res = t.finish({0: 10})
        self.assertFalse(res["ok"])
        self.assertIn("too slow", res["reason"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "compressed.json")))

    def test_a_full_queue_drops_the_frame_before_its_row_and_fails_a_take_with_many_drops(self):
        os.environ["FHT_LIVE_QUEUE"] = "1"
        t = livehw.LiveTake(self.tmp, bitrate="16M")
        ok = sum(1 for k in range(40) if t.submit(0, W, H, ST, 0, Fake(camera_buffer(k)).mm))
        self.assertLess(ok, 40)                                  # a burst against a one-frame queue loses frames...
        self.assertEqual(t.cams[0].dropped, 40 - ok)             # ...and every loss is counted
        res = t.finish({0: ok})
        self.assertFalse(res["ok"])
        self.assertEqual(res["dropped"], {0: 40 - ok})

    def test_a_frozen_encoder_does_not_hang_the_end_of_the_take(self):
        import signal
        os.environ["FHT_LIVE_QUEUE"] = "2"
        t = livehw.LiveTake(self.tmp, bitrate="16M")
        t.submit(0, W, H, ST, 0, Fake(camera_buffer(0)).mm)
        t.cams[0].proc.send_signal(signal.SIGSTOP)
        for k in range(1, 30):
            t.submit(0, W, H, ST, 0, Fake(camera_buffer(k)).mm)
        t0 = time.time()
        res = t.finish({0: 5})
        self.assertLess(time.time() - t0, 90)
        self.assertFalse(res["ok"])

    def test_packet_count_off_by_one_frame_is_a_failure(self):
        t = livehw.LiveTake(self.tmp, bitrate="16M", sentinel=False)
        for k in range(10):
            t.submit(0, W, H, ST, 0, Fake(camera_buffer(k)).mm)
        res = t.finish({0: 11})                           # one row more than frames sent
        self.assertFalse(res["ok"])
        self.assertIn("packets", res["reason"])

    def test_tee_mode_writes_raw_and_live_for_the_same_frames(self):
        os.environ["FHT_LIVE_TEE_RAW"] = "1"
        sock = os.path.join(self.tmp, "s.sock")
        r = rp.Receiver(sock)
        r.live_cfg = dict(bitrate="16M")
        d = os.path.join(self.tmp, "tee")
        try:
            for k in range(10):
                r.bufs[(0, k)] = rp.Buf(0, W, H, 0, ST, 0, Fake(camera_buffer(k)).mm)
            r.start_recording(d)
            for k in range(10):
                r._on_frame((0, 0, 0, k, k, 0, k))
            res = r.stop_recording()
        finally:
            os.environ.pop("FHT_LIVE_TEE_RAW")
            r.close()
        self.assertTrue(res["live"]["ok"], res["live"]["reason"])
        self.assertTrue(os.path.exists(os.path.join(d, "cam0.raw")))
        self.assertEqual(os.path.getsize(os.path.join(d, "cam0.raw")), 10 * W * H)
        rows = list(csv.DictReader(open(os.path.join(d, "frames.csv"))))
        self.assertEqual(len(rows), 10)                            # one row per frame, not two

    def test_previews_read_a_live_take(self):
        import record_shots as rs
        t, res, counts = self.run_take(n=16, nodes=(0,))
        os.makedirs(self.tmp, exist_ok=True)
        with open(os.path.join(self.tmp, "frames.csv"), "w") as f:
            f.write("node,seq,timestamp_ns,width,height,file_offset\n")
            for k in range(16):
                f.write(f"0,{k},{k},{W},{H},{k * W * H}\n")
        mem = rs.clip_frames(self.tmp, pairs=2, samples=res["samples"])
        self.assertEqual(len(mem["0"][2]), 2)
        disk = rs.clip_frames(self.tmp, pairs=2)                # no samples: decoded from compressed.json
        self.assertEqual((disk["0"][0], disk["0"][1]), (W, H))
        self.assertEqual(len(disk["0"][2]), 2)
        self.assertEqual(len(disk["0"][2][0]), W * H)


    # --- review fixes (Dec 20) ---
    def test_startup_drops_do_not_fail_a_take(self):
        livehw.STARTUP_GRACE_S = 60
        os.environ["FHT_LIVE_QUEUE"] = "1"
        t = livehw.LiveTake(self.tmp, bitrate="16M")
        ok = sum(1 for k in range(40) if t.submit(0, W, H, ST, 0, Fake(camera_buffer(k)).mm))
        self.assertLess(ok, 40)
        res = t.finish({0: ok})
        self.assertTrue(res["ok"], res["reason"])
        self.assertEqual(res["startup_dropped"], {0: 40 - ok})
        self.assertEqual(res["dropped"], {})

    def test_missing_ffmpeg_fails_the_take_without_raising_or_leaking(self):
        old = os.environ.get("FFMPEG")
        os.environ["FFMPEG"] = "/nonexistent/ffmpeg"
        try:
            t = livehw.LiveTake(self.tmp, bitrate="16M", cameras={0: (W, H), 3: (W, H)})
            self.assertIsNotNone(t.dead())
            self.assertFalse(t.submit(0, W, H, ST, 0, Fake(camera_buffer(0)).mm))   # never raises
            res = t.finish({})
            self.assertFalse(res["ok"])
            self.assertEqual([f for f in os.listdir(self.tmp) if f.startswith("cam") or f == "compressed.json"], [])
        finally:
            if old is None:
                os.environ.pop("FFMPEG", None)
            else:
                os.environ["FFMPEG"] = old

    def test_size_change_mid_take_fails_the_take(self):
        t = livehw.LiveTake(self.tmp, bitrate="16M")
        self.assertTrue(t.submit(0, W, H, ST, 0, Fake(camera_buffer(0)).mm))
        self.assertFalse(t.submit(0, W + 8, H, ST, 0, Fake(camera_buffer(1, W + 8)).mm))
        res = t.finish({0: 1})
        self.assertFalse(res["ok"])
        self.assertIsNotNone(t.dead())

    def test_a_dead_encoder_is_reported_during_the_take(self):
        import signal
        t = livehw.LiveTake(self.tmp, bitrate="16M", cameras={0: (W, H)})
        self.assertIsNone(t.dead())
        t.cams[0].proc.send_signal(signal.SIGKILL)
        t.cams[0].proc.wait()
        self.assertIn("exited", t.dead())
        res = t.finish({0: 0})
        self.assertFalse(res["ok"])
        self.assertEqual([f for f in os.listdir(self.tmp) if f.endswith((".part", ".err", ".ok"))], [])

    def test_a_shifted_stream_is_caught(self):
        """Decoded frame k is really frame k+1 (a frame was lost inside the encoder): the take must fail."""
        t = livehw.LiveTake(self.tmp, bitrate="16M", cameras={0: (W, H)})
        n = 0
        for k in range(24):
            n += bool(t.submit(0, W, H, ST, 0, Fake(camera_buffer(k)).mm))
        real = livehw.decode_frames
        def shifted(path, idx, w, h):
            got = real(path, [min(n - 1, i + 1) for i in idx], w, h)
            return {i: got.get(min(n - 1, i + 1)) for i in idx if got.get(min(n - 1, i + 1))}
        livehw.decode_frames = shifted
        try:
            res = t.finish({0: n})
        finally:
            livehw.decode_frames = real
        self.assertFalse(res["ok"])


    def test_buffer_pool_does_not_leak_with_a_small_queue(self):
        """The first rewrite lost one pooled buffer per frame: with the default 12-frame queue only about 15 frames were ever accepted."""
        os.environ["FHT_LIVE_QUEUE"] = "3"
        t = livehw.LiveTake(self.tmp, bitrate="16M")
        ok = 0
        for k in range(80):
            ok += bool(t.submit(0, W, H, ST, 0, Fake(camera_buffer(k)).mm))
            time.sleep(0.02)                                  # paced like a camera: the encoder keeps up
        res = t.finish({0: ok})
        self.assertTrue(res["ok"], res["reason"])
        self.assertGreaterEqual(ok, 78)


    def test_failed_live_take_in_a_real_run_does_not_end_the_run(self):
        """A failed live take has no files: the run must report it and go on (found by the app thread's end-to-end walk)."""
        import subprocess
        from test_record_shots import FakeXR
        td = tempfile.mkdtemp()
        sock, out = os.path.join(td, "camtap.sock"), os.path.join(td, "s")
        fake = FakeXR(sock)
        fake.start()
        env = dict(os.environ, FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1", FHT_IR_LED=os.path.join(td, "none"),
                   FHT_LIVE_ENCODER_ARGS="-c:v no_such_encoder")
        me = os.path.join(HERE, "record_shots.py")
        p = subprocess.Popen([sys.executable, me, "run", "--light", "C", "--only", "ref,r_palm", "--out", out, "--quiet",
                              "--no-stdin", "--live-hw"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            for _ in range(100):
                if os.path.exists(os.path.join(out, "status.json")):
                    break
                time.sleep(0.1)
            r = subprocess.run([sys.executable, me, "send", "go", "--session", out], capture_output=True, text=True, timeout=90)
            self.assertEqual(r.returncode, 0, r.stderr)
            for _ in range(400):                                  # until the take is processed (or the run died)
                try:
                    ph = json.load(open(os.path.join(out, "status.json"))).get("phase")
                except (OSError, ValueError):
                    ph = None
                if ph in ("recorded", "ended") or p.poll() is not None:
                    break
                time.sleep(0.1)
            self.assertIsNone(p.poll(), "the run ended after a failed live take: " + (p.stdout.read() if p.poll() is not None else ""))
            self.assertEqual(ph, "recorded")
            subprocess.run([sys.executable, me, "send", "quit", "--session", out, "--wait", "30"], capture_output=True)
            p.wait(timeout=60)
            self.assertEqual(subprocess.run(["pgrep", "-f", "no_such_encoder"], capture_output=True).returncode, 1)
        finally:
            fake.stop = True
            if p.poll() is None:
                p.kill()
            shutil.rmtree(td, ignore_errors=True)


    def test_stale_part_and_err_files_of_a_killed_take_are_removed_at_the_next_take(self):
        for n in ("cam0.h264_live_b16.h264.part", "cam0.h264_live_b16.h264.err", "cam3.h264_live_b16.h264.ok"):
            open(os.path.join(self.tmp, n), "wb").write(b"x")
        t = livehw.LiveTake(self.tmp, bitrate="16M")
        for k in range(10):
            t.submit(0, W, H, ST, 0, Fake(camera_buffer(k)).mm)
        res = t.finish({0: 10})
        self.assertTrue(res["ok"], res["reason"])
        self.assertEqual([f for f in os.listdir(self.tmp) if f.endswith((".part", ".err", ".ok"))], [])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "cam3.h264_live_b16.h264")))

    def test_selftest_sigterm_ends_the_take_and_leaves_nothing(self):
        import signal, subprocess
        d = os.path.join(self.tmp, "st")
        env = dict(os.environ)
        p = subprocess.Popen([sys.executable, os.path.join(HERE, "..", "tools", "hwenc", "live_selftest.py"), "--seconds", "30",
                              "--out", d], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        time.sleep(4)
        p.send_signal(signal.SIGTERM)
        out = p.communicate(timeout=60)[0]
        self.assertEqual([f for f in os.listdir(d) if f.endswith((".part", ".err", ".ok"))], [], out)
        self.assertEqual(subprocess.run(["pgrep", "-f", "live_h264|h264_live"], capture_output=True).returncode, 1)
        self.assertIn("RESULT PASS", out)


if __name__ == "__main__":
    unittest.main()