import json, os, tempfile, unittest
from every_map import every_for, parse_every_map
import set_compare

MAP = "^12-1[56]_=1;^12-14_=3"


class EveryMapTest(unittest.TestCase):
    def test_first_match_and_default(self):
        m = parse_every_map(MAP)
        self.assertEqual(every_for("12-15_lightC_x", 2, m), 1)
        self.assertEqual(every_for("12-16_lightD_x", 2, m), 1)
        self.assertEqual(every_for("12-14_lightC_x", 2, m), 3)
        self.assertEqual(every_for("12-19_lightC_x", 2, m), 2)
        self.assertEqual(every_for("12-19_lightC_x", 2, None), 2)

    def test_set_gate_per_day(self):
        with tempfile.TemporaryDirectory() as d:
            def shard(name, sess, n):
                os.makedirs(f"{d}/{name}")
                json.dump([{"pos": [[0, 0, 1, 1]]}] * n, open(f"{d}/{name}/l.json", "w"))
                json.dump({"takes": [{"session": sess, "take": "t", "labels_file": "l.json"}]}, open(f"{d}/{name}/index.json", "w"))
                return f"{d}/{name}"
            # old: stride 1 labels trained [::3]; new: stride 3 archive, 1/3 of the pictures
            old = shard("o", "12-15_x", 300); new = shard("n", "12-15_x", 100)
            args = ["--old", old, "--new", new, "--old-every", "3", "--new-every", "2"]
            self.assertEqual(set_compare.main(args), 1)                                 # every 2 halves it: gate stops
            self.assertEqual(set_compare.main(args + ["--new-every-map", MAP]), 0)      # every 1: same pictures


if __name__ == "__main__":
    unittest.main()
