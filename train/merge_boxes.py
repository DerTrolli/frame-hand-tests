#!/usr/bin/env python3
"""Merge several owl_label.py output folders into one folder of symlinks plus ONE summary.json.

    merge_boxes.py DEST SRC [SRC ...] [--only TEXT ...]

Rows come from each source's summary.json AND its parts/*.json (see source_rows). For every (session, take) the FIRST source that has it wins (put the relabelled folder first). Its row goes into
DEST/summary.json and its <session>/<take>.jsonl is linked into DEST/<session>/. Nothing is copied or deleted; DEST
is rebuilt from scratch each time (only symlinks and the summary are replaced). --only keeps sessions whose name
contains one of the texts."""
import argparse
import json
import os
import re


def source_rows(src):
    """summary.json plus every <src>/parts/*.json (owl_label.py --part writes its rows there; a run without --part
    overwrites summary.json with only its own rows, so the parts files are the safer record). A take found in both
    counts once, the parts file (newer rows) winning."""
    rows, seen = [], set()
    pdir = os.path.join(src, "parts")
    files = sorted((os.path.join(pdir, n) for n in os.listdir(pdir) if n.endswith(".json")),
                   key=os.path.getmtime, reverse=True) if os.path.isdir(pdir) else []
    files.append(os.path.join(src, "summary.json"))
    for f in files:
        try:
            part = json.load(open(f))
        except (OSError, ValueError):
            continue
        for r in part:
            k = (r["session"], r["take"])
            if k not in seen:
                seen.add(k)
                rows.append(r)
    return rows


BENCH_RE = re.compile(r"_bench[a-z0-9]*(_|$)")


def merge(dest, sources, only=None, bench=False):
    """Benchmark-room sessions (docs/BENCHMARK.md) are left out unless bench=True, which keeps only them."""
    rows, seen, linked = [], set(), 0
    os.makedirs(dest, exist_ok=True)
    for src in sources:
        for r in source_rows(src):
            key = (r["session"], r["take"])
            if bool(BENCH_RE.search(r["session"])) != bench:
                continue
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
    ap.add_argument("--bench", action="store_true", help="keep only benchmark-room sessions (for the test set); default leaves them out")
    a = ap.parse_args(argv)
    n = merge(a.dest, a.sources, a.only, a.bench)
    print(f"merged {n} takes into {a.dest}")
    return 0 if n else 1


if __name__ == "__main__":
    raise SystemExit(main())
