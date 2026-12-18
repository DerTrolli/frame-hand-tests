"""Checks for the parts of autolabel.py that need no model: python3 -m unittest test_autolabel (needs numpy)."""
import os
import sys
import tempfile
import unittest
import zlib

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al


class Geometry(unittest.TestCase):
    def test_unrotate_matches_rot90(self):
        w, h = 7, 5
        img = np.arange(w * h).reshape(h, w)
        for rot in al.ROTS:
            t = np.rot90(img, rot // 90)
            for py in range(t.shape[0]):
                for px in range(t.shape[1]):
                    x, y = al.unrotate(px, py, rot, w, h)
                    self.assertEqual(img[y, x], t[py, px])

    def test_tiles_cover_the_picture(self):
        tl = al.tiles_of(1056, 1024, 640)
        self.assertEqual(tl[0], (0, 0, 1056, 1024))
        self.assertEqual(len(tl), 10)
        seen = np.zeros((1024, 1056), bool)
        for x0, y0, x1, y1 in tl[1:]:
            self.assertEqual((x1 - x0, y1 - y0), (640, 640))
            seen[y0:y1, x0:x1] = True
        self.assertTrue(seen.all())
        self.assertEqual(al.tiles_of(640, 480, 640), [(0, 0, 640, 480)])

    def test_merge_keeps_one_per_hand(self):
        a = dict(box=[10, 10, 110, 110], score=0.9, tile=0)
        b = dict(box=[15, 12, 112, 108], score=0.8, tile=3)
        c = dict(box=[400, 400, 480, 480], score=0.5, tile=2)
        kept = al.merge([a, b, c])
        self.assertEqual(len(kept), 2)
        self.assertIn(b, kept)      # the tile's finer detection wins over the whole picture's
        self.assertIn(c, kept)


class Clips(unittest.TestCase):
    def test_raw_and_packed_clips_and_dark_frames(self):
        with tempfile.TemporaryDirectory() as td:
            w, h = 32, 16
            frames = [np.full((h, w), 20 if i % 2 else 120, np.uint8) for i in range(12)]
            blob = b"".join(f.tobytes() + b"\0" * 8 for f in frames)      # 8 bytes of other planes after each picture
            rows = [(i, i * 1000, w, h, i * (w * h + 8)) for i in range(12)]
            with open(os.path.join(td, "cam3.raw"), "wb") as f:
                f.write(blob)
            c = al.Clip(td, "3")
            picked = al.pick_frames(rows, c, 3)
            c.close()
            self.assertTrue(picked)
            self.assertTrue(all(im.mean() == 120 for _, im in picked))     # dark exposures are skipped
            os.remove(os.path.join(td, "cam3.raw"))
            with open(os.path.join(td, "cam3.raw.z"), "wb") as f:
                f.write(zlib.compress(blob))
            c = al.Clip(td, "3")
            self.assertEqual(int(c.frame(w, h, rows[2][4]).mean()), 120)
            self.assertIsNone(c.frame(w, h, len(blob)))


if __name__ == "__main__":
    unittest.main()
