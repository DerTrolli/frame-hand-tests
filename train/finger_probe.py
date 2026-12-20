#!/usr/bin/env python3
"""Finger teacher probe: run candidate 21-point hand models on crops of hands that the hand finder already boxed.

Why: a future small finger-correction model needs a teacher for fingertips/joints on the Frame's grey fisheye pictures.
Nothing is hand-labelled at finger level, so this probe compares candidates without ground truth:
  rate     share of crops with a hand found / mean score
  jitter   mean point movement between neighbouring frames of one track (per hand size), real fingers move smoothly
  bones    spread of the finger bone lengths over a track (a rigid hand keeps them constant in 2D roughly; large = unstable)
  agree    mean point distance between two candidates on the same crop (per hand size); low = they agree on the same fingers
It also writes overlay sheets (crop + 21 points per candidate) to look at by eye. Run on the laptop (CPU) or PC.
Models are NOT in the repo: pass paths. Candidates: rtmpose (ONNX from rtmlib's release), mediapipe (hand_landmarker.task).

    python3 finger_probe.py <hand-shots root> <boxes dir> --session S --takes t1 t2 --out OUT \
        --rtmpose rtmpose-m_hand5.onnx --mediapipe hand_landmarker.task --frames 30
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
CROP = 256
FINGERS = ((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20))


def square_crop(img, box, pad=0.35, size=CROP, shift=True):
    """Square crop around a box (x0,y0,x1,y1) padded by pad, resized to size; shifted into the picture when it fits, else padded with black.
    Returns (crop, (x0, y0, side)) - points map back with x0 + p * side / size."""
    import cv2
    h, w = img.shape[:2]
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    side = max(box[2] - box[0], box[3] - box[1]) * (1 + 2 * pad)
    x0, y0 = int(round(cx - side / 2)), int(round(cy - side / 2))
    s = int(round(side))
    if shift:  # keep the square inside the picture when it fits (no black pad band); x0/y0 stay the true origin for the point mapping
        if s <= w:
            x0 = min(max(x0, 0), w - s)
        if s <= h:
            y0 = min(max(y0, 0), h - s)
    canvas = np.zeros((s, s), np.uint8)
    sx0, sy0, sx1, sy1 = max(0, x0), max(0, y0), min(w, x0 + s), min(h, y0 + s)
    if sx1 > sx0 and sy1 > sy0:
        canvas[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = img[sy0:sy1, sx0:sx1]
    return cv2.resize(canvas, (size, size), interpolation=cv2.INTER_AREA), (x0, y0, s)


class RTMPose:
    """RTMPose-m hand (21 points, 256x256 SimCC, ONNX). Output simcc_x/simcc_y, split ratio 2."""
    name = "rtmpose"

    def __init__(self, path):
        import onnxruntime as ort
        self.s = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
        self.inp = self.s.get_inputs()[0].name

    def __call__(self, crop):
        x = np.repeat(crop[..., None], 3, 2).astype(np.float32)
        x = (x - np.array([123.675, 116.28, 103.53], np.float32)) / np.array([58.395, 57.12, 57.375], np.float32)
        sx, sy = self.s.run(None, {self.inp: x.transpose(2, 0, 1)[None]})
        sx, sy = sx[0], sy[0]
        px, py = sx.argmax(1) / 2.0, sy.argmax(1) / 2.0
        sc = np.minimum(sx.max(1), sy.max(1))
        return np.stack([px, py], 1), float(np.mean(sc))


class MediaPipe:
    name = "mediapipe"

    def __init__(self, path):
        import autolabel
        self.mp, self.lm = autolabel.landmarker(path, 0.2)

    def __call__(self, crop):
        import cv2
        rgb = cv2.cvtColor(crop, cv2.COLOR_GRAY2RGB)
        r = self.lm.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb))
        if not r.hand_landmarks:
            return None, 0.0
        pts = np.array([[p.x * crop.shape[1], p.y * crop.shape[0]] for p in r.hand_landmarks[0]], np.float32)
        return pts, float(r.handedness[0][0].score)


def bone_lengths(pts):
    return np.array([np.linalg.norm(pts[f[i + 1]] - pts[f[i]]) for f in FINGERS for i in range(3)])


def metrics(per_cand):
    """per_cand: {name: [ (track_id, frame, pts or None, score) ... ]} -> summary numbers (see module doc)."""
    out = {}
    for name, rows in per_cand.items():
        found = [r for r in rows if r[2] is not None]
        jit, spread, bytrack = [], [], {}
        for r in found:
            bytrack.setdefault(r[0], []).append(r)
        for tr in bytrack.values():
            tr.sort(key=lambda r: r[1])
            for a, b in zip(tr, tr[1:]):
                if b[1] - a[1] <= 6:
                    jit.append(float(np.mean(np.linalg.norm(a[2] - b[2], axis=1))) / CROP)
            if len(tr) >= 3:
                bl = np.stack([bone_lengths(r[2]) for r in tr])
                spread.append(float(np.mean(bl.std(0) / (bl.mean(0) + 1e-6))))
        out[name] = dict(crops=len(rows), found=round(len(found) / max(1, len(rows)), 3),
                         score=round(float(np.mean([r[3] for r in found])), 3) if found else 0.0,
                         jitter=round(float(np.mean(jit)), 4) if jit else None,
                         bone_spread=round(float(np.mean(spread)), 3) if spread else None)
    names = sorted(per_cand)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            d = []
            for ra, rb in zip(per_cand[a], per_cand[b]):
                if ra[2] is not None and rb[2] is not None:
                    d.append(float(np.mean(np.linalg.norm(ra[2] - rb[2], axis=1))) / CROP)
            out[f"agree_{a}_{b}"] = dict(both=len(d), mean_dist=round(float(np.mean(d)), 4) if d else None,
                                         pct50_90_99=[round(float(v), 4) for v in np.percentile(d, [50, 90, 99])] if d else None,
                                         share_over_5pct=round(float(np.mean(np.array(d) > 0.05)), 3) if d else None)
    return out


def sheet(crops, per_cand, path, cols=6):
    import cv2
    cols_c = {"rtmpose": (0, 255, 0), "mediapipe": (0, 160, 255), "wilor": (255, 80, 80)}
    tiles = []
    for k, c in enumerate(crops):
        t = cv2.cvtColor(c, cv2.COLOR_GRAY2BGR)
        for name, rows in per_cand.items():
            pts = rows[k][2]
            if pts is None:
                continue
            for f in FINGERS:
                chain = [0] + list(f)
                for a, b in zip(chain, chain[1:]):
                    cv2.line(t, tuple(int(v) for v in pts[a]), tuple(int(v) for v in pts[b]), cols_c.get(name, (255, 255, 0)), 1)
        tiles.append(t)
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    rows_ = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    cv2.imwrite(path, np.vstack(rows_))


def save_points(per, crops, path):
    """points.npz for the picker: crops (N,256,256) uint8, tid/frame, and per candidate pts (N,21,2) (nan where not found)."""
    d = dict(crops=np.stack(crops), tid=np.array([r[0] for r in next(iter(per.values()))]), frame=np.array([r[1] for r in next(iter(per.values()))]))
    for k, rows in per.items():
        d["score_" + k] = np.array([r[3] for r in rows], np.float32)
        d["pts_" + k] = np.stack([r[2] if r[2] is not None else np.full((21, 2), np.nan, np.float32) for r in rows]).astype(np.float32)
    np.savez_compressed(path, **d)


class Rot180:
    """Wrap an estimator: feed the crop turned 180 degrees, turn the points back (fingers-down hands become fingers-up)."""

    def __init__(self, est):
        self.est, self.name = est, est.name

    def __call__(self, crop):
        pts, sc = self.est(crop[::-1, ::-1].copy())
        return (None if pts is None else np.array([CROP - 1, CROP - 1], np.float32) - pts), sc


def run(estimators, items, out=None):
    """items: [(track_id, frame, crop)]; estimators: list of callables with .name."""
    per = {e.name: [] for e in estimators}
    for tid, fr, crop in items:
        for e in estimators:
            pts, sc = e(crop)
            per[e.name].append((tid, fr, pts, sc))
    m = metrics(per)
    if out:
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "metrics.json"), "w") as f:
            json.dump(m, f, indent=1)
        save_points(per, [c for _, _, c in items], os.path.join(out, "points.npz"))
        sheet([c for _, _, c in items][:48], {k: v[:48] for k, v in per.items()}, os.path.join(out, "sheet.jpg"))
    return m, per


def all_takes(boxes, session):
    """Take names that have a box file for the session (name = file name without .jsonl)."""
    d = os.path.join(boxes, session)
    return sorted(n[:-6] for n in os.listdir(d) if n.endswith(".jsonl") and not n.startswith("rejected_"))  # rejected takes live in <S>/rejected/


TRANSIENT = {4, 5, 11, 104, 107, 110, 112, 113, 116}   # EINTR EIO EAGAIN ECONNRESET ENOTCONN ETIMEDOUT EHOSTDOWN EHOSTUNREACH ESTALE (NAS hiccups)


def retry_io(fn, tries=6, base=2.0, cap=120.0, sleep=None):
    """fn() with backoff on OSError (NAS 'Host is down'): waits base, 2*base ... up to cap seconds, raises the last error."""
    import time
    sleep = sleep or time.sleep
    for i in range(tries):
        try:
            return fn()
        except OSError as e:
            if i == tries - 1 or e.errno not in TRANSIENT:  # a missing file is not a hiccup
                raise
            sleep(min(cap, base * 2 ** i))


def take_dir(root, session, take):
    """<root>/<session>/<take>, or <root>/<day>/<session>/<take> (NAS layout recordings/<day>/<session>/<take>)."""
    import glob
    d = os.path.join(root, session, take)
    if os.path.isdir(d):
        return d
    hits = sorted(glob.glob(os.path.join(glob.escape(root), "*", glob.escape(session), glob.escape(take))))
    if not hits:
        raise FileNotFoundError(f"{session}/{take} not under {root}")
    return hits[0]


def collect(root, boxes, session, takes, frames, cam="slam", geom=False, keep=None, box_scale=1.0):
    """keep(record, box_dict, seconds_from_take_start, picture) -> bool drops boxes (bystander spans, TV content test, ...). box_scale > 1 widens every
    box about its centre (takes whose boxes sit tight on the fingers).
    [(track_id, frame, crop)]; with geom=True [(track_id, frame, crop, dict(img, box, side, x0, y0, s))] for full-picture models."""
    import autolabel as al
    items = []
    for take in takes:
        tdir = take_dir(root, session, take)
        rows = retry_io(lambda: al.read_index(tdir))
        recs = {}
        bp = os.path.join(boxes, session, take.replace("/", "_") + ".jsonl")
        for line in retry_io(lambda: open(bp).read().splitlines()):
            r = json.loads(line)
            recs.setdefault(r["node"], []).append(r)
        t0 = min((r["timestamp_ns"] for rl in recs.values() for r in rl), default=0)  # all cameras share the take's first time stamp
        for node, rl in recs.items():
            clip = retry_io(lambda: al.Clip(tdir, node))
            holder = [clip]

            def read(seq, holder=holder, tdir=tdir, node=node):
                try:
                    return holder[0].frame(seq[2], seq[3], seq[4])
                except OSError:  # stale file handle after a NAS drop: reopen, the caller retries
                    try:
                        holder[0].close()
                    except OSError:
                        pass
                    holder[0] = al.Clip(tdir, node)
                    raise
            hands = [r for r in rl if any(d["role"] == "hand" for d in r["boxes"])]
            # contiguous run from the middle of the take (neighbouring frames, so jitter can be measured)
            mid = max(0, len(hands) // 2 - frames // 2)
            for r in hands[mid:mid + frames]:
                seq = rows[str(node)][r["frame"]]
                img = retry_io(lambda: read(seq))
                if img is None:
                    continue
                for d in r["boxes"]:
                    if d["role"] == "hand" and (keep is None or keep(r, d, (r["timestamp_ns"] - t0) / 1e9, img)):
                        box = d["box"]
                        if box_scale != 1.0:
                            cx, cy, hw, hh = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, (box[2] - box[0]) / 2 * box_scale, (box[3] - box[1]) / 2 * box_scale
                            box = [max(0, cx - hw), max(0, cy - hh), min(img.shape[1], cx + hw), min(img.shape[0], cy + hh)]
                        crop, (x0, y0, side) = square_crop(img, box)
                        it = (f"{take}:{node}:{d['track']}", r["frame"], crop)
                        if geom:
                            it += (dict(img=img, box=box, side=d.get("side"), x0=x0, y0=y0, s=side, role=r["role"], node=node, tdir=tdir),)
                        items.append(it)
            holder[0].close()
    return items


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("boxes")
    ap.add_argument("--session", required=True)
    ap.add_argument("--takes", nargs="*", help="default: every take of the session that has a box file")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rtmpose")
    ap.add_argument("--mediapipe")
    ap.add_argument("--frames", type=int, default=30)
    ap.add_argument("--rot180", action="store_true", help="feed crops turned 180 degrees")
    a = ap.parse_args(argv)
    est = []
    if a.rtmpose:
        est.append(RTMPose(a.rtmpose))
    if a.mediapipe:
        est.append(MediaPipe(a.mediapipe))
    if a.rot180:
        est = [Rot180(e) for e in est]
    items = collect(a.root, a.boxes, a.session, a.takes or all_takes(a.boxes, a.session), a.frames)
    m, _ = run(est, items, a.out)
    print(json.dumps(m, indent=1))


if __name__ == "__main__":
    main()
