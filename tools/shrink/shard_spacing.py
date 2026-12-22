#!/usr/bin/env python3
"""Read-only: how are the frames of the training shards spaced and where do they start? (answers: "every 3rd from frame 0 or from frame 2?")

    python3 -I shard_spacing.py SHARDS [SHARDS ...]

Per shard folder and session day (first 8 characters of the session name): takes, labelled pictures, first-frame phase (first frame % 3 per camera role),
gap histogram between consecutive labelled frames of one camera (1, 2, 3, 4-5, 6+), and the same after labels[::3] (what `train --every 3` uses).
A "gap" is the difference of two consecutive frame numbers of one role, in the shard's own order. Frames of a take in several roles are separate sequences."""
import collections
import json
import os
import sys


def gaps_of(labels):
    by = collections.defaultdict(list)
    for lab in labels:
        by[lab["role"]].append(int(lab["frame"]))
    return by


def bucket(g):
    return str(g) if g in (1, 2, 3) else ("4-5" if g in (4, 5) else ("<=0" if g <= 0 else "6+"))


def main(shards):
    for sh in shards:
        idx = json.load(open(os.path.join(sh, "index.json")))
        stats = collections.defaultdict(lambda: dict(takes=0, pics=0, phase=collections.Counter(), g_all=collections.Counter(), g_third=collections.Counter(), pics3=0))
        for t in idx["takes"]:
            labels = json.load(open(os.path.join(sh, t["labels_file"])))
            s = stats[t["session"][:8]]
            s["takes"] += 1
            s["pics"] += len(labels)
            s["pics3"] += len(labels[::3])
            for role, fr in gaps_of(labels).items():
                s["phase"][fr[0] % 3] += 1
                s["g_all"].update(bucket(b - a) for a, b in zip(fr, fr[1:]))
            for role, fr in gaps_of(labels[::3]).items():
                s["g_third"].update(bucket(b - a) for a, b in zip(fr, fr[1:]))
        print(f"== {sh}")
        for day, s in sorted(stats.items()):
            tot = sum(s["g_all"].values()) or 1
            tot3 = sum(s["g_third"].values()) or 1
            fmt = lambda c, n: ", ".join(f"{k}: {100 * c[k] / n:.0f}%" for k in sorted(c))
            print(f"  {day}: {s['takes']} takes, {s['pics']} pictures ({s['pics3']} with [::3]); first frame %3 per camera role: "
                  f"{dict(sorted(s['phase'].items()))}; gaps all: {fmt(s['g_all'], tot)}; gaps after [::3]: {fmt(s['g_third'], tot3)}")


if __name__ == "__main__":
    main(sys.argv[1:])
