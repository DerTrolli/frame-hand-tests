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
    cnt = collections.defaultdict(lambda: collections.Counter())
    for p in glob.glob(os.path.join(labels, "**", "*.jsonl"), recursive=True):
        rel = os.path.relpath(p, labels).split(os.sep)
        if "boxes" in rel[:-1] or len(rel) < 2:
            continue
        session, take = rel[-2], rel[-1][:-6]
        k = kept.get((session, take))
        kd = kind(session, take)
        for line in open(p):
            r = json.loads(line)
            has = k is not None and int(r["frame"]) in k.get(str(r["node"]), ())
            cnt[kd][("in" if has else "out", r.get("tier", "notier"))] += 1
    tiers = ("keep", "weak", "drop", "notier")
    print(f"{'kind':<16}" + "".join(f"{'in:' + t:>11}" for t in tiers) + "".join(f"{'out:' + t:>11}" for t in tiers))
    tot = collections.Counter()
    for kd in sorted(cnt):
        c = cnt[kd]; tot.update(c)
        print(f"{kd:<16}" + "".join(f"{c[('in', t)]:>11}" for t in tiers) + "".join(f"{c[('out', t)]:>11}" for t in tiers))
    print(f"{'TOTAL':<16}" + "".join(f"{tot[('in', t)]:>11}" for t in tiers) + "".join(f"{tot[('out', t)]:>11}" for t in tiers))
    print(f"rows with their picture in the archive: {sum(v for (w, _), v in tot.items() if w == 'in')}, without: {sum(v for (w, _), v in tot.items() if w == 'out')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
