#!/usr/bin/env python3
"""Replay the OLD and candidate time filters on STORED detections ('raw' of every row), judge them by STABILITY, and export pictures for a check by eye. Read-only; pictures go to --out only.

    python3 filter_v2_replay.py diag   C=BOXES R2=BOXES R3=BOXES P=BOXES [--min-cover 0.15]
    python3 filter_v2_replay.py eye    R3=BOXES --raw RAW_ROOT --variant fuse_motion --out DIR [--n 40]
    python3 filter_v2_replay.py score  DIR/judge.tsv

Arms as in ablation_eval.py (C old labels, R2 raw at C's frames, R3 raw at the archive frames, P archive pictures; same flags). Variants: old, fuse, motion, fuse_motion, perframe (train/track_filter.py).
diag prints (1) WHAT differs: for the OLD filter, P vs R3 (compression), the best overlap between the kept boxes of the two arms where both have one: <0.1 = another object,
0.1-0.7 = same place, other extent, >= 0.7 = same; and how often the strongest RAW box is the same in both arms (is the detector itself stable?).
(2) per variant the STABILITY rule, fixed before the numbers: S1 compression = filter(P.raw) vs filter(R3.raw), S2 spacing = filter(R3.raw) vs filter(R2.raw) on the common frames;
a variant passes when, in every class (fast, crossed, lap), mean union_agree >= 0.90 and mean |all-hands share diff| <= 0.05 for BOTH. Agreement with the old labels (C) is printed for
information only: it is not proof of being right.
eye: about --n frames (14 fast, 14 crossed, rest lap; at most 3 per take and camera; seed 1) where old filter and --variant disagree on the SAME raw detections; sheets of 4 pictures,
old boxes ORANGE (A), new boxes GREEN (B), numbered; judge.tsv gets one row per picture: write A, B, both or neither into the last column (which box is ON A HAND).
score: the new filter passes the eye check if, of the judged pictures, B-or-both >= 90% AND B-or-both >= A-or-both. Pictures stay in --out (a private folder), never in git."""
import argparse
import collections
import glob
import json
import os
import random
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "train"))
sys.path.insert(0, HERE)
import ablation_eval as ae  # noqa: E402
import compare_labels as cl  # noqa: E402
import owl_label as ol  # noqa: E402
import track_filter as tf  # noqa: E402

CLASSES = ae.CLASSES


def load(folder):
    rows, want, takes = {}, {}, {}
    for f in sorted(glob.glob(os.path.join(folder, "*", "*.jsonl"))):
        ses, stem = os.path.basename(os.path.dirname(f)), os.path.basename(f)[:-6]
        for line in open(f):
            r = json.loads(line)
            rows.setdefault((ses, stem, r["role"]), []).append((r["frame"], r["node"], r.get("raw", []),
                                                                [d["box"] for d in r["boxes"] if d["role"] == "hand"], [d["score"] for d in r["boxes"] if d["role"] == "hand"]))
    try:
        for r in json.load(open(os.path.join(folder, "summary.json"))):
            want[(r["session"], r["take"].replace("/", "_"))] = len(r.get("hands") or {})
            takes[(r["session"], r["take"].replace("/", "_"))] = r["take"]
    except (OSError, ValueError):
        pass
    for v in rows.values():
        v.sort(key=lambda x: x[0])
    return rows, want, takes


def run_filter(rows, want, variant, min_cover, s_hi=0.0):
    """key -> {frame: (hand boxes, raw)} as ablation_eval's arms"""
    out = {}
    for key, seq in rows.items():
        w = want.get(key[:2], 0)
        idx = [x[0] for x in seq]
        raw = [x[2] for x in seq]
        if variant == "perframe":
            kept = tf.perframe(raw, w, s_hi)
            out[key] = {f: (kept[t], raw[t]) for t, f in enumerate(idx)}
            continue
        if variant == "old":
            tracks = ol.link(raw)
        else:
            fr = [tf.fuse(b) for b in raw] if "fuse" in variant else raw
            tracks = tf.link2(fr, idx, motion="motion" in variant) if "motion" in variant else ol.link(fr)
        hand, _ = ol.choose(tracks, len(seq), w, min_cover) if w else ([], [])
        kept = [[] for _ in seq]
        for tr in hand:
            for t, b in tr:
                kept[t].append(b[:4])
        out[key] = {f: (kept[t], raw[t]) for t, f in enumerate(idx)}
    return out


def as_arm(rows):
    return {k: {f: (hands, raw) for f, _, raw, hands, _s in v} for k, v in rows.items()}


def class_table(A, B, wa, wb, x, y, ref=False):
    rows, skipped = ae.pair_rows(A, B, wa, wb, 20)
    ok = True
    for cls, rx in CLASSES.items():
        rs = [r for r in rows if re.search(rx, r["key"][0] + "/" + r["key"][1])]
        if not rs:
            print(f"    {x} vs {y} {cls}: NO DATA"); ok = False; continue
        ag = sum(r["agree"] for r in rs) / len(rs); dd = sum(abs(r["all_a"] - r["all_b"]) for r in rs) / len(rs)
        good = ag >= 0.90 and dd <= 0.05; ok &= good
        print(f"    {x} vs {y} {cls}: {len(rs)} rows, union_agree {ag:.3f}, |share diff| {dd:.3f} -> {'PASS' if good else 'FAIL'}")
    return ok


def diag(a):
    arms = {}
    for s in a.arms:
        k, v = s.split("=", 1); arms[k] = load(v)
    P, R3, R2 = (arms[k] for k in ("P", "R3", "R2"))
    scope = {k[:2] for k in P[0]}
    # (1) what differs, old filter, P vs R3
    oP, oR3 = run_filter(P[0], P[1], "old", a.min_cover), run_filter(R3[0], R3[1], "old", a.min_cover)
    hist, top_same, top_n = collections.Counter(), 0, 0
    for key in oP:
        if key not in oR3:
            continue
        for f in set(oP[key]) & set(oR3[key]):
            ha, hb = oP[key][f][0], oR3[key][f][0]
            if ha and hb:
                best = max(tf.iou(x, y) for x in ha for y in hb)
                hist["<0.1 other object" if best < 0.1 else "0.1-0.7 same place, other extent" if best < 0.7 else ">=0.7 same"] += 1
            ra, rb = oP[key][f][1], oR3[key][f][1]
            if ra and rb:
                top_n += 1; top_same += tf.iou(max(ra, key=lambda b: b[4]), max(rb, key=lambda b: b[4])) >= 0.7
    print("OLD filter, compression (P vs R3), frames where both kept a hand box:", dict(hist))
    print(f"strongest RAW box the same (IoU >= 0.7) in P and R3: {top_same}/{top_n} frames = {top_same / max(1, top_n):.3f}")
    # (2) variants
    verdict = []
    # per-frame variant: threshold FIXED by this rule before the numbers = the 10th percentile of the scores of the hand boxes the OLD filter kept on the raw arm R3
    sc = sorted(x for seq in R3[0].values() for *_, scs in seq for x in scs)
    s_hi = sc[len(sc) // 10] if sc else 0.0
    print(f"per-frame threshold s_hi = {s_hi:.3f} (10th percentile of {len(sc)} kept hand-box scores of R3)")
    for v in ("old", "fuse", "motion", "fuse_motion", "perframe"):
        fP, fR3, fR2 = (run_filter(x[0], x[1], v, a.min_cover, s_hi) for x in (P, R3, R2))
        share = lambda arm: sum(bool(h) for k in arm for h, _ in arm[k].values()) / max(1, sum(len(arm[k]) for k in arm))
        print(f"\n== variant {v}   (frames with a hand box: P {share(fP):.2f}, R3 {share(fR3):.2f}, R2 {share(fR2):.2f})")
        s1 = class_table(fP, fR3, P[1], R3[1], "P", "R3")
        s2 = class_table(fR3, fR2, R3[1], R2[1], "R3", "R2")
        if "C" in arms:
            Cc = {k: v_ for k, v_ in as_arm(arms["C"][0]).items() if k[:2] in scope}
            print("  (information only, old labels as reference)")
            class_table(fR2, Cc, R2[1], arms["C"][1], "R2", "C")
        verdict.append(f"{v}: compression {'PASS' if s1 else 'FAIL'}, spacing {'PASS' if s2 else 'FAIL'}")
    print("\nSTABILITY: " + "; ".join(verdict))
    return 0


def eye(a):
    import cv2
    import autolabel as al
    k, v = a.arms[0].split("=", 1)
    rows, want, takes = load(v)
    old, new = run_filter(rows, want, "old", a.min_cover), run_filter(rows, want, a.variant, a.min_cover)
    cand = collections.defaultdict(list)
    for key in rows:
        for f, node, _, _, _s in rows[key]:
            ha, hb = old[key][f][0], new[key][f][0]
            if (ha or hb) and (cl.match(ha, hb) < max(len(ha), len(hb))):
                cls = next((c for c, rx in CLASSES.items() if re.search(rx, key[0] + "/" + key[1])), None)
                if cls and want.get(key[:2]):
                    cand[(cls, key)].append((f, node, ha, hb))
    rnd = random.Random(1)
    quota = {"fast": a.n * 14 // 40, "crossed": a.n * 14 // 40}
    quota["lap"] = a.n - quota["fast"] - quota["crossed"]
    pick = []
    for cls in ("fast", "crossed", "lap"):
        keys = sorted(k for c, k in cand if c == cls)
        pool = []
        for key in keys:
            fr = cand[(cls, key)]; rnd.shuffle(fr); pool += [(key,) + x for x in fr[:3]]
        rnd.shuffle(pool); pick += [(cls,) + p for p in pool[:quota[cls]]]
    os.makedirs(a.out, exist_ok=True)
    judge = open(os.path.join(a.out, "judge.tsv"), "w"); judge.write("id\tclass\tsession\ttake\trole\tframe\twhich_box_is_on_a_hand(A|B|both|neither)\n")
    tiles = []
    for n, (cls, key, f, node, ha, hb) in enumerate(pick, 1):
        take = takes.get(key[:2], key[1]); tdir = os.path.join(a.raw, key[0], take)
        rws = al.read_index(tdir)[str(node)]; clip = al.Clip(tdir, node)
        try:
            _, _, w, h, off = rws[f]; im = clip.frame(w, h, off)
        finally:
            clip.close()
        if im is None:
            continue
        o = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
        for boxes, col, th in ((ha, (0, 160, 255), 4), (hb, (0, 255, 0), 2)):
            for b in boxes:
                cv2.rectangle(o, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), col, th)
        o = cv2.resize(o, (640, int(640 * h / w))); cv2.putText(o, f"#{n} A=orange B=green", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        tiles.append(o); judge.write(f"{n}\t{cls}\t{key[0]}\t{key[1]}\t{key[2]}\t{f}\t\n")
        if len(tiles) == 4 or n == len(pick):
            hh = max(t.shape[0] for t in tiles)
            tiles = [cv2.copyMakeBorder(t, 0, hh - t.shape[0], 0, 0, cv2.BORDER_CONSTANT) for t in tiles] + [np.zeros((hh, 640, 3), np.uint8)] * (4 - len(tiles))
            cv2.imwrite(os.path.join(a.out, f"sheet_{(n - 1) // 4 + 1:02d}.jpg"), cv2.vconcat([cv2.hconcat(tiles[:2]), cv2.hconcat(tiles[2:])]), [cv2.IMWRITE_JPEG_QUALITY, 85])
            tiles = []
    judge.close()
    print(f"{len(pick)} pictures chosen where old and {a.variant} disagree (candidates per class: " + ", ".join(f"{c}: {sum(len(v) for (cc, k), v in cand.items() if cc == c)}" for c in CLASSES) + f"); sheets and judge.tsv in {a.out}")
    return 0


def score(a):
    cnt = collections.Counter()
    for line in list(open(a.arms[0]))[1:]:
        v = line.rstrip("\n").split("\t")[-1].strip().lower()
        if v in ("a", "b", "both", "neither"):
            cnt[v] += 1
    n = sum(cnt.values())
    if not n:
        print("no judged pictures"); return 1
    new, old = (cnt["b"] + cnt["both"]) / n, (cnt["a"] + cnt["both"]) / n
    ok = new >= 0.90 and new >= old
    print(f"judged {n}: A only {cnt['a']}, B only {cnt['b']}, both {cnt['both']}, neither {cnt['neither']}; new filter box on a hand {new:.2f}, old {old:.2f}")
    print("EYE CHECK " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["diag", "eye", "score"]); ap.add_argument("arms", nargs="*")
    ap.add_argument("--min-cover", type=float, default=0.15); ap.add_argument("--raw"); ap.add_argument("--variant", default="fuse_motion")
    ap.add_argument("--out", default="eyecheck"); ap.add_argument("--n", type=int, default=40)
    a = ap.parse_args(argv)
    return dict(diag=diag, eye=eye, score=score)[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
