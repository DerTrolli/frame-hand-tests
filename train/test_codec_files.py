import os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))


@unittest.skipUnless(shutil.which("ffmpeg") and os.path.exists(os.path.join(HERE, "codec_test.py")), "needs ffmpeg and codec_test.py")
class Files(unittest.TestCase):
    def test_round_trip_ffv1_is_lossless_and_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as t:
            os.environ["CODEC_TMP"] = os.path.join(t, "tmp")
            sys.path.insert(0, HERE)
            import codec_files as cf

            class Src:
                def frame(self, w, h, off):
                    return bytes([(off + i) % 251 for i in range(w * h)])
            w, h, offs = 64, 48, [0, 7, 13, 21]
            path = os.path.join(t, "s.mkv")
            cf.encode_ffmpeg("ffv1", Src(), w, h, offs, path)
            got = list(cf.decode_ffmpeg(path, w, h))
            self.assertEqual(got, [Src().frame(w, h, o) for o in offs])
            self.assertEqual(os.listdir(os.path.join(t, "tmp")), [])

    def test_a_stuck_ffmpeg_ends_with_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            os.environ["CODEC_TMP"] = os.path.join(t, "tmp")
            sys.path.insert(0, HERE)
            import codec_files as cf
            old = cf.LIMIT, cf.ct.FFMPEG
            cf.LIMIT = 1
            cf.ct.FFMPEG = ["sh", "-c", "sleep 5", "sh"]
            try:
                with self.assertRaises(RuntimeError):
                    cf.encode_ffmpeg("ffv1", type("S", (), {"frame": lambda s, w, h, o: bytes(w * h)})(), 8, 8, [0], os.path.join(t, "x.mkv"))
            finally:
                cf.LIMIT, cf.ct.FFMPEG = old


if __name__ == "__main__":
    unittest.main()
