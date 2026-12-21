import json
import os
import sys
import tempfile
import unittest

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shrink_session as ss  # noqa: E402
import test_shrink_session as tss  # noqa: E402
import twin_shards as tw  # noqa: E402


class TwinTest(unittest.TestCase):
    def test_build_and_verify(self):
        with tempfile.TemporaryDirectory() as d:
            shots = os.path.join(d, "shots")
            t, frames = tss.make_take(shots)                      # shots/sess/take1, camera 7
            SIZE = 64
            # shards as finder.py prepare + shardify would write them: pictures of frames 0,3,4,7,10,... (labelled), resized
            fr = [0, 3, 4, 7, 10, 13, 16, 19, 22]
            sh = os.path.join(d, "shards")
            os.makedirs(sh)
            np.save(os.path.join(sh, "c__a.npy"), np.stack([cv2.resize(frames[k], (SIZE, SIZE), interpolation=cv2.INTER_AREA) for k in fr]))
            json.dump([dict(pos=[], ign=[], role="x", frame=k) for k in fr], open(os.path.join(sh, "c__a.json"), "w"))
            json.dump(dict(size=SIZE, npy=True, takes=[dict(file="c__a.npy", labels_file="c__a.json", session="sess", take="take1", frames=len(fr))]),
                      open(os.path.join(sh, "index.json"), "w"))
            lab = os.path.join(d, "labels", "sess")
            os.makedirs(lab)
            open(os.path.join(lab, "take1.jsonl"), "w").write("".join(json.dumps(dict(node="7", role="x", frame=k)) + "\n" for k in fr))
            arch = os.path.join(d, "arch", "place", "sess")
            self.assertEqual(ss.main([os.path.join(shots, "sess"), arch, "--codec", "av1_crf25", "--labels", os.path.join(d, "labels")]), 0)
            out, view = os.path.join(d, "twin"), os.path.join(d, "view")
            rc = tw.main(["build", sh, "--every", "3", "--shots", shots, "--archive", os.path.join(d, "arch"), "--out", out, "--rawview", view])
            self.assertEqual(rc, 0)
            twin = np.load(os.path.join(out, "c__a.npy"))
            self.assertEqual(twin.shape, (3, SIZE, SIZE))          # labels[::3] = frames 0, 7, 16
            labs = json.load(open(os.path.join(out, "c__a.json")))
            self.assertEqual([x["frame"] for x in labs], [0, 7, 16])
            orig = np.load(os.path.join(sh, "c__a.npy"))[::3]
            self.assertLess(np.abs(twin.astype(int) - orig.astype(int)).mean(), 8)      # same pictures, only codec noise
            self.assertTrue(os.path.islink(os.path.join(view, "c__a.npy")))
            self.assertEqual(json.load(open(os.path.join(view, "index.json")))["takes"][0]["take"], "take1")
            self.assertEqual(tw.main(["relink", view, "--shards", sh]), 0)
            self.assertEqual(tw.main(["compare", view, "--every", "3", "--out", out]), 0)
            # a shard picture that is not the raw frame leaves the take out of both arms
            bad = np.load(os.path.join(sh, "c__a.npy"))
            bad[3] = 0
            np.save(os.path.join(sh, "c__a.npy"), bad)
            self.assertEqual(tw.main(["verify", sh, "--every", "3", "--shots", shots, "--archive", os.path.join(d, "arch")]), 1)


if __name__ == "__main__":
    unittest.main()
