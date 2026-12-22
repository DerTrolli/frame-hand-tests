import unittest
import finder


class Guard(unittest.TestCase):
    def test_guard(self):
        self.assertTrue(finder.hand_take_without_hands(dict(take="r_point", hands={})))
        self.assertTrue(finder.hand_take_without_hands(dict(take="h7/l_turn_take2", hands={})))
        self.assertTrue(finder.hand_take_without_hands(dict(take="both_palms", hands={})))
        self.assertFalse(finder.hand_take_without_hands(dict(take="r_point", hands={"right": 1})))
        self.assertFalse(finder.hand_take_without_hands(dict(take="ref", hands={})))
        self.assertFalse(finder.hand_take_without_hands(dict(take="none_look", hands={})))


if __name__ == "__main__":
    unittest.main()


class LoadCacheSkipsEmpty(unittest.TestCase):
    def test_empty_rows_in_hand_takes_are_skipped(self):
        import json, os, tempfile
        import numpy as np
        with tempfile.TemporaryDirectory() as d:
            takes = []
            for name, labs in (("r_point", [dict(pos=[[0, 0, .5, .5, 1]], ign=[]), dict(pos=[], ign=[[0, 0, .1, .1]]), dict(pos=[], ign=[])]),
                               ("ref", [dict(pos=[], ign=[]), dict(pos=[], ign=[])])):
                np.save(os.path.join(d, name + ".npy"), np.zeros((len(labs), 4, 4, 3), np.uint8))
                json.dump([dict(l, role="slam_left", frame=i) for i, l in enumerate(labs)], open(os.path.join(d, name + ".json"), "w"))
                takes.append(dict(session="20261214_S", take=name, file=name + ".npy", labels_file=name + ".json"))
            json.dump(dict(size=4, npy=True, takes=takes), open(os.path.join(d, "index.json"), "w"))
            _, items = finder.load_cache(d)
            self.assertEqual([(i["take"], i["frame"]) for i in items], [("r_point", 0), ("ref", 0), ("ref", 1)])
