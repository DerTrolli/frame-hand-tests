#!/usr/bin/env python3
"""Single-crop "is there a hand, and where?" check images for cheap vision agents.

Three kinds, all cut from teacher raw boxes of a take (owl_label jsonl) and the raw clips:
  pos  raw box score >= 0.5      (calibration: agent should say yes, centre cell should match the box centre)
  low  0.12 <= score < 0.35      (the real question)
  neg  random crop of a frame with no raw box >= 0.05 (calibration; may hide a missed hand, so a "yes" is shown to a human)
Each image is a square crop (1.6x the box, or 40% of the picture for neg) resized to 320 px with a faint 3x3 grid; the agent
names the grid cell (1-9, row by row) holding the hand centre. manifest.json (private) keeps truth; never give it to the agent.
Test-set sessions: pilot only, nothing from here may feed training.
"""
import argparse
import json
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
SIZE = 320


def cell_of(cx, cy, X, Y, s):
    c = min(2, max(0, int(3 * (cx - X) / s))); r = min(2, max(0, int(3 * (cy - Y) / s)))
    return r * 3 + c + 1


def square(box, w, h, grow=1.6):
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    s = int(min(max(max(box[2] - box[0], box[3] - box[1]) * grow, 96), min(w, h)))
    return int(min(max(cx - s / 2, 0), w - s)), int(min(max(cy - s / 2, 0), h - s)), s


def kind_of(score):
    return "pos" if score >= 0.5 else "low" if 0.12 <= score < 0.35 else None


def main(argv=None):
    import cv2
    import autolabel as al
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("shots"); p.add_argument("boxes"); p.add_argument("--session", nargs="*"); p.add_argument("--out", required=True)
    p.add_argument("--per-kind", type=int, default=40); p.add_argument("--seed", type=int, default=1)
    a = p.parse_args(argv)
    rng = random.Random(a.seed)
    pool = {"pos": [], "low": [], "neg": []}
    for session in sorted(os.listdir(a.boxes)):
        if a.session and not any(s in session for s in a.session):
            continue
        sd = os.path.join(a.boxes, session)
        if not os.path.isdir(sd):
            continue
        for fn in sorted(f for f in os.listdir(sd) if f.endswith(".jsonl")):
            for line in open(os.path.join(sd, fn)):
                r = json.loads(line)
                tops = [b[4] for b in r["raw"]]
                for b in r["raw"]:
                    k = kind_of(b[4])
                    if k:
                        pool[k].append((session, fn[:-6], r, b))
                if not tops or max(tops) < 0.05:
                    pool["neg"].append((session, fn[:-6], r, None))
    os.makedirs(a.out, exist_ok=True)
    manifest, n = [], 0
    for kind, items in pool.items():
        rng.shuffle(items)
        for session, take, r, b in items[:a.per_kind]:
            sdir = os.path.join(a.shots, session)
            tdir = next((os.path.join(sdir, c) for c in (take, take.replace("_", "/", 1))
                         if os.path.isfile(os.path.join(sdir, c, "frames.csv"))), None)
            if not tdir:
                continue
            w, h = r["width"], r["height"]
            if b is not None:
                X, Y, s = square(b, w, h)
            else:
                s = int(0.4 * min(w, h)); X = rng.randint(0, w - s); Y = rng.randint(0, h - s)
            _, _, fw, fh, off = al.read_index(tdir)[str(r["node"])][r["frame"]]
            clip = al.Clip(tdir, r["node"]); im = clip.frame(fw, fh, off); clip.close()
            t = cv2.resize(im[Y:Y + s, X:X + s], (SIZE, SIZE), interpolation=cv2.INTER_AREA)
            for g in (1, 2):
                cv2.line(t, (g * SIZE // 3, 0), (g * SIZE // 3, SIZE), 255, 1); cv2.line(t, (0, g * SIZE // 3), (SIZE, g * SIZE // 3), 255, 1)
            for c in range(9):
                cv2.putText(t, str(c + 1), ((c % 3) * SIZE // 3 + 4, (c // 3) * SIZE // 3 + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 255, 1)
            cid = f"k{n:04d}"; n += 1
            cv2.imwrite(os.path.join(a.out, cid + ".jpg"), t, [cv2.IMWRITE_JPEG_QUALITY, 88])
            truth = dict(id=cid, kind=kind, session=session, take=take, node=r["node"], frame=r["frame"], crop=[X, Y, s])
            if b is not None:
                truth.update(score=round(b[4], 3), cell=cell_of((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, X, Y, s))
            manifest.append(truth)
    rng.shuffle(manifest)
    json.dump(manifest, open(os.path.join(a.out, "manifest.json"), "w"), indent=1)
    print(len(manifest), "check images in", a.out)


if __name__ == "__main__":
    main()
