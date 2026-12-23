import json, os, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); SH = os.path.join(HERE, "..", "tools", "shrink")
sys.path.insert(0, HERE); sys.path.insert(0, SH)
import ablation_eval, filter_replay, frames_file


def arm(d, name, frames, hand_every=1, drop=()):
    os.makedirs(f"{d}/{name}/S1")
    with open(f"{d}/{name}/S1/g17_fast.jsonl", "w") as f:
        for i in frames:
            b = [] if (i in drop or i % hand_every) else [dict(box=[10 + i % 3, 10, 60, 60], role="hand", score=.5)]
            f.write(json.dumps(dict(node="3", role="slam_left", frame=i, boxes=b, raw=[[10, 10, 60, 60, .5]])) + "\n")
    json.dump([dict(session="S1", take="g17_fast", hands={"right": "x"}, cameras={})], open(f"{d}/{name}/summary.json", "w"))
    return f"{d}/{name}"


class Ablation(unittest.TestCase):
    def test_factor_separation(self):
        with tempfile.TemporaryDirectory() as d:
            fr3 = list(range(0, 120, 3)); fr2 = list(range(0, 120, 2))
            C = arm(d, "C", fr2); R2 = arm(d, "R2", fr2); R3 = arm(d, "R3", fr3)
            P = arm(d, "P", fr3, drop=set(range(30, 90, 3)))        # compression loses the hand in half the frames
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ablation_eval.main([f"C={C}", f"R2={R2}", f"R3={R3}", f"P={P}", "--min-common", "10"])
            out = buf.getvalue()
            self.assertIn("flags INCOMPLETE", out); self.assertIn("spacing INCOMPLETE", out)
            self.assertIn("compression FAIL", out); self.assertIn("pilot FAIL", out)

    def test_frames_file_and_skips(self):
        with tempfile.TemporaryDirectory() as d:
            C = arm(d, "C", [0, 2, 4])
            open(f"{d}/t.txt", "w").write("place/S1/other\n")
            self.assertEqual(frames_file.main(["--boxes", C, f"{d}/o.json", "--takes", f"{d}/t.txt"]), 1)   # take name does not match: nothing silently used
            open(f"{d}/t.txt", "w").write("place/S1/g17_fast\n")
            self.assertEqual(frames_file.main(["--boxes", C, f"{d}/o.json", "--takes", f"{d}/t.txt"]), 0)
            self.assertEqual(json.load(open(f"{d}/o.json"))["S1"]["g17_fast"]["3"], [0, 2, 4])

    def test_filter_replay_runs(self):
        with tempfile.TemporaryDirectory() as d:
            C = arm(d, "C", list(range(0, 90, 2))); P = arm(d, "P", list(range(0, 90, 3)))
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                filter_replay.main([P, C, "--min-common", "5"])
            self.assertIn("frames9", buf.getvalue()); self.assertIn("3 frames apart", buf.getvalue())


if __name__ == "__main__":
    unittest.main()


class FramesFile(unittest.TestCase):
    def test_owl_label_labels_exactly_the_listed_frames(self):
        import csv, numpy as np, owl_label as ol
        with tempfile.TemporaryDirectory() as td:
            sdir = os.path.join(td, "shots", "S1"); d = os.path.join(sdir, "r_palm"); os.makedirs(d)
            w, h = 64, 48; rows = []
            with open(os.path.join(d, "cam3.raw"), "wb") as f:
                for i in range(30):
                    rows.append(("3", i, i * 11_000_000, w, h, f.tell())); f.write(np.full((h, w), 110, np.uint8).tobytes())
            with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                wr = csv.writer(f); wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"]); wr.writerows(rows)
            json.dump(dict(cameras={"3": {"role": "slam_left"}}, rejected=[], poses=[dict(id="r_palm", extra=dict(hands={"right": "c"}))]), open(os.path.join(sdir, "manifest.json"), "w"))
            ff = os.path.join(td, "f.json"); json.dump({"S1": {"r_palm": {"3": [1, 4, 5, 99]}}}, open(ff, "w"))
            out = os.path.join(td, "o")
            self.assertEqual(ol.main([os.path.join(td, "shots"), "--out", out, "--frames-file", ff, "--min-cover", "0.1"], det=lambda im, thr: [[5.0, 5.0, 30.0, 30.0, 0.3]]), 0)
            got = [json.loads(x)["frame"] for x in open(os.path.join(out, "S1", "r_palm.jsonl"))]
            self.assertEqual(got, [1, 4, 5])


class SpacingAwareLink(unittest.TestCase):
    def test_gap_in_original_frames(self):
        import owl_label as ol
        box = [10, 10, 50, 50, 0.5]
        fr = [[box], [box], [box]]
        idx = [0, 3, 12]                                          # the last two analysed frames are 9 original frames apart
        self.assertEqual(len(ol.link(fr)), 1)                     # default: positions, joined
        self.assertEqual(len(ol.link(fr, idx=idx, max_gap_frames=9)), 1)
        self.assertEqual(len(ol.link(fr, idx=idx, max_gap_frames=6)), 2)   # 9 > 6: the track breaks


class Audit(unittest.TestCase):
    def test_superset_and_extras(self):
        sys.path.insert(0, SH)
        import archive_audit as aa
        with tempfile.TemporaryDirectory() as d:
            for name, kept in (("plain", [0, 3, 6]), ("final", [0, 3, 4, 6]), ("bad", [0, 3])):
                t = f"{d}/{name}/pl/S/t1"; os.makedirs(t)
                json.dump({"cameras": {"3": {"kept": kept}}}, open(f"{t}/compressed.json", "w"))
            self.assertEqual(aa.superset(f"{d}/plain", f"{d}/final"), 0)
            self.assertEqual(aa.superset(f"{d}/plain", f"{d}/bad"), 1)
            os.makedirs(f"{d}/raw/pl/S/t1"); open(f"{d}/raw/pl/S/t1/frames.csv", "w").write("x"); open(f"{d}/raw/pl/S/t1/imu_3.bin", "w").write("abc")
            self.assertEqual(aa.extras(f"{d}/raw", f"{d}/final"), 0)


class FramesFileLayouts(unittest.TestCase):
    def test_place_layout_counts_and_missing_report(self):
        import io, contextlib, frames_file as ff
        with tempfile.TemporaryDirectory() as d:
            for take, cams in (("t1", {"3": {"kept": [0, 3, 6]}, "4": {"kept": [0, 3]}}), ("t2", {"3": {"frames": 9}})):
                t = f"{d}/a/pl/20261220_x_S/{take}"; os.makedirs(t)
                json.dump({"cameras": cams}, open(f"{t}/compressed.json", "w"))
            os.makedirs(f"{d}/man/20261220_x_S"); json.dump({"cameras": {"3": {"role": "slam_left"}, "4": {"role": "upper_left"}}}, open(f"{d}/man/20261220_x_S/manifest.json", "w"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ff.main(["--archive", f"{d}/a", f"{d}/o.json", "--cameras", "slam", "--manifests", f"{d}/man", "--spf", "1"]), 0)
            out = buf.getvalue()
            self.assertEqual(list(json.load(open(f"{d}/o.json"))), ["20261220_x_S"])          # session, not place
            self.assertIn("'slam': 3", out); self.assertIn("NO FRAMES: 20261220_x_S/t2", out)


class BatchPath(unittest.TestCase):
    def test_batched_detector_gives_the_same_rows(self):
        import csv, numpy as np, owl_label as ol
        with tempfile.TemporaryDirectory() as td:
            sdir = os.path.join(td, "shots", "S1"); d = os.path.join(sdir, "r_palm"); os.makedirs(d)
            w, h = 64, 48; rows = []
            with open(os.path.join(d, "cam3.raw"), "wb") as f:
                for i in range(10):
                    rows.append(("3", i, i * 11_000_000, w, h, f.tell())); f.write(np.full((h, w), 100 + i, np.uint8).tobytes())
            with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                wr = csv.writer(f); wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"]); wr.writerows(rows)
            json.dump(dict(cameras={"3": {"role": "slam_left"}}, rejected=[], poses=[dict(id="r_palm", extra=dict(hands={"right": "c"}))]), open(os.path.join(sdir, "manifest.json"), "w"))
            det = lambda im, thr: [[5.0, 5.0, 30.0, 30.0, 0.3]] if im.mean() > 99 else []
            calls = []
            def many(ims, thr):
                calls.append(len(ims)); return [det(i, thr) for i in ims]
            outs = []
            for k, b in enumerate((1, 4)):
                a = ol.main([os.path.join(td, "shots"), "--out", os.path.join(td, f"o{k}"), "--stride", "1", "--min-cover", "0.1", "--batch", str(b)], det=det, det_many=many)
                outs.append(open(os.path.join(td, f"o{k}", "S1", "r_palm.jsonl")).read())
            self.assertEqual(outs[0], outs[1]); self.assertEqual(calls, [4, 4, 2])


class CoverAndTrial(unittest.TestCase):
    def test_boxes_cover_and_finger_trial_boxes(self):
        import io, contextlib
        sys.path.insert(0, SH)
        import boxes_cover as bc, finger_trial_boxes as ftb
        with tempfile.TemporaryDirectory() as d:
            t = f"{d}/arch/pl/20261220_S/t1"; os.makedirs(t)
            json.dump({"cameras": {"3": {"kept": [0, 3, 6, 9]}}}, open(f"{t}/compressed.json", "w"))
            os.makedirs(f"{d}/boxes/20261220_S")
            with open(f"{d}/boxes/20261220_S/t1.jsonl", "w") as f:
                for i in (0, 3, 6, 8):                                  # frame 9 has no box, frame 8 is not in the archive
                    f.write(json.dumps(dict(node="3", role="slam_left", frame=i, boxes=[dict(role="hand", box=[1, 1, 2, 2])])) + "\n")
            os.makedirs(f"{d}/sl/20261220_S")
            with open(f"{d}/sl/20261220_S/t1.jsonl", "w") as f:
                for i in (0, 3, 6, 9):
                    f.write(json.dumps(dict(session="20261220_S", take="t1", role="slam_left", frame=i)) + "\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                bc.main([f"{d}/arch", f"{d}/boxes", "--shard-labels", f"{d}/sl"])
            out = buf.getvalue()
            self.assertIn("shard pictures: 4; with a hand box 3; with a picture in the archive 4; both 3", out); self.assertIn("COVER INCOMPLETE", out)
            open(f"{d}/takes.txt", "w").write("20261220_S/t1\n")
            with contextlib.redirect_stdout(buf):
                self.assertEqual(ftb.main([f"{d}/boxes", f"{d}/arch", f"{d}/out", "--takes", f"{d}/takes.txt"]), 0)
            rows = [json.loads(x) for x in open(f"{d}/out/20261220_S/t1.jsonl")]
            self.assertEqual([r["frame"] for r in rows], [0, 3, 6])      # frame 8 is not in the archive


class ArchiveVsRaw(unittest.TestCase):
    def test_archive_vs_raw_alignment(self):
        import io, contextlib
        sys.path.insert(0, SH)
        import archive_vs_raw as avr
        import numpy as np
        rng = np.random.default_rng(1)
        w = h = 16
        frames = [rng.integers(0, 255, (h, w)).astype(np.uint8) for _ in range(6)]
        with tempfile.TemporaryDirectory() as d:
            rt, at = f"{d}/raw/S1/t1", f"{d}/arch/pl/S1/t1"
            os.makedirs(rt); os.makedirs(at)
            for t in (rt, at):
                with open(f"{t}/frames.csv", "w", newline="") as f:
                    f.write("node,seq,timestamp_ns,width,height,file_offset\n" + "".join(f"3,{i},{i},{w},{h},{i * w * h}\n" for i in range(6)))
            open(f"{rt}/cam3.raw", "wb").write(b"".join(x.tobytes() for x in frames))
            kept = [0, 2, 4]
            noisy = [np.clip(x.astype(int) + 1, 0, 255).astype(np.uint8) for x in frames]       # same layout as the raw take; the real archive path (ffmpeg) is covered elsewhere
            open(f"{at}/cam3.raw", "wb").write(b"".join(x.tobytes() for x in noisy))
            for name in ("ref", "test"):
                os.makedirs(f"{d}/{name}/S1")
                with open(f"{d}/{name}/S1/t1.jsonl", "w") as f:
                    for i in kept:
                        f.write(json.dumps(dict(session="S1", take="t1", node="3", track="0", frame=i, box=[0, 0, 8, 8], x0=0, y0=0, s=8)) + "\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                avr.main([f"{d}/raw", f"{d}/arch", f"{d}/ref", f"{d}/test"])
            out = buf.getvalue()
            self.assertIn("rows checked 3, archive frame missing 0, crop/box differs between arms 0, frames.csv entry differs 0", out)
            self.assertIn("0/0/3/0/0", out.replace(" ", ""))


class FingerTierCount(unittest.TestCase):
    def test_counts(self):
        import io, contextlib
        sys.path.insert(0, SH)
        import finger_tier_count as ftc
        with tempfile.TemporaryDirectory() as d:
            t = f"{d}/arch/pl/20261220_S_sweep/g3_both_cross_1"; os.makedirs(t)
            json.dump({"cameras": {"3": {"kept": [0, 3]}}}, open(f"{t}/compressed.json", "w"))
            os.makedirs(f"{d}/fl/grp/20261220_S_sweep")
            with open(f"{d}/fl/grp/20261220_S_sweep/g3_both_cross_1.jsonl", "w") as f:
                for fr, tier in ((0, "keep"), (3, "weak"), (4, "keep")):
                    f.write(json.dumps(dict(node="3", frame=fr, tier=tier, track="0")) + "\n")
            os.makedirs(f"{d}/fl/grp2/20261220_S_sweep")
            with open(f"{d}/fl/grp2/20261220_S_sweep/g3_both_cross_1.jsonl", "w") as f:       # same rows again in a second folder, one tier differs
                for fr, tier in ((0, "keep"), (3, "keep")):
                    f.write(json.dumps(dict(node="3", frame=fr, tier=tier, track="0", session="20261220_S_sweep", take="g3_both_cross_1")) + "\n")
            os.makedirs(f"{d}/fl/boxes/20261220_S_sweep")
            open(f"{d}/fl/boxes/20261220_S_sweep/x.jsonl", "w").write(json.dumps(dict(node="3", frame=0)) + "\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ftc.main([f"{d}/fl", f"{d}/arch"])
            out = buf.getvalue()
            self.assertIn("overlap grp / grp2: 2 rows in both, same tier in 1", out); self.assertIn("DISTINCT ROWS", out)
            self.assertIn("crossed", out)


class FalseBoxAgreement(unittest.TestCase):
    def test_agreement_counts(self):
        sys.path.insert(0, SH)
        import false_box_agreement as fba
        a = [[0.1, 0.1, 0.2, 0.2], [0.6, 0.6, 0.7, 0.7]]       # model 0: a lamp and a one-off box
        b = [[0.11, 0.1, 0.21, 0.2]]                              # model 1: the lamp only
        c = [[0.1, 0.12, 0.2, 0.22]]                              # model 2: the lamp only
        res = fba.agreement([a, b, c])
        self.assertEqual(sorted(res), [(0, 1), (0, 3), (1, 3), (2, 3)])


class EnsembleEval(unittest.TestCase):
    def test_verdict_and_known(self):
        sys.path.insert(0, SH)
        import ensemble_eval as ee
        self.assertTrue(ee.verdict(0.891, 300).startswith("GO")); self.assertTrue(ee.verdict(0.889, 100).startswith("STOP")); self.assertTrue(ee.verdict(0.90, 301).startswith("STOP"))
        self.assertEqual(ee.known_check(0.8654, 797, "0.8654:797"), "reproduced")
        self.assertTrue(ee.known_check(0.8654, 798, "0.8654:797").startswith("DIFFERENT"))

    @unittest.skipUnless(__import__("importlib").util.find_spec("torch"), "needs torch (runs on the PC)")
    def test_mean_outputs_and_score_outputs_equal_evaluate(self):
        import torch
        sys.path.insert(0, SH)
        import ensemble_eval as ee
        import finder
        torch.manual_seed(0)
        a, b = torch.randn(3, 6, 8, 8), torch.randn(3, 6, 8, 8)
        m = ee.mean_outputs([a, a])                                        # the mean of identical outputs is that output
        self.assertTrue(torch.allclose(m, a, atol=1e-4))
        m2 = ee.mean_outputs([a, b])
        self.assertTrue(torch.allclose(torch.sigmoid(m2[:, 0]), (torch.sigmoid(a[:, 0]) + torch.sigmoid(b[:, 0])) / 2, atol=1e-5))
        self.assertTrue(torch.allclose(m2[:, 2:], (a[:, 2:] + b[:, 2:]) / 2, atol=1e-6))
        items = [dict(img=None, pos=[[.2, .2, .6, .6, 1]], ign=[], session="20261214_a_S_p1_x_g1") for _ in range(3)]
        t = finder.score_outputs(a, items, (0.4,))["0.4"]
        self.assertIn("f1", t); self.assertEqual(t["frames"], 3)


class StudentNight(unittest.TestCase):
    def test_verdict_rule(self):
        sys.path.insert(0, SH)
        import student_verdict as sv
        self.assertTrue(sv.verdict([(0.880, 400), (0.900, 100)])[0])
        self.assertIn("f1 below", sv.verdict([(0.877, 100), (0.88, 100)])[1][0])
        self.assertIn("false boxes above", sv.verdict([(0.9, 501), (0.9, 10)])[1][0])
        self.assertIn("spread", sv.verdict([(0.880, 100), (0.911, 100)])[1][0])
        self.assertTrue(sv.verdict([(0.880, 500), (0.910, 100)])[0])       # limits are inclusive: 500 false boxes, 3.0 points

    def test_run_script_with_stubs(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            R = f"{d}/runs"; os.makedirs(R)
            for n in (1, 2, 3):
                os.makedirs(f"{R}/r4_third_twin_ema_s{n}"); open(f"{R}/r4_third_twin_ema_s{n}/best.pt", "w").write("x")
            open(f"{d}/train.sh", "w").write('#!/bin/bash\nargs=("$@"); for i in "${!args[@]}"; do [ "${args[$i]}" = --out ] && O=${args[$((i+1))]}; done\n'
                                             'mkdir -p "$O"; echo "100 training pictures, 20 check pictures"; echo "ARGS $*" > "$O/args.txt"\n')
            open(f"{d}/eval.sh", "w").write('#!/bin/bash\nargs=("$@"); thr=0; for i in "${!args[@]}"; do [ "${args[$i]}" = --out ] && O=${args[$((i+1))]}; [ "${args[$i]}" = --thr ] && thr=1; done\n'
                                            'python3 - "$O" "$thr" <<PY\nimport json,sys\n'
                                            'a={"f1":0.9,"recall":0.8,"precision":0.9,"fp":100,"empty_alarm":0,"empty_frames":256}\n'
                                            'r={"threshold":0.4,"all":a}\n'
                                            'if sys.argv[2]=="1": r["by_threshold"]={"0.4":a,"0.5":a}\n'
                                            'json.dump(r,open(sys.argv[1],"w"))\nPY\n')
            for f in ("train.sh", "eval.sh"):
                os.chmod(f"{d}/{f}", 0o755)
            env = dict(os.environ, H=d, R=R, CODE=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."), TRAIN_PREFIX=f"{d}/train.sh", EVAL_PREFIX=f"{d}/eval.sh",
                       BENCH=f"{d}/bench", POLL="1")
            r = subprocess.run(["bash", os.path.join(SH, "student_run.sh")], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("STUDENT RULE: PASS", r.stdout)
            a = open(f"{R}/r4_third_twin_ema_student_s2/args.txt").read()
            for want in ("--epochs 60", "--every 1", "--seed 2", "--ema 0.9995", "--soft-weight 0.5", f"{R}/r4_third_twin_ema_s3", "hand-shards-r4b"):
                self.assertIn(want, a)
            r2 = subprocess.run(["bash", os.path.join(SH, "student_run.sh")], env=env, capture_output=True, text=True, timeout=60)      # second start refuses: folder exists
            self.assertNotEqual(r2.returncode, 0); self.assertIn("exists", r2.stdout)


class GpuBusyGuard(unittest.TestCase):
    def _busy(self):
        import subprocess
        r = subprocess.run(["bash", "-c", f'. "{SH}/gpu_busy.sh"; gpu_busy && echo BUSY || echo FREE'], capture_output=True, text=True)
        return r.stdout.strip()

    def test_matches_only_a_real_python_job(self):
        import subprocess, time
        with tempfile.TemporaryDirectory() as d:
            open(f"{d}/finder.py", "w").write("import time\ntime.sleep(30)\n")
            self.assertEqual(self._busy(), "FREE")
            decoy = subprocess.Popen(["bash", "-c", "sleep 20 # python3 x/finder.py train"])     # text only: the command line starts with bash
            try:
                time.sleep(0.3); self.assertEqual(self._busy(), "FREE")
                job = subprocess.Popen(["python3", f"{d}/finder.py", "train"])
                try:
                    time.sleep(0.5); self.assertEqual(self._busy(), "BUSY")
                finally:
                    job.kill(); job.wait()
            finally:
                decoy.kill(); decoy.wait()
            time.sleep(0.3); self.assertEqual(self._busy(), "FREE")

    def test_timeout_wrapper_is_refused(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            R = f"{d}/runs"; os.makedirs(R)
            env = dict(os.environ, H=d, R=R, CODE=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."), TRAIN_PREFIX="timeout 4h python3 finder.py train")
            r = subprocess.run(["bash", os.path.join(SH, "student_run.sh")], env=env, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(r.returncode, 0); self.assertIn("timeout wrapper", r.stdout)
