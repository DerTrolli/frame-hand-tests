#!/usr/bin/env python3
"""READ-ONLY: which shard pictures are negatives (no hand box in the label) and how are they used by training?

    python3 negatives_count.py SHARDS [SHARDS ...]
Counts rows of every take's label file by: with hand box (pos non-empty) / empty label with ignore areas / empty label without any. Per take kind
(first word of take name after the shot id, plus 'sweep' when the session name has it). Training (finder.load_cache + loss_fn): an empty-pos row is a full negative
(every cell below the ignore areas is pushed to 'no hand'); ignore areas are neither rewarded nor punished."""
import collections
import json
import os
import sys


def main(argv=None):
    tot = collections.defaultdict(lambda: [0, 0, 0])
    for sh in (argv if argv is not None else sys.argv[1:]):
        for t in json.load(open(os.path.join(sh, "index.json")))["takes"]:
            kind = ("sweep:" if "sweep" in t["session"] else "") + t["take"].split("/")[-1].split("_take")[0][:24]
            for lab in json.load(open(os.path.join(sh, t["labels_file"]))):
                tot[kind][0 if lab["pos"] else (1 if lab["ign"] else 2)] += 1
    print(f"{'take kind':<32}{'with box':>10}{'empty+ignore':>14}{'empty, no ignore':>18}")
    for k, v in sorted(tot.items(), key=lambda kv: -(kv[1][1] + kv[1][2])):
        print(f"{k:<32}{v[0]:>10}{v[1]:>14}{v[2]:>18}")
    print(f"{'TOTAL':<32}{sum(v[0] for v in tot.values()):>10}{sum(v[1] for v in tot.values()):>14}{sum(v[2] for v in tot.values()):>18}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
