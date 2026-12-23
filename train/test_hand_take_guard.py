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


class LightAug(unittest.TestCase):
    def test_lights_never_touch_boxes_and_do_paste(self):
        import numpy as np
        pasted = 0
        for seed in range(300):
            rng = np.random.default_rng(seed)
            img = np.random.default_rng(1000 + seed).integers(0, 200, (64, 64)).astype(np.uint8)
            boxes = []
            for _ in range(int(rng.integers(0, 4))):
                x0, y0 = rng.uniform(0, 0.7, 2)
                boxes.append([x0, y0, x0 + rng.uniform(0.1, 0.3), y0 + rng.uniform(0.1, 0.3)])
            pos, ign = [b + [1] for b in boxes[:2]], boxes[2:]
            out = finder.paste_lights(img, pos, ign, rng)
            self.assertEqual(out.shape, img.shape); self.assertEqual(out.dtype, np.uint8)
            for b in boxes:                                   # every pixel inside every hand / ignore box is unchanged
                x0, y0, x1, y1 = [int(np.floor(b[0] * 64)), int(np.floor(b[1] * 64)), int(np.ceil(b[2] * 64)), int(np.ceil(b[3] * 64))]
                self.assertTrue((out[y0:y1, x0:x1] == img[y0:y1, x0:x1]).all(), f"seed {seed}: a light touched a box")
            pasted += int((out != img).any())
        self.assertGreater(pasted, 250)                       # with few boxes, nearly every call pastes something

    def test_default_off_changes_nothing(self):
        import numpy as np
        img = np.random.default_rng(0).integers(0, 255, (32, 32)).astype(np.uint8)
        a = finder.augment(img, [[.1, .1, .3, .3, 1]], [], np.random.default_rng(5))
        b = finder.augment(img, [[.1, .1, .3, .3, 1]], [], np.random.default_rng(5), light_p=0.0)
        self.assertTrue((a[0] == b[0]).all())
        c = finder.augment(img, [[.1, .1, .3, .3, 1]], [], np.random.default_rng(5), light_p=1.0)
        self.assertEqual(c[0].shape, a[0].shape)

    def test_step0_and_sheet(self):
        import json, os, sys, tempfile, io, contextlib
        import numpy as np
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "shrink"))
        import light_share, light_sheet
        with tempfile.TemporaryDirectory() as d:
            imgs = np.full((4, 64, 64), 80, np.uint8)
            imgs[0, 5:25, 5:25] = 255            # blob outside boxes
            imgs[1, 30:50, 30:50] = 255          # blob on a hand
            labs = [dict(pos=[], ign=[], role="slam_left", frame=0), dict(pos=[[.4, .4, .9, .9, 1]], ign=[], role="slam_left", frame=1),
                    dict(pos=[], ign=[], role="slam_left", frame=2), dict(pos=[], ign=[], role="slam_left", frame=3)]
            np.save(f"{d}/a.npy", imgs); json.dump(labs, open(f"{d}/a.json", "w"))
            json.dump(dict(size=64, npy=True, takes=[dict(session="20261214_ZZ_S", take="ref", file="a.npy", labels_file="a.json")]), open(f"{d}/index.json", "w"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                light_share.main([d])
            out = buf.getvalue()
            self.assertIn("NEGATIVE blob (outside hand and ignore boxes) 1 (", out); self.assertIn("blob on a hand 1", out)
            self.assertIn("SKIP THE NIGHT", out)          # 1 of 4 = 25% >= the 15% limit
            self.assertEqual(light_sheet.main([d, f"{d}/sheet.png", "--n", "4"]), 0) if not light_sheet.inside_git_repo(f"{d}/sheet.png") else None
