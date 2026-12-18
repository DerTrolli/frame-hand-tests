#!/usr/bin/env python3
"""Where do the upper cameras see the hands the lower (slam) cameras see? PC + GPU, reads recordings, changes nothing.

For takes that have upper_* cameras: take frames where the slam labels (owl_label output) have a hand box, find the upper
camera frame closest in time, run the OWLv2 teacher on it, and tabulate: for each place of the hand in the slam picture
(3 x 3 grid), in how many of those moments the upper cameras also show a hand box. Also writes sheets for a look by eye:
one row per moment = slam_left | slam_right (kept boxes, green) | upper_left | upper_right (teacher boxes, yellow).

    python3 upper_probe.py SHOTS BOXES --out OUT --sessions TEXT... [--takes TEXT...] [--per-take 12]

Output: OUT/grid.md (the table, per camera pair and per take kind), OUT/sheet_NN.jpg, OUT/upper_probe.json.
A box count says nothing about correctness: the sheets decide. Lap takes are reported as their own kind.
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al


def nearest(times, t):
    """Index of the value in the sorted list `times` closest to t."""
    i = int(np.searchsorted(times, t))
    if i == 0:
        return 0
    if i == len(times):
        return len(times) - 1
    return i if times[i] - t < t - times[i - 1] else i - 1


def cell(box, w, h, n=3):
    """Grid cell (row, col) of the box centre in an n x n grid."""
    cx, cy = (box[0] + box[2]) / 2 / w, (box[1] + box[3]) / 2 / h
    return min(n - 1, int(cy * n)), min(n - 1, int(cx * n))


def kind(take):
    for k in ("lap", "cross", "quick", "top", "edge"):
        if k in take:
            return k
    return "other"


def load_hands(path):
    """frame index -> {role: [hand boxes]} from an owl_label jsonl (timestamps of the slam frames kept)."""
    out = {}
    for line in open(path):
        r = json.loads(line)
        hs = [d["box"] for d in r["boxes"] if d["role"] == "hand"]
        if hs:
            out.setdefault(r["timestamp_ns"], {})[r["role"]] = (hs, r["width"], r["height"], r["frame"])
    return out


def draw(im, boxes, col, scale):
    import cv2
    o = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    for b in boxes:
        cv2.rectangle(o, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), col, 3)
    return cv2.resize(o, (int(o.shape[1] * scale), int(o.shape[0] * scale)))


def main(argv=None, det=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shots")
    ap.add_argument("boxes")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sessions", nargs="*")
    ap.add_argument("--takes", nargs="*")
    ap.add_argument("--per-take", type=int, default=12, help="moments per take")
    ap.add_argument("--thr", type=float, default=0.12)
    ap.add_argument("--model", default="google/owlv2-large-patch14-ensemble")
    ap.add_argument("--device", default=None)
    ap.add_argument("--fp16", action="store_true")
    a = ap.parse_args(argv)
    import cv2
    os.makedirs(a.out, exist_ok=True)
    if det is None:
        import torch
        import teacher_probe as tp
        det = tp.Detector(a.model, a.device or ("cuda" if torch.cuda.is_available() else "cpu"), fp16=a.fp16).boxes
    a.stride, a.cameras = 1, None
    cells, sheet, usheet, records = {}, [], [], []
    n_up_read = n_up_none = 0
    for sdir, tdir, name, hands, cams, *_ in al.jobs_of(a.shots, a):
        if a.takes and not any(t in name for t in a.takes):
            continue
        session = os.path.basename(sdir.rstrip("/"))
        jl = os.path.join(a.boxes, session, name.replace("/", "_") + ".jsonl")
        roles = {n: c.get("role", "") for n, c in cams.items()}
        up = [n for n, r in roles.items() if r.startswith("upper")]
        up = [n for n in up if os.path.exists(os.path.join(tdir, f"cam{n}.raw")) or os.path.exists(os.path.join(tdir, f"cam{n}.raw.z"))]   # manifest lists them even where nothing was recorded
        slam = [n for n, r in roles.items() if r.startswith("slam")]
        if not up or not os.path.isfile(jl):
            continue
        hand = load_hands(jl)
        idx = al.read_index(tdir)
        stamps = sorted(hand)
        if not stamps:
            continue
        pick = [stamps[int(len(stamps) * (k + 0.5) / a.per_take)] for k in range(min(a.per_take, len(stamps)))]
        clips = {n: al.Clip(tdir, n) for n in up + slam if n in idx}
        times = {n: [r[1] for r in idx[n]] for n in clips}
        try:
            for t in pick:
                row, any_up, where = [], False, []
                for n in slam:
                    if n not in clips:
                        continue
                    i = nearest(times[n], t)
                    _, _, w, h, off = idx[n][i]
                    im = clips[n].frame(w, h, off)
                    role = roles[n]
                    got = hand.get(t, {}).get(role)
                    if got is None or im is None:
                        continue
                    where += [cell(b, w, h) for b in got[0]]
                    row.append(draw(im, got[0], (0, 255, 0), 0.4))
                found, urow = {}, []
                for n in up:
                    if n not in clips:
                        continue
                    i = nearest(times[n], t)
                    _, _, w, h, off = idx[n][i]
                    im = clips[n].frame(w, h, off)
                    if im is None:
                        n_up_none += 1
                        continue
                    n_up_read += 1
                    bx = det(im, a.thr)
                    found[roles[n]] = bx
                    any_up |= bool(bx)
                    row.append(draw(im, bx, (0, 220, 255), 0.64))
                    urow.append(draw(im, bx, (0, 220, 255), 0.64))
                for c in set(where):
                    k = (kind(name), c)
                    cells.setdefault(k, [0, 0])
                    cells[k][0] += 1
                    cells[k][1] += any_up
                records.append(dict(session=session, take=name, t=t, slam_cells=sorted(set(where)), upper=found))
                if row:
                    hmax = max(r.shape[0] for r in row)
                    row = [np.pad(r, ((0, hmax - r.shape[0]), (0, 0), (0, 0))) for r in row]
                    r = np.hstack(row)
                    cv2.putText(r, f"{session[9:25]} {name}", (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 0), 1)
                    sheet.append(r)
                if urow:
                    ur = np.hstack(urow)
                    cv2.putText(ur, f"{session[9:25]} {name}", (4, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 0), 1)
                    usheet.append(ur)
        finally:
            for c in clips.values():
                c.close()
        print(f"{session} {name}: {len(pick)} moments, slam nodes {slam}, upper nodes {up}, upper frames read {n_up_read}, unreadable {n_up_none}", flush=True)
    lines = ["# Upper cameras: moments where they show a hand box, by where the slam camera sees the hand", "",
             "Cell = place of the hand box centre in the slam picture (row, column of a 3 x 3 grid, row 0 = top). "
             "Share = moments with a hand box in either upper camera. Counts boxes, not correct hands.", "",
             "| Take kind | Cell (row, col) | Moments | Upper cameras show a box |", "|---|---|---|---|"]
    for (k, c), (n, u) in sorted(cells.items()):
        lines.append(f"| {k} | {c} | {n} | {u / n:.0%} |")
    with open(os.path.join(a.out, "grid.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    with open(os.path.join(a.out, "upper_probe.json"), "w") as f:
        json.dump(records, f)
    for s in range(0, len(sheet), 8):
        w = max(r.shape[1] for r in sheet[s:s + 8])
        cv2.imwrite(os.path.join(a.out, f"sheet_{s // 8:02d}.jpg"),
                    np.vstack([np.pad(r, ((0, 0), (0, w - r.shape[1]), (0, 0))) for r in sheet[s:s + 8]]), [cv2.IMWRITE_JPEG_QUALITY, 80])
    for s in range(0, len(usheet), 8):
        cv2.imwrite(os.path.join(a.out, f"upper_only_{s // 8:02d}.jpg"), np.vstack(usheet[s:s + 8]), [cv2.IMWRITE_JPEG_QUALITY, 80])
    print(f"done: {len(records)} moments, {len(sheet)} sheet rows in {a.out}")
    return 0 if records else 1


if __name__ == "__main__":
    sys.exit(main())
