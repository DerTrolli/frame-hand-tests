#!/usr/bin/env python3
"""A smaller finder cache from a prepare folder: only the sessions whose name contains one of the texts.

    cache_subset.py SRC DEST --sessions TEXT [TEXT ..] [--link]

Writes DEST/index.json (the chosen takes) and the take files: symlinks with --link (rsync -L copies the real bytes),
else copies. Prints the picture count and the size in MB, so the copy can be checked before it is sent anywhere."""
import argparse
import json
import os
import shutil
import sys


def subset(src, dest, texts, link=False):
    index = json.load(open(os.path.join(src, "index.json")))
    takes = [t for t in index["takes"] if any(x in t["session"] for x in texts)]
    os.makedirs(dest, exist_ok=True)
    mb = 0.0
    for t in takes:
        s, d = os.path.join(src, t["file"]), os.path.join(dest, t["file"])
        if os.path.lexists(d):
            os.remove(d)
        if link:
            os.symlink(os.path.abspath(s), d)
        else:
            shutil.copyfile(s, d)
        mb += os.path.getsize(s) / 1e6
    out = dict(index)
    out["takes"] = takes
    json.dump(out, open(os.path.join(dest, "index.json"), "w"))
    return len(takes), mb


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("dest")
    ap.add_argument("--sessions", nargs="+", required=True)
    ap.add_argument("--link", action="store_true")
    a = ap.parse_args(argv)
    n, mb = subset(a.src, a.dest, a.sessions, a.link)
    print(f"{n} takes, {mb:.0f} MB in {a.dest}")
    return 0 if n else 1


if __name__ == "__main__":
    sys.exit(main())
