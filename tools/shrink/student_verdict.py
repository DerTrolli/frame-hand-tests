#!/usr/bin/env python3
"""Applies the rule fixed BEFORE the student run (docs/STABILITY-TEST.md, step 2) to the test-room score files of the students.

    python3 student_verdict.py bench-full2-r4_third_twin_ema_student_s1.json bench-full2-..._s2.json
Rule: every student f1 >= 0.878, every student false boxes <= 500, and the f1 of the students within 3.0 points of each other, all at each run's OWN checkpoint threshold
(chosen on the check set). The scores at 0.4 and 0.5 (files *-thr.json next to each) are printed beside it as diagnosis and never decide. Two seeds: a pass is 'candidate'."""
import json
import os
import sys

F1_MIN, FALSE_MAX, SPREAD_MAX = 0.878, 500, 0.030


def verdict(rows):
    """rows = [(f1, false_boxes)] -> (passed, [reasons])"""
    why = []
    if any(f < F1_MIN for f, _ in rows):
        why.append(f"f1 below {F1_MIN}: " + ", ".join(f"{f:.4f}" for f, _ in rows))
    if any(b > FALSE_MAX for _, b in rows):
        why.append(f"false boxes above {FALSE_MAX}: " + ", ".join(str(b) for _, b in rows))
    spread = max(f for f, _ in rows) - min(f for f, _ in rows)
    if spread > SPREAD_MAX + 1e-9:
        why.append(f"f1 spread {spread * 100:.1f} points above {SPREAD_MAX * 100:.1f}")
    return not why, why


def main(argv=None):
    files = sys.argv[1:] if argv is None else argv
    rows = []
    for f in files:
        d = json.load(open(f))["all"]
        rows.append((d["f1"], d["fp"]))
        print(f"{os.path.basename(f)}: own threshold {json.load(open(f))['threshold']}: f1 {d['f1']}, finds {d['recall']}, false boxes {d['fp']}, empty alarms {d['empty_alarm']}/{d['empty_frames']}")
        tj = f[:-5] + "-thr.json"
        if os.path.isfile(tj):
            for t, g in json.load(open(tj)).get("by_threshold", {}).items():
                print(f"   diagnosis at {t}: f1 {g['f1']}, finds {g['recall']}, false boxes {g['fp']}, empty alarms {g['empty_alarm']}")
    ok, why = verdict(rows)
    print("STUDENT RULE: " + ("PASS (candidate, 2 seeds)" if ok else "FAIL: " + "; ".join(why)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
