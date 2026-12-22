#!/usr/bin/env python3
"""READ-ONLY: replay owl_label's time filter (link + choose) on the stored pre-filter detections ('raw' in every boxes row) with other settings.

    python3 filter_replay.py ARM_BOXES REFERENCE_BOXES [--min-cover 0.15] [--class fast=REGEX ...]

For each take and camera of ARM_BOXES, with the settings of the grid below, it rebuilds the hand tracks from `raw`, and on the frames both folders analysed it prints the
union_agree against REFERENCE_BOXES' kept hand boxes (same definition as ablation_eval.py), the share of frames with all hands, and the number of hand tracks.
Settings: 'now' = owl_label's (min_iou 0.25, max_gap 3 POSITIONS); 'gap2' = 2 positions; 'iou15' = min_iou 0.15; 'frames6' / 'frames9' = gap counted in ORIGINAL frame numbers (6 or 9 frames,
whatever the spacing). Also 'step IoU': how much the strongest box overlaps the best box of the next analysed frame (median, share < 0.25) by frame distance: that is
what decides whether tracks break when the frames are 3 apart instead of 2. Nothing is written. A setting is only a CANDIDATE: it is judged on the ablation table, never on the test room."""
import argparse
import collections
import glob
import json
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "train"))
import autolabel as al  # noqa: E402
import compare_labels as cl  # noqa: E402
import owl_label as ol  # noqa: E402


def link_frames(frames, idx, min_iou, max_gap_frames):
    """Like owl_label.link, but the gap is counted in original frame numbers."""
    tracks = []
    for t, boxes in enumerate(frames):
        used = set()
        for b in sorted(boxes, key=lambda b: -b[4]):
            best, best_iou = None, min_iou
            for k, tr in enumerate(tracks):
                lt, lb = tr[-1]
                if k in used or lt == t or idx[t] - idx[lt] > max_gap_frames:
                    continue
                v = al.iou(b, lb)
                if v >= best_iou:
                    best, best_iou = k, v
            if best is None:
                tracks.append([(t, b)]); used.add(len(tracks) - 1)
            else:
                tracks[best].append((t, b)); used.add(best)
    return tracks


SETTINGS = {
    "now": lambda fr, idx: ol.link(fr),
    "gap2": lambda fr, idx: ol.link(fr, max_gap=2),
    "iou15": lambda fr, idx: ol.link(fr, min_iou=0.15),
    "frames6": lambda fr, idx: link_frames(fr, idx, 0.25, 6),
    "frames9": lambda fr, idx: link_frames(fr, idx, 0.25, 9),
}


def read(folder):
    out = {}
    for f in sorted(glob.glob(os.path.join(folder, "*", "*.jsonl"))):
        ses, take = os.path.basename(os.path.dirname(f)), os.path.basename(f)[:-6]
        for line in open(f):
            r = json.loads(line)
            out.setdefault((ses, take, r["role"]), []).append(r)
    for v in out.values():
        v.sort(key=lambda r: r["frame"])
    wants = {}
    try:
        for r in json.load(open(os.path.join(folder, "summary.json"))):
            wants[(r["session"], r["take"].replace("/", "_"))] = len(r.get("hands") or {})
    except (OSError, ValueError):
        pass
    return out, wants


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("arm"); ap.add_argument("ref")
    ap.add_argument("--min-cover", type=float, default=0.15)
    ap.add_argument("--min-common", type=int, default=20)
    a = ap.parse_args(argv)
    arm, wants = read(a.arm)
    ref, _ = read(a.ref)
    steps = collections.defaultdict(list)
    for key in sorted(arm):
        rows = arm[key]
        want = wants.get(key[:2], 0)
        if not want or key not in ref:
            print(f"{key[0]} {key[1]} {key[2]}: not counted ({'no hand count' if not want else 'missing in the reference'})")
            continue
        idx = [r["frame"] for r in rows]
        raw = [r["raw"] for r in rows]
        refmap = {r["frame"]: [d["box"] for d in r["boxes"] if d["role"] == "hand"] for r in ref[key]}
        common = [t for t, i in enumerate(idx) if i in refmap]
        if len(common) < a.min_common:
            print(f"{key[0]} {key[1]} {key[2]}: only {len(common)} common frames, not counted")
            continue
        for t in range(len(rows) - 1):                     # step IoU of the strongest box to the best box of the next analysed frame
            if raw[t] and raw[t + 1]:
                top = max(raw[t], key=lambda b: b[4])
                steps[idx[t + 1] - idx[t]].append(max(al.iou(top, b) for b in raw[t + 1]))
        print(f"{key[0]} {key[1]} {key[2]} want {want}, {len(rows)} frames, {len(common)} common:")
        for name, fn in SETTINGS.items():
            hand_tr, _ = ol.choose(fn(raw, idx), len(rows), want, a.min_cover)
            kept = [[] for _ in rows]
            for tr in hand_tr:
                for t, b in tr:
                    kept[t].append(b[:4])
            hit = tot = 0
            for t in common:
                r_, k_ = refmap[idx[t]], kept[t]
                if r_ or k_:
                    hit += cl.match(k_, r_); tot += max(len(k_), len(r_))
            allsh = sum(len(kept[t]) >= want for t in common) / len(common)
            refall = sum(len(refmap[idx[t]]) >= want for t in common) / len(common)
            print(f"    {name:8} tracks {len(hand_tr)}, union_agree {hit / tot if tot else float('nan'):.3f}, all_share {allsh:.2f} (reference {refall:.2f})")
    print("\nstep IoU of the strongest box to the best box of the next analysed frame, by frame distance (all counted rows):")
    for d in sorted(steps):
        v = np.array(steps[d])
        if len(v) >= 10:
            print(f"  {d} frames apart: {len(v)} steps, median {np.median(v):.2f}, share < 0.25: {float((v < 0.25).mean()):.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
