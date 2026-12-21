#!/usr/bin/env python3
"""Compare two finder.py prepare caches (npz) built from the same boxes: raw recordings vs thinned/compressed archive.

    python3 compare_caches.py CACHE_RAW CACHE_CMP

Same take list, same labels (boxes, sides, frame numbers, roles) and picture count per take; reports PSNR of every compressed picture
against its raw one (mean, min, count below 28 dB). Exit 1 on any difference in take list, labels or picture count."""
import json
import os
import sys

import numpy as np


def main(argv=None):
    a, b = (argv or sys.argv[1:3])
    ia, ib = [json.load(open(os.path.join(c, "index.json"))) for c in (a, b)]
    bad = 0
    if ia["size"] != ib["size"] or [(t["session"], t["take"]) for t in ia["takes"]] != [(t["session"], t["take"]) for t in ib["takes"]]:
        print("DIFFERENT: size or take list differ", [(t["session"], t["take"]) for t in ia["takes"]], [(t["session"], t["take"]) for t in ib["takes"]])
        return 1
    ps, n = [], 0
    for ta, tb in zip(ia["takes"], ib["takes"]):
        za, zb = np.load(os.path.join(a, ta["file"])), np.load(os.path.join(b, tb["file"]))
        la, lb = json.loads(str(za["labels"])), json.loads(str(zb["labels"]))
        if la != lb or za["imgs"].shape != zb["imgs"].shape:
            bad += 1
            print(f"DIFFERENT {ta['session']} {ta['take']}: labels equal {la == lb}, pictures {za['imgs'].shape} vs {zb['imgs'].shape}")
            continue
        for x, y in zip(za["imgs"], zb["imgs"]):
            m = float(np.mean((x.astype(np.float32) - y.astype(np.float32)) ** 2))
            ps.append(99.0 if m == 0 else 10 * np.log10(255 ** 2 / m))
        n += len(la)
        print(f"{ta['session']} {ta['take']}: {len(la)} pictures, labels identical", flush=True)
    if ps:
        print(f"{len(ia['takes'])} takes, {n} pictures; PSNR compressed vs raw: mean {np.mean(ps):.1f}, min {min(ps):.1f}, "
              f"{sum(p < 28 for p in ps)} below 28 dB; takes that differ: {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
