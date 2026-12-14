#!/usr/bin/env python3
"""Hand-side check: how often does the tracker label a hand with the wrong side?

  side_check.py --results results.csv --gt gt.csv.gz [--radius-cm 6] [--wrist-joint 1] [--per-pose] [--offset-fit]

results.csv: bench/fht_replay output (pose_id,timestamp_ns,side,tracked,confidence,ncams, 26 joints x,y,z, head frame m).
gt.csv.gz:   convert_umetrack.py ground truth (pose_id,timestamp_ns,side, 21 landmarks x,y,z, head frame m; landmark 5 =
             wrist). Both are matched on (pose_id, timestamp_ns).

For every GT hand in every frame set the replay produced:
  correct side : the output hand on the GT side is tracked and its wrist is within --radius-cm of the GT wrist
  wrong side   : the output hand on the OTHER side is tracked and within --radius-cm of the GT wrist
                 (checked first when both sides are near, i.e. when the tracker put a hand on each side at one spot;
                 then the closer one decides)
  missed       : neither output hand is within --radius-cm (not tracked, or tracked somewhere else)
Wrist error (mm) is over the correct-side frames only. GT frames with no frame set at that timestamp (the classifier's
warm-up, dropped sets) are counted as "no set" and left out of the percentages.
The tracker's wrist joint (OpenXR joint 1) and UmeTrack's wrist landmark are not the same point, so a constant offset
adds to the error; --offset-fit prints the mean offset (output - GT) so you can judge it.
"""
import argparse, csv, gzip, math, sys
from collections import defaultdict


def read_gt(path, joint=5):
    gt = {}
    with gzip.open(path, "rt", newline="") as f:
        rd = csv.reader(f)
        next(rd)
        for row in rd:
            gt[(row[0], int(row[1]), row[2])] = tuple(float(row[3 + 3 * joint + k]) for k in range(3))
    return gt


def read_results(path, joint=1):
    res = {}
    with open(path, newline="") as f:
        rd = csv.reader(f)
        next(rd)
        for row in rd:
            if len(row) < 6 + 3 * (joint + 1):
                continue
            w = tuple(float(row[6 + 3 * joint + k]) for k in range(3)) if row[3] == "1" else None
            res[(row[0], int(row[1]), row[2])] = w
    return res


def dist(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def analyse(gt, res, radius_m):
    """-> {(pose, side): dict(n, correct, wrong, missed, no_set, err[], off[])}"""
    stats = defaultdict(lambda: dict(n=0, correct=0, wrong=0, missed=0, no_set=0, err=[], off=[]))
    for (pose, ts, side), g in gt.items():
        s = stats[(pose, side)]
        other = "right" if side == "left" else "left"
        if (pose, ts, side) not in res and (pose, ts, other) not in res:
            s["no_set"] += 1
            continue
        s["n"] += 1
        mine, theirs = res.get((pose, ts, side)), res.get((pose, ts, other))
        dm = dist(mine, g) if mine else None
        do = dist(theirs, g) if theirs else None
        ok_m = dm is not None and dm <= radius_m
        ok_o = do is not None and do <= radius_m
        if ok_m and not (ok_o and do < dm):
            s["correct"] += 1
            s["err"].append(dm * 1000)
            s["off"].append(tuple((a - b) * 1000 for a, b in zip(mine, g)))
        elif ok_o:
            s["wrong"] += 1
        else:
            s["missed"] += 1
    return stats


def pct(a, n):
    return 100.0 * a / n if n else float("nan")


def median(v):
    v = sorted(v)
    return v[len(v) // 2] if v else float("nan")


def report(stats, per_pose, offset_fit):
    def line(name, s):
        n = s["n"]
        print(f"{name:<22} frames {n:5d}  correct {pct(s['correct'], n):5.1f}%  wrong side {pct(s['wrong'], n):5.1f}%  "
              f"missed {pct(s['missed'], n):5.1f}%  wrist err median {median(s['err']):5.1f} mm "
              f"mean {sum(s['err']) / len(s['err']) if s['err'] else float('nan'):5.1f} mm  (no set: {s['no_set']})")
    tot = defaultdict(lambda: dict(n=0, correct=0, wrong=0, missed=0, no_set=0, err=[], off=[]))
    for (pose, side), s in sorted(stats.items()):
        if per_pose:
            line(f"{pose} {side}", s)
        for key in (side, "all"):
            t = tot[key]
            for k in ("n", "correct", "wrong", "missed", "no_set"):
                t[k] += s[k]
            t["err"] += s["err"]
            t["off"] += s["off"]
    for key in ("left", "right", "all"):
        if key in tot:
            line("TOTAL " + key, tot[key])
    if offset_fit:
        for key in ("left", "right"):
            o = tot[key]["off"]
            if o:
                m = [sum(p[k] for p in o) / len(o) for k in range(3)]
                print(f"mean offset (output - GT) {key}: x {m[0]:+.0f} y {m[1]:+.0f} z {m[2]:+.0f} mm")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--radius-cm", type=float, default=6.0)
    ap.add_argument("--wrist-joint", type=int, default=1, help="output joint index compared with the GT wrist (default 1)")
    ap.add_argument("--per-pose", action="store_true")
    ap.add_argument("--offset-fit", action="store_true")
    a = ap.parse_args()
    stats = analyse(read_gt(a.gt), read_results(a.results, a.wrist_joint), a.radius_cm / 100.0)
    if not stats:
        sys.exit("no GT rows")
    report(stats, a.per_pose, a.offset_fit)


if __name__ == "__main__":
    main()
