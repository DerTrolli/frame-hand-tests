import unittest
import numpy as np
import lap_probe as lp


class T(unittest.TestCase):
    def test_tiles_cover_whole_picture(self):
        t = lp.tile_boxes(1000, 1056)
        self.assertEqual(len(t), 4)
        self.assertEqual((min(b[0] for b in t), min(b[1] for b in t)), (0, 0))
        self.assertEqual((max(b[2] for b in t), max(b[3] for b in t)), (1056, 1000))
        self.assertLess(t[1][0], t[0][2])
        self.assertLess(t[2][1], t[0][3])

    def test_tiles_map_back(self):
        img = np.zeros((100, 300), np.uint8)
        seen = []
        def det(im, thr):
            seen.append(im.shape)
            return [[1, 2, 11, 12, .5]]
        v = lp.variants(img, det)
        self.assertEqual(len(v["tiles"]) >= 1, True)
        self.assertTrue(all(b[0] >= 1 for b in v["tiles"]))
        self.assertEqual(set(v), set(lp.VARIANTS))

    def test_filter_drops_flicker(self):
        per = [[[0, 0, 10, 10, .5]]] * 10 + [[[200, 200, 210, 210, .5]]] + [[]] * 9
        share, n = lp.filtered_share(per, 20)
        self.assertEqual(n, 1)
        self.assertEqual(share, 0.5)


if __name__ == "__main__":
    unittest.main()
