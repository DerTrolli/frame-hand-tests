#!/usr/bin/env python3
"""READ-ONLY technical check for a finger trial: is each archive row compared with the same raw picture, and how far apart are the two pictures?

    python3 archive_vs_raw.py RAW_ROOT ARCHIVE_ROOT REF_OUT TEST_OUT [--max-rows 400]
REF_OUT / TEST_OUT = wilor_label.py output folders of the raw arm and the archive arm (rows session, take, node, frame, box, x0, y0, s). Roots hold <session>/<take>
(or <place>/<session>/<take>). Rows are matched as finger_codec_compare does, by (session, take, node, track, frame). Per take it prints:
  rows matched; rows whose box/crop (box, x0, y0, s) differ between the two arms (must be 0: same boxes in, same crop out);
  frames.csv entry (w, h, file_offset) differing between raw and archive take (must be 0);
  archive frame missing (thinned out); PSNR of the whole frame and of the crop region (raw vs archive), mean difference and a linear fit archive = a*raw + b over all
  pixels (a level or range shift shows as a != 1 or b != 0); alignment: for how many rows the archive frame is closest (lowest MSE) to the raw frame of the SAME index,
  against raw frames 1 and 2 before and after (a mapping off by one shows here, not in the PSNR average).
Tier is decided per row from wilor vs rtm of that row alone (d = mean distance / crop), not from neighbouring rows."""
import argparse
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "train"))
import autolabel as al  # noqa: E402


def load(out):
    rows = {}
    for p in sorted(glob.glob(os.path.join(out, "*", "*.jsonl"))):
        for line in open(p):
            r = json.loads(line)
            rows[(r["session"], r["take"], r["node"], r["track"], r["frame"])] = r
    return rows


def take_dir(root, session, take):
    for cand in (os.path.join(root, session, take), *glob.glob(os.path.join(root, "*", session, take))):
        if os.path.isfile(os.path.join(cand, "frames.csv")):
            return cand
    return None


def psnr(a, b):
    mse = float(np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2))
    return 99.0 if mse == 0 else 10 * np.log10(255.0 ** 2 / mse)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("raw_root"); ap.add_argument("arch_root"); ap.add_argument("ref_out"); ap.add_argument("test_out")
    ap.add_argument("--max-rows", type=int, default=400, help="per take, evenly spread")
    a = ap.parse_args(argv)
    ref, test = load(a.ref_out), load(a.test_out)
    keys = sorted(set(ref) & set(test))
    takes = sorted({(k[0], k[1]) for k in keys})
    print(f"matched rows {len(keys)} (raw arm {len(ref)}, archive arm {len(test)}), takes {len(takes)}")
    for ses, take in takes:
        ks = [k for k in keys if k[0] == ses and k[1] == take]
        ks = ks[::max(1, len(ks) // a.max_rows)]
        rd, ad = take_dir(a.raw_root, ses, take), take_dir(a.arch_root, ses, take)
        if not rd or not ad:
            print(f"{ses}/{take}: take folder not found (raw {bool(rd)}, archive {bool(ad)})"); continue
        ri, ai = al.read_index(rd), al.read_index(ad)
        clips = {}
        box_diff = idx_diff = missing = 0
        ps_full, ps_crop, dm, la, lb, best = [], [], [], [], [], {o: 0 for o in (-2, -1, 0, 1, 2)}
        n_al = 0
        for k in ks:
            r, t, node, fr = ref[k], test[k], k[2], k[4]
            box_diff += any(r[f] != t[f] for f in ("box", "x0", "y0", "s"))
            rs, as_ = ri[str(node)][fr], ai[str(node)][fr]
            idx_diff += (rs[2], rs[3], rs[4]) != (as_[2], as_[3], as_[4])
            for root, d in (("r", rd), ("a", ad)):
                if (root, node) not in clips:
                    clips[(root, node)] = al.Clip(d, node)
            fa = clips[("a", node)].frame(as_[2], as_[3], as_[4])
            fr_ = clips[("r", node)].frame(rs[2], rs[3], rs[4])
            if fa is None or fr_ is None:
                missing += 1; continue
            x0, y0, s = int(r["x0"]), int(r["y0"]), int(r["s"])
            ps_full.append(psnr(fr_, fa)); dm.append(float(fa.mean()) - float(fr_.mean()))
            cr, ca = fr_[max(0, y0):y0 + s, max(0, x0):x0 + s], fa[max(0, y0):y0 + s, max(0, x0):x0 + s]
            if cr.size:
                ps_crop.append(psnr(cr, ca))
            sub = slice(None, None, 7)
            la.append(fr_[sub, sub].ravel()); lb.append(fa[sub, sub].ravel())
            errs = {}
            for o in best:
                j = fr + o
                if 0 <= j < len(ri[str(node)]):
                    q = ri[str(node)][j]
                    other = clips[("r", node)].frame(q[2], q[3], q[4])
                    if other is not None:
                        errs[o] = float(np.mean((other.astype(np.float32) - fa.astype(np.float32)) ** 2))
            if errs:
                best[min(errs, key=errs.get)] += 1; n_al += 1
        for c in clips.values():
            c.close()
        if la:
            x, y = np.concatenate(la).astype(np.float64), np.concatenate(lb).astype(np.float64)
            slope, icpt = np.polyfit(x, y, 1)
        else:
            slope = icpt = float("nan")
        q = lambda v, p: float(np.percentile(v, p)) if v else float("nan")
        print(f"{ses}/{take}: rows checked {len(ks)}, archive frame missing {missing}, crop/box differs between arms {box_diff}, frames.csv entry differs {idx_diff}")
        print(f"   PSNR full frame p50 {q(ps_full, 50):.1f} dB (min {min(ps_full, default=float('nan')):.1f}), crop region p50 {q(ps_crop, 50):.1f} dB (p10 {q(ps_crop, 10):.1f}), "
              f"mean diff {float(np.mean(dm)) if dm else float('nan'):+.2f} grey levels, fit archive = {slope:.4f} * raw + {icpt:+.2f}")
        print(f"   archive frame closest to raw frame at offset -2/-1/0/+1/+2: " + "/".join(str(best[o]) for o in (-2, -1, 0, 1, 2)) + f" of {n_al}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
