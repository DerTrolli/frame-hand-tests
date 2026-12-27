"""The faces run in two parts (eye thread, Dec 26): faces1 and faces2, each useful alone. Synthetic data only."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))         # recorder/lang.py, before anything imports canvas
import eyes  # noqa: E402
import eyes3  # noqa: E402
from test_eyes import Base  # noqa: E402

AHEAD = [("laugh", "ahead"), ("smile", "ahead"), ("frown", "ahead"), ("evil_squint", "ahead"), ("sad", "ahead"),
         ("sun_squint", "ahead")]


def moves(part, wear=1):
    return [i for i in eyes3.script(part, wear) if i["kind"] == "move"]


def count(items, label, d, brows=None):
    return sum(1 for i in items if i["label"] == label and i["dir"] == d and (brows is None or i["brows"] == brows))


class Parts(unittest.TestCase):
    def test_contents(self):
        for w in (1, 2, 3):
            for part in eyes3.FACE_PARTS:
                m = moves(part, w)
                for lb, d in AHEAD:
                    self.assertEqual(count(m, lb, d), 1, (part, lb))
                for br in ("up", "neutral", "down"):
                    self.assertEqual(count(m, "brows", "ahead", br), 1)
            m1, m2 = moves("faces1", w), moves("faces2", w)
            self.assertEqual((count(m1, "puppy", "up"), count(m2, "puppy", "up")), (2, 1))
            self.assertEqual((count(m1, "shock", "ahead"), count(m2, "shock", "ahead")), (1, 2))
            for lb in ("laugh", "frown", "evil_squint", "sad"):
                self.assertEqual(count(m1, lb, "down"), 1)
                self.assertEqual(count(m2, lb, "down"), 0)
            for lb in ("laugh", "frown", "evil_squint"):
                self.assertEqual(count(m2, lb, "up"), 1)
                self.assertEqual(count(m1, lb, "up"), 0)
            self.assertEqual(count(m2, "sad", "up"), 0)

    def test_each_part_stands_alone(self):
        for part in eyes3.FACE_PARTS:
            st = eyes3.script(part, 1)
            self.assertEqual((st[0]["label"], st[0].get("ref")), ("normal_open", "ahead"))
            self.assertEqual(st[1]["kind"], "dots")
            self.assertEqual(st[1]["points"], eyes3.LINE_DOTS)
            self.assertEqual(st[2]["label"], "shut")
            breaks = [k for k, i in enumerate(st) if i["kind"] == "break"]
            self.assertEqual(len(breaks), 1)
            self.assertEqual(st[breaks[0]]["hold"], 15)
            mv = [k for k, i in enumerate(st) if i["kind"] == "move"]
            before = sum(1 for k in mv if k < breaks[0])
            self.assertLessEqual(abs(before - (len(mv) - before)), 3)        # in the middle (chunks of 1 or 2)
            self.assertTrue(all(i.get("cut") is None for i in st))           # never cut automatically
            self.assertIn(eyes3.LINES3["neutral_intro"], eyes3.spoken_in(st, part))
            self.assertEqual(eyes3.spoken_in(st, part)[0], eyes3.LINES3["intro_" + part])
            self.assertFalse([i for i in st if i.get("preview")])           # the rehearsal replaced the preview
            self.assertEqual(eyes3.rehearsal_lines(part)[0], eyes3.LINES3["rehearsal"])

    def test_repeats_numbered_across_parts(self):
        for w in (1, 2, 3):
            m1, m2 = moves("faces1", w), moves("faces2", w)
            self.assertEqual(sorted(i["repeat"] for i in m1 if i["label"] == "puppy"), [1, 2])
            self.assertEqual([i["repeat"] for i in m2 if i["label"] == "puppy"], [3])
            self.assertEqual([i["repeat"] for i in m1 if i["label"] == "shock"], [1])
            self.assertEqual(sorted(i["repeat"] for i in m2 if i["label"] == "shock"), [2, 3])
            self.assertEqual([i["repeat"] for i in m2 if i["label"] == "laugh" and i["dir"] == "ahead"], [2])
            self.assertEqual([i["repeat"] for i in m2 if i["label"] == "laugh" and i["dir"] == "up"], [1])

    def test_order_mixed_and_never_twice(self):
        for part in eyes3.FACE_PARTS:
            orders = {tuple((i["label"], i["dir"], i["brows"]) for i in moves(part, w)) for w in (1, 2, 3)}
            self.assertEqual(len(orders), 3)
            for w in (1, 2, 3):
                m = moves(part, w)
                for a, b in zip(m, m[1:]):
                    if a["label"] == b["label"]:          # only inside a repeat pair: the same short cue again
                        self.assertTrue(not b["again"] and b["dir"] == a["dir"] and b["cue"] == a["cue"]
                                        and b["repeat"] == a["repeat"] + 1, (part, w, a["label"]))
                self.assertEqual(eyes3.script(part, w), eyes3.script(part, w))
        self.assertNotEqual([i["label"] for i in moves("faces1", 1)], [i["label"] for i in moves("faces2", 1)])

    def test_limits(self):
        for part in eyes3.FACE_PARTS:
            r = eyes3.length(part, 1, speech=lambda t: 0.0)
            self.assertEqual(r["limit_s"], 360)
            self.assertLess(r["fixed_s"], 360)
            self.assertEqual(eyes3.auto_cut(part, 1, speech=lambda t: 20.0)["why"], "over the limit even with every cut")
            self.assertEqual(eyes3.length(part, 1, cut=3, speech=lambda t: 0.0)["fixed_s"], r["fixed_s"])

    def test_faces_alone_refused(self):
        with self.assertRaises(ValueError) as e:
            eyes3.EyeRunV3(None, print, None, None, "p1", "x", "C", "t", None, 1, run="faces")
        self.assertIn("faces1", str(e.exception))
        self.assertIn("faces2", str(e.exception))
        self.assertTrue({"faces1-v3", "faces2-v3", "levels-v3"} <= set(eyes.V3_ROUTINES))
        self.assertLessEqual(set(eyes3.ROUTINES.values()), set(eyes.V3_ROUTINES))


class Command(Base):
    def test_cli_names_the_parts(self):
        import contextlib
        import io
        import handrec
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = handrec.main(["eyes", "--run", "faces", "--agree"])
        self.assertEqual(rc, 2)
        self.assertIn("faces1", out.getvalue())
        self.assertIn("faces2", out.getvalue())


class CommandList(Base):
    def test_cli_refuses_unknown_and_repeated(self):
        import contextlib
        import io
        import handrec
        for arg in ("levels,nope", "levels,levels", "levels,faces"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = handrec.main(["eyes", "--run", arg, "--agree"])
            self.assertEqual(rc, 2, arg)


if __name__ == "__main__":
    unittest.main()
