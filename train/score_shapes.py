#!/usr/bin/env python3
"""Score vision-agent hand-shape answers against the shape the recording script asked for (no hand dictation needed).

Scripted take names carry the shape (record_shots.py): [l_|r_]fist_back, pinch, point, thumb_up, ... The prompt is the truth.
    python3 score_shapes.py manifest.json answers.jsonl [more.jsonl ...]
Prints per expected shape: tiles agreeing / tiles, and the most common confusions. Clips whose take has no static shape are skipped.
"""
import collections
import json
import re
import sys

EXPECT = (("fist", "fist"), ("pinch", "pinch"), ("hook", "other"), ("half", "other"), ("point", "point"), ("thumb_up", "other"),
          ("middle", "other"), ("two", "other"), ("three", "other"), ("palm", "open"), ("back", "open"), ("relaxed", "open"),
          ("center", "open"), ("far", "open"), ("tips_away", "open"), ("turn", "open"))


def expected(take):
    """Shape the script asked for, from a take name; None when the take moves or is not a single shape."""
    t = re.sub(r"^(?:[a-z0-9]+_)?(?:l|r)_", "", take) if re.match(r"^(?:.*_)?[lr]_", take) else take
    t = re.sub(r"(?:_take\d+|_\d+)+$", "", t)
    for key, shape in EXPECT:
        if t == key or t.startswith(key + "_") or t.endswith("_" + key):
            return shape
    return None


def main(argv):
    man = {m["id"]: m for m in json.load(open(argv[0]))}
    conf, tot = collections.defaultdict(collections.Counter), collections.Counter()
    for fn in argv[1:]:
        for line in open(fn):
            if not line.startswith("{"):
                continue
            r = json.loads(line)
            exp = expected(man.get(r["id"], {}).get("take", ""))
            if not exp:
                continue
            for s in r["shapes"]:
                conf[exp][s] += 1
    for exp, c in sorted(conf.items()):
        n = sum(c.values())
        print(f"{exp}: {c[exp]}/{n} tiles ok ({100 * c[exp] // n}%); answers {dict(c.most_common(5))}")


if __name__ == "__main__":
    main(sys.argv[1:])
