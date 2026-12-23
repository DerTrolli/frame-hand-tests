import json, os, tempfile, unittest
import cv2
import numpy as np
import twin_stats


def shard(d, name, imgs, session="20261216_100000_a", take="t1"):
    os.makedirs(f"{d}/{name}")
    np.save(f"{d}/{name}/t.npy", imgs)
    with open(f"{d}/{name}/index.json", "w") as f:
        json.dump({"size": 64, "npy": True, "takes": [{"session": session, "take": take, "file": "t.npy", "labels_file": "l.json"}]}, f)
    return f"{d}/{name}"


class TwinStatsTest(unittest.TestCase):
    def test_noise_and_offset_found(self):
        rng = np.random.default_rng(0)
        base = cv2.GaussianBlur(rng.uniform(40, 200, (9, 64, 64)).astype(np.float32), (0, 0), 4)
        raw = np.clip(base + rng.normal(0, 4.0, base.shape), 0, 255).astype(np.uint8)       # sensor noise 4
        twin = np.clip(cv2.GaussianBlur(raw.astype(np.float32).transpose(1, 2, 0), (5, 5), 0).transpose(2, 0, 1) + 3, 0, 255).astype(np.uint8)   # smoothed, +3 offset
        with tempfile.TemporaryDirectory() as d:
            v, t = shard(d, "v", raw), shard(d, "t", twin[::3])
            out = f"{d}/o.json"
            self.assertEqual(twin_stats.main([v, t, "--every", "3", "--per-take", "3", "--out", out]), 0)
            r = json.load(open(out))["ALL"]
        self.assertAlmostEqual(r["signed_mean"], 3, delta=0.6)
        self.assertGreater(r["noise_raw"], 2.5)
        self.assertLess(r["noise_twin"], r["noise_raw"])
        self.assertGreater(r["extra_sigma"], 1.5)
        self.assertLess(r["hf_ratio"], 0.6)

    def test_bench_refused(self):
        with tempfile.TemporaryDirectory() as d:
            x = np.zeros((3, 64, 64), np.uint8)
            v, t = shard(d, "v", x, "20261219_a_benchx_1"), shard(d, "t", x[::3], "20261219_a_benchx_1")
            with self.assertRaises(SystemExit):
                twin_stats.main([v, t])


class AugmentNoiseTest(unittest.TestCase):
    def test_noise_off_is_unchanged_and_on_adds(self):
        import finder
        img = np.full((64, 64), 100, np.uint8)
        a0, _, _ = finder.augment(img, [], [], np.random.default_rng(1))
        a0b, _, _ = finder.augment(img, [], [], np.random.default_rng(1), noise_sigma=0.0)
        np.testing.assert_array_equal(a0, a0b)
        a1, _, _ = finder.augment(img, [], [], np.random.default_rng(1), noise_sigma=8.0)
        self.assertGreater(float(np.std(a1 - a0)), 0.005)


if __name__ == "__main__":
    unittest.main()
