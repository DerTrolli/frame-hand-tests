#!/usr/bin/env python3
"""Do two labelling runs agree? Compares the kept hand boxes of two owl_label output folders, take by take.
Use it before changing the labeller's speed settings (stride, --fp16): the faster run must keep the same hands.

    python3 compare_labels.py BOXES_A BOXES_B [--session TEXT]

Per take and camera: share of frames with any hand boxed and with all hands boxed (the summary.md 'labelled' column is the latter) of each run, and on the frames both runs analysed and
both labelled: how many boxes match (IoU >= 0.7, best pairing). Frames only one run analysed are ignored.
"""
import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al


def load(folder, session):
    out = {}
    for f in sorted(glob.glob(os.path.join(folder, "*", "*.jsonl"))):
        sess, take = os.path.basename(os.path.dirname(f)), os.path.basename(f)[:-6]
        if session and session not in sess:
            continue
        for line in open(f):
            r = json.loads(line)
            hands = [d["box"] for d in r["boxes"] if d["role"] == "hand"]
            out.setdefault((sess, take, r["role"]), {})[r["frame"]] = hands
    return out


def match(a, b, thr=0.7):
    """Boxes of a that have an unused box of b with IoU >= thr (greedy by IoU)."""
    pairs = sorted(((al.iou(x, y), i, j) for i, x in enumerate(a) for j, y in enumerate(b)), reverse=True)
    ui, uj, n = set(), set(), 0
    for v, i, j in pairs:
        if v >= thr and i not in ui and j not in uj:
            ui.add(i), uj.add(j)
            n += 1
    return n


def compare(A, B):
    rows = []
    for key in sorted(set(A) & set(B)):
        fa, fb = A[key], B[key]
        common = sorted(set(fa) & set(fb))
        both = [t for t in common if fa[t] and fb[t]]
        boxes = sum(max(len(fa[t]), len(fb[t])) for t in both)
        hit = sum(match(fa[t], fb[t]) for t in both)
        most = max([len(v) for v in list(fa.values()) + list(fb.values())] or [0])
        rows.append(dict(key=key, share_a=sum(bool(v) for v in fa.values()) / max(1, len(fa)),
                         share_b=sum(bool(v) for v in fb.values()) / max(1, len(fb)),
                         all_a=sum(len(v) >= most > 0 for v in fa.values()) / max(1, len(fa)),
                         all_b=sum(len(v) >= most > 0 for v in fb.values()) / max(1, len(fb)),
                         common=len(common), both=len(both), agree=hit / boxes if boxes else float("nan")))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--session")
    a = ap.parse_args(argv)
    rows = compare(load(a.a, a.session), load(a.b, a.session))
    for r in rows:
        print(f"{r['key'][0][9:30]} {r['key'][1]} {r['key'][2]}: any hand boxed A {r['share_a']:.0%} B {r['share_b']:.0%}, all hands boxed A {r['all_a']:.0%} B {r['all_b']:.0%}, "
              f"{r['common']} common frames, {r['both']} labelled in both, boxes matching {r['agree']:.1%}")
    ok = [r["agree"] for r in rows if r["agree"] == r["agree"]]
    if ok:
        print(f"mean box agreement {sum(ok) / len(ok):.1%} over {len(ok)} take-cameras")
    return 0


if __name__ == "__main__":
    sys.exit(main())
