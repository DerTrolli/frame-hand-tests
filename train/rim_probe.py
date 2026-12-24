#!/usr/bin/env python3
"""Does the teacher (OWLv2) find hands at the fish-eye rim if the rim is unwrapped and enlarged? PC + GPU only, reads recordings.

Variants per frame (hands asked as "a photo of a human hand"):
  full    whole picture, threshold 0.12 (what labelling uses)
  low     whole picture, threshold 0.04
  polar   the outer ring of the fish-eye circle unwrapped to a strip (radius horizontal, angle vertical, 2x), cut into
          overlapping square tiles; boxes come back as the point at the box centre mapped to the picture
Output: <out>/rim_probe.json, <out>/stats.md (share of frames with a rim detection per variant) and <out>/sheet_NN.jpg:
per frame the raw picture with markers (green full, blue low, red polar centres) next to the strip piece with the
polar boxes. Counts say nothing about correctness: judge the sheets by eye.

    python3 rim_probe.py /var/home/trolli/hand-shots --out /var/home/trolli/hand-rim-probe \
        --sessions 20261218_211651 20261218_212040 --takes both_hang hands_up --frames 12
"""
import argparse
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al
import owl_label as ol

RING_FROM = 0.55          # ring starts at this share of the circle radius
SCALE = 2.0               # enlargement of the ring (both directions)


def circle(h, w):
    """Fish-eye circle: centre of the picture, radius a bit under half the short side (checked on the Dec 18 frames by eye)."""
    return w / 2.0, h / 2.0, 0.48 * min(h, w)


def unwrap(img, cx, cy, radius):
    """Ring RING_FROM..1 of the circle as a strip: x = radius, y = angle. Returns (strip, info for mapping back)."""
    import cv2
    wid = int(round(radius * SCALE))
    hei = int(round(2 * math.pi * radius * SCALE))
    polar = cv2.warpPolar(img, (wid, hei), (cx, cy), radius, cv2.WARP_POLAR_LINEAR | cv2.INTER_LINEAR)
    x0 = int(RING_FROM * wid)
    return polar[:, x0:], dict(x0=x0, wid=wid, hei=hei, cx=cx, cy=cy, radius=radius)


def strip_tiles(strip_h, strip_w, overlap=0.25):
    """Square tiles along the angle axis, wrapping around: list of (y0, y1) with y1 possibly > strip_h (wraps)."""
    s = strip_w
    step = max(1, int(s * (1 - overlap)))
    return [(y, y + s) for y in range(0, strip_h, step)]


def tile_pixels(strip, y0, y1):
    h = strip.shape[0]
    if y1 <= h:
        return strip[y0:y1]
    return np.vstack([strip[y0:], strip[:y1 - h]])


def back(u, v, info):
    """Point (u, v) in the strip (columns from the ring start, rows = angle) -> (x, y) in the picture."""
    rho = (u + info["x0"]) / info["wid"] * info["radius"]
    phi = (v % info["hei"]) / info["hei"] * 2 * math.pi
    return info["cx"] + rho * math.cos(phi), info["cy"] + rho * math.sin(phi)


def polar_boxes(img, det, thr):
    cx, cy, r = circle(*img.shape[:2])
    strip, info = unwrap(img, cx, cy, r)
    out = []
    for y0, y1 in strip_tiles(strip.shape[0], strip.shape[1]):
        tile = tile_pixels(strip, y0, y1)
        for b in det(tile, thr):
            u, v = (b[0] + b[2]) / 2, y0 + (b[1] + b[3]) / 2
            x, y = back(u, v, info)
            out.append([x, y, b[4], (b[2] - b[0]) / SCALE, (b[3] - b[1]) / SCALE])   # centre x, y, score, box size in picture px
    keep = []
    for o in sorted(out, key=lambda o: -o[2]):                      # a hand cut by a tile edge shows twice: merge near centres
        if all(math.hypot(o[0] - k[0], o[1] - k[1]) > 0.5 * max(o[3], o[4], k[3], k[4]) for k in keep):
            keep.append(o)
    return keep


def on_rim(x, y, h, w):
    cx, cy, r = circle(h, w)
    return math.hypot(x - cx, y - cy) >= RING_FROM * r


def main(argv=None, det=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sessions", nargs="*")
    ap.add_argument("--takes", nargs="*", default=["both_hang"])
    ap.add_argument("--cameras", nargs="*", default=["slam"])
    ap.add_argument("--frames", type=int, default=12, help="frames per take and camera, evenly spread")
    ap.add_argument("--model", default="google/owlv2-large-patch14-ensemble")
    ap.add_argument("--device", default=None)
    a = ap.parse_args(argv)
    import cv2
    os.makedirs(a.out, exist_ok=True)
    a.stride = 1
    jobs = [j for j in al.jobs_of(a.root, a) if any(t in j[2] for t in a.takes)]
    if not jobs:
        print("no takes found", file=sys.stderr)
        return 1
    if det is None:
        import torch
        import teacher_probe as tp
        det = tp.Detector(a.model, a.device or ("cuda" if torch.cuda.is_available() else "cpu")).boxes
    results, rows, sheet = [], [], []
    for n, (sdir, tdir, name, hands, cams, *_) in enumerate(jobs, 1):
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
            share = dict(full=0, low=0, polar=0)
            for i, im in frames:
                h, w = im.shape[:2]
                full = [b for b in det(im, 0.12) if on_rim((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, h, w)]
                low = [b for b in det(im, 0.04) if on_rim((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, h, w)]
                pol = polar_boxes(im, det, 0.04)
                for v, f in (("full", full), ("low", low), ("polar", pol)):
                    share[v] += bool(f)
                results.append(dict(session=session, take=name, role=role, frame=i, full=full, low=low, polar=pol))
                o = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
                for b in full:
                    cv2.rectangle(o, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (0, 200, 0), 3)
                for b in low:
                    cv2.rectangle(o, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (255, 120, 0), 2)
                for p in pol:
                    cv2.circle(o, (int(p[0]), int(p[1])), int(max(12, max(p[3], p[4]) / 2)), (0, 0, 255), 3)
                cx, cy, r = circle(h, w)
                cv2.circle(o, (int(cx), int(cy)), int(RING_FROM * r), (90, 90, 90), 1)
                cv2.putText(o, f"{session[9:]} {name} {role} #{i}", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
                sheet.append(cv2.resize(o, (520, int(520 * h / w))))
            rows.append(dict(session=session, take=name, role=role, frames=len(frames), **{k: round(v / max(1, len(frames)), 2) for k, v in share.items()}))
            print(f"[{n}/{len(jobs)}] {session} {name} {role}: " + " ".join(f"{k}={v}/{len(frames)}" for k, v in share.items()), flush=True)
    with open(os.path.join(a.out, "rim_probe.json"), "w") as f:
        json.dump(dict(rows=rows, results=results), f)
    lines = ["# Rim probe: share of frames with a detection on the rim ring", "",
             "Counts detections, not correct hands: judge on the sheets (green = full, blue = low threshold, red circles = unwrapped ring).", "",
             "| Session | Take | Camera | Frames | full | low | polar |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['session']} | {r['take']} | {r['role']} | {r['frames']} | {r['full']:.0%} | {r['low']:.0%} | {r['polar']:.0%} |")
    with open(os.path.join(a.out, "stats.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    for s in range(0, len(sheet), 6):
        grp = sheet[s:s + 6]
        while len(grp) % 3:
            grp.append(np.zeros_like(grp[0]))
        rows3 = [np.hstack(grp[k:k + 3]) for k in range(0, len(grp), 3)]
        cv2.imwrite(os.path.join(a.out, f"sheet_{s // 6:02d}.jpg"), np.vstack(rows3), [cv2.IMWRITE_JPEG_QUALITY, 80])
    print(f"done: {len(rows)} take-cameras, {len(sheet)} frames in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
