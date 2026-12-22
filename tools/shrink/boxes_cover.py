#!/usr/bin/env python3
"""READ-ONLY: do the old hand boxes cover the frames of the final archive and of the training shards?

    python3 boxes_cover.py ARCHIVE_ROOT BOXES_DIR [BOXES_DIR ...] [--shard-labels DIR]

BOXES_DIR = owl_label output folders (<session>/<take with / as _>.jsonl, rows with role, node, frame, boxes). ARCHIVE_ROOT = recordings folder with compressed.json per take
(layout <place>/<session>/<take> or <session>/<take>). --shard-labels = shard_labels.py output (rows session, take, role, frame: the pictures training uses).
Prints, summed over takes: shard pictures, of them with a hand box in the old boxes and with their picture in the archive (must be ALL for route A), kept archive frames that have a
hand box / have none (those could not be finger-labelled without new hand boxes), and the takes where shard pictures lack a box or a picture (first 10)."""
import argparse
import glob
import json
import os
import re
import sys


def kept_of(root):
    out = {}
    date = re.compile(r"\d{8}_")
    for cj in glob.glob(os.path.join(root, "**", "compressed.json"), recursive=True):
        rel = os.path.relpath(os.path.dirname(cj), root).split(os.sep)
        if not date.match(rel[0]) and len(rel) > 2 and date.match(rel[1]):
            rel = rel[1:]
        out[(rel[0], "_".join(rel[1:]))] = {str(n): set(c["kept"]) for n, c in json.load(open(cj)).get("cameras", {}).items() if c.get("kept") is not None}
    return out


def boxed_of(dirs):
    out = {}
    for d in dirs:
        for f in glob.glob(os.path.join(d, "*", "*.jsonl")):
            key = (os.path.basename(os.path.dirname(f)), os.path.basename(f)[:-6])
            e = out.setdefault(key, dict(role_node={}, hand=set()))
            for line in open(f):
                r = json.loads(line)
                e["role_node"][r["role"]] = str(r["node"])
                if any(b.get("role") == "hand" for b in r["boxes"]):
                    e["hand"].add((r["role"], r["frame"]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archive"); ap.add_argument("boxes", nargs="+"); ap.add_argument("--shard-labels")
    a = ap.parse_args(argv)
    kept, boxed = kept_of(a.archive), boxed_of(a.boxes)
    tot = dict(shard=0, shard_boxed=0, shard_kept=0, shard_both=0, kept=0, kept_boxed=0)
    bad = []
    for key, e in boxed.items():
        k = kept.get(key, {})
        rn = e["role_node"]; node_role = {v: r for r, v in rn.items()}
        for node, fr in k.items():
            for f in fr:
                tot["kept"] += 1; tot["kept_boxed"] += (node_role.get(node), f) in e["hand"]
    if a.shard_labels:
        for f in glob.glob(os.path.join(a.shard_labels, "*", "*.jsonl")):
            key = (os.path.basename(os.path.dirname(f)), os.path.basename(f)[:-6])
            e, k = boxed.get(key), kept.get(key, {})
            miss_box = miss_pic = 0
            for line in open(f):
                r = json.loads(line); tot["shard"] += 1
                has_box = bool(e) and (r["role"], r["frame"]) in e["hand"]
                node = e["role_node"].get(r["role"]) if e else None
                has_pic = node is not None and r["frame"] in k.get(node, ())
                tot["shard_boxed"] += has_box; tot["shard_kept"] += has_pic; tot["shard_both"] += has_box and has_pic
                miss_box += not has_box; miss_pic += not has_pic
            if (miss_box or miss_pic) and len(bad) < 10:
                bad.append(f"{key[0]}/{key[1]}: {miss_box} shard pictures without a hand box, {miss_pic} without a picture in the archive")
    print(f"takes with boxes {len(boxed)}, takes in the archive {len(kept)}")
    print(f"archive frames: {tot['kept']} kept, {tot['kept_boxed']} with a hand box, {tot['kept'] - tot['kept_boxed']} without")
    if a.shard_labels:
        print(f"shard pictures: {tot['shard']}; with a hand box {tot['shard_boxed']}; with a picture in the archive {tot['shard_kept']}; both {tot['shard_both']}")
        print("\n".join(bad))
        print("COVER OK" if tot["shard"] and tot["shard_both"] == tot["shard"] else "COVER INCOMPLETE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
