#!/usr/bin/env python3
"""Every n-th picture of one or more shard folders (finder.py shardify output) in ONE new shard folder.

    shard_every.py DEST SRC [SRC ...] [--every 3]

For a machine that can't hold the full set (the laptop): the same takes and the same check split (is_val goes by take name,
so the check takes stay the check takes), 1/n of the pictures. Training on it with the same number of steps as on all
frames (n times the epochs) was as good in the Dec 18 shard A/B. Nothing in SRC is changed. Prints picture count and GB."""
import argparse
import json
import os


def shard_every(dest, srcs, every=3):
    import numpy as np
    os.makedirs(dest, exist_ok=True)
    takes, size, n = [], None, 0
    for src in srcs:
        idx = json.load(open(os.path.join(src, "index.json")))
        if not idx.get("npy"):
            raise SystemExit(f"{src}: not a shard folder (run finder.py shardify first)")
        if size not in (None, idx["size"]):
            raise SystemExit(f"{src}: picture size differs")
        size = idx["size"]
        pre = os.path.basename(os.path.normpath(src))
        for t in idx["takes"]:
            base = f"{pre}__{os.path.splitext(t['file'])[0]}"
            imgs = np.load(os.path.join(src, t["file"]), mmap_mode="r")[::every]
            labels = json.load(open(os.path.join(src, t["labels_file"])))[::every]
            if len(imgs) != len(labels):
                raise SystemExit(f"{src} {t['file']}: {len(imgs)} pictures but {len(labels)} labels")
            np.save(os.path.join(dest, base + ".npy"), np.ascontiguousarray(imgs))
            json.dump(labels, open(os.path.join(dest, base + ".json"), "w"))
            takes.append(dict(t, file=base + ".npy", labels_file=base + ".json", frames=len(labels)))
            n += len(labels)
    json.dump(dict(size=size, npy=True, takes=takes), open(os.path.join(dest, "index.json"), "w"))
    return n, size


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dest")
    ap.add_argument("srcs", nargs="+")
    ap.add_argument("--every", type=int, default=3)
    a = ap.parse_args(argv)
    n, size = shard_every(a.dest, a.srcs, a.every)
    print(f"done: {n} pictures, {n * size * size / 1e9:.1f} GB in {a.dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
