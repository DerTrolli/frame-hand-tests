import unittest
import upper_probe as up


class T(unittest.TestCase):
    def test_nearest(self):
        self.assertEqual(up.nearest([10, 20, 30], 4), 0)
        self.assertEqual(up.nearest([10, 20, 30], 26), 2)
        self.assertEqual(up.nearest([10, 20, 30], 99), 2)
        self.assertEqual(up.nearest([10, 20, 30], 14), 1 - 1 + (1 if 20 - 14 < 14 - 10 else 0))

    def test_cell(self):
        self.assertEqual(up.cell([0, 0, 10, 10], 100, 100), (0, 0))
        self.assertEqual(up.cell([90, 90, 100, 100], 100, 100), (2, 2))

    def test_kind(self):
        self.assertEqual(up.kind("both_lap_pinch_1"), "lap")
        self.assertEqual(up.kind("zzz"), "other")


if __name__ == "__main__":
    unittest.main()
