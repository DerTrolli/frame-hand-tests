#!/usr/bin/env python3
"""Draw a sample from wilor_label.py outputs and write RUN/points.npz (crops + both skeletons) for finger_picker.py build.
Sample is stratified: per tier (keep/weak/drop) half from the lowest quarter of rtm_score (likely non-hands: armrest, clothes), half random,
at most --per-take rows from any take. Needs the recordings (same ROOT as the labelling).

    bulk_to_npz.py ROOT OUTDIR [OUTDIR ..] --run RUN_DIR --n 600
    finger_picker.py build PAGE RUN_DIR --n 120        (the page's pictures show rooms: private)
"""
import argparse
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bulk_stats
import finger_probe as fp


def sample(rows, n, per_take=6, seed=1):
    rng = random.Random(seed)
    rows = [r for r in rows if r.get("rtm_score") is not None]
    out, seen = [], {}
    sc = sorted(r["rtm_score"] for r in rows)
    low = sc[len(sc) // 4] if sc else 0
    for tier in ("keep", "weak", "drop"):
        pool = [r for r in rows if r["tier"] == tier]
        rng.shuffle(pool)
        low_first = sorted(pool, key=lambda r: r["rtm_score"] > low)  # likely non-hands first (stable: random within each group)
        chosen = []
        for src, want in ((low_first[:max(1, len(low_first) // 4 + 1)], n // 6), (pool, n // 3)):
            for r in src:
                key = (r["session"], r["take"])
                if len(chosen) >= want or seen.get(key, 0) >= per_take or any(r is c for c in chosen):
                    continue
                chosen.append(r)
                seen[key] = seen.get(key, 0) + 1
        out += chosen
    return out


def main(argv=None):
    import autolabel as al
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("outdirs", nargs="+")
    ap.add_argument("--run", required=True)
    ap.add_argument("--n", type=int, default=600)
    a = ap.parse_args(argv)
    rows = sample(list(bulk_stats.rows(a.outdirs)), a.n)
    crops, pa, pb, sa, sb, tid, fr = [], [], [], [], [], [], []
    clips, indexes = {}, {}
    for r in rows:
        try:
            tdir = fp.take_dir(a.root, r["session"], r["take"])
        except FileNotFoundError:
            continue
        if tdir not in indexes:
            indexes[tdir] = al.read_index(tdir)
        idx = indexes[tdir][str(r["node"])]
        key = (tdir, r["node"])
        if key not in clips:
            clips[key] = al.Clip(tdir, r["node"])
        _, _, w, h, off = idx[r["frame"]]
        im = clips[key].frame(w, h, off)
        if im is None:
            continue
        crop, (cx0, cy0, cs) = fp.square_crop(im, [r["x0"], r["y0"], r["x0"] + r["s"], r["y0"] + r["s"]], pad=0.0)  # shifted into the picture if it fits
        k = fp.CROP / cs
        o = np.array([cx0, cy0], np.float32)
        crops.append(crop)
        pa.append((np.array(r["wilor"], np.float32) - o) * k)
        pb.append((np.array(r["rtm"], np.float32) - o) * k)
        sa.append(1.0)
        sb.append(r["rtm_score"])
        tid.append(f"{r['take']}:{r['node']}:{r['track']}")
        fr.append(r["frame"])
    os.makedirs(a.run, exist_ok=True)
    np.savez_compressed(os.path.join(a.run, "points.npz"), crops=np.stack(crops), tid=np.array(tid), frame=np.array(fr),
                        pts_wilor=np.stack(pa), pts_rtmpose=np.stack(pb), score_wilor=np.array(sa, np.float32), score_rtmpose=np.array(sb, np.float32))
    print(f"{len(crops)} crops -> {a.run}/points.npz")


if __name__ == "__main__":
    main()
