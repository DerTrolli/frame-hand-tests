#!/usr/bin/env python3
"""Merge several owl_label.py output folders into one folder of symlinks plus ONE summary.json.

    merge_boxes.py DEST SRC [SRC ...] [--only TEXT ...]

For every (session, take) the FIRST source that has it wins (put the relabelled folder first). Its row goes into
DEST/summary.json and its <session>/<take>.jsonl is linked into DEST/<session>/. Nothing is copied or deleted; DEST
is rebuilt from scratch each time (only symlinks and the summary are replaced). --only keeps sessions whose name
contains one of the texts."""
import argparse
import json
import os


def merge(dest, sources, only=None):
    rows, seen, linked = [], set(), 0
    os.makedirs(dest, exist_ok=True)
    for src in sources:
        p = os.path.join(src, "summary.json")
        if not os.path.isfile(p):
            continue
        for r in json.load(open(p)):
            key = (r["session"], r["take"])
            if key in seen or (only and not any(t in r["session"] for t in only)):
                continue
            j = os.path.join(src, r["session"], r["take"].replace("/", "_") + ".jsonl")
            if not os.path.isfile(j):
                continue
            seen.add(key)
            d = os.path.join(dest, r["session"])
            os.makedirs(d, exist_ok=True)
            link = os.path.join(d, os.path.basename(j))
            if os.path.lexists(link):
                os.remove(link)
            os.symlink(os.path.abspath(j), link)
            rows.append(r)
            linked += 1
    with open(os.path.join(dest, "summary.json"), "w") as f:
        json.dump(rows, f, indent=1)
    return linked


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dest")
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args(argv)
    n = merge(a.dest, a.sources, a.only)
    print(f"merged {n} takes into {a.dest}")
    return 0 if n else 1


if __name__ == "__main__":
    raise SystemExit(main())
