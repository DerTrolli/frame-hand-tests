#!/usr/bin/env python3
"""READ-ONLY: how do the compressed twin pictures differ from the raw ones they replace (same frame, same size)?

    python3 twin_stats.py VIEW TWIN [--every 3] [--per-take 6] [--train-only] [--max-takes N] [--out stats.json]

VIEW = the raw arm (twin_shards.py build --rawview, trained with --every N), TWIN = the compressed arm (trained with --every 1).
Picture k of a TWIN take is picture k*N of the same take in VIEW. Per group (the day in the session name) it prints, over the sampled pictures:
  signed mean of (twin - raw), and the std of the difference                    -> brightness offset / total change
  noise sigma of raw and of twin (gray levels): 1.4826 * median|picture - 3x3 median|   -> sensor noise left in the picture
  extra_sigma = sqrt(mean(noise_raw^2 - noise_twin^2))                           -> the Gaussian noise that would add back what the codec removed
  high-frequency energy ratio twin/raw (mean of (picture - 5x5 Gaussian)^2)       -> smoothing
  mean, std, share of pixels at 0 and at 255 for both                            -> range, clipping
--train-only skips the check takes (finder.is_val), so the number never comes from the check split; the frozen test room (bench) is refused.
Nothing is written except --out. Use extra_sigma of the TRAINING takes for finder.py train --noise-sigma.
"""
import argparse
import collections
import json
import os
import re
import sys
import zlib

import cv2
import numpy as np

BENCH_RE = re.compile(r"_bench[a-z0-9]*(_|/|$)")


def is_val(session, take):                    # same rule as finder.is_val (kept here so that this tool needs no torch)
    return zlib.crc32(f"{session}/{take}".encode()) % 5 == 0


def noise(img):
    f = img.astype(np.float32)
    return float(1.4826 * np.median(np.abs(f - cv2.medianBlur(img, 3).astype(np.float32))))


def hf(img):
    f = img.astype(np.float32)
    return float(np.mean((f - cv2.GaussianBlur(f, (5, 5), 0)) ** 2))


def group_of(session):
    m = re.match(r"(?:\d{4})?(\d\d)-?(\d\d)", session.split("/")[-1]) or re.match(r"(?:\d{4})?(\d\d)-?(\d\d)", session)
    return f"{m.group(1)}-{m.group(2)}" if m else "other"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("view"); ap.add_argument("twin")
    ap.add_argument("--every", type=int, default=3)
    ap.add_argument("--per-take", type=int, default=6)
    ap.add_argument("--train-only", action="store_true")
    ap.add_argument("--max-takes", type=int, default=0)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    with open(os.path.join(a.view, "index.json")) as f:
        vidx = {(t["session"], t["take"]): t for t in json.load(f)["takes"]}
    with open(os.path.join(a.twin, "index.json")) as f:
        tidx = json.load(f)["takes"]
    acc = collections.defaultdict(lambda: collections.defaultdict(list))
    done = 0
    for t in tidx:
        key = (t["session"], t["take"])
        if BENCH_RE.search(t["session"]):
            sys.exit(f"{t['session']}: the frozen test room is not measured here")
        if key not in vidx or (a.train_only and is_val(*key)):
            continue
        raw = np.load(os.path.join(a.view, vidx[key]["file"]), mmap_mode="r")[::a.every]
        tw = np.load(os.path.join(a.twin, t["file"]), mmap_mode="r")
        n = min(len(raw), len(tw))
        if len(raw) != len(tw):
            print(f"WARNING {key}: {len(raw)} raw vs {len(tw)} twin pictures, using the first {n}", file=sys.stderr)
        if not n:
            continue
        g = acc[group_of(t["session"])]
        for k in np.unique(np.linspace(0, n - 1, min(a.per_take, n)).astype(int)):
            r, c = np.ascontiguousarray(raw[k]), np.ascontiguousarray(tw[k])
            if r.dtype != np.uint8 or r.ndim != 2:
                sys.exit(f"{key}: expected 2-D uint8 pictures, got {r.dtype} {r.shape}")
            d = c.astype(np.float32) - r.astype(np.float32)
            g["dmean"].append(float(d.mean())); g["dvar"].append(float(d.var()))
            nr, nc = noise(r), noise(c)
            g["nr2"].append(nr * nr); g["nc2"].append(nc * nc)
            g["hfr"].append(hf(r)); g["hfc"].append(hf(c))
            g["mr"].append(float(r.mean())); g["mc"].append(float(c.mean()))
            g["sr"].append(float(r.std())); g["sc"].append(float(c.std()))
            g["z0r"].append(float((r == 0).mean())); g["z0c"].append(float((c == 0).mean()))
            g["z255r"].append(float((r == 255).mean())); g["z255c"].append(float((c == 255).mean()))
        done += 1
        if a.max_takes and done >= a.max_takes:
            break
    res = {}
    print(f"{'group':7} {'pics':>5} {'signed mean':>11} {'diff std':>8} {'noise raw':>9} {'noise twin':>10} {'extra sigma':>11} {'HF twin/raw':>11} {'mean r/t':>11} {'std r/t':>11} {'0 r/t %':>11} {'255 r/t %':>11}")
    allg = collections.defaultdict(list)
    for name, g in sorted(acc.items()):
        for k, v in g.items():
            allg[k] += v
    for name, g in sorted(acc.items()) + [("ALL", allg)]:
        if not g["dmean"]:
            continue
        m = lambda k: float(np.mean(g[k]))
        extra = float(np.sqrt(max(0.0, m("nr2") - m("nc2"))))
        res[name] = dict(pictures=len(g["dmean"]), signed_mean=m("dmean"), diff_std=float(np.sqrt(m("dvar"))), noise_raw=float(np.sqrt(m("nr2"))),
                         noise_twin=float(np.sqrt(m("nc2"))), extra_sigma=extra, hf_ratio=m("hfc") / max(1e-9, m("hfr")))
        print(f"{name:7} {res[name]['pictures']:5d} {res[name]['signed_mean']:11.3f} {res[name]['diff_std']:8.2f} {res[name]['noise_raw']:9.2f} {res[name]['noise_twin']:10.2f} "
              f"{extra:11.2f} {res[name]['hf_ratio']:11.3f} {m('mr'):5.1f}/{m('mc'):5.1f} {m('sr'):5.1f}/{m('sc'):5.1f} {100 * m('z0r'):5.2f}/{100 * m('z0c'):5.2f} {100 * m('z255r'):5.2f}/{100 * m('z255c'):5.2f}")
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1)
    return 0 if res else 1


if __name__ == "__main__":
    sys.exit(main())
