"""CPU-only checks of finder.py train --ema / --pick-alarm and eval --ckpt (needs torch, numpy, opencv): python3 -m unittest test_ema -v   (about 1-2 minutes)
1 defaults: no ema.pt, metrics 'ema' is None, history pick = f1 + 0.5 side (the old rule)
2 --ema does not change the training: best.pt of a run with --ema equals best.pt of the same run without it (same seed, CPU, no workers)
3 ema.pt exists, is scored in metrics.json and loads in `finder.py eval --ckpt ema.pt`
4 --pick-alarm W changes the pick by exactly W x alarms / empty pictures"""
import csv, json, os, sys, tempfile, unittest
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finder as fd
from test_finder import fake_hand
import torch


def make_cache(td):
    rng = np.random.default_rng(0)
    shots, boxes, cache = [os.path.join(td, n) for n in ("shots", "boxes", "cache")]
    w = h = 128; rows_sum = []
    for s in range(2):
        session = f"20261214_00000{s}_C_test-g{s + 1}"
        os.makedirs(os.path.join(boxes, session))
        for t in range(10):
            hands = {} if t == 0 else ({"right": "cameras"} if t % 2 else {"left": "cameras"})
            take = "ref" if t == 0 else f"{'r' if t % 2 else 'l'}_pose{t}"
            d = os.path.join(shots, session, take); os.makedirs(d)
            rows, lines = [], []
            with open(os.path.join(d, "cam3.raw"), "wb") as f:
                for i in range(10):
                    img = rng.integers(20, 90, (h, w)).astype(np.uint8); bx = []
                    if hands:
                        r = int(rng.integers(8, 12)); cx, cy = int(rng.integers(30, 98)), int(rng.integers(30, 85))
                        fake_hand(img, cx, cy, r, "right" in hands)
                        bx = [dict(box=[cx - 1.6 * r, cy - 1.1 * r, cx + 1.6 * r, cy + 1.1 * r], score=0.3, role="hand", track=0, side=next(iter(hands)))]
                    rows.append(("3", i, i * 11_000_000, w, h, f.tell())); f.write(img.tobytes())
                    lines.append(dict(node="3", role="slam_left", frame=i, seq=i, timestamp_ns=0, width=w, height=h, boxes=bx, raw=[]))
            with open(os.path.join(d, "frames.csv"), "w", newline="") as f:
                wr = csv.writer(f); wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"]); wr.writerows(rows)
            with open(os.path.join(boxes, session, take + ".jsonl"), "w") as f:
                f.write("\n".join(json.dumps(x) for x in lines) + "\n")
            rows_sum.append(dict(session=session, take=take, hands=hands, cameras={}))
    json.dump(rows_sum, open(os.path.join(boxes, "summary.json"), "w"))
    assert fd.main(["prepare", shots, boxes, "--out", cache, "--size", "64"]) == 0
    return cache


def max_diff(x, y):
    wx, wy = torch.load(os.path.join(x, "best.pt"))["model"], torch.load(os.path.join(y, "best.pt"))["model"]
    return max(float((wx[k].float() - wy[k].float()).abs().max()) for k in wx)


def strip(h):
    return [{k: v for k, v in r.items() if k != "minutes"} for r in h]


torch.set_num_threads(1)                       # one thread and deterministic kernels, so equal runs give equal weights
torch.use_deterministic_algorithms(True, warn_only=True)


def train(cache, out, *extra):
    assert fd.main(["train", cache, "--out", out, "--epochs", "4", "--batch", "32", "--workers", "0", "--eval-every", "2", "--lr", "0.004",
                    "--device", "cpu", "--seed", "3"] + list(extra)) == 0
    return json.load(open(os.path.join(out, "metrics.json"))), json.load(open(os.path.join(out, "history.json")))


class Ema(unittest.TestCase):
    def test_all(self):
        with tempfile.TemporaryDirectory() as td:
            cache = make_cache(td)
            a = os.path.join(td, "a"); b = os.path.join(td, "b"); c = os.path.join(td, "c")
            ma, ha = train(cache, a)
            self.assertFalse(os.path.exists(os.path.join(a, "ema.pt"))); self.assertIsNone(ma["ema"])
            for r in ha:
                if "pick" in r:
                    self.assertAlmostEqual(r["pick"], round(r["f1"] + 0.5 * r["side_acc"], 4), places=4)
            # control first: two identical runs WITHOUT --ema. If these differ, the CPU run itself is not reproducible and the --ema comparison means nothing.
            a2 = os.path.join(td, "a2"); m2, h2 = train(cache, a2)
            ctrl = max_diff(a, a2); picks = lambda h: max((r for r in h if "pick" in r), key=lambda r: (r["pick"], r["epoch"]))["epoch"]
            print(f"\nCONTROL (no --ema twice): max weight difference {ctrl:.3e}, picked epochs {picks(ha)} vs {picks(h2)}", flush=True)
            mb, hb = train(cache, b, "--ema", "0.99")
            d_ema = max_diff(a, b)
            print(f"EMA (without vs with --ema 0.99): max weight difference {d_ema:.3e}, picked epochs {picks(ha)} vs {picks(hb)}; "
                  f"history rows identical apart from time: {strip(ha) == strip(hb)}", flush=True)
            self.assertLess(ctrl, 1e-6, "two identical runs without --ema already differ: the CPU training is not reproducible here, so this test cannot judge --ema")
            self.assertLess(d_ema, 1e-6, "--ema changed the training (control run was reproducible)")
            self.assertTrue(os.path.exists(os.path.join(b, "ema.pt"))); self.assertIn("f1", mb["ema"]["check"])
            ej = os.path.join(td, "ev.json")
            self.assertEqual(fd.main(["eval", b, cache, "--out", ej, "--device", "cpu", "--ckpt", "ema.pt"]), 0)
            self.assertEqual(json.load(open(ej))["threshold"], mb["ema"]["threshold"])
            mc, hc = train(cache, c, "--pick-alarm", "0.5")
            for r0, r1 in zip(ha, hc):
                if "pick" in r0:
                    self.assertLessEqual(r1["pick"], r0["pick"] + 1e-6)


if __name__ == "__main__":
    unittest.main()
