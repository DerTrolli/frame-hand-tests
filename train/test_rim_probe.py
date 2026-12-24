import math, unittest
import numpy as np
import rim_probe as rp

try:
    import cv2
except ImportError:
    cv2 = None


@unittest.skipIf(cv2 is None, "needs cv2")
class Polar(unittest.TestCase):
    def test_dot_maps_back(self):
        h, w = 400, 420
        img = np.zeros((h, w), np.uint8)
        cx, cy, r = rp.circle(h, w)
        px, py = int(cx + 0.9 * r * math.cos(2.0)), int(cy + 0.9 * r * math.sin(2.0))
        cv2.circle(img, (px, py), 6, 255, -1)
        strip, info = rp.unwrap(img, cx, cy, r)
        ys, xs = np.nonzero(strip > 128)
        x, y = rp.back(float(xs.mean()), float(ys.mean()), info)
        self.assertLess(math.hypot(x - px, y - py), 3.0)

    def test_tiles_cover_and_wrap(self):
        t = rp.strip_tiles(1000, 200)
        self.assertEqual(t[0][0], 0)
        self.assertGreaterEqual(t[-1][1], 1000)
        strip = np.arange(1000 * 3, dtype=np.int32).reshape(1000, 3)
        self.assertEqual(rp.tile_pixels(strip, 900, 1100).shape[0], 200)

    def test_polar_boxes_with_fake_detector(self):
        h, w = 400, 420
        img = np.zeros((h, w), np.uint8)
        cx, cy, r = rp.circle(h, w)
        px, py = int(cx + 0.85 * r), int(cy)
        cv2.circle(img, (px, py), 8, 255, -1)

        def det(tile, thr):
            ys, xs = np.nonzero(tile > 128)
            return [[xs.min(), ys.min(), xs.max(), ys.max(), 0.5]] if len(xs) else []
        out = rp.polar_boxes(img, det, 0.04)
        self.assertTrue(any(math.hypot(o[0] - px, o[1] - py) < 6 for o in out))


if __name__ == "__main__":
    unittest.main()
