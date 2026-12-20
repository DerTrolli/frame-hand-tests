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

    def tearDown(self):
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


if __name__ == "__main__":
    unittest.main()
