#!/usr/bin/env python3
"""READ-ONLY: candidate whole-room holdouts for `finder.py train --holdout`. Lists every session of the shards with its pictures (as `--every N` would use them),
pictures without a hand ('empty', what the false-alarm count needs) and share of all pictures.

    python3 holdout_list.py SHARDS... [--every 3]

Rule fixed before any result (docs/STABILITY-TEST.md): choose 2 or more whole sessions of DIFFERENT rooms or lights, together 10-15% of the pictures and at least
300 empty pictures; never a test-room (bench) session; the choice is written down before any model is scored on the test room. Nothing is written."""
import argparse
import collections
import json
import os
import re
import sys

BENCH_RE = re.compile(r"_bench[a-z0-9]*(_|/|$)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shards", nargs="+"); ap.add_argument("--every", type=int, default=3)
    a = ap.parse_args(argv)
    ses = collections.defaultdict(lambda: [0, 0, 0])
    for sh in a.shards:
        idx = json.load(open(os.path.join(sh, "index.json")))
        for t in idx["takes"]:
            labels = json.load(open(os.path.join(sh, t["labels_file"])))[::a.every]
            s = ses[t["session"]]
            s[0] += 1; s[1] += len(labels); s[2] += sum(not lab.get("pos") for lab in labels)
    tot = sum(v[1] for v in ses.values()) or 1
    print(f"{'session':60} {'takes':>5} {'pictures':>8} {'share':>6} {'empty':>6}")
    for k, v in sorted(ses.items()):
        flag = "  BENCH: never" if BENCH_RE.search(k) else ""
        print(f"{k:60} {v[0]:5d} {v[1]:8d} {100 * v[1] / tot:5.1f}% {v[2]:6d}{flag}")
    print(f"TOTAL {sum(v[1] for v in ses.values())} pictures, {sum(v[2] for v in ses.values())} empty")
    return 0


if __name__ == "__main__":
    sys.exit(main())
