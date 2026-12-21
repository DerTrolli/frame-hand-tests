#!/usr/bin/env python3
"""Do finger labels survive compression? Compares two wilor_label.py output dirs made from the SAME boxes on the SAME takes:
REF (raw or lossless frames) and TEST (decoded AV1 / H.264 frames). Rows are matched by (session, take, node, track, frame).

    python finger_codec_compare.py REF_OUT TEST_OUT [--json out.json]

Per teacher (wilor, rtm) and over all 21 points / fingertips only (points 4,8,12,16,20), the shift between the two label sets is given
as a fraction of the crop side (x = same unit as `dist` in the label files, so it can be read next to the teacher-vs-teacher gap):
mean, p50, p90, p99. Also: share of crops whose tier changes (keep/weak/drop), share of REF "keep" crops still "keep", and the same
numbers split by REF tier. Nothing is deleted or written next to the inputs."""
import argparse
import glob
import json
import os

import numpy as np

TIPS = [4, 8, 12, 16, 20]
KEY = ("session", "take", "node", "track", "frame")


def load(out):
    rows = {}
    for p in sorted(glob.glob(os.path.join(out, "*", "*.jsonl"))):
        for line in open(p):
            r = json.loads(line)
            rows[tuple(r[k] for k in KEY)] = r
    return rows


def pct(a, q):
    return float(np.percentile(a, q)) if len(a) else None


def stats(v):
    v = np.asarray(v, float)
    return dict(n=int(len(v)), mean=float(v.mean()) if len(v) else None, p50=pct(v, 50), p90=pct(v, 90), p99=pct(v, 99))


def compare(ref, test):
    keys = sorted(set(ref) & set(test))
    res = dict(ref_rows=len(ref), test_rows=len(test), matched=len(keys))
    d = {"wilor": [], "rtm": []}
    dt = {"wilor": [], "rtm": []}
    tiers = []
    for k in keys:
        a, b = ref[k], test[k]
        for m in d:
            diff = np.linalg.norm(np.array(a[m], float) - np.array(b[m], float), axis=1) / a["s"]
            d[m].append(float(diff.mean()))
            dt[m].append(float(diff[TIPS].mean()))
        tiers.append((a["tier"], b["tier"]))
    res["shift_all_points"] = {m: stats(v) for m, v in d.items()}
    res["shift_fingertips"] = {m: stats(v) for m, v in dt.items()}
    if tiers:
        res["tier_changed"] = sum(a != b for a, b in tiers) / len(tiers)
        keep = [b for a, b in tiers if a == "keep"]
        res["keep_still_keep"] = sum(b == "keep" for b in keep) / len(keep) if keep else None
        res["keep_became_drop"] = sum(b == "drop" for b in keep) / len(keep) if keep else None
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ref")
    ap.add_argument("test")
    ap.add_argument("--json")
    ap.add_argument("--by-session", action="store_true", help="also print the comparison per session")
    a = ap.parse_args(argv)
    ref, test = load(a.ref), load(a.test)
    res = compare(ref, test)
    if a.by_session:
        res["by_session"] = {}
        for sess in sorted({k[0] for k in ref}):
            res["by_session"][sess] = compare({k: v for k, v in ref.items() if k[0] == sess}, {k: v for k, v in test.items() if k[0] == sess})
    print(json.dumps(res, indent=1))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res, f, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
