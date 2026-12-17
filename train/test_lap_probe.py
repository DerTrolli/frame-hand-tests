import unittest
import numpy as np
import lap_probe as lp


class T(unittest.TestCase):
    def test_tiles_cover_lower_part(self):
        t = lp.tile_boxes(1000, 1056)
        self.assertEqual(t[0][0], 0)
        self.assertEqual(t[-1][2], 1056)
        self.assertTrue(all(b[1] == 400 and b[3] == 1000 for b in t))
        for a, b in zip(t, t[1:]):
            self.assertLess(b[0], a[2])

    def test_tiles_map_back(self):
        img = np.zeros((100, 300), np.uint8)
        seen = []
        def det(im, thr):
            seen.append(im.shape)
            return [[1, 2, 11, 12, .5]]
        v = lp.variants(img, det)
        self.assertEqual(len(v["tiles"]) >= 1, True)
        self.assertTrue(all(b[1] >= 40 for b in v["tiles"]))
        self.assertEqual(set(v), set(lp.VARIANTS))

    def test_filter_drops_flicker(self):
        per = [[[0, 0, 10, 10, .5]]] * 10 + [[[200, 200, 210, 210, .5]]] + [[]] * 9
        share, n = lp.filtered_share(per, 20)
        self.assertEqual(n, 1)
        self.assertEqual(share, 0.5)


if __name__ == "__main__":
    unittest.main()
