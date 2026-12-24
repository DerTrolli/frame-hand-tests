import json, os, tempfile, unittest
import merge_boxes


def make(root, rows):
    for r in rows:
        d = os.path.join(root, r["session"]); os.makedirs(d, exist_ok=True)
        open(os.path.join(d, r["take"] + ".jsonl"), "w").write(r["tag"])
    json.dump([{k: v for k, v in r.items() if k != "tag"} for r in rows], open(os.path.join(root, "summary.json"), "w"))


class Merge(unittest.TestCase):
    def test_first_wins_and_union(self):
        with tempfile.TemporaryDirectory() as t:
            a, b, d = (os.path.join(t, x) for x in "abd")
            make(a, [dict(session="s1", take="t1", cameras={}, hands=[], tag="A")])
            make(b, [dict(session="s1", take="t1", cameras={}, hands=[], tag="B"),
                     dict(session="s1", take="t2", cameras={}, hands=[], tag="B"),
                     dict(session="s2", take="t1", cameras={}, hands=[], tag="B")])
            self.assertEqual(merge_boxes.merge(d, [a, b]), 3)
            rows = json.load(open(os.path.join(d, "summary.json")))
            self.assertEqual(len(rows), 3)
            self.assertEqual(open(os.path.join(d, "s1", "t1.jsonl")).read(), "A")
            self.assertEqual(open(os.path.join(d, "s1", "t2.jsonl")).read(), "B")
            self.assertEqual(merge_boxes.merge(d, [a, b], only=["s2"]), 1)

class Bench(unittest.TestCase):
    def test_benchmark_sessions_never_in_the_default_merge(self):
        with tempfile.TemporaryDirectory() as t:
            a, d, e = (os.path.join(t, x) for x in "ade")
            make(a, [dict(session="20261219_1_C_p4_benchroom_g1", take="t", cameras={}, hands=[], tag="B"),
                     dict(session="20261219_2_C_p1_livingroom_g1", take="t", cameras={}, hands=[], tag="T")])
            self.assertEqual(merge_boxes.merge(d, [a]), 1)
            self.assertFalse(os.path.exists(os.path.join(d, "20261219_1_C_p4_benchroom_g1")))
            self.assertEqual(merge_boxes.merge(e, [a], bench=True), 1)
            self.assertTrue(os.path.exists(os.path.join(e, "20261219_1_C_p4_benchroom_g1")))


class DatePrefix(unittest.TestCase):
    def test_fullnight_step_two_only_new_days_with_summary_and_no_bench(self):
        """fullnight.sh builds its boxes folder with merge_boxes (not bare symlinks): prepare needs the summary.json."""
        with tempfile.TemporaryDirectory() as t:
            a, d = os.path.join(t, "a"), os.path.join(t, "d")
            make(a, [dict(session="20261218_1_C_p1_bedroom_g1", take="t", cameras={}, hands=[], tag="old"),
                     dict(session="20261219_1_A_p1_livingroom_g1", take="t", cameras={}, hands=[], tag="n1"),
                     dict(session="20261220_1_D_p1_bedroom_g17", take="t", cameras={}, hands=[], tag="n2"),
                     dict(session="20261219_9_C_p1_benchbedroom_g16_bench", take="t", cameras={}, hands=[], tag="b")])
            self.assertEqual(merge_boxes.main([d, a, "--only", "20261219", "20261220"]), 0)
            rows = json.load(open(os.path.join(d, "summary.json")))
            self.assertEqual(sorted(r["session"][:8] for r in rows), ["20261219", "20261220"])
            self.assertEqual(sorted(os.listdir(d)), ["20261219_1_A_p1_livingroom_g1", "20261220_1_D_p1_bedroom_g17", "summary.json"])


class Parts(unittest.TestCase):
    def test_parts_files_are_read_and_win_over_a_short_summary(self):
        with tempfile.TemporaryDirectory() as t:
            a, d = os.path.join(t, "a"), os.path.join(t, "d")
            make(a, [dict(session="s9", take="t1", cameras={}, hands=[], tag="X")])      # summary.json: the last session only
            for s in ("s1", "s2"):
                os.makedirs(os.path.join(a, s))
                open(os.path.join(a, s, "t1.jsonl"), "w").write("P")
            os.makedirs(os.path.join(a, "parts"))
            json.dump([dict(session="s1", take="t1", cameras={}, hands=[])], open(os.path.join(a, "parts", "s1_1of2.json"), "w"))
            json.dump([dict(session="s2", take="t1", cameras={}, hands=[])], open(os.path.join(a, "parts", "s2_1of2.json"), "w"))
            self.assertEqual(merge_boxes.merge(d, [a]), 3)
            self.assertEqual(sorted(r["session"] for r in json.load(open(os.path.join(d, "summary.json")))), ["s1", "s2", "s9"])


if __name__ == "__main__":
    unittest.main()
