import unittest
try:
    import numpy as np
    import cv2  # noqa: F401
except ImportError:
    np = None
import tv_filter


def pic():
    g = np.full((400, 400), 90, np.uint8)
    g[260:320, 60:160] = 250          # a TV: 100x60 = 3.75% of the picture, lit
    g[20:110, 250:350] = 250          # the window at the top right: 5.6%
    g[200:250, 220:260] = 120         # a hand: mid grey
    return g


@unittest.skipIf(np is None, "numpy/cv2 missing")
class Tv(unittest.TestCase):
    def test_blobs_find_tv_and_leave_out_the_window(self):
        g = pic()
        self.assertEqual(len(tv_filter.tv_blobs(g, None)), 2)
        b = tv_filter.tv_blobs(g, (0.60, 0.05, 0.92, 0.50))
        self.assertEqual(len(b), 1)
        self.assertTrue(55 <= b[0][0] <= 65 and 255 <= b[0][1] <= 265)

    def test_boxes(self):
        g = pic()
        blobs = tv_filter.tv_blobs(g, (0.60, 0.05, 0.92, 0.50))
        self.assertIsNone(tv_filter.box_on_tv(g, (220, 200, 260, 250), blobs))           # the hand
        self.assertEqual(tv_filter.box_on_tv(g, (60, 260, 160, 320), blobs, frac=0.15), "sat")   # on the screen (rule off by default)
        self.assertEqual(tv_filter.box_on_tv(g, (100, 280, 190, 350), blobs, frac=0.9), "blob")   # centre on the screen, sat test off
        self.assertIsNone(tv_filter.box_on_tv(g, (300, 300, 300, 300), blobs))            # empty box

    def test_saturation_rule_is_off_by_default(self):
        g = pic()
        g[200:250, 220:260] = 120
        g[210:220, 225:255] = 250                                        # a hand with the lit screen showing through
        self.assertIsNone(tv_filter.box_on_tv(g, (220, 200, 260, 250), []))
        self.assertIn("20261219_143536_A_p1_livingroom_g10_sweep", tv_filter.SKIP_TAKES)

    def test_hand_in_front_of_the_window_is_kept(self):
        g = pic()
        g[40:90, 280:320] = 120                                      # a hand drawn over the window
        blobs = tv_filter.tv_blobs(g, (0.60, 0.05, 0.92, 0.50))
        self.assertIsNone(tv_filter.box_on_tv(g, (270, 30, 330, 100), blobs, frac=0.9))


if __name__ == "__main__":
    unittest.main()
