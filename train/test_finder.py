"""Checks for finder.py on made-up pictures: python3 -m unittest test_finder (needs numpy, opencv, torch; CPU is enough)."""
import csv
import json
import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finder as fd


def fake_hand(img, cx, cy, r, right):
    """A bright blob with a 'thumb' on one side: the side is only readable from the shape, as with real hands."""
    import cv2
    cv2.circle(img, (cx, cy), r, 220, -1)
    cv2.circle(img, (cx + (r if right else -r), cy - r // 2), max(2, r // 2), 220, -1)


class Pieces(unittest.TestCase):
    def test_targets_and_decode_round_trip(self):
        import torch
        pos = [[0.25, 0.25, 0.5, 0.5, 1], [0.6, 0.7, 0.7, 0.9, 0]]
        heat, reg, side, pm, sm, ign = fd.targets(pos, [[0.0, 0.0, 0.1, 0.1]], 128)
        self.assertEqual(int(pm.sum()), 2)
        self.assertEqual(ign[0, 0], 1)
        out = np.concatenate([np.where(pm > 0, 8.0, -8.0)[None], np.where(side > 0, 8.0, -8.0)[None], reg])[None]
        dets = fd.decode(torch.from_numpy(out.astype(np.float32)), 0.5)[0]
        self.assertEqual(len(dets), 2)
        for d in dets:
            want = next(p for p in pos if (d[5] > 0.5) == (p[4] == 1))
            np.testing.assert_allclose(d[:4], want[:4], atol=0.01)
        self.assertEqual(fd.score_frame(dets, pos, []), (2, 0, 0, 2, 2))
        self.assertEqual(fd.score_frame([[0.0, 0.0, 0.08, 0.08, 0.9, 0.5]], pos, [[0.0, 0.0, 0.1, 0.1]]), (0, 2, 0, 0, 0))
        self.assertEqual(fd.score_frame([[0.8, 0.1, 0.9, 0.2, 0.9, 0.5]], pos, [])[2], 1)

    def test_mirror_swaps_the_side(self):
        class Rng:                       # always mirror, no turn, no zoom, no shift, no blur
            def random(self):
                return 0.0
            def uniform(self, a, b, n=None):
                return np.zeros(n) if n else (1.0 if (a, b) in ((0.8, 1.25), (0.6, 1.5), (0.7, 1.4)) else 0.0)
            def choice(self, v):
                return 3
            def normal(self, m, s, shape):
                return np.zeros(shape)
        img = np.zeros((64, 64), np.uint8)
        img[10:20, 8:16] = 200
        x, pos, ign = fd.augment(img, [[8 / 64, 10 / 64, 16 / 64, 20 / 64, 0]], [], Rng())
        self.assertEqual(pos[0][4], 1)
        np.testing.assert_allclose(pos[0][:4], [48 / 64, 10 / 64, 56 / 64, 20 / 64], atol=0.02)
        self.assertGreater(x[12:18, 50:54].mean(), 0.5)

    def test_resting_hand_is_not_the_shots_hand(self):
        def line(boxes):
            return dict(width=100, height=100, raw=[], boxes=[dict(box=b, role=r, track=t) for b, r, t in boxes])
        rest = [(0.15, 0.45)]                                           # where a hand lay in the no-hands shot
        # the teacher's stronger box ("hand") is the resting hand at the left edge, the shot's hand is its "other"
        lines = [line([([10, 40, 22, 52], "hand", 0), ([45, 55, 60, 70], "other", 0)]) for _ in range(5)]
        lines.append(line([([10, 40, 22, 52], "hand", 0)]))             # one frame without the shot's hand
        plan, must = fd.take_plan(lines, {"left": "away"}, rest)
        self.assertEqual((must, plan[("other", 0)], plan[("hand", 0)]), (("other", 0), 0, 1))
        med = fd.track_centres(lines)
        pos, ign = fd.frame_labels(lines[0], plan, must, 1, med)
        self.assertEqual(sorted(p[4] for p in pos), [0, 1])
        self.assertIsNone(fd.frame_labels(lines[5], plan, must, 1, med))
        # no rest spot known and two lasting boxes: strongest box is a hand of unknown side, the other is not judged
        plan, must = fd.take_plan(lines, {"left": "away"}, [])
        self.assertEqual((must, plan[("hand", 0)], plan[("other", 0)]), (("hand", 0), -1, None))
        pos, ign = fd.frame_labels(lines[0], plan, must, 1, med)
        self.assertEqual((pos[0][4], len(pos), len(ign)), (-1, 1, 1))
        # a single box away from every rest spot: the shot's hand with its side
        one = [line([([45, 55, 60, 70], "hand", 0)])]
        self.assertEqual(fd.take_plan(one, {"right": "cameras"}, rest), ({("hand", 0): 1}, ("hand", 0)))
        # a single box ON a rest spot (the shot's hand was missed): unknown side, never the shot's side
        one = [line([([10, 40, 22, 52], "hand", 0)])]
        plan, must = fd.take_plan(one, {"right": "cameras"}, rest)
        self.assertEqual(plan[("hand", 0)], -1)
        # sweep: the same hand followed as two boxes one after the other (it left the view in between)
        sweep = [line([([10 + 5 * t, 40, 25 + 5 * t, 55], "hand", 0)]) for t in range(4)] + [line([])] * 2 + \
                [line([([70 - 5 * t, 20, 85 - 5 * t, 35], "other", 0)]) for t in range(4)]
        plan, must = fd.take_plan(sweep, {"right": "cameras"}, [])
        self.assertEqual((plan, set(must)), ({("hand", 0): 1, ("other", 0): 1}, {("hand", 0), ("other", 0)}))
        med = fd.track_centres(sweep)
        self.assertEqual(fd.frame_labels(sweep[0], plan, must, 1, med), ([[0.1, 0.4, 0.25, 0.55, 1]], []))
        self.assertEqual(fd.frame_labels(sweep[7], plan, must, 1, med)[0][0][4], 1)
        self.assertIsNone(fd.frame_labels(sweep[4], plan, must, 1, med))       # hand out of this camera's view: skip
        # two-hand shot needs both boxes; no-hands shot: lasting boxes are hands of unknown side
        two = line([([10, 10, 30, 30], "hand", 0), ([60, 60, 80, 80], "hand", 1)])
        plan, must = fd.take_plan([two], {"left": "a", "right": "a"}, rest)
        self.assertEqual(len(fd.frame_labels(two, plan, must, 2, {})[0]), 2)
        self.assertIsNone(fd.frame_labels(line([([10, 10, 30, 30], "hand", 0)]), plan, must, 2, {}))
        ref = [line([([10, 40, 22, 52], "other", 0)])]
        plan, must = fd.take_plan(ref, {}, [])
        self.assertEqual((plan, must), ({("other", 0): -1}, None))

    def test_two_hand_take_gets_sides_only_from_the_first_hand_rule(self):
        def line(n, boxes):
            return dict(width=100, height=100, raw=[], frame=n, boxes=[dict(box=b, role="hand", track=t) for b, t in boxes])
        both = {"left": "a", "right": "a"}
        # track 1 is alone for 10 frames, then track 0 comes in; from frame 16 the boxes touch
        lines = [line(n, [([60, 40, 75, 55], 1)]) for n in range(10)] + \
                [line(n, [([60, 40, 75, 55], 1), ([10, 40, 25, 55], 0)]) for n in range(10, 16)] + \
                [line(n, [([60, 40, 75, 55], 1), ([50, 40, 65, 55], 0)]) for n in range(16, 20)]
        plan, must = fd.take_plan(lines, both, [], "right")
        self.assertEqual((plan, must), ({("hand", 1): 1, ("hand", 0): 0}, "all"))
        self.assertEqual(fd.side_cutoff(lines), 16)
        self.assertIsNone(fd.side_cutoff(lines[:16]))
        # no hint, or both hands there from the start: sides stay open
        self.assertEqual(set(fd.take_plan(lines, both, [])[0].values()), {-1})
        self.assertEqual(set(fd.take_plan(lines[10:], both, [], "right")[0].values()), {-1})

    def test_sweep_labels_carry_sides_between_boxes_seen_together(self):
        def line(*boxes):
            return dict(width=1000, height=1000, raw=[list(b) + [0.4] for b in boxes])
        both = {"left": "a", "right": "a"}
        A, B = (100, 400, 200, 500), (700, 400, 800, 500)
        # right hand alone for 10 frames, then the left comes in; the right leaves and comes back elsewhere
        lines = [line(B)] * 10 + [line(A, B)] * 10 + [line(A)] * 10 + [line(A, (600, 100, 700, 200))] * 10
        labs = fd.sweep_labels(lines, both, "right")
        self.assertEqual([p[4] for p in labs[0][0]], [1])
        self.assertEqual(sorted((round(p[0], 1), p[4]) for p in labs[15][0]), [(0.1, 0), (0.7, 1)])
        self.assertEqual(sorted((round(p[0], 1), p[4]) for p in labs[35][0]), [(0.1, 0), (0.6, 1)])   # came back: still right
        # no first hand named, or both there from the first frame: boxes yes, sides no
        self.assertEqual({p[4] for lb in fd.sweep_labels(lines, both, None) for p in lb[0]}, {-1})
        self.assertEqual({p[4] for lb in fd.sweep_labels(lines[10:], both, "right") for p in lb[0]}, {-1})
        # the two boxes overlap for a while: sides before, none after (the hands may have been mixed up)
        over = [line(B)] * 10 + [line(A, B)] * 10 + [line((640, 400, 740, 500), B)] * 10 + [line(A, B)] * 10
        labs = fd.sweep_labels(over, both, "right")
        self.assertEqual({p[4] for p in labs[15][0]}, {0, 1})
        self.assertEqual({p[4] for lb in labs[20:] for p in lb[0]}, {-1})
        # a third box together with both hands cannot be a hand of this person: no sides at all
        C = (400, 100, 500, 200)
        three = [line(B)] * 10 + [line(A, B)] * 10 + [line(A, B), line(A, C), line(B, C)] * 6
        self.assertEqual({p[4] for lb in fd.sweep_labels(three, both, "right") if lb for p in lb[0]}, {-1})
        # one-hand take: the shot's side; weak boxes are ignore areas; a frame with nothing strong is skipped
        one = [dict(width=1000, height=1000, raw=[list(A) + [0.4], [500, 500, 560, 560, 0.15]])] * 10 + \
              [dict(width=1000, height=1000, raw=[[500, 500, 560, 560, 0.15]])]
        labs = fd.sweep_labels(one, {"left": "a"})
        self.assertEqual((labs[0][0][0][4], len(labs[0][1]), labs[10]), (0, 1, None))
        # ... and a second strong box (the hidden hand showed) takes the side away for that frame
        self.assertEqual(fd.sweep_labels([line(A, B)] * 10, {"left": "a"})[0][0][0][4], -1)

    def test_first_hand_comes_from_the_shot_list(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "s1"))
            with open(os.path.join(d, "s1", "manifest.json"), "w") as f:
                json.dump({"poses": [{"id": "both_enter_cross", "extra": {"first": "left"}}, {"id": "both_wide"}]}, f)
            self.assertEqual(fd.first_hand(d, "s1", "both_enter_cross"), "left")
            self.assertEqual(fd.first_hand(d, "s1", "rejected/both_enter_cross_take1"), "left")
            self.assertIsNone(fd.first_hand(d, "s1", "both_wide"))
            self.assertIsNone(fd.first_hand(d, "nope", "both_wide"))

    def test_split_is_stable(self):
        v = [fd.is_val("20261214_214317_C_sitting-g1", t) for t in ("r_palm", "l_palm", "both_wide", "ref", "r_back")]
        self.assertEqual(v, [fd.is_val("20261214_214317_C_sitting-g1", t) for t in ("r_palm", "l_palm", "both_wide", "ref", "r_back")])


class EndToEnd(unittest.TestCase):
    def test_prepare_then_train_learns_made_up_hands(self):
        rng = np.random.default_rng(0)
        with tempfile.TemporaryDirectory() as td:
            shots, boxes, cache, run = [os.path.join(td, n) for n in ("shots", "boxes", "cache", "run")]
            w = h = 256
            rows_sum = []
            for s in range(2):
                session = f"20261214_00000{s}_C_test-g{s + 1}"
                os.makedirs(os.path.join(boxes, session))
                for t in range(12):
                    hands = {} if t == 0 else ({"right": "cameras"} if t % 2 else {"left": "cameras"})
                    take = "ref" if t == 0 else f"{'r' if t % 2 else 'l'}_pose{t}"
                    d = os.path.join(shots, session, take)
                    os.makedirs(d)
                    rows, lines = [], []
                    with open(os.path.join(d, "cam3.raw"), "wb") as f:
                        for i in range(16):
                            img = rng.integers(20, 90, (h, w)).astype(np.uint8)
                            img[200:210, :] = 230                                    # a bright strip that is not a hand
                            bx = []
                            if hands:
                                r = int(rng.integers(12, 22))
                                cx, cy = int(rng.integers(40, 216)), int(rng.integers(40, 170))
                                fake_hand(img, cx, cy, r, "right" in hands)
                                bx = [dict(box=[cx - 1.6 * r, cy - 1.1 * r, cx + 1.6 * r, cy + 1.1 * r], score=0.3, role="hand",
                                           track=0, side=next(iter(hands)))]
                            rows.append(("3", i, i * 11_000_000, w, h, f.tell()))
                            f.write(img.tobytes())
                            lines.append(dict(node="3", role="slam_left", frame=i, seq=i, timestamp_ns=0, width=w, height=h,
                                              boxes=bx if i != 5 else [], raw=[[0, 195, 60, 215, 0.2]]))
                    with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                        wr = csv.writer(f)
                        wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
                        wr.writerows(rows)
                    with open(os.path.join(boxes, session, take + ".jsonl"), "w") as f:
                        f.write("\n".join(json.dumps(x) for x in lines) + "\n")
                    rows_sum.append(dict(session=session, take=take, hands=hands, cameras={}))
            with open(os.path.join(boxes, "summary.json"), "w") as f:
                json.dump(rows_sum, f)
            self.assertEqual(fd.main(["prepare", shots, boxes, "--out", cache, "--size", "128"]), 0)
            with open(os.path.join(cache, "index.json")) as f:
                idx = json.load(f)
            by = {(t["session"][-2:], t["take"]): t["frames"] for t in idx["takes"]}
            self.assertEqual(by[("g1", "ref")], 16)
            self.assertEqual(by[("g1", "r_pose1")], 15)              # the frame whose hand has no box is left out
            self.assertEqual(fd.main(["train", cache, "--out", run, "--epochs", "14", "--batch", "32", "--workers", "0",
                                      "--eval-every", "7", "--lr", "0.004", "--device", "cpu"]), 0)
            with open(os.path.join(run, "metrics.json")) as f:
                m = json.load(f)
            c = m["check"]
            self.assertGreater(c["recall"], 0.8, c)
            self.assertGreater(c["precision"], 0.8, c)
            self.assertGreater(c["side_acc"], 0.8, c)
            self.assertTrue(os.path.exists(os.path.join(run, "best.pt")))
            self.assertTrue(os.path.exists(os.path.join(run, "check_0.jpg")))
            # a whole session held out, and MediaPipe scored on the same pictures with the same yardstick
            run2 = os.path.join(td, "run2")
            self.assertEqual(fd.main(["train", cache, "--out", run2, "--epochs", "4", "--batch", "32", "--workers", "0",
                                      "--eval-every", "2", "--device", "cpu", "--holdout", "test-g2"]), 0)
            with open(os.path.join(run2, "metrics.json")) as f:
                m2 = json.load(f)
            self.assertEqual(list(m2["check"]["groups"]), ["C_test-g2"])
            self.assertEqual(m2["check"]["empty_frames"], 16)
            mp = os.path.join(td, "mp")
            os.makedirs(os.path.join(mp, "20261214_000001_C_test-g2"))
            with open(os.path.join(boxes, "20261214_000001_C_test-g2", "r_pose1.jsonl")) as f, \
                    open(os.path.join(mp, "20261214_000001_C_test-g2", "r_pose1.jsonl"), "w") as g:
                for raw in f:
                    ln = json.loads(raw)
                    ln["hands"] = [dict(box=b["box"], score=0.9, mp_side="left") for b in ln.pop("boxes")]
                    g.write(json.dumps(ln) + "\n")
            bj = os.path.join(td, "baseline.json")
            ej = os.path.join(td, "ev", "g2.json")
            self.assertEqual(fd.main(["eval", run, cache, "--out", ej, "--sessions", "test-g2", "--device", "cpu",
                                      "--sheets", os.path.join(td, "ev", "check")]), 0)
            with open(ej) as f:
                ev = json.load(f)
            self.assertEqual(list(ev["all"]["groups"]), ["C_test-g2"])
            self.assertGreater(ev["all"]["recall"], 0.8)
            self.assertTrue(os.path.isfile(os.path.join(td, "ev", "check_0.jpg")))
            self.assertEqual(fd.main(["baseline", cache, mp, "--out", bj, "--holdout", "test-g2"]), 0)
            with open(bj) as f:
                bl = json.load(f)
            self.assertEqual((bl["side_as_given"]["tp"], bl["side_as_given"]["side_acc"], bl["side_mirrored"]["side_acc"]), (15, 0.0, 1.0))
            with open(os.path.join(run, "progress.html")) as f:
                page = f.read()
            self.assertIn("finished, best epoch", page)
            self.assertIn("<polyline", page)
            self.assertIn("live_0.jpg", page)
            self.assertNotIn("http-equiv=refresh", page)


class SkipEmpty(unittest.TestCase):
    busy = dict(other_tracks=0, raw_any=40, frames=100)

    def test_clutter_only_take_is_skipped(self):
        self.assertTrue(fd.skip_empty_take(dict(hands=[], take="ref"), self.busy))

    def test_none_look_is_kept(self):
        self.assertFalse(fd.skip_empty_take(dict(hands=[], take="none_look_2"), self.busy))

    def test_keep_list_can_be_emptied_or_changed(self):
        self.assertTrue(fd.skip_empty_take(dict(hands=[], take="none_look_2"), self.busy, keep=[]))
        self.assertFalse(fd.skip_empty_take(dict(hands=[], take="ref"), self.busy, keep=["ref"]))

    def test_takes_with_hands_and_quiet_takes_unchanged(self):
        self.assertFalse(fd.skip_empty_take(dict(hands=["left"], take="ref"), self.busy))
        self.assertFalse(fd.skip_empty_take(dict(hands=[], take="ref"), dict(other_tracks=0, raw_any=10, frames=100)))
        self.assertFalse(fd.skip_empty_take(dict(hands=[], take="ref"), dict(other_tracks=2, raw_any=90, frames=100)))


class NoTrackIsUnknown(unittest.TestCase):
    line = dict(width=100, height=100, boxes=[], raw=[])

    def test_one_hand_take_without_a_track_is_skipped_not_a_negative(self):
        self.assertIsNone(fd.frame_labels(self.line, {}, None, 1, {}))

    def test_no_hands_take_still_gives_a_negative(self):
        self.assertEqual(fd.frame_labels(self.line, {}, None, 0, {}), ([], []))


class CacheBytes(unittest.TestCase):
    def test_counts_frames_times_size_squared(self):
        with tempfile.TemporaryDirectory() as t:
            json.dump(dict(size=10, takes=[dict(frames=3), dict(frames=2)]), open(os.path.join(t, "index.json"), "w"))
            self.assertEqual(fd.cache_bytes(t), 500)
            self.assertEqual(fd.cache_bytes([t, t]), 1000)


class LoadEvery(unittest.TestCase):
    def test_every_nth_frame(self):
        import tempfile
        d = tempfile.mkdtemp()
        labs = [dict(pos=[], ign=[], role="r", frame=i) for i in range(10)]
        np.savez(os.path.join(d, "a.npz"), imgs=np.zeros((10, 8, 8), np.uint8), labels=json.dumps(labs))
        with open(os.path.join(d, "index.json"), "w") as f:
            json.dump(dict(size=8, takes=[dict(file="a.npz", session="s", take="t", frames=10)]), f)
        self.assertEqual(len(fd.load_cache(d)[1]), 10)
        self.assertEqual([x["frame"] for x in fd.load_cache(d, None, None, 3)[1]], [0, 3, 6, 9])


class Shardify(unittest.TestCase):
    def test_roundtrip_and_mmap(self):
        d, o = tempfile.mkdtemp(), os.path.join(tempfile.mkdtemp(), "sh")
        imgs = (np.arange(6 * 8 * 8) % 251).astype(np.uint8).reshape(6, 8, 8)
        labs = [dict(pos=[[0.1, 0.1, 0.2, 0.2, 0]], ign=[], role="r", frame=i) for i in range(6)]
        np.savez(os.path.join(d, "a.npz"), imgs=imgs, labels=json.dumps(labs))
        with open(os.path.join(d, "index.json"), "w") as f:
            json.dump(dict(size=8, takes=[dict(file="a.npz", session="s", take="t", hands=1, frames=6)]), f)
        class A: pass
        a = A(); a.cache, a.out = [d], o
        self.assertEqual(fd.shardify(a), 0)
        size, items = fd.load_cache(o)
        self.assertEqual(size, 8)
        self.assertEqual(len(items), 6)
        self.assertTrue((np.asarray(items[3]["img"]) == imgs[3]).all())
        self.assertEqual(items[2]["frame"], 2)
        self.assertEqual(fd.cache_bytes(o), 0)
        self.assertEqual([x["frame"] for x in fd.load_cache(o, None, None, 2)[1]], [0, 2, 4])


class Benchmark(unittest.TestCase):
    def test_names(self):
        self.assertTrue(fd.is_benchmark("20261219_101500_C_p4_benchroom_g1_sweep"))
        self.assertTrue(fd.is_benchmark("20261219_101500_D_p4_bench_g2"))
        self.assertFalse(fd.is_benchmark("20261217_133811_A_p1_bedroom_g1_sweep"))
        self.assertFalse(fd.is_benchmark("20261218_100000_C_p1_livingroom_g1"))

    def test_train_loader_refuses_but_eval_reads(self):
        d = tempfile.mkdtemp()
        np.savez(os.path.join(d, "a.npz"), imgs=np.zeros((2, 8, 8), np.uint8),
                 labels=json.dumps([dict(pos=[], ign=[], role="r", frame=i) for i in range(2)]))
        with open(os.path.join(d, "index.json"), "w") as f:
            json.dump(dict(size=8, takes=[dict(file="a.npz", session="20261219_101500_C_p4_benchroom_g1", take="t", hands=0, frames=2)]), f)
        with self.assertRaises(SystemExit):
            fd.load_cache(d)
        self.assertEqual(len(fd.load_cache(d, allow_benchmark=True)[1]), 2)


if __name__ == "__main__":
    unittest.main()
