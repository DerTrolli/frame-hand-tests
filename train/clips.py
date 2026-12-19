#!/usr/bin/env python3
"""Cut short hand clips (contact sheets) from teacher boxes, for cheap vision-agent labelling.

Reads <boxes>/<session>/*.jsonl (owl_label output) and the session's raw clips. For each box track it takes
windows of N frames (every STEP-th labelled frame, so movement shows), crops the union of the boxes with a margin,
and writes ONE jpeg per clip: N tiles in a grid, numbered. Plus manifest.json (teacher side/role/score per clip).
Images are private recordings: keep the output out of git (zip name poses-private-*.zip).

    python3 clips.py ~/hand-shots ~/hand-boxes-bench --session bench --out ~/clips-bench --count 250
"""
import argparse
import json
import os
import random
import re
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

TILE = 192


def windows(frames, n=6, step=3, hop=None):
    """frames: sorted labelled-frame ids of one track. Returns lists of n ids, `step` labelled frames apart, hop apart."""
    hop = hop or n * step
    out = []
    for s in range(0, len(frames) - (n - 1) * step, hop):
        out.append([frames[s + k * step] for k in range(n)])
    return out


def crop_box(boxes, w, h, margin=0.35):
    """One square crop (x0, y0, side) covering all boxes plus margin, kept inside the picture."""
    x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
    x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)
    side = max(x1 - x0, y1 - y0) * (1 + 2 * margin)
    side = int(min(max(side, 64), min(w, h)))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    X = int(min(max(cx - side / 2, 0), w - side))
    Y = int(min(max(cy - side / 2, 0), h - side))
    return X, Y, side


def tracks_of(jsonl, floor=0.2):
    """(node, camera, role, track) -> {frame: (box, score, side, w, h)} from one take's jsonl.
    Uses the kept boxes; when a take has none (free-play takes are labelled with hands = none) it links the raw
    teacher boxes above `floor` by overlap into tracks (role "raw", side None)."""
    import owl_label as ol
    rows = [json.loads(line) for line in open(jsonl)]
    out = {}
    for r in rows:
        for d in r["boxes"]:
            key = (r["node"], r["role"], d["role"], d["track"])
            out.setdefault(key, {})[r["frame"]] = (d["box"], d["score"], d.get("side"), r["width"], r["height"])
    if out:
        return out
    for node in sorted({r["node"] for r in rows}):
        rs = [r for r in rows if r["node"] == node]
        raw = [[b for b in r["raw"] if b[4] >= floor] for r in rs]
        for k, tr in enumerate(ol.link(raw, min_iou=0.15, max_gap=8)):
            for t, b in tr:
                r = rs[t]
                out.setdefault((node, r["role"], "raw", k), {})[r["frame"]] = (b[:4], b[4], None, r["width"], r["height"])
    return out


def build(a):
    import cv2
    import autolabel as al
    cands = []
    for session in sorted(os.listdir(a.boxes)):
        if a.session and not any(s in session for s in a.session):
            continue
        sdir = os.path.join(a.shots, session)
        if not os.path.isdir(sdir):
            continue
        for fn in sorted(os.listdir(os.path.join(a.boxes, session))):
            if not fn.endswith(".jsonl"):
                continue
            take = fn[:-6]
            if a.takes and not re.search(a.takes, take):
                continue
            for key, fr in tracks_of(os.path.join(a.boxes, session, fn)).items():
                ws = windows(sorted(fr), a.n, a.step, a.hop)
                random.Random(a.seed).shuffle(ws)
                for win in ws[:a.per_track]:
                    cands.append((session, take, key, win, fr))
    random.Random(a.seed).shuffle(cands)
    cands = cands[:a.count]
    if a.like:
        # re-cut the clips of an earlier manifest (same take/camera/track and first frame), possibly denser
        old = {m["id"]: m for m in json.load(open(a.like))}
        cands = []
        for m in old.values():
            if a.ids and m["id"] not in a.ids:
                continue
            fn = os.path.join(a.boxes, m["session"], m["take"] + ".jsonl")
            fr = tracks_of(fn).get((m["node"], m["camera"], m["teacher_role"], m["track"]), {})
            ids = sorted(f for f in fr if f >= m["frames"][0])[:a.n * a.step]
            win = ids[::a.step][:a.n]
            if len(win) == a.n:
                cands.append((m["session"], m["take"], (m["node"], m["camera"], m["teacher_role"], m["track"]), win, fr))
    os.makedirs(a.out, exist_ok=True)
    manifest = []
    for session, take, key, win, fr in sorted(cands, key=lambda c: c[:2]):
        tdir = None
        sdir = os.path.join(a.shots, session)
        for cand in (take, take.replace("_", "/", 1)):
            if os.path.isfile(os.path.join(sdir, cand, "frames.csv")):
                tdir = os.path.join(sdir, cand)
                break
        if tdir is None:
            continue
        rows = al.read_index(tdir)[str(key[0])]
        clip = al.Clip(tdir, key[0])
        w, h = fr[win[0]][3], fr[win[0]][4]
        X, Y, s = crop_box([fr[i][0] for i in win], w, h)
        tiles = []
        for k, i in enumerate(win):
            _, _, fw, fh, off = rows[i]
            im = clip.frame(fw, fh, off)
            t = cv2.resize(im[Y:Y + s, X:X + s], (TILE, TILE), interpolation=cv2.INTER_AREA)
            if a.rotate:
                t = cv2.rotate(t, cv2.ROTATE_180)
            cv2.putText(t, str(k + 1), (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 255, 2)
            tiles.append(t)
        clip.close()
        cols = 4 if len(tiles) > 6 else 3
        grid = np.vstack([np.hstack(tiles[r:r + cols]) for r in range(0, len(tiles), cols)])
        cid = f"c{len(manifest):04d}"
        cv2.imwrite(os.path.join(a.out, cid + ".jpg"), grid, [cv2.IMWRITE_JPEG_QUALITY, 85])
        sc = [fr[i][1] for i in win]
        manifest.append(dict(id=cid, session=session, take=take, node=key[0], camera=key[1], teacher_role=key[2],
                             teacher_side=fr[win[0]][2], track=key[3], frames=win, score_mean=round(float(np.mean(sc)), 3),
                             score_min=round(float(min(sc)), 3), crop=[X, Y, s]))
    with open(os.path.join(a.out, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1)
    print(f"{len(manifest)} clips in {a.out}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("shots"); p.add_argument("boxes")
    p.add_argument("--session", nargs="*"); p.add_argument("--out", required=True)
    p.add_argument("--count", type=int, default=250); p.add_argument("--n", type=int, default=6)
    p.add_argument("--step", type=int, default=2, help="labelled frames between tiles")
    p.add_argument("--takes", help="regex on the take name (scripted takes: fist_back, pinch, point ...)")
    p.add_argument("--rotate", action="store_true", help="turn tiles 180 deg (lower cameras are mounted turned)")
    p.add_argument("--like", help="manifest.json of an earlier cut: re-cut those clips"); p.add_argument("--ids", nargs="*")
    p.add_argument("--hop", type=int, default=4); p.add_argument("--per-track", type=int, default=4); p.add_argument("--seed", type=int, default=1)
    build(p.parse_args(argv))


if __name__ == "__main__":
    main()
