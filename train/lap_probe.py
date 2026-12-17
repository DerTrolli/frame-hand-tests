#!/usr/bin/env python3
"""Can the teacher find hands in the lap? Tries candidate fixes on lap takes. PC + GPU only, reads recordings, changes nothing.

Variants (each runs OWLv2-large asked for "a photo of a human hand"):
  full      whole picture, threshold 0.12 (what labelling uses today)
  low       whole picture, threshold 0.04
  clahe     whole picture after local contrast boost, threshold 0.04
  tiles     the lower part of the picture cut into overlapping tiles, each tile enlarged by the model, threshold 0.04
  tiles_c   tiles after the contrast boost
Boxes are mapped back to picture coordinates. Output: <out>/lap_probe.json (every box, per frame and variant),
<out>/stats.md (per take: dark/contrast numbers of the lap area, share of frames with a box per variant, with
and without a time filter) and <out>/sheet_NN.jpg (one row per frame, one panel per variant, lower part only).
The sheets are for a person to judge: a box count says nothing about whether the box is a hand.

    python3 lap_probe.py /var/home/trolli/hand-shots --out /var/home/trolli/hand-lap-probe --sessions 150408 151302 --takes lap
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al
import owl_label as ol

VARIANTS = ["full", "low", "clahe", "tiles", "tiles_c"]
LOW = 0.04


def contrast(img, clip=3.0, grid=8):
    import cv2
    return cv2.createCLAHE(clipLimit=clip, tileGridSize=(grid, grid)).apply(img)


def tile_boxes(h, w, n=2, overlap=0.25):
    """n x n tiles over the whole picture, overlapping. The lap sits at the picture rim (the lower cameras are fish-eye
    and turned about 45 degrees), so tiles must cover the top too."""
    tw, th = int(w / (n - (n - 1) * overlap)), int(h / (n - (n - 1) * overlap))
    sx, sy = int(tw * (1 - overlap)), int(th * (1 - overlap))
    xs = [w - tw if i == n - 1 else i * sx for i in range(n)]
    ys = [h - th if j == n - 1 else j * sy for j in range(n)]
    return [(x, y, x + tw, y + th) for y in ys for x in xs]


def run_tiles(img, det, thr, tiles):
    out = []
    for x0, y0, x1, y1 in tiles:
        for b in det(img[y0:y1, x0:x1], thr):
            out.append([b[0] + x0, b[1] + y0, b[2] + x0, b[3] + y0, b[4]])
    return ol.clean_keep(out)


def variants(img, det):
    h, w = img.shape
    tiles = tile_boxes(h, w)
    c = contrast(img)
    return {
        "full": [b for b in det(img, 0.12)],
        "low": det(img, LOW),
        "clahe": det(c, LOW),
        "tiles": run_tiles(img, det, LOW, tiles),
        "tiles_c": run_tiles(c, det, LOW, tiles),
    }


def lap_numbers(img, top=0.55):
    h = img.shape[0]
    lap = img[int(h * top):]
    return dict(mean=round(float(lap.mean()), 1), std=round(float(lap.std()), 1), dark=round(float((lap < 25).mean()), 3))


def filtered_share(per_frame, n):
    """Share of frames that still hold a box after the time filter of the labeller (track present in >= 15% of frames)."""
    tr = ol.link([[b for b in fr] for fr in per_frame])
    keep = [t for t in tr if len(t) / max(1, n) >= 0.15]
    have = {t for tr_ in keep for t, _ in tr_}
    return round(len(have) / max(1, n), 3), len(keep)


def sheet_row(img, found, text, h_top=0.0, side=360):
    import cv2
    o = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    h, w = img.shape
    panels = []
    for name in VARIANTS:
        p = o.copy()
        for x0, y0, x1, y1, s in found[name]:
            cv2.rectangle(p, (int(x0), int(y0)), (int(x1), int(y1)), (0, 255, 0), 3)
            cv2.putText(p, f"{s:.2f}", (int(x0), max(20, int(y0) - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 0), 2)
        p = p[int(h * h_top):]
        p = cv2.resize(p, (side, int(side * p.shape[0] / w)))
        cv2.putText(p, name, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        panels.append(p)
    row = np.hstack(panels)
    cv2.putText(row, text, (4, row.shape[0] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 0), 1)
    return row


def main(argv=None, det=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sessions", nargs="*")
    ap.add_argument("--takes", nargs="*", default=["lap"], help="only takes whose name contains one of these")
    ap.add_argument("--cameras", nargs="*", default=["slam"])
    ap.add_argument("--frames", type=int, default=30, help="frames per take and camera, evenly spread")
    ap.add_argument("--sheet-frames", type=int, default=4, help="frames per take and camera on the sheets")
    ap.add_argument("--top", type=float, default=0.0, help="sheets show the picture from this height down (0 = whole picture)")
    ap.add_argument("--model", default="google/owlv2-large-patch14-ensemble")
    ap.add_argument("--device", default=None)
    a = ap.parse_args(argv)
    import cv2
    os.makedirs(a.out, exist_ok=True)
    a.stride = 1
    jobs = [j for j in al.jobs_of(a.root, a) if any(t in j[2] for t in a.takes)]
    if not jobs:
        print("no lap takes found", file=sys.stderr)
        return 1
    if det is None:
        import torch
        import teacher_probe as tp
        d = tp.Detector(a.model, a.device or ("cuda" if torch.cuda.is_available() else "cpu"))
        det = d.boxes
    results, rows, sheet = [], [], []
    for n, (sdir, tdir, name, hands, cams, *_ ) in enumerate(jobs, 1):
        session = os.path.basename(sdir.rstrip("/"))
        for node, idx in sorted(al.read_index(tdir).items()):
            role = cams.get(node, {}).get("role", "") or f"node{node}"
            if a.cameras and not any(role.startswith(c) for c in a.cameras):
                continue
            clip = al.Clip(tdir, node)
            try:
                frames = al.pick_frames(idx, clip, max(1, len(idx) // a.frames))[:a.frames]
            finally:
                clip.close()
            if not frames:
                continue
            per = {v: [] for v in VARIANTS}
            nums = []
            for k, (i, im) in enumerate(frames):
                found = variants(im, det)
                nums.append(lap_numbers(im))
                for v in VARIANTS:
                    per[v].append(found[v])
                results.append(dict(session=session, take=name, role=role, frame=i, found=found))
                if k in {int(len(frames) * (q + 0.5) / a.sheet_frames) for q in range(a.sheet_frames)}:
                    sheet.append(sheet_row(im, found, f"{session[9:]} {name} {role} #{i}", h_top=a.top))
            row = dict(session=session, take=name, role=role, frames=len(frames),
                       mean=round(float(np.mean([x["mean"] for x in nums])), 1), std=round(float(np.mean([x["std"] for x in nums])), 1),
                       dark=round(float(np.mean([x["dark"] for x in nums])), 3))
            for v in VARIANTS:
                row[v] = round(sum(bool(f) for f in per[v]) / len(frames), 2)
                row[v + "_t"] = filtered_share(per[v], len(frames))[0]
            rows.append(row)
            print(f"[{n}/{len(jobs)}] {session} {name} {role}: " + " ".join(f"{v}={row[v]}/{row[v + '_t']}" for v in VARIANTS), flush=True)
    with open(os.path.join(a.out, "lap_probe.json"), "w") as f:
        json.dump(dict(rows=rows, results=results), f)
    head = "| Session | Take | Camera | Lap mean | Lap std | Dark share | " + " | ".join(f"{v} (any / time-filtered)" for v in VARIANTS) + " |"
    lines = ["# Lap probe: share of frames with a box", "", "Counts boxes, not correct hands: judge on the sheets.", "", head,
             "|" + "---|" * (6 + len(VARIANTS))]
    for r in rows:
        lines.append(f"| {r['session']} | {r['take']} | {r['role']} | {r['mean']} | {r['std']} | {r['dark']} | "
                     + " | ".join(f"{r[v]:.0%} / {r[v + '_t']:.0%}" for v in VARIANTS) + " |")
    with open(os.path.join(a.out, "stats.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    per_sheet = 6
    for s in range(0, len(sheet), per_sheet):
        cv2.imwrite(os.path.join(a.out, f"sheet_{s // per_sheet:02d}.jpg"), np.vstack(sheet[s:s + per_sheet]), [cv2.IMWRITE_JPEG_QUALITY, 80])
    print(f"done: {len(rows)} take-cameras, {len(sheet)} sheet rows in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
