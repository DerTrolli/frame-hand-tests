import json, os, tempfile, unittest
import cache_subset


class Subset(unittest.TestCase):
    def test_picks_sessions_and_keeps_other_index_fields(self):
        with tempfile.TemporaryDirectory() as t:
            src, dst = os.path.join(t, "s"), os.path.join(t, "d")
            os.makedirs(src)
            takes = [dict(session=n, take="x", file=f"{n}__x.npz") for n in ("a-g1", "a-g2", "b-g5")]
            for k in takes:
                open(os.path.join(src, k["file"]), "wb").write(b"1234")
            json.dump(dict(size=384, takes=takes), open(os.path.join(src, "index.json"), "w"))
            n, mb = cache_subset.subset(src, dst, ["g1", "g5"], link=True)
            idx = json.load(open(os.path.join(dst, "index.json")))
            self.assertEqual((n, idx["size"], [k["session"] for k in idx["takes"]]), (2, 384, ["a-g1", "b-g5"]))
            self.assertTrue(os.path.islink(os.path.join(dst, "a-g1__x.npz")))
            self.assertFalse(os.path.exists(os.path.join(dst, "a-g2__x.npz")))


if __name__ == "__main__":
    unittest.main()
