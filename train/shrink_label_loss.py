#!/usr/bin/env python3
"""Read-only: how many label rows would lose their picture if only the thinned archive were kept?

    python3 shrink_label_loss.py ARCHIVE_ROOT LABEL_DIR [LABEL_DIR ...] [--fail-on-loss]

ARCHIVE_ROOT = the output of shrink_session.py laid out as <place>/<session>/<take>/compressed.json.
LABEL_DIR = a folder of <session>/<take with / as _>.jsonl files (labels/, finger-labels/, boxes ...); rows need 'node' and 'frame'.
A row keeps its picture when its frame number is in that camera's `kept` list. Rows of takes that are not in the archive
(bench sessions, takes not converted yet) are counted separately and are not losses. Nothing is written.
"""
import argparse
import collections
import json
import os
import sys


def archive_index(root):
    """(session, take stem) -> {node: set(kept)}"""
    out = {}
    for r, _, fs in os.walk(root):
        if "compressed.json" not in fs:
            continue
        parts = os.path.relpath(r, root).split(os.sep)
        if len(parts) < 3:
            continue
        session, take = parts[1], "_".join(parts[2:])
        cams = json.load(open(os.path.join(r, "compressed.json"))).get("cameras", {})
        out[(session, take)] = {str(n): set(c["kept"]) for n, c in cams.items() if "kept" in c}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archive")
    ap.add_argument("labels", nargs="+")
    ap.add_argument("--fail-on-loss", action="store_true")
    a = ap.parse_args(argv)
    idx = archive_index(a.archive)
    lost_total = 0
    for root in a.labels:
        tot = ok = lost = no_take = bad = 0
        by_session = collections.Counter()
        by_group = collections.defaultdict(lambda: [0, 0])      # sub-folder of the label root -> [rows, rows that lose their picture]
        for r, _, fs in os.walk(root):
            for f in sorted(fs):
                if not f.endswith(".jsonl"):
                    continue
                grp = os.path.dirname(os.path.relpath(r, root)) or "."      # <group>/<session>/<take>.jsonl
                kept = idx.get((os.path.basename(r), f[:-6]))
                for ln in open(os.path.join(r, f)):
                    try:
                        row = json.loads(ln)
                        node, frame = str(row["node"]), int(row["frame"])
                    except (ValueError, KeyError, TypeError):
                        bad += 1
                        continue
                    tot += 1
                    by_group[grp][0] += 1
                    if kept is None:
                        no_take += 1
                    elif frame in kept.get(node, ()):
                        ok += 1
                    else:
                        lost += 1
                        by_group[grp][1] += 1
                        by_session[os.path.basename(r)] += 1
        print(f"{root}: rows {tot}, keep their picture {ok}, LOSE their picture {lost}, take not in archive {no_take}, unreadable rows {bad}")
        for g, (n, l) in sorted(by_group.items()):
            print(f"    folder {g}: rows {n}, lose their picture {l}")
        for s, n in by_session.most_common(10):
            print(f"    {s}: {n} rows lose their picture")
        lost_total += lost
    return 1 if (a.fail_on_loss and lost_total) else 0


if __name__ == "__main__":
    sys.exit(main())
