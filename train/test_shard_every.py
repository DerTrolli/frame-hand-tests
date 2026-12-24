import json, os, tempfile, unittest
import shard_every

try:
    import numpy as np
except ImportError:
    np = None


@unittest.skipIf(np is None, "numpy missing")
class Every(unittest.TestCase):
    def test_every_third_keeps_labels_aligned(self):
        with tempfile.TemporaryDirectory() as t:
            s, d = os.path.join(t, "r3"), os.path.join(t, "d")
            os.makedirs(s)
            np.save(os.path.join(s, "a.npy"), np.arange(7 * 4 * 4, dtype=np.uint8).reshape(7, 4, 4))
            json.dump([dict(pos=[], ign=[], role="slam_left", frame=i) for i in range(7)], open(os.path.join(s, "a.json"), "w"))
            json.dump(dict(size=4, npy=True, takes=[dict(file="a.npy", labels_file="a.json", session="s", take="t", frames=7)]), open(os.path.join(s, "index.json"), "w"))
            n, size = shard_every.shard_every(d, [s], 3)
            self.assertEqual((n, size), (3, 4))
            idx = json.load(open(os.path.join(d, "index.json")))
            self.assertTrue(idx["npy"])
            imgs = np.load(os.path.join(d, idx["takes"][0]["file"]))
            labs = json.load(open(os.path.join(d, idx["takes"][0]["labels_file"])))
            self.assertEqual([l["frame"] for l in labs], [0, 3, 6])
            self.assertEqual(imgs[1, 0, 0], 3 * 16)


if __name__ == "__main__":
    unittest.main()
