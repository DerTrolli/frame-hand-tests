#!/usr/bin/env python3
"""Stats over wilor_label.py outputs: crops, tier shares (keep <2% / weak 2-5% / drop >5%) per session and overall, rtm_score quartiles.
    bulk_stats.py OUTDIR [OUTDIR ...]"""
import json
import os
import sys

import numpy as np


def rows(dirs):
    for d in dirs:
        for s in sorted(os.listdir(d)):
            sd = os.path.join(d, s)
            if os.path.isdir(sd):
                for n in sorted(os.listdir(sd)):
                    if n.endswith(".jsonl"):
                        with open(os.path.join(sd, n)) as f:
                            for ln in f:
                                if ln.strip():
                                    yield json.loads(ln)


def main(argv=None):
    per = {}
    for r in rows(argv or sys.argv[1:]):
        per.setdefault(r["session"], []).append(r)
    allr = [r for v in per.values() for r in v]

    def line(name, rs):
        t = {k: sum(1 for r in rs if r["tier"] == k) / len(rs) for k in ("keep", "weak", "drop")}
        sc = [r["rtm_score"] for r in rs if "rtm_score" in r]
        q = np.percentile(sc, [25, 50, 75]).round(2).tolist() if sc else "-"
        print(f"{name[:48]:48} {len(rs):6d} crops  keep {t['keep']:.0%} weak {t['weak']:.0%} drop {t['drop']:.0%}  rtm score q1/med/q3 {q}")
    line("ALL", allr) if allr else print("no rows")
    for s, v in per.items():
        line(s, v)
    print(f"{len(per)} sessions, {len({(r['session'], r['take']) for r in allr})} takes")


if __name__ == "__main__":
    main()
