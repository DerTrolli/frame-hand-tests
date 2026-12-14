#!/usr/bin/env python3
"""Scores a Phase 0 bench session (record_poses.py --set phase0) replayed by fht_replay.
    python3 phase0_score.py --session DIR --results results.csv [--results other.csv ...] [--md out.md]
Per pose: how often each expected hand was tracked, frames with a hand on the wrong side, hands where none was up,
palm direction against the label, the longest gap of a hand that should stay tracked, and pickup time of a joining
hand. Summary: left/right detection, side accuracy, two-hand rate, palm/back flips (the menu false-fire driver)."""
import argparse
import csv
import gzip
import json
import math
import os
import statistics as st

J = {"wrist": 1, "index_prox": 7, "little_prox": 22, "palm": 0}


def read(path):
    op = gzip.open if path.endswith(".gz") else open
    out = {}
    with op(path, "rt") as f:
        rd = csv.reader(f)
        next(rd)
        for r in rd:
            pid, t, side, tracked = r[0], int(r[1]), r[2], r[3] == "1"
            pts = [float(x) for x in r[6:6 + 78]] if tracked else None
            out.setdefault(pid, {}).setdefault(t, {})[side] = pts
    return out


def P(pts, k):
    return pts[3 * k:3 * k + 3]


def palm_faces(side, pts):
    w, i, l, c = P(pts, J["wrist"]), P(pts, J["index_prox"]), P(pts, J["little_prox"]), P(pts, J["palm"])
    u = [i[k] - w[k] for k in range(3)]
    v = [l[k] - w[k] for k in range(3)]
    n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    if side == "left":
        n = [-x for x in n]  # mirrored skeleton
    to_eye = [-x for x in c]  # head frame: eyes at the origin
    d = sum(n[k] * to_eye[k] for k in range(3))
    return d > 0


def score(manifest, res):
    rows, summ = [], {"left_det": [], "right_det": [], "side_ok": [], "both": [], "flip": [], "pickup": [], "fp": []}
    for p in manifest["poses"]:
        ex = p.get("extra", {})
        hands = ex.get("hands", {})
        frames = res.get(p["id"], {})
        ts = sorted(frames)
        if not ts:
            rows.append(dict(id=p["id"], note="no frames"))
            continue
        row = dict(id=p["id"], n=len(ts))
        for s in ("left", "right"):
            tr = [frames[t].get(s) is not None for t in ts]
            row[s] = sum(tr) / len(ts)
            if s in hands:
                summ[f"{s}_det"].append(row[s])
                # longest gap while the hand should stay up (not the hand that is moving in and out)
                if ex.get("motion") not in ("refind", "join") or ex.get("moving") not in (s, "both") and ex.get("first", s) == s:
                    gap = run = 0
                    prev = ts[0]
                    for t, k in zip(ts, tr):
                        if not k:
                            run += t - prev
                            gap = max(gap, run)
                        else:
                            run = 0
                        prev = t
                    row[f"{s}_gap_ms"] = gap / 1e6
        if len(hands) == 1:
            want = next(iter(hands))
            other = "left" if want == "right" else "right"
            got = sum(1 for t in ts if frames[t].get(want) is not None)
            wrong = sum(1 for t in ts if frames[t].get(other) is not None and frames[t].get(want) is None)
            row["wrong_side"] = wrong / len(ts)
            if got + wrong:
                summ["side_ok"].append(got / (got + wrong))
            lab = hands[want]
            if lab in ("cameras", "away"):
                f = [palm_faces(want, frames[t][want]) for t in ts if frames[t].get(want) is not None]
                if f:
                    agree = sum(1 for x in f if x == (lab == "cameras")) / len(f)
                    row["palm_ok"] = agree
                    if lab == "away":
                        summ["flip"].append(1 - agree)
        if len(hands) == 2:
            row["both"] = sum(1 for t in ts if all(frames[t].get(s) is not None for s in ("left", "right"))) / len(ts)
            summ["both"].append(row["both"])
        if not hands:
            row["false_hand"] = sum(1 for t in ts if any(v is not None for v in frames[t].values())) / len(ts)
            summ["fp"].append(row["false_hand"])
        if ex.get("motion") == "join":
            s = "left" if ex.get("first") == "right" else "right"
            first = next((t for t in ts if frames[t].get(s) is not None), None)
            row["pickup_s"] = (first - ts[0]) / 1e9 if first else None
            if first:
                summ["pickup"].append(row["pickup_s"])
        rows.append(row)
    mean = lambda v: (sum(v) / len(v)) if v else None
    summary = {
        "left hand tracked (when up)": mean(summ["left_det"]), "right hand tracked (when up)": mean(summ["right_det"]),
        "correct side (one hand up)": mean(summ["side_ok"]), "both tracked (two hands up)": mean(summ["both"]),
        "palm read as facing you while back faces you": mean(summ["flip"]),
        "joining hand pickup, median s": st.median(summ["pickup"]) if summ["pickup"] else None,
        "a hand tracked with none up": mean(summ["fp"])}
    return rows, summary


def pct(v):
    return "-" if v is None else f"{v * 100:.0f}%"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", required=True)
    ap.add_argument("--results", action="append", required=True)
    ap.add_argument("--md")
    a = ap.parse_args(argv)
    man = json.load(open(os.path.join(a.session, "manifest.json")))
    out = []
    for path in a.results:
        rows, summary = score(man, read(path))
        out.append(f"## {os.path.basename(path)}\n")
        for k, v in summary.items():
            out.append(f"- {k}: " + (f"{v:.2f}" if "median" in k and v is not None else pct(v)))
        out.append("\n| pose | frames | left | right | wrong side | palm ok | both | gap L/R ms | pickup s | none up |")
        out.append("|---|---|---|---|---|---|---|---|---|---|")
        for r in rows:
            if "n" not in r:
                out.append(f"| {r['id']} | 0 | | | | | | | | |")
                continue
            gap = "/".join("-" if r.get(f"{s}_gap_ms") is None else f"{r[f'{s}_gap_ms']:.0f}" for s in ("left", "right"))
            out.append(f"| {r['id']} | {r['n']} | {pct(r['left'])} | {pct(r['right'])} | {pct(r.get('wrong_side'))} | "
                       f"{pct(r.get('palm_ok'))} | {pct(r.get('both'))} | {gap} | "
                       f"{'-' if r.get('pickup_s') is None else format(r['pickup_s'], '.1f')} | {pct(r.get('false_hand'))} |")
        out.append("")
    text = "\n".join(out)
    print(text)
    if a.md:
        open(a.md, "w").write(text)


if __name__ == "__main__":
    main()
