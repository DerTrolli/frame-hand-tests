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

if __name__ == "__main__":
    unittest.main()
