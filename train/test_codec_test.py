import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zlib

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import codec_test as ct  # noqa: E402

HAVE_FFMPEG = shutil.which(ct.FFMPEG[0]) is not None


def make_take(tdir, nodes=("0", "3"), n=24, w=160, h=120, packed=("3",)):
    """Grey frames with a moving bright square; even frames normal exposure, odd frames dark (like the Frame)."""
    os.makedirs(tdir)
    rows = []
    for node in nodes:
        data = bytearray()
        for k in range(n):
            img = np.full((h, w), 60 if k % 2 == 0 else 8, np.uint8)
            img += (np.arange(w)[None, :] % 7).astype(np.uint8)
            x = 10 + 3 * k
            img[40:70, x:x + 30] = 200 if k % 2 == 0 else 30
            rows.append((node, k, k * 1000, w, h, len(data)))
            data += img.tobytes()
        if node in packed:
            with open(os.path.join(tdir, f"cam{node}.raw.z"), "wb") as f:
                f.write(zlib.compress(bytes(data), 1))
        else:
            with open(os.path.join(tdir, f"cam{node}.raw"), "wb") as f:
                f.write(data)
    with open(os.path.join(tdir, "frames.csv"), "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
        wr.writerows(rows)


class Streams(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.shots = os.path.join(self.tmp, "shots")
        make_take(os.path.join(self.shots, "20261214_000000_C_test-g1", "l_palm"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_parity_split(self):
        st = ct.streams(os.path.join(self.shots, "20261214_000000_C_test-g1", "l_palm"))
        self.assertEqual([(s[0], s[1], len(s[4])) for s in st], [("0", 0, 12), ("0", 1, 12), ("3", 0, 12), ("3", 1, 12)])
        one = ct.streams(os.path.join(self.shots, "20261214_000000_C_test-g1", "l_palm"), split=False)
        self.assertEqual([(s[0], s[1], len(s[4])) for s in one], [("0", None, 24), ("3", None, 24)])

    def test_find_takes_needs_one_session(self):
        os.makedirs(os.path.join(self.shots, "20261214_000001_C_test-g10"))
        with self.assertRaises(SystemExit):
            ct.find_takes(self.shots, "test-g1", ["l_palm"])
        self.assertEqual(len(ct.find_takes(self.shots, "000000_C_test-g1", ["l_palm"])), 1)

    @unittest.skipUnless(HAVE_FFMPEG, "no ffmpeg")
    def test_encode_and_import(self):
        out = os.path.join(self.tmp, "out")
        have, _ = ct.available(["zlib1", "ffv1", "x265_lossless", "x265_crf16"])
        rc = ct.main(["encode", self.shots, "--session", "test-g1", "--takes", "l_palm", "--out", out, "--size", "64",
                      "--codecs"] + have)
        self.assertEqual(rc, 0)
        rows = [json.loads(ln) for ln in open(os.path.join(out, "streams.jsonl"))]
        self.assertEqual(len(rows), 4 * len(have))
        for r in rows:
            self.assertGreater(r["ratio"], 1.0, r)
            if r["codec"] in ("zlib1", "ffv1", "x265_lossless"):
                self.assertEqual(r["max_err"], 0, r)
                self.assertNotIn("warning", r)
            self.assertEqual(r.get("frames_bad", 0), 0, r)
        dark = [r["mean_brightness"] for r in rows if r["parity"] == 1]
        light = [r["mean_brightness"] for r in rows if r["parity"] == 0]
        self.assertLess(max(dark), min(light))
        small = np.load(os.path.join(out, "small", "ffv1", "20261214_000000_C_test-g1__l_palm__cam3_p1.npy"))
        raw = np.load(os.path.join(out, "small", "raw", "20261214_000000_C_test-g1__l_palm__cam3_p1.npy"))
        self.assertEqual(small.shape, (12, 64, 64))
        self.assertTrue((small == raw).all())
        summ = json.load(open(os.path.join(out, "summary.json")))
        self.assertEqual(summ["ffv1"]["psnr"], 99.0)

        # dump -> encode elsewhere (here: ffv1 by hand) -> import
        dump = os.path.join(self.tmp, "dump")
        ct.main(["dump", self.shots, "--session", "test-g1", "--takes", "l_palm", "--out", dump, "--max-frames", "10"])
        lst = [ln.split("\t") for ln in open(os.path.join(dump, "list.tsv")).read().splitlines()]
        self.assertEqual(len(lst), 4)
        enc = os.path.join(self.tmp, "enc")
        os.makedirs(enc)
        for name, w, h, n in lst:
            self.assertEqual(os.path.getsize(os.path.join(dump, name + ".gray")), int(w) * int(h) * int(n))
            subprocess.run(ct.FFMPEG + ["-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-i",
                                        os.path.join(dump, name + ".gray"), "-c:v", "ffv1", os.path.join(enc, name + ".mkv")],
                           check=True)
        with open(os.path.join(enc, "times.tsv"), "w") as f:
            f.write("\n".join(f"{name}\t0.5\t0.4" for name, *_ in lst))
        ct.main(["import", enc, out, "--codec", "elsewhere_ffv1", "--max-frames", "10"])
        summ = json.load(open(os.path.join(out, "summary.json")))
        self.assertEqual(summ["elsewhere_ffv1"]["psnr"], 99.0)
        self.assertEqual(summ["elsewhere_ffv1"]["frames"], 40)
        self.assertEqual(summ["elsewhere_ffv1"]["where"], "Frame")
        self.assertIn("elsewhere_ffv1", open(os.path.join(out, "summary.md")).read())


def have_torch():
    try:
        import torch  # noqa: F401
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(HAVE_FFMPEG and have_torch(), "needs ffmpeg, torch and opencv")
class Score(unittest.TestCase):
    def test_score_lossless_equals_raw_and_prepare_sees_the_same_frames(self):
        import torch
        import finder as fd
        from test_finder import fake_hand
        rng = np.random.default_rng(0)
        with tempfile.TemporaryDirectory() as td:
            shots, boxes, out = [os.path.join(td, n) for n in ("shots", "boxes", "out")]
            session, w, h = "20261214_000000_C_test-g1", 256, 192
            rows_sum = []
            os.makedirs(os.path.join(boxes, session))
            for take, hands in (("ref", {}), ("r_pose1", {"right": "cameras"}), ("l_pose2", {"left": "cameras"})):
                d = os.path.join(shots, session, take)
                os.makedirs(d)
                rows, lines = [], []
                with open(os.path.join(d, "cam3.raw"), "wb") as f:
                    for i in range(12):
                        img = rng.integers(20, 90, (h, w)).astype(np.uint8)
                        if i % 2:
                            img //= 4                                                  # the short exposure
                        bx = []
                        if hands:
                            cx, cy, r = 60 + 8 * i, 90, 18
                            fake_hand(img, cx, cy, r, "right" in hands)
                            bx = [dict(box=[cx - 29, cy - 20, cx + 29, cy + 20], score=0.3, role="hand", track=0,
                                       side=next(iter(hands)))]
                        rows.append(("3", i, i * 11_000_000, w, h, f.tell()))
                        f.write(img.tobytes())
                        lines.append(dict(node="3", role="slam_left", frame=i, seq=i, timestamp_ns=0, width=w, height=h,
                                          boxes=bx, raw=[]))
                with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                    wr = csv.writer(f)
                    wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
                    wr.writerows(rows)
                with open(os.path.join(boxes, session, take + ".jsonl"), "w") as f:
                    f.write("\n".join(json.dumps(x) for x in lines) + "\n")
                rows_sum.append(dict(session=session, take=take, hands=hands, cameras={}))
            rows_sum.append(dict(session="20261214_000001_C_other-g2", take="ref", hands={}, cameras={}))
            with open(os.path.join(boxes, "summary.json"), "w") as f:
                json.dump(rows_sum, f)
            torch.manual_seed(0)
            model = os.path.join(td, "best.pt")
            torch.save(dict(model=fd.build_model(0.5).state_dict(), width=0.5, size=64, thr=0.3), model)
            have, _ = ct.available(["ffv1", "x265_crf28"])
            self.assertEqual(ct.main(["encode", shots, "--session", "test-g1", "--takes", "ref", "r_pose1", "l_pose2",
                                      "--out", out, "--size", "64", "--codecs"] + have), 0)
            self.assertEqual(ct.main(["score", shots, boxes, out, "--model", model, "--threads", "1"]), 0)
            with open(os.path.join(out, "finder_scores.json")) as f:
                res = json.load(f)["results"]
            self.assertEqual(res["raw"]["frames"], 36)
            if "ffv1" in res:
                self.assertEqual(res["ffv1"]["same_as_raw"], 1.0)
                for k in ("recall", "precision", "side_acc"):
                    self.assertEqual(res["ffv1"][k], res["raw"][k])
            # the raw pictures are exactly what finder.prepare makes from the recording itself
            fd.main(["prepare", shots, os.path.join(out, "boxes"), "--out", os.path.join(td, "direct"), "--size", "64"])
            _, a = fd.load_cache(os.path.join(td, "direct"))
            _, b = fd.load_cache(os.path.join(out, "cache", "raw"))
            key = lambda it: (it["take"], it["frame"])
            self.assertEqual(sorted(map(key, a)), sorted(map(key, b)))
            for x, y in zip(sorted(a, key=key), sorted(b, key=key)):
                self.assertEqual(int(np.abs(x["img"].astype(int) - y["img"]).max()), 0, (x["take"], x["frame"], y["take"], y["frame"]))
                self.assertEqual((x["pos"], x["ign"]), (y["pos"], y["ign"]))

            # the overnight path: every labelled take of a boxes folder, one codec per run into one folder, a training
            # cache per codec, training on it, and the trained model checked on the raw cache
            out2 = os.path.join(td, "out2")
            have, _ = ct.available(["hevc_hw_qp30", "av1_p10_crf40"])
            for c in have:
                self.assertEqual(ct.main(["encode", shots, "--boxes", boxes, "--sessions", "test-g1", "--out", out2,
                                          "--size", "64", "--psnr-every", "3", "--codecs", c]), 0)
            self.assertEqual(ct.main(["encode", shots, "--boxes", boxes, "--sessions", "test-g1", "--out", out2,
                                      "--size", "64", "--codecs"] + have), 0)          # rerun: nothing left to do
            rows = [json.loads(ln) for ln in open(os.path.join(out2, "streams.jsonl"))]
            self.assertEqual(len(rows), 3 * 2 * len(have))                              # 3 takes x 2 exposures, once each
            self.assertEqual(sorted(json.load(open(os.path.join(out2, "takes.json")))["takes"]),
                             [[session, "l_pose2"], [session, "r_pose1"], [session, "ref"]])
            for c in ["raw"] + have:
                self.assertEqual(ct.main(["cache", boxes, out2, "--codec", c, "--cache", os.path.join(td, "c_" + c)]), 0)
            _, a = fd.load_cache(os.path.join(td, "c_raw"))
            self.assertEqual(len(a), 36)
            if have:
                c = have[0]
                _, b = fd.load_cache(os.path.join(td, "c_" + c))
                self.assertEqual(sorted(map(key, a)), sorted(map(key, b)))
                self.assertEqual(fd.main(["train", os.path.join(td, "c_" + c), "--out", os.path.join(td, "run"),
                                          "--epochs", "2", "--batch", "16", "--workers", "0", "--eval-every", "1",
                                          "--device", "cpu", "--width", "0.5"]), 0)
                ej = os.path.join(td, "ev", "on_raw.json")
                self.assertEqual(ct.main(["eval", os.path.join(td, "run", "best.pt"), os.path.join(td, "c_raw"),
                                          "--out-json", ej, "--device", "cpu"]), 0)
                ev = json.load(open(ej))
                with open(os.path.join(td, "run", "metrics.json")) as f:
                    self.assertEqual(ev["frames"], json.load(f)["check"]["frames"])

    def test_select_takes_new_sessions_and_spread(self):
        with tempfile.TemporaryDirectory() as td:
            b1, b2, shots = (os.path.join(td, n) for n in ("b1", "b2", "shots"))
            rows1 = [dict(session="S_old", take="ref")]
            rows2 = rows1 + [dict(session="S_new", take=t) for t in ["ref"] + [f"t{k:02d}" for k in range(10)]]
            for b, rows in ((b1, rows1), (b2, rows2)):
                os.makedirs(b)
                json.dump(rows, open(os.path.join(b, "summary.json"), "w"))
            for r in rows2:
                d = os.path.join(shots, r["session"], r["take"])
                os.makedirs(d, exist_ok=True)
                open(os.path.join(d, "frames.csv"), "w").close()
            import argparse
            a = argparse.Namespace(shots=shots, boxes=b2, not_in=b1, sessions=None, max_takes=4, session=None, takes=None)
            self.assertEqual([t for _, t, _ in ct.select_takes(a)], ["ref", "t00", "t04", "t09"])


@unittest.skipUnless(HAVE_FFMPEG and have_torch(), "needs ffmpeg, torch and opencv")
class Agree(unittest.TestCase):
    def test_lossless_compressed_session_agrees_fully(self):
        import torch
        import finder as fd
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "recorder"))
        import encode_session as es
        with tempfile.TemporaryDirectory() as td:
            raw, comp = os.path.join(td, "raw"), os.path.join(td, "comp")
            make_take(os.path.join(raw, "S1", "t1"), n=20, packed=())
            make_take(os.path.join(raw, "S1", "rejected", "t1_take1"), n=20, packed=())
            shutil.copytree(raw, comp)
            for codec in ("ffv1",):
                self.assertEqual(es.main([os.path.join(comp, "S1"), "--codec", codec]), 0)
            model = os.path.join(td, "best.pt")
            torch.manual_seed(0)
            torch.save(dict(model=fd.build_model(0.5).state_dict(), width=0.5, size=64, thr=0.05), model)
            oj = os.path.join(td, "agree.json")
            self.assertEqual(ct.main(["agree", raw, comp, "--sessions", "S1", "--model", model, "--out-json", oj,
                                      "--every", "2", "--threads", "1"]), 0)
            r = json.load(open(oj))["results"]["S1"]
            self.assertEqual(r["frames"], 2 * 2 * 10)
            self.assertEqual((r["same_as_raw"], r["lost_hands"], r["psnr"], r["max_err"]), (1.0, 0.0, 99.0, 0))
            self.assertTrue(os.path.isfile(os.path.join(td, "agree.md")))


class Matching(unittest.TestCase):
    def test_same_dets(self):
        a = [[0.1, 0.1, 0.3, 0.3, 0.9, 0.8]]
        self.assertTrue(ct.same_dets(a, [[0.11, 0.1, 0.31, 0.3, 0.7, 0.9]]))
        self.assertFalse(ct.same_dets(a, [[0.11, 0.1, 0.31, 0.3, 0.7, 0.2]]))   # other side
        self.assertFalse(ct.same_dets(a, []))
        self.assertFalse(ct.same_dets(a, [[0.5, 0.5, 0.7, 0.7, 0.9, 0.8]]))
        self.assertAlmostEqual(ct.iou([0, 0, 1, 1], [0, 0, 1, 1]), 1.0)


if __name__ == "__main__":
    unittest.main()
