#!/usr/bin/env python3
"""Read-only: how many label rows would lose their picture if only the thinned archive were kept, and what keeping them would cost.

    python3 shrink_label_loss.py ARCHIVE_ROOT LABEL_DIR [LABEL_DIR ...] [--fail-on-loss] [--combine GROUP,GROUP ...]

ARCHIVE_ROOT = the output of shrink_session.py laid out as <place>/<session>/<take>/compressed.json.
LABEL_DIR = a folder of [<group>/]<session>/<take with / as _>.jsonl files (labels/, finger-labels/, boxes ...); rows need 'node' and 'frame'.
A row keeps its picture when its frame number is in that camera's `kept` list. Rows of takes that are not in the archive
(bench sessions, takes not converted yet) are counted separately and are not losses. Nothing is written.
For every group (sub-folder of a label dir) it also prints the UNIQUE extra frames that would have to be kept (a frame named by
several rows counts once), their raw bytes (exact: width x height) and an ESTIMATE of their compressed size (the camera's own measured
average bytes per kept frame, not a measurement of those frames). --combine GROUP,GROUP prints the same for the union of those groups
(group = folder path relative to its label dir, as printed); the union of all groups of a label dir is always printed.
"""
import argparse
import collections
import json
import os
import sys


def archive_index(root, raw=None):
    """(session, take stem) -> {node: (kept set, width, height, compressed bytes per kept frame)}"""
    out = {}
    paths = archive_index.paths = {}
    roles = archive_index.roles = {}
    for r, _, fs in os.walk(root):
        if "compressed.json" not in fs:
            continue
        parts = os.path.relpath(r, root).split(os.sep)
        if len(parts) < 3:
            continue
        session, take = parts[1], "_".join(parts[2:])
        cams = json.load(open(os.path.join(r, "compressed.json"))).get("cameras", {})
        paths[(session, take)] = os.path.relpath(r, root)
        if raw and session not in roles:             # camera role -> node, from the raw session's manifest.json (as autolabel does)
            mp = os.path.join(raw, parts[0], session, "manifest.json")
            roles[session] = {v.get("role"): str(k) for k, v in json.load(open(mp)).get("cameras", {}).items()} if os.path.isfile(mp) else {}
        out[(session, take)] = {str(n): (set(c["kept"]), c["width"], c["height"], c["bytes"] / max(1, len(c["kept"])))
                                for n, c in cams.items() if "kept" in c}
    return out


def cost(lost, idx):
    """lost = set of (session, take, node, frame) -> (frames, raw bytes, estimated compressed bytes)"""
    raw = est = 0
    for s, t, n, f in lost:
        _, w, h, bpf = idx[(s, t)][n]
        raw += w * h
        est += bpf
    return len(lost), raw, int(est)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archive")
    ap.add_argument("labels", nargs="+")
    ap.add_argument("--fail-on-loss", action="store_true")
    ap.add_argument("--raw", help="raw root (<place>/<session>/manifest.json): needed for label rows that carry a camera role and no node (shard_labels.py)")
    ap.add_argument("--takes-file", help="write the archive path (place/session/take) of every take that has rows losing their picture")
    ap.add_argument("--combine", action="append", default=[], metavar="GROUP,GROUP")
    a = ap.parse_args(argv)
    idx = archive_index(a.archive, a.raw)
    lost_total = 0
    lost_takes = set()
    for root in a.labels:
        tot = ok = lost = no_take = bad = 0
        by_session = collections.Counter()
        by_group = collections.defaultdict(lambda: [0, 0])      # sub-folder of the label root -> [rows, rows that lose their picture]
        frames = collections.defaultdict(set)                   # sub-folder -> {(session, take, node, frame)} that lose their picture
        for r, _, fs in os.walk(root):
            for f in sorted(fs):
                if not f.endswith(".jsonl"):
                    continue
                grp = os.path.dirname(os.path.relpath(r, root)) or "."      # <group>/<session>/<take>.jsonl
                sess, take = os.path.basename(r), f[:-6]
                kept = idx.get((sess, take))
                for ln in open(os.path.join(r, f)):
                    try:
                        row = json.loads(ln)
                        node = str(row["node"]) if "node" in row else archive_index.roles.get(sess, {})[row["role"]]
                        frame = int(row["frame"])
                    except (ValueError, KeyError, TypeError):
                        bad += 1
                        continue
                    tot += 1
                    by_group[grp][0] += 1
                    if kept is None:
                        no_take += 1
                    elif node not in kept:
                        bad += 1
                    elif frame in kept[node][0]:
                        ok += 1
                    else:
                        lost += 1
                        by_group[grp][1] += 1
                        by_session[sess] += 1
                        frames[grp].add((sess, take, node, frame))
                        lost_takes.add((sess, take))
        print(f"{root}: rows {tot}, keep their picture {ok}, LOSE their picture {lost}, take not in archive {no_take}, unreadable rows or unknown camera {bad}")
        for g, (n, l) in sorted(by_group.items()):
            fr, rb, eb = cost(frames[g], idx) if frames[g] else (0, 0, 0)
            print(f"    folder {g}: rows {n}, lose their picture {l}; unique extra frames {fr}, raw {rb / 1e9:.2f} GB, estimated compressed {eb / 1e9:.2f} GB")
        groups = [c.split(",") for c in a.combine] + [sorted(frames)]
        for gs in groups:
            if all(g in frames for g in gs) and gs:
                u = set().union(*(frames[g] for g in gs))
                fr, rb, eb = cost(u, idx)
                print(f"    union of {', '.join(gs)}: unique extra frames {fr}, raw {rb / 1e9:.2f} GB, estimated compressed {eb / 1e9:.2f} GB")
        for s, n in by_session.most_common(5):
            print(f"    {s}: {n} rows lose their picture")
        lost_total += lost
    if a.takes_file:
        with open(a.takes_file, "w") as f:
            for k in sorted(lost_takes):
                f.write(archive_index.paths[k] + "\n")
        print(f"{len(lost_takes)} takes with rows that lose their picture -> {a.takes_file}")
    return 1 if (a.fail_on_loss and lost_total) else 0


if __name__ == "__main__":
    sys.exit(main())
