#!/usr/bin/env python3
"""Example sheet of pasted lights for a check by eye (private: refuses to write inside a git repository).

    python3 light_sheet.py CACHE OUT.png [--n 24] [--seed 1]
Takes n evenly spread training pictures, pastes lights with finder.paste_lights (probability 1), draws hand boxes green, ignore areas yellow, and tiles them 6 per row.
Look for: a light on or touching a hand, a light on an unboxed hand, shapes that look nothing like a lamp or light strip."""
import argparse
import os
import subprocess
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "train"))
import finder  # noqa: E402


def inside_git_repo(path):
    d = os.path.dirname(os.path.abspath(path)) or "."
    while not os.path.isdir(d):
        d = os.path.dirname(d)
    return subprocess.run(["git", "-C", d, "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True).stdout.strip() == "true"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cache", nargs="+"); ap.add_argument("out"); ap.add_argument("--n", type=int, default=24); ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    if inside_git_repo(a.out):
        print("refusing: the output path is inside a git repository (pictures stay private on the PC)", file=sys.stderr)
        return 2
    _, items = finder.load_cache(a.cache)
    items = [it for it in items if not it["val"]]
    pick = items[::max(1, len(items) // a.n)][:a.n]
    rng = np.random.default_rng(a.seed)
    tiles = []
    for it in pick:
        img = finder.paste_lights(np.asarray(it["img"]), it["pos"], it["ign"], rng)
        t = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR) if img.ndim == 2 else img.copy()
        s = t.shape[0]
        for boxes, col in (([p[:4] for p in it["pos"]], (0, 255, 0)), (it["ign"], (0, 255, 255))):
            for b in boxes:
                cv2.rectangle(t, (int(b[0] * s), int(b[1] * s)), (int(b[2] * s), int(b[3] * s)), col, 1)
        tiles.append(cv2.resize(t, (192, 192)))
    while len(tiles) % 6:
        tiles.append(np.zeros_like(tiles[0]))
    rows = [np.hstack(tiles[i:i + 6]) for i in range(0, len(tiles), 6)]
    cv2.imwrite(a.out, np.vstack(rows))
    print(f"{len(pick)} pictures -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
