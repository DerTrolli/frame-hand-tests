#!/usr/bin/env python3
"""Hand boxes that sit on a lit TV screen (Dec 19 living-room sessions: a movie plays in view, with actors).

The TV moves with the head (a small bright rectangle, 4-6% of the picture, anywhere in the lower half), so no fixed region
works. Two content tests per box instead, on the full-resolution grey picture:
  sat   : (OFF by default since Dec 20, see --frac) more than --frac of the box's pixels are above --sat (default 235). A lit screen saturates, a hand
          in IR is mid-grey.
  blob  : the box centre lies inside a bright connected blob (grey > --bright 200, 1-8% of the picture, roughly
          rectangular, filled) that is NOT the window. The window is a static bright blob; --window X0 Y0 X1 Y1
          (fractions of the picture, per camera role, defaults below) marks where it is, blobs centred there are not TV.
A box that fails either test is dropped for that frame: no hand label, which means unknown, never "no hand".

  tv_filter.py SHOTS BOXES --sessions 20261219 [--every 4] [--out report.json]       dry run: prints what would be dropped
Functions for other tools: tv_blobs(gray, window), box_on_tv(gray, box, blobs). Nothing is changed or deleted."""
import argparse
import json
import os
import sys

# Takes to leave out of finger work whole (a TV face/actor inside the hand box, seen on full-resolution dumps, Dec 20): the filter
# cannot find them, so they are listed. _2 has not been looked at, so it is left out with _1 until somebody does.
SKIP_TAKES = {"20261219_143536_A_p1_livingroom_g10_sweep": ("both_sweep_beyond_1", "both_sweep_beyond_2")}

WINDOW = {"slam_left": (0.60, 0.05, 0.92, 0.50)}      # measured on Dec 19 overlays (centre 0.67-0.85 x, 0.17-0.35 y); right camera: none seen


def tv_blobs(gray, window=None, bright=200, min_area=0.01, max_area=0.08, min_fill=0.55):
    """Bright rectangular blobs as (x0, y0, x1, y1) pixels, without the ones centred inside `window` (fractions)."""
    import cv2
    import numpy as np
    h, w = gray.shape
    m = (gray > bright).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, y, bw, bh, a = (int(v) for v in st[i])
        if not (min_area * w * h <= a <= max_area * w * h and 0.4 < bw / bh < 3.5 and a / (bw * bh) >= min_fill):
            continue
        cx, cy = (x + bw / 2) / w, (y + bh / 2) / h
        if window and window[0] <= cx <= window[2] and window[1] <= cy <= window[3]:
            continue
        out.append((x, y, x + bw, y + bh))
    return out


def sat_frac(gray, box, sat=235):
    """Share of the box's pixels above `sat`."""
    h, w = gray.shape
    x0, y0, x1, y1 = (max(0, int(box[0])), max(0, int(box[1])), min(w, int(box[2])), min(h, int(box[3])))
    return float((gray[y0:y1, x0:x1] > sat).mean()) if x1 > x0 and y1 > y0 else 0.0


def box_on_tv(gray, box, blobs, sat=235, frac=1.0):
    """'sat', 'blob' or None for one box (x0, y0, x1, y1 in pixels)."""
    h, w = gray.shape
    x0, y0, x1, y1 = (max(0, int(box[0])), max(0, int(box[1])), min(w, int(box[2])), min(h, int(box[3])))
    if x1 <= x0 or y1 <= y0:
        return None
    if float((gray[y0:y1, x0:x1] > sat).mean()) > frac:
        return "sat"
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in blobs):
        return "blob"
    return None


def dump(out, session, take, ln, im, box, why, blobs):
    """One picture per dropped box for looking at: the whole frame (half size) with the box in white and the blobs in grey,
    next to a 3x zoom of the box with its surroundings. Pictures show rooms: project files only, never git."""
    import cv2
    import numpy as np
    os.makedirs(out, exist_ok=True)
    h, w = im.shape
    full = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    for b in blobs:
        cv2.rectangle(full, (b[0], b[1]), (b[2], b[3]), (255, 160, 0), 2)
    x0, y0, x1, y1 = (int(v) for v in box)
    cv2.rectangle(full, (x0, y0), (x1, y1), (0, 0, 255), 3)
    mx, my = (x1 - x0) // 2 + 10, (y1 - y0) // 2 + 10
    crop = cv2.cvtColor(im[max(0, y0 - my):min(h, y1 + my), max(0, x0 - mx):min(w, x1 + mx)], cv2.COLOR_GRAY2BGR)
    crop = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    full = cv2.resize(full, (int(crop.shape[0] * w / h), crop.shape[0]) if crop.shape[0] < 900 else (w // 2, h // 2))
    ph = max(full.shape[0], crop.shape[0])
    pad = lambda a: np.pad(a, ((0, ph - a.shape[0]), (0, 0), (0, 0)))
    cv2.imwrite(os.path.join(out, f"{session[-20:]}_{take}_{ln['role']}_{ln['frame']:05d}_{why}{int(100 * sat_frac(im, box))}.jpg"), np.hstack([pad(full), pad(crop)]), [cv2.IMWRITE_JPEG_QUALITY, 85])


def dry_run(a):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import autolabel as al
    report, tot = {}, dict(boxes=0, sat=0, blob=0)
    for s in sorted(os.listdir(a.boxes)):
        if not any(t in s for t in a.sessions) or "_bench" in s or not os.path.isdir(os.path.join(a.boxes, s)):
            continue
        for fn in sorted(os.listdir(os.path.join(a.boxes, s))):
            if not fn.endswith(".jsonl"):
                continue
            take = fn[:-6]
            if a.takes and not any(t in take for t in a.takes):
                continue
            tdir = os.path.join(a.shots, s, take)
            if not os.path.isfile(os.path.join(tdir, "frames.csv")):
                continue
            idx, clips, c = al.read_index(tdir), {}, dict(boxes=0, sat=0, blob=0)
            try:
                with open(os.path.join(a.boxes, s, fn)) as f:
                    for k, raw in enumerate(f):
                        if k % a.every:
                            continue
                        ln = json.loads(raw)
                        hands = [d for d in ln.get("boxes", []) if d.get("role") == "hand"]
                        if not hands:
                            continue
                        node = ln["node"]
                        if node not in clips:
                            clips[node] = al.Clip(tdir, node)
                        _, _, w, h, off = idx[node][ln["frame"]]
                        im = clips[node].frame(w, h, off)
                        if im is None:
                            continue
                        blobs = tv_blobs(im, WINDOW.get(ln["role"]))
                        for d in hands:
                            c["boxes"] += 1
                            why = box_on_tv(im, d["box"], blobs, a.sat, a.frac)
                            if why:
                                c[why] += 1
                                c.setdefault("fracs", []).append(round(sat_frac(im, d["box"], a.sat), 2))
                                if a.dump and c["sat"] + c["blob"] <= a.dump_max:
                                    dump(a.dump, s, take, ln, im, d["box"], why, blobs)
            finally:
                for cl in clips.values():
                    cl.close()
            report.setdefault(s, {})[take] = c
            for k2 in tot:
                tot[k2] += c[k2]
            if c.get("fracs"):
                print(f"  {take}: sat shares of the dropped boxes {sorted(c['fracs'])}", flush=True)
            if c["sat"] + c["blob"]:
                print(f"{s} {take}: {c['sat']} sat + {c['blob']} blob of {c['boxes']} hand boxes would be dropped", flush=True)
    print(f"total (every {a.every}th frame): {tot['boxes']} hand boxes, {tot['sat']} sat, {tot['blob']} blob")
    if a.out:
        with open(a.out, "w") as f:
            json.dump(dict(total=tot, sessions=report, sat=a.sat, frac=a.frac, every=a.every), f, indent=1)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shots")
    ap.add_argument("boxes")
    ap.add_argument("--sessions", nargs="+", required=True, help="session name contains one of these (benchmark sessions are always skipped)")
    ap.add_argument("--every", type=int, default=4, help="look at every n-th labelled frame")
    ap.add_argument("--sat", type=int, default=235)
    ap.add_argument("--frac", type=float, default=1.0, help="saturation rule: drop boxes with more than this share of pixels above --sat. Default 1.0 = OFF: calibrated Dec 20 on Dec 19 frames, real hands in front of the screen and a TV face both have 15-35%% white, the rule cannot tell them apart")
    ap.add_argument("--out", help="json report")
    ap.add_argument("--dump", help="folder for one picture per dropped box (whole frame + 3x zoom), up to --dump-max per take")
    ap.add_argument("--dump-max", type=int, default=12)
    ap.add_argument("--takes", nargs="*", help="only takes whose name contains one of these")
    return dry_run(ap.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
