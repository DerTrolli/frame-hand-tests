#!/usr/bin/env python3
"""READ-ONLY: finger label rows by tier (keep / weak / drop), split into rows whose picture is in the final archive and rows without, by kind of take.

    python3 finger_tier_count.py FINGER_LABELS_DIR ARCHIVE_ROOT
FINGER_LABELS_DIR = folder of [<group>/]<session>/<take with / as _>.jsonl (rows with node, frame, tier; boxes/ folders are skipped). ARCHIVE_ROOT = recordings
folder with compressed.json per take (<place>/<session>/<take> or <session>/<take>). A row 'has its picture' when its frame is in the node's `kept` list.
Kinds from the take and session names: ref, sweep, fast, crossed, lap, hand-named held pose (r_/l_/both_), other. Rows without a tier are counted as 'notier'."""
import collections
import glob
import json
import os
import re
import sys

DATE = re.compile(r"\d{8}_")


def kept_of(root):
    out = {}
    for cj in glob.glob(os.path.join(root, "**", "compressed.json"), recursive=True):
        rel = os.path.relpath(os.path.dirname(cj), root).split(os.sep)
        if not DATE.match(rel[0]) and len(rel) > 2 and DATE.match(rel[1]):
            rel = rel[1:]
        out[(rel[0], "_".join(rel[1:]))] = {str(n): set(c["kept"]) for n, c in json.load(open(cj)).get("cameras", {}).items() if c.get("kept") is not None}
    return out


def kind(session, take):
    t = take.lower()
    if t.startswith("ref"):
        return "ref"
    for k, w in (("fast", "fast"), ("crossed", "cross"), ("lap", "lap")):
        if w in t:
            return k
    if "sweep" in session:
        return "sweep (other)"
    if re.match(r"(r|l|both)_", t):
        return "held pose"
    return "other"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    labels, archive = argv[0], argv[1]
    kept = kept_of(archive)
    cnt = collections.defaultdict(lambda: collections.Counter())            # all rows as written
    dist = collections.defaultdict(lambda: collections.Counter())           # distinct rows (first folder in sorted order wins)
    seen, per_folder, files, empty = {}, collections.defaultdict(dict), collections.Counter(), collections.Counter()
    for p in sorted(glob.glob(os.path.join(labels, "**", "*.jsonl"), recursive=True)):
        rel = os.path.relpath(p, labels).split(os.sep)
        if "boxes" in rel[:-1] or len(rel) < 2:
            continue
        folder, session, take = rel[0] if len(rel) > 2 else ".", rel[-2], rel[-1][:-6]
        k = kept.get((session, take))
        kd = kind(session, take)
        files[kd] += 1
        n = 0
        for line in open(p):
            r = json.loads(line); n += 1
            has = k is not None and int(r["frame"]) in k.get(str(r["node"]), ())
            tier = r.get("tier", "notier")
            cnt[kd][("in" if has else "out", tier)] += 1
            key = (r["session"] if "session" in r else session, r["take"] if "take" in r else take, str(r["node"]), str(r.get("track")), int(r["frame"]))
            per_folder[folder][key] = tier
            if key not in seen:
                seen[key] = (folder, tier)
                dist[kd][("in" if has else "out", tier)] += 1
        empty[kd] += n == 0
    tiers = ("keep", "weak", "drop", "notier")

    def table(title, c):
        print(title)
        print(f"{'kind':<16}" + "".join(f"{'in:' + t:>11}" for t in tiers) + "".join(f"{'out:' + t:>11}" for t in tiers))
        tot = collections.Counter()
        for kd in sorted(c):
            tot.update(c[kd])
            print(f"{kd:<16}" + "".join(f"{c[kd][('in', t)]:>11}" for t in tiers) + "".join(f"{c[kd][('out', t)]:>11}" for t in tiers))
        print(f"{'TOTAL':<16}" + "".join(f"{tot[('in', t)]:>11}" for t in tiers) + "".join(f"{tot[('out', t)]:>11}" for t in tiers))
        print(f"rows with their picture in the archive: {sum(v for (w, _), v in tot.items() if w == 'in')}, without: {sum(v for (w, _), v in tot.items() if w == 'out')}\n")

    table("ALL ROWS AS WRITTEN (a row in two folders counts twice)", cnt)
    table("DISTINCT ROWS by (session, take, node, track, frame), first folder in sorted order wins", dist)
    print("label files per kind (files / of them with 0 rows): " + ", ".join(f"{k} {files[k]}/{empty[k]}" for k in sorted(files)))
    print("rows per folder: " + ", ".join(f"{f} {len(v)}" for f, v in sorted(per_folder.items())) + f"; distinct overall {len(seen)}")
    fs = sorted(per_folder)
    for a_i, a in enumerate(fs):
        for b in fs[a_i + 1:]:
            both = per_folder[a].keys() & per_folder[b].keys()
            agree = sum(per_folder[a][k] == per_folder[b][k] for k in both)
            print(f"overlap {a} / {b}: {len(both)} rows in both, same tier in {agree}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
