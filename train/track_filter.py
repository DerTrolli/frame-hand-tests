"""Time filter v2 for owl_label's detections: stable under small changes of the pictures (codec) and of the frame spacing. Candidate, default OFF.

Why a v2 (docs/RELABEL-ON-ARCHIVE.md section 12): the detector finds hands equally often on raw and compressed pictures, but link+choose keeps a different box:
  - two overlapping boxes on one hand (hand, hand+wrist) survive NMS; tiny score changes decide which one a track follows  -> fuse()
  - IoU-only, score-ordered greedy linking breaks when the hand moves more than about its width between analysed frames, or two hands cross -> link2()
fuse(): boxes that overlap (IoU >= iou, or one inside the other by >= contain) become ONE box (score-weighted mean of the coordinates, score = best member).
link2(): constant-velocity prediction, gap counted in ORIGINAL frames, matches by distance of the predicted centre in box widths, assigned in order of cost over ALL pairs
(not in the order of the scores), so the result does not depend on which box happens to score highest.
Both are plain numpy-free functions on lists, boxes are [x0, y0, x1, y1, score]."""
import math


def iou(a, b):
    ix0, iy0, ix1, iy1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def inside(a, b):
    """share of the SMALLER box that lies inside the other"""
    ix0, iy0, ix1, iy1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return inter / small if small > 0 else 0.0


def fuse(boxes, iou_thr=0.3, contain=0.8):
    out = []
    for b in sorted(boxes, key=lambda b: -b[4]):
        for cl in out:
            if iou(b, cl["best"]) >= iou_thr or inside(b, cl["best"]) >= contain:
                cl["m"].append(b)
                break
        else:
            out.append(dict(best=b, m=[b]))
    res = []
    for cl in out:
        w = sum(m[4] for m in cl["m"]) or 1.0
        res.append([sum(m[k] * m[4] for m in cl["m"]) / w for k in range(4)] + [cl["best"][4]])
    return res


def _c(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _w(b):
    return max(1e-6, (b[2] - b[0] + b[3] - b[1]) / 2)


def link2(frames, idx, max_gap_frames=9, gate=1.5, size_ratio=2.0, motion=True):
    """frames: boxes per analysed frame (time order), idx: original frame numbers. Returns tracks [(position, box)] like owl_label.link."""
    tracks, vel = [], []                                   # vel: centre velocity per original frame
    for t, boxes in enumerate(frames):
        pairs = []
        for k, tr in enumerate(tracks):
            lt, lb = tr[-1]
            age = idx[t] - idx[lt]
            if age <= 0 or age > max_gap_frames:
                continue
            cx, cy = _c(lb)
            if motion:
                cx, cy = cx + vel[k][0] * age, cy + vel[k][1] * age
            for j, b in enumerate(boxes):
                bx, by = _c(b)
                d = math.hypot(bx - cx, by - cy) / ((_w(lb) + _w(b)) / 2)
                ratio = max(_w(b) / _w(lb), _w(lb) / _w(b)) ** 2
                if d <= gate * (1 + 0.15 * age / 3) and ratio <= size_ratio:
                    pairs.append((d - 0.05 * b[4], k, j))
        used_t, used_b = set(), set()
        for _, k, j in sorted(pairs):
            if k in used_t or j in used_b:
                continue
            used_t.add(k); used_b.add(j)
            lt, lb = tracks[k][-1]
            age = idx[t] - idx[lt]
            if motion:
                (x0, y0), (x1, y1) = _c(lb), _c(boxes[j])
                v = ((x1 - x0) / age, (y1 - y0) / age)
                vel[k] = tuple(0.5 * a + 0.5 * b for a, b in zip(vel[k], v))     # smoothed
            tracks[k].append((t, boxes[j]))
        for j, b in enumerate(boxes):
            if j not in used_b:
                tracks.append([(t, b)]); vel.append((0.0, 0.0))
    return tracks


def perframe(raw, want, s_hi, iou_thr=0.3):
    """No time filter at all. Per frame: fuse overlapping boxes, take the `want` strongest that do not overlap each other; the frame is LABELLED only if there are `want` of
    them and the weakest has score >= s_hi, otherwise it gets no hand box (finder.py prepare leaves a frame without its hand out of the training set). A frame's label then depends
    on that frame's detections only, so a small change of the pictures can only move a frame across the threshold, never re-route a whole take."""
    out = []
    for boxes in raw:
        sel = []
        for b in sorted(fuse(boxes), key=lambda b: -b[4]):
            if all(iou(b, c) < iou_thr for c in sel):
                sel.append(b)
            if len(sel) == want:
                break
        out.append([b[:4] for b in sel] if want and len(sel) == want and sel[-1][4] >= s_hi else [])
    return out
