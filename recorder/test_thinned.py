"""Training takes saved as every 3rd recorded frame, then HEVC (Dec 22, Trolli: one data set, thinned + compressed).

    python3 -m unittest test_thinned      (the encode tests need ffmpeg with libx265)

Covers: the pick (same rule as train/autolabel.pick_frames), the receiver writing cam<n>.kept.raw + thinned.json with
frames.csv still listing every recorded frame, the take checks reading kept frames, encode_session.py turning a thinned
take into the training archive's format (hardware path through a stand-in v4l2-ctl, and the PC's x265 fallback), and
that a failed encode keeps the frames.
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import encode_session as es  # noqa: E402
import record_poses as rp  # noqa: E402
import record_shots as rs  # noqa: E402

W, H = 160, 120


def have_x265():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return False
    r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    return "libx265" in r.stdout


X265 = have_x265()


def picture(node, k, w=W, h=H, dark=False):
    """A frame that changes with k (a moving gradient); dark frames are the camera's short exposures."""
    if dark:
        return bytes([4]) * (w * h)
    return bytes(((x * 2 + y + 5 * k + 40 * node) % 200) + 30 for y in range(h) for x in range(w))


class FakeBuf:
    def __init__(self, data, w=W, h=H):
        self.width, self.height, self.stride, self.data_off, self.mm = w, h, w, 0, data


def record(tdir, nodes=("0", "3"), n=30, keep_every=3, dark_every=0):
    """Feed n frames per camera through record_poses.Receiver as the camera socket would; returns stop_recording()."""
    sock = os.path.join(tempfile.mkdtemp(), "s.sock")
    r = rp.Receiver(sock)
    r.keep_every = keep_every
    r.start_recording(tdir)
    for k in range(n):
        for node in nodes:
            dark = bool(dark_every) and k % dark_every == dark_every - 1
            r.bufs[(int(node), k % 3)] = FakeBuf(picture(int(node), k, dark=dark))
            r._on_frame((0, 0, int(node), k % 3, k, 0, 1_000_000 + k * 33_000_000, 0, 0, 0, 0))
    out = r.stop_recording()
    r.close()
    return out


def rows_of(tdir):
    with open(os.path.join(tdir, "frames.csv")) as f:
        return list(csv.DictReader(f))


class Pick(unittest.TestCase):
    def test_every_third_from_the_first(self):
        st = dict(since=3, levels=[], kept=[])
        self.assertEqual([k for k in range(12) if rp.thin_pick(st, 100.0, 3)], [0, 3, 6, 9])

    def test_a_dark_frame_passes_the_turn_to_the_next(self):
        lv = [100.0] * 9 + [5.0] + [100.0] * 6           # frame 9 would be picked, but is a short dark exposure
        st = dict(since=3, levels=[], kept=[])
        self.assertEqual([k for k, x in enumerate(lv) if rp.thin_pick(st, x, 3)], [0, 3, 6, 10, 13])

    def test_same_picks_as_the_labeller(self):
        """train/autolabel.pick_frames on the same brightness sequence (skipped without numpy)."""
        try:
            sys.path.insert(0, os.path.join(HERE, "..", "train"))
            import autolabel as al
            import numpy as np
        except ImportError:
            self.skipTest("no numpy / autolabel here")
        lv = ([120.0, 118.0, 4.0] * 10) + [119.0] * 7

        class Clip:
            def frame(self, w, h, off):
                return np.full((h, w), lv[off // (w * h)], np.uint8)
        rows = [(k, k, 16, 16, k * 256) for k in range(len(lv))]
        want = [i for i, _ in al.pick_frames(rows, Clip(), 3)]
        st = dict(since=3, levels=[], kept=[])
        got = [k for k, x in enumerate(lv) if rp.thin_pick(st, x, 3)]
        self.assertEqual(got[2:], want[2:])     # the first frames differ only while the running median fills up


class Receiver(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def test_kept_frames_and_the_whole_frame_list(self):
        t = os.path.join(self.td, "take")
        res = record(t, n=30)
        self.assertEqual(res["counts"], {"0": 30, "3": 30})
        self.assertEqual(res["kept"], {"0": 10, "3": 10})
        self.assertEqual(sorted(os.listdir(t)), ["cam0.kept.raw", "cam3.kept.raw", "frames.csv", "thinned.json"])
        rows = rows_of(t)
        self.assertEqual(len(rows), 60)                                       # every recorded frame is listed
        for node in ("0", "3"):
            mine = [r for r in rows if r["node"] == node]
            self.assertEqual([int(r["file_offset"]) for r in mine], [k * W * H for k in range(30)])
        info = json.load(open(os.path.join(t, "thinned.json")))
        self.assertEqual(info["stride"], 3)
        self.assertEqual(info["cameras"]["3"]["kept"], list(range(0, 30, 3)))
        self.assertEqual(info["cameras"]["3"]["frames"], 30)
        data = open(os.path.join(t, "cam3.kept.raw"), "rb").read()
        self.assertEqual(len(data), 10 * W * H)
        for i, k in enumerate(range(0, 30, 3)):
            self.assertEqual(data[i * W * H:(i + 1) * W * H], picture(3, k))

    def test_short_dark_exposures_are_not_kept(self):
        t = os.path.join(self.td, "take")
        record(t, n=30, dark_every=4)
        kept = json.load(open(os.path.join(t, "thinned.json")))["cameras"]["0"]["kept"]
        self.assertFalse([k for k in kept if k % 4 == 3 and k > 5], kept)    # after the median has settled

    def test_keep_every_one_is_the_old_layout(self):
        t = os.path.join(self.td, "take")
        record(t, n=6, keep_every=1)
        self.assertEqual(sorted(os.listdir(t)), ["cam0.raw", "cam3.raw", "frames.csv"])
        self.assertEqual(os.path.getsize(os.path.join(t, "cam0.raw")), 6 * W * H)

    def test_take_checks_read_the_kept_frames(self):
        t = os.path.join(self.td, "take")
        record(t, n=30)
        fr = rs.clip_frames(t, pairs=4)
        self.assertEqual(sorted(fr), ["0", "3"])
        kept = {picture(3, k) for k in range(0, 30, 3)}
        self.assertTrue(all(img in kept for img in fr["3"][2]))

    def test_the_live_view_still_sees_every_frame(self):
        """The live hand check (findcheck) and the card's pictures read Receiver.snapshot, not the files: thinning must
        not change what they see."""
        t = os.path.join(self.td, "take")
        sock = os.path.join(tempfile.mkdtemp(), "s.sock")
        r = rp.Receiver(sock)
        r.keep_every = 3
        r.start_recording(t)
        for k in range(5):                       # frame 4 is not kept (0 and 3 are)
            r.bufs[(0, k % 3)] = FakeBuf(picture(0, k))
            r._on_frame((0, 0, 0, k % 3, k, 0, 1_000_000 + k, 0, 0, 0, 0))
            w, h, img = r.snapshot(0)
            self.assertIn(img, {picture(0, j) for j in range(max(0, k - 2), k + 1)})
        r.stop_recording()
        r.close()

    def test_test_sessions_keep_every_frame(self):
        self.assertEqual(rs.keep_every(argparse.Namespace(keep_every=3, purpose="training")), 3)
        self.assertEqual(rs.keep_every(argparse.Namespace(keep_every=3, purpose="test")), 1)
        self.assertEqual(rs.keep_every(argparse.Namespace(purpose="training")), 1)


@unittest.skipUnless(X265, "needs ffmpeg with libx265")
class Encode(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.s = os.path.join(self.td, "20261222_150000_C_p1_bedroom_g1_sweep")
        for take in ("ref", "quick_palms_1"):
            record(os.path.join(self.s, take), n=30)
        self.env = dict(os.environ)
        os.environ["V4L2_CTL"] = os.path.join(HERE, "fake_v4l2ctl.py")
        os.environ["HEVC_ENC_DEV"] = "/dev/null"

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)
        os.environ.clear()
        os.environ.update(self.env)

    def decoded(self, path):
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                           capture_output=True, check=True)
        return r.stdout

    def check_take(self, codec, min_psnr=30):
        t = os.path.join(self.s, "quick_palms_1")
        self.assertEqual(sorted(os.listdir(t)), ["cam0.%s.hevc" % codec, "cam3.%s.hevc" % codec, "compressed.json",
                                                 "frames.csv", "thinned.json"])
        info = json.load(open(os.path.join(t, "compressed.json")))
        self.assertEqual((info["codec"], info["stride"]), (codec, 3))
        c = info["cameras"]["3"]
        self.assertEqual((c["frames"], c["kept"], c["width"], c["height"]), (30, list(range(0, 30, 3)), W, H))
        self.assertGreaterEqual(c["psnr_min"], min_psnr)
        self.assertLess(abs(c["mean_diff"]), 1.0)                 # no brightness offset (range, padding)
        self.assertEqual(c["sha256"], es.sha256(os.path.join(t, c["file"])))
        self.assertEqual(c["source"], "cam3.kept.raw")
        dec = self.decoded(os.path.join(t, c["file"]))
        self.assertEqual(len(dec), 10 * W * H)                        # the original size: padding cropped away
        return t, info

    def test_hardware_path_gives_the_archive_format(self):
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26"]), 0)
        t, info = self.check_take("hevc_hw_qp26")
        try:                                       # the trainer reads it like any thinned archive take
            sys.path.insert(0, os.path.join(HERE, "..", "train"))
            import autolabel as al
            import numpy as np
        except ImportError:
            return
        import inspect
        if "kept" not in inspect.getsource(al.Clip):
            return                                  # the thinned-archive reader comes with the shrink branch (PR 55)
        clip = al.Clip(t, "3")
        a = clip.frame(W, H, 6 * W * H).astype(int)
        b = np.frombuffer(picture(3, 6), np.uint8).reshape(H, W).astype(int)
        self.assertLess(abs(a - b).mean(), 3)
        self.assertIsNone(clip.frame(W, H, 7 * W * H))            # a thinned-out frame is not stored

    def test_encoder_runs_in_chunks_that_join_into_one_stream(self):
        old = es.HW_CHUNK
        es.HW_CHUNK = 4                              # 10 kept frames: runs of 4, 4, 2
        try:
            self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26"]), 0)
        finally:
            es.HW_CHUNK = old
        t, info = self.check_take("hevc_hw_qp26")
        dec = self.decoded(os.path.join(t, info["cameras"]["0"]["file"]))
        for i, k in enumerate(range(0, 30, 3)):    # in order, none lost or doubled at a join
            got, want = dec[i * W * H:(i + 1) * W * H], picture(0, k)
            self.assertLess(sum(abs(got[j] - want[j]) for j in range(0, W * H, 11)) / len(range(0, W * H, 11)), 3, i)

    def test_pc_fallback_x265(self):
        self.assertEqual(es.main([self.s, "--codec", "hevc_sw_crf22", "--threads", "1"]), 0)
        self.check_take("hevc_sw_crf22")

    def test_a_failed_encode_keeps_the_frames(self):
        os.environ["FAKE_V4L2_FAIL"] = "1"
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26"]), 1)
        t = os.path.join(self.s, "quick_palms_1")
        self.assertEqual(sorted(os.listdir(t)), ["cam0.kept.raw", "cam3.kept.raw", "frames.csv", "thinned.json"])
        os.environ.pop("FAKE_V4L2_FAIL")
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26"]), 0)   # next time it works: done then
        self.check_take("hevc_hw_qp26")

    def test_another_encoder_layout_stops_before_encoding(self):
        os.environ["FAKE_V4L2_LAYOUT"] = "1088"         # wider rows: fine with a crop rectangle (v4l2-ctl places
        os.environ["FAKE_V4L2_NO_CROP"] = "1"          # them), but whole buffers would need rows we do not write
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26"]), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.s, "ref", "cam0.kept.raw")))

    def encode_640(self):
        """An upper camera's size (640x480 GREY): already x128 / x32, so nothing is padded by us, but iris rounds
        Size Image up to 4 KiB (462,848). Dec 22 headset selftest of 94a24e7 stopped on it."""
        src = os.path.join(self.td, "cam9.kept.raw")
        with open(src, "wb") as f:
            for k in range(4):
                f.write(picture(9, k, 640, 480))
        out = os.path.join(self.td, "cam9.hevc")
        es.encode_hw(src, 640, 480, 4, out, es.HW_QP["hevc_hw_qp26"])
        return es.check_all(out, src, 640, 480, 4, 28)

    def test_the_drivers_padded_size_with_a_crop_rectangle(self):
        lay = es.hw_layout(640, 480)
        self.assertEqual((lay["mode"], lay["frame"], lay["size_image"]), ("crop", 640 * 480 * 3 // 2, 462848))
        self.assertGreaterEqual(self.encode_640()[0], 40)

    def test_the_drivers_padded_size_without_a_crop_rectangle(self):
        os.environ["FAKE_V4L2_NO_CROP"] = "1"          # v4l2-ctl then reads whole buffers: the padding goes in the file
        lay = es.hw_layout(640, 480)
        self.assertEqual((lay["mode"], lay["frame"]), ("whole", 462848))
        self.assertGreaterEqual(self.encode_640()[0], 40)

    def test_layouts_it_does_not_understand_are_refused(self):
        for env in (dict(FAKE_V4L2_SIZE="400000"),                           # smaller than one frame
                    dict(FAKE_V4L2_NO_CROP="1", FAKE_V4L2_SIZE=str(460800 + 8192)),   # more than 4 KiB of padding
                    dict(FAKE_V4L2_NO_CROP="1", FAKE_V4L2_LAYOUT="768")):  # rows wider than ours, whole buffers
            os.environ.update(env)
            with self.assertRaises(RuntimeError, msg=env):
                es.hw_layout(640, 480)
            for k in env:
                os.environ.pop(k)

    def test_a_run_cut_off_anywhere_is_finished_by_the_next_one(self):
        """Dec 23: the headset can go to standby, run out of battery or be switched off half way. Nothing half done
        counts as done, nothing is lost, and the next run finishes the take."""
        t = os.path.join(self.s, "quick_palms_1")
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26", "--keep-raw"]), 0)   # = cut off before the delete
        info = json.load(open(os.path.join(t, "compressed.json")))
        out0 = os.path.join(t, info["cameras"]["0"]["file"])
        out3 = os.path.join(t, info["cameras"]["3"]["file"])
        # cut off while camera 3 was written: its file and entry missing, a half output and a half json left
        os.remove(out3)
        del info["cameras"]["3"]
        json.dump(info, open(os.path.join(t, "compressed.json"), "w"))
        open(out3 + ".part", "wb").write(b"half")
        open(os.path.join(t, "compressed.json.part"), "w").write("{half")
        m0 = os.stat(out0).st_mtime_ns
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26"]), 0)
        self.assertEqual(os.stat(out0).st_mtime_ns, m0)                  # camera 0 was done: not encoded again
        self.check_take("hevc_hw_qp26")                                  # all there, raw files gone, no .part

    def test_a_damaged_output_is_encoded_again(self):
        t = os.path.join(self.s, "quick_palms_1")
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26", "--keep-raw"]), 0)
        info = json.load(open(os.path.join(t, "compressed.json")))
        out0 = os.path.join(t, info["cameras"]["0"]["file"])
        with open(out0, "r+b") as f:                 # same size, other bytes (a write that never reached the disk)
            f.seek(200)
            f.write(b"\0" * 16)
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26"]), 0)
        self.check_take("hevc_hw_qp26")
        self.assertEqual(es.sha256(out0), json.load(open(os.path.join(t, "compressed.json")))["cameras"]["0"]["sha256"])

    def test_work_time_leaves_out_pauses(self):
        """Dec 23: "seconds" 683.8 for one camera was wall time with a suspend and the queue's pauses in it."""
        import signal
        os.environ["FAKE_V4L2_SLEEP"] = "1.5"
        p = subprocess.Popen([sys.executable, os.path.join(HERE, "encode_session.py"), os.path.join(self.s, "ref"),
                              "--codec", "hevc_hw_qp26", "--timeout-per-frame", "0"], start_new_session=True,
                             stdout=subprocess.DEVNULL)
        time.sleep(0.8)
        os.killpg(p.pid, signal.SIGSTOP)          # as the headset's queue does when the headset is picked up
        time.sleep(3.0)
        os.killpg(p.pid, signal.SIGCONT)
        self.assertEqual(p.wait(120), 0)
        info = json.load(open(os.path.join(self.s, "ref", "compressed.json")))
        cams = info["cameras"]
        self.assertGreaterEqual(sum(c["seconds"] for c in cams.values()) - sum(c["work_seconds"] for c in cams.values()),
                                2.0)
        for c in cams.values():
            self.assertGreater(c["work_seconds"], 1.0)                    # the 1.5 s stream run is in it
            self.assertGreaterEqual(c["cpu_seconds"], 0.0)

    def test_hardware_codec_refuses_a_full_raw_take(self):
        record(os.path.join(self.s, "full"), n=6, keep_every=1)
        self.assertEqual(es.main([self.s, "--codec", "hevc_hw_qp26"]), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.s, "full", "cam0.raw")))

    def test_keep_raw_and_a_cut_kept_file(self):
        t = os.path.join(self.s, "ref")
        with open(os.path.join(t, "cam0.kept.raw"), "r+b") as f:
            f.truncate(5 * W * H)                    # half the kept frames: refused, nothing deleted
        self.assertEqual(es.main([self.s, "--codec", "hevc_sw_crf22", "--keep-raw", "--threads", "1"]), 1)
        self.assertTrue(os.path.isfile(os.path.join(t, "cam0.kept.raw")))
        self.assertFalse(os.path.isfile(os.path.join(t, "compressed.json")) and
                         "0" in json.load(open(os.path.join(t, "compressed.json")))["cameras"])
        self.assertTrue(os.path.isfile(os.path.join(self.s, "quick_palms_1", "cam0.kept.raw")))   # --keep-raw


if __name__ == "__main__":
    unittest.main()
