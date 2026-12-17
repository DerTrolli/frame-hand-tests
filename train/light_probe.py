#!/usr/bin/env python3
"""Room-lighting probe: brightness statistics per camera from existing recordings. CPU only, reads, changes nothing.

For every take of the chosen sessions and every camera, samples N moments; at each moment takes two consecutive frames
(the cameras alternate a normal and a very short exposure) and writes one row per frame with picture statistics:
mean, percentiles, share of saturated / bright / dark pixels, the biggest saturated blob (area, centre), left/right and
top/bottom means. The columns are what a lighting detector could use; nothing here decides anything.

    python3 light_probe.py SHOTS --out light_stats.csv [--sessions TEXT...] [--moments 6] [--max-takes 40]

Output is numbers only (no pictures), safe to copy off the PC.
"""
import argparse
import csv
import glob
import json
import os
import sys
import zlib

import numpy as np

COLS = ["session", "light", "take", "kind", "node", "role", "moment", "exp", "w", "h", "ts_ns",
        "mean", "std", "p1", "p5", "p50", "p95", "p99", "sat250", "bright200", "bright128", "dark16", "dark4",
        "blob_area", "blob_cx", "blob_cy", "blob2_area", "n_blobs", "mean_l", "mean_r", "mean_t", "mean_b",
        "grad", "noise"]


def kind_of(take):
    for k in ("ref", "lap", "cross", "quick", "top", "edge", "nohands", "no_hands", "dark"):
        if k in take:
            return k
    return "other"


def read_rows(tdir):
    rows = {}
    with open(os.path.join(tdir, "frames.csv")) as f:
        for r in csv.DictReader(f):
            rows.setdefault(r["node"], []).append((int(r["timestamp_ns"]), int(r["width"]), int(r["height"]), int(r["file_offset"])))
    for v in rows.values():
        v.sort()
    return rows


def open_clip(tdir, node):
    raw = os.path.join(tdir, f"cam{node}.raw")
    if os.path.exists(raw):
        return open(raw, "rb"), None
    with open(raw + ".z", "rb") as f:
        return None, zlib.decompress(f.read())


def get(fh, data, w, h, off):
    if fh:
        fh.seek(off)
        b = fh.read(w * h)
    else:
        b = data[off:off + w * h]
    return np.frombuffer(b, np.uint8).reshape(h, w) if len(b) == w * h else None


def blobs(mask, min_frac=0.0005):
    """(areas sorted desc as fraction, centre of the biggest) of connected regions of mask."""
    h, w = mask.shape
    try:
        import cv2
        n, lab, st, cen = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
        items = [(st[i, cv2.CC_STAT_AREA] / (w * h), cen[i][0] / w, cen[i][1] / h) for i in range(1, n)]
    except ImportError:
        from scipy import ndimage
        lab, n = ndimage.label(mask, structure=np.ones((3, 3)))
        areas = ndimage.sum(mask, lab, range(1, n + 1))
        cens = ndimage.center_of_mass(mask, lab, range(1, n + 1))
        items = [(a / (w * h), c[1] / w, c[0] / h) for a, c in zip(areas, cens)]
    items.sort(reverse=True)
    items = [b for b in items if b[0] >= min_frac]
    return items


def stats(im):
    h, w = im.shape
    f = im.astype(np.float32)
    p = np.percentile(im, [1, 5, 50, 95, 99])
    bl = blobs(im >= 250)
    gx = np.abs(np.diff(f[:, ::4], axis=1)).mean() if w > 8 else 0.0
    # noise: median absolute difference between neighbouring pixels in dark areas (sensor noise level)
    d = np.abs(f[:, 1:] - f[:, :-1])
    dark = f[:, 1:] < 40
    noise = float(d[dark].mean()) if dark.sum() > 100 else float("nan")
    return dict(
        mean=f.mean(), std=f.std(), p1=p[0], p5=p[1], p50=p[2], p95=p[3], p99=p[4],
        sat250=(im >= 250).mean(), bright200=(im >= 200).mean(), bright128=(im >= 128).mean(),
        dark16=(im < 16).mean(), dark4=(im < 4).mean(),
        blob_area=bl[0][0] if bl else 0.0, blob_cx=bl[0][1] if bl else float("nan"), blob_cy=bl[0][2] if bl else float("nan"),
        blob2_area=bl[1][0] if len(bl) > 1 else 0.0, n_blobs=len(bl),
        mean_l=f[:, : w // 3].mean(), mean_r=f[:, 2 * w // 3:].mean(), mean_t=f[: h // 3].mean(), mean_b=f[2 * h // 3:].mean(),
        grad=gx, noise=noise)


def probe_take(session, light, tdir, moments, writer):
    take = os.path.basename(tdir)
    rows = read_rows(tdir)
    roles = {}
    try:
        man = json.load(open(os.path.join(os.path.dirname(tdir), "manifest.json")))
        roles = {k: v.get("role", "") for k, v in man.get("cameras", {}).items()}
    except (OSError, ValueError):
        pass
    for node, rs in rows.items():
        try:
            fh, data = open_clip(tdir, node)
        except OSError:
            continue
        n = len(rs)
        if n < 2:
            continue
        idx = sorted({min(n - 2, int(x)) for x in np.linspace(0, n - 2, moments)})
        for m, i in enumerate(idx):
            for e in (0, 1):
                ts, w, h, off = rs[i + e]
                im = get(fh, data, w, h, off)
                if im is None:
                    continue
                s = stats(im)
                row = dict(session=session, light=light, take=take, kind=kind_of(take), node=node, role=roles.get(node, ""),
                           moment=m, exp=e, w=w, h=h, ts_ns=ts, **s)
                writer.writerow({k: (round(v, 5) if isinstance(v, float) else v) for k, v in row.items()})
        if fh:
            fh.close()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shots")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sessions", nargs="*", help="only sessions whose folder name contains one of these")
    ap.add_argument("--moments", type=int, default=6)
    ap.add_argument("--max-takes", type=int, default=40, help="per session; takes spread evenly")
    a = ap.parse_args(argv)
    sessions = sorted(d for d in glob.glob(os.path.join(a.shots, "*")) if os.path.isdir(d))
    if a.sessions:
        sessions = [d for d in sessions if any(t in os.path.basename(d) for t in a.sessions)]
    with open(a.out, "w", newline="") as fo:
        wr = csv.DictWriter(fo, COLS)
        wr.writeheader()
        for sd in sessions:
            name = os.path.basename(sd)
            light = ""
            try:
                light = json.load(open(os.path.join(sd, "manifest.json"))).get("light", "")
            except (OSError, ValueError):
                pass
            if not light:
                parts = name.split("_")
                light = parts[2] if len(parts) > 2 and len(parts[2]) == 1 else ""
            takes = sorted(os.path.dirname(p) for p in glob.glob(os.path.join(sd, "*", "frames.csv")))
            if len(takes) > a.max_takes:
                takes = [takes[int(x)] for x in np.linspace(0, len(takes) - 1, a.max_takes)]
            for t in takes:
                try:
                    probe_take(name, light, t, a.moments, wr)
                except Exception as e:  # keep going, report
                    print(f"skip {t}: {e}", file=sys.stderr)
            fo.flush()
            print(f"{name}: light={light} takes={len(takes)}", file=sys.stderr)


if __name__ == "__main__":
    main()
