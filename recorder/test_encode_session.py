"""python3 -m unittest test_encode_session (needs ffmpeg with libsvtav1 and ffv1)."""
import csv
import json
import os
import shutil
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import encode_session as es  # noqa: E402

HAVE = shutil.which("ffmpeg") and shutil.which("ffprobe")


def make_take(tdir, n=20, w=160, h=120, packed=("3",)):
    os.makedirs(tdir)
    rows = []
    for node in ("0", "3"):
        data = bytearray()
        for k in range(n):
            img = bytearray((x * 3 + y + k) % 200 for y in range(h) for x in range(w))
            rows.append((node, k, k * 1000, w, h, len(data)))
            data += img
        name = f"cam{node}.raw" + (".z" if node in packed else "")
        with open(os.path.join(tdir, name), "wb") as f:
            f.write(zlib.compress(bytes(data), 1) if node in packed else data)
    with open(os.path.join(tdir, "frames.csv"), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
        wr.writerows(rows)


@unittest.skipUnless(HAVE, "needs ffmpeg and ffprobe")
class EncodeSession(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.s = os.path.join(self.tmp, "20261216_100000_C_guest")
        make_take(os.path.join(self.s, "ref"))
        make_take(os.path.join(self.s, "r_palm"))
        make_take(os.path.join(self.s, "rejected", "r_palm_take1"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_lossless_removes_raw_and_rerun_is_a_no_op(self):
        self.assertEqual(es.main([self.s, "--codec", "ffv1", "--threads", "1"]), 0)
        for t in ("ref", "r_palm", "rejected/r_palm_take1"):
            d = os.path.join(self.s, t)
            files = sorted(os.listdir(d))
            self.assertEqual(files, ["cam0.ffv1.mkv", "cam3.ffv1.mkv", "compressed.json", "frames.csv"], t)
            info = json.load(open(os.path.join(d, "compressed.json")))
            self.assertEqual(info["cameras"]["3"]["frames"], 20)
            self.assertEqual(info["cameras"]["0"]["spot_psnr"], [99.0, 99.0, 99.0])
            self.assertEqual(info["cameras"]["0"]["sha256"], es.sha256(os.path.join(d, "cam0.ffv1.mkv")))
        self.assertEqual(es.main([self.s, "--codec", "ffv1"]), 0)
        # the trainer reads a compressed take like a raw one
        try:
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "train"))
            import autolabel
        except ImportError:                      # no numpy here (the Frame)
            autolabel = None
        if autolabel:
            ref = os.path.join(self.tmp, "ref_copy")
            make_take(ref)
            c, r = autolabel.Clip(os.path.join(self.s, "r_palm"), "3"), autolabel.Clip(ref, "3")
            for k in (0, 7, 19):
                self.assertTrue((c.frame(160, 120, k * 160 * 120) == r.frame(160, 120, k * 160 * 120)).all())
        with self.assertRaises(SystemExit):
            es.main([self.s, "--codec", "nope"])

    def test_av1_keep_raw(self):
        self.assertEqual(es.main([self.s, "--codec", "av1_crf35", "--keep-raw", "--threads", "2"]), 0)
        d = os.path.join(self.s, "r_palm")
        self.assertTrue(os.path.isfile(os.path.join(d, "cam0.raw")))
        self.assertTrue(os.path.isfile(os.path.join(d, "cam3.raw.z")))
        info = json.load(open(os.path.join(d, "compressed.json")))
        self.assertGreater(min(info["cameras"]["0"]["spot_psnr"]), 28)
        self.assertLess(info["cameras"]["0"]["bytes"], info["cameras"]["0"]["raw_bytes"])
        # a second codec over a compressed take is refused, nothing is touched
        self.assertEqual(es.main([self.s, "--codec", "ffv1"]), 1)
        self.assertTrue(os.path.isfile(os.path.join(d, "cam0.raw")))

    def test_broken_take_keeps_its_raw_and_others_go_on(self):
        bad = os.path.join(self.s, "r_palm", "cam0.raw")
        with open(bad, "r+b") as f:
            f.truncate(160 * 120 * 15)               # 15 of 20 frames
        out = es.main([self.s, "--codec", "ffv1", "--threads", "1"])
        self.assertEqual(out, 1)
        self.assertTrue(os.path.isfile(bad))
        self.assertFalse(any(f.endswith(".part") for f in os.listdir(os.path.join(self.s, "r_palm"))))
        self.assertFalse(os.path.exists(os.path.join(self.s, "ref", "cam0.raw")))      # the good take is done

    def test_bad_quality_is_refused(self):
        self.assertEqual(es.main([self.s, "--codec", "av1_crf35", "--min-psnr", "98"]), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.s, "ref", "cam0.raw")))
        self.assertFalse(os.path.exists(os.path.join(self.s, "ref", "cam0.av1_crf35.mkv")))


@unittest.skipUnless(HAVE, "needs ffmpeg and ffprobe")
class HardwarePath(unittest.TestCase):
    """The Frame's hardware encoder cannot run here: libx264 stands in with the same pad (x128 / x32) + NV12 + bare .h264 shape."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.s = os.path.join(self.tmp, "20261220_100000_C_guest")
        make_take(os.path.join(self.s, "ref"))
        es.CODECS["fake_hw"] = ("h264", ["-vf", "pad=ceil(iw/128)*128:ceil(ih/32)*32:0:0,format=nv12", "-c:v", "libx264", "-qp", "10"], None, False)
        es.CODECS["broken_hw"] = ("h264", ["-c:v", "no_such_encoder"], None, False)

    def tearDown(self):
        es.CODECS.pop("fake_hw", None)
        es.CODECS.pop("broken_hw", None)
        shutil.rmtree(self.tmp)

    def test_padded_stream_is_cropped_back_and_checked(self):
        self.assertEqual(es.main([self.s, "--codec", "fake_hw", "--keep-raw"]), 0)
        info = json.load(open(os.path.join(self.s, "ref", "compressed.json")))
        self.assertEqual(info["codec"], "fake_hw")
        self.assertEqual((info["cameras"]["0"]["width"], info["cameras"]["0"]["height"]), (160, 120))
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "train"))
        import autolabel
        self.assertEqual(len(autolabel.decode_compressed(os.path.join(self.s, "ref"), "0")), 20 * 160 * 120)

    def test_failed_hardware_take_falls_back_and_keeps_raw_until_done(self):
        self.assertEqual(es.main([self.s, "--codec", "broken_hw", "--fallback", "ffv1", "--threads", "1"]), 0)
        d = os.path.join(self.s, "ref")
        self.assertEqual(json.load(open(os.path.join(d, "compressed.json")))["codec"], "ffv1")
        self.assertEqual(sorted(os.listdir(d)), ["cam0.ffv1.mkv", "cam3.ffv1.mkv", "compressed.json", "frames.csv"])

    def test_failure_without_fallback_keeps_raw(self):
        self.assertEqual(es.main([self.s, "--codec", "broken_hw"]), 1)
        self.assertTrue(os.path.exists(os.path.join(self.s, "ref", "cam0.raw")))


    def test_hardware_codec_is_retried_once_and_every_attempt_is_logged(self):
        es.CODECS["h264_hw_flaky"] = es.CODECS["fake_hw"]
        calls = []
        real = es.encode

        def flaky(*args, **kw):
            calls.append(args[5])
            if len(calls) == 1:
                raise RuntimeError("encoder failed (-11) after 3 of 20 frames sent: VIDIOC_DQBUF: Resource temporarily unavailable")
            return real(*args, **kw)
        es.encode = flaky
        try:
            self.assertEqual(es.main([self.s, "--codec", "h264_hw_flaky", "--fallback", "ffv1", "--keep-raw"]), 0)
        finally:
            es.encode = real
            es.CODECS.pop("h264_hw_flaky")
        info = json.load(open(os.path.join(self.s, "ref", "compressed.json")))
        self.assertEqual(info["codec"], "h264_hw_flaky")            # the second hardware attempt worked: no software fallback
        log = open(os.path.join(self.s, "encode.log")).read()
        self.assertIn("attempt=1 FAILED", log)
        self.assertIn("Resource temporarily unavailable", log)
        self.assertIn("attempt=2 OK", log)


if __name__ == "__main__":
    unittest.main()
