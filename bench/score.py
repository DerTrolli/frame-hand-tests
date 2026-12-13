#!/usr/bin/env python3
"""Scores fht_replay results against the labels of a record_poses.py session.

  score.py --session S --conf a.conf [--conf b.conf ...] [--out-dir D] [--pose id]   # runs fht_replay per conf, scores
  score.py --session S --results results.csv [--results other.csv]                    # score existing CSVs

Per pose and labelled side: % of frame sets tracked, time to first track, per-finger up/down accuracy, jitter.
Several confs / results are put side by side. Writes <out-dir>/report.md and <out-dir>/report.json.

Finger classification (per tracked frame; joints are OpenXR order, 26 per hand):
  non-thumb finger: FLEXION = sum of the three bend angles (deg) at the finger's joints, between consecutive bones
      metacarpal->proximal, proximal->intermediate, intermediate->distal, distal->tip   (3 angles).
      A straight finger sums to ~0-40, a fist to ~200-260. UP when flexion < CURL_UP_MAX_DEG (100).
  thumb: tip distance to the index proximal joint (index base) divided by hand length (wrist -> middle proximal).
      Extended thumb ~0.7-1.0, folded across the palm ~0.3-0.5. UP when ratio > THUMB_UP_MIN_RATIO (0.6).
Jitter: for consecutive tracked sets (<= 100 ms apart), the mean displacement over wrist + 5 fingertips; the median of
that over the pose, in mm ('jitter_mm'). Also reported separately for the wrist ('jitter_wrist_mm'). A moving hand
(wave) naturally scores high; compare confs on the same pose.
"""
import argparse, csv, json, math, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CURL_UP_MAX_DEG = 100.0
THUMB_UP_MIN_RATIO = 0.6
FINGERS = ("thumb", "index", "middle", "ring", "pinky")
# joint indices (XR_EXT_hand_tracking order)
WRIST, PALM = 1, 0
CHAINS = {"index": (6, 7, 8, 9, 10), "middle": (11, 12, 13, 14, 15), "ring": (16, 17, 18, 19, 20),
          "pinky": (21, 22, 23, 24, 25)}
TIPS = (5, 10, 15, 20, 25)
THUMB_TIP, INDEX_PROX, MIDDLE_PROX = 5, 7, 12


def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def _norm(a): return math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2)
def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _angle_deg(u, v):
    nu, nv = _norm(u), _norm(v)
    if nu < 1e-9 or nv < 1e-9:
        return 0.0
    c = max(-1.0, min(1.0, _dot(u, v) / (nu * nv)))
    return math.degrees(math.acos(c))


def finger_flexion_deg(joints, finger):
    """Sum of the 3 bend angles of a non-thumb finger. joints: list of 26 (x, y, z)."""
    c = CHAINS[finger]
    bones = [_sub(joints[c[i + 1]], joints[c[i]]) for i in range(4)]
    return sum(_angle_deg(bones[i], bones[i + 1]) for i in range(3))


def thumb_ratio(joints):
    hand_len = _norm(_sub(joints[MIDDLE_PROX], joints[WRIST]))
    if hand_len < 1e-9:
        return 0.0
    return _norm(_sub(joints[THUMB_TIP], joints[INDEX_PROX])) / hand_len


def classify_fingers(joints):
    """-> {finger: 'up'|'down'} for one tracked hand."""
    out = {"thumb": "up" if thumb_ratio(joints) > THUMB_UP_MIN_RATIO else "down"}
    for f in CHAINS:
        out[f] = "up" if finger_flexion_deg(joints, f) < CURL_UP_MAX_DEG else "down"
    return out


# --------------------------------------------------------------------------
def read_results(path):
    """-> {pose_id: {side: [dict(ts, tracked, conf, joints)]}} in file order."""
    res = {}
    with open(path, newline="") as f:
        rd = csv.reader(f)
        head = next(rd)
        for row in rd:
            if len(row) < 6 + 78:
                continue
            joints = [(float(row[6 + 3 * j]), float(row[7 + 3 * j]), float(row[8 + 3 * j])) for j in range(26)]
            res.setdefault(row[0], {}).setdefault(row[2], []).append(
                dict(ts=int(row[1]), tracked=row[3] == "1", conf=float(row[4]), joints=joints))
    return res


def median(v):
    v = sorted(v)
    n = len(v)
    if not n:
        return None
    return v[n // 2] if n % 2 else 0.5 * (v[n // 2 - 1] + v[n // 2])


def score_side(frames, labels):
    """frames: list of dict(ts, tracked, joints); labels: {finger: up/down} or None (unlabelled side)."""
    n = len(frames)
    tr = [f for f in frames if f["tracked"]]
    r = dict(sets=n, tracked=len(tr), tracked_pct=100.0 * len(tr) / n if n else 0.0)
    t0 = frames[0]["ts"] if frames else 0
    r["time_to_first_track_s"] = (tr[0]["ts"] - t0) * 1e-9 if tr else None
    # jitter
    disp, wr = [], []
    prev = None
    for f in frames:
        if f["tracked"] and prev is not None and 0 < f["ts"] - prev["ts"] <= 100_000_000:
            pts = [WRIST] + list(TIPS)
            d = [_norm(_sub(f["joints"][j], prev["joints"][j])) * 1000.0 for j in pts]
            disp.append(sum(d) / len(d))
            wr.append(d[0])
        prev = f if f["tracked"] else None
    r["jitter_mm"] = median(disp)
    r["jitter_wrist_mm"] = median(wr)
    if labels is None:
        return r
    preds = [classify_fingers(f["joints"]) for f in tr]
    acc = {}
    for fg in FINGERS:
        ok = sum(1 for p in preds if p[fg] == labels[fg])
        acc[fg] = 100.0 * ok / len(preds) if preds else None
    r["finger_acc_pct"] = acc
    vals = [v for v in acc.values() if v is not None]
    r["finger_acc_mean_pct"] = sum(vals) / len(vals) if vals else None
    r["all_fingers_ok_pct"] = (100.0 * sum(1 for p in preds if all(p[g] == labels[g] for g in FINGERS)) / len(preds)
                               if preds else None)
    # confusion note: only middle up (index/ring/pinky down) read as index up
    note = None
    up = {g for g in FINGERS if labels[g] == "up"}
    if preds and up - {"thumb"} == {"middle"}:
        idx_up = sum(1 for p in preds if p["index"] == "up")
        swapped = sum(1 for p in preds if p["index"] == "up" and p["middle"] == "down")
        r["only_middle_index_up_pct"] = 100.0 * idx_up / len(preds)
        r["only_middle_read_as_index_pct"] = 100.0 * swapped / len(preds)
        if idx_up / len(preds) > 0.5:
            note = (f"CONFUSION: label only-middle-up but index read UP in {100.0 * idx_up / len(preds):.0f}% of tracked "
                    f"frames (middle down and index up: {100.0 * swapped / len(preds):.0f}%)")
    r["note"] = note
    return r


def score_session(manifest, results):
    """-> {pose_id: {'hand','palm','sides': {side: metrics}}}"""
    out = {}
    for p in manifest["poses"]:
        pid = p["id"]
        if pid not in results:
            continue
        sides = ("left", "right") if p["hand"] == "both" else (p["hand"],)
        entry = dict(hand=p["hand"], palm=p.get("palm"), labels=p["fingers"], sides={})
        for side in ("left", "right"):
            frames = results[pid].get(side, [])
            entry["sides"][side] = score_side(frames, p["fingers"] if side in sides else None)
            entry["sides"][side]["labelled"] = side in sides
        out[pid] = entry
    return out


# --------------------------------------------------------------------------
def fmt(v, spec="{:.0f}", none="-"):
    return none if v is None else spec.format(v)


def markdown(names, scored, manifest):
    L = []
    L.append("# Hand tracking replay scores\n")
    L.append(f"Finger up/down: flexion (sum of 3 bend angles) < {CURL_UP_MAX_DEG:.0f} deg = up; thumb up if tip-to-index-base / "
             f"hand length > {THUMB_UP_MIN_RATIO}. Cells: tracked% / time-to-first-track s / mean finger acc% / jitter mm.\n")
    hdr = "| pose | side | " + " | ".join(names) + " |"
    L += [hdr, "|" + "---|" * (2 + len(names))]
    notes = []
    for p in manifest["poses"]:
        pid = p["id"]
        for side in ("left", "right"):
            cells, present = [], False
            for n in names:
                e = scored[n].get(pid)
                if e is None:
                    cells.append("n/a")
                    continue
                present = True
                m = e["sides"][side]
                if not m["labelled"]:
                    cells.append(f"(unlabelled: {m['tracked_pct']:.0f}% tracked)" if m["tracked"] else "")
                    continue
                cells.append(f"{m['tracked_pct']:.0f}% / {fmt(m['time_to_first_track_s'], '{:.2f}')} / "
                             f"{fmt(m.get('finger_acc_mean_pct'))}% / {fmt(m['jitter_mm'], '{:.1f}')}")
                if m.get("note"):
                    notes.append(f"- {pid} {side} [{n}]: {m['note']}")
            if present and any(c not in ("", ) for c in cells) and any(
                    scored[n].get(pid) and scored[n][pid]["sides"][side]["labelled"] for n in names):
                L.append(f"| {pid} | {side} | " + " | ".join(cells) + " |")
    L.append("\n## Per-finger accuracy % (up/down vs label)\n")
    for n in names:
        L.append(f"### {n}\n")
        L += ["| pose | side | thumb | index | middle | ring | pinky | all ok |", "|---|---|---|---|---|---|---|---|"]
        for p in manifest["poses"]:
            e = scored[n].get(p["id"])
            if not e:
                continue
            for side in ("left", "right"):
                m = e["sides"][side]
                if m["labelled"] and "finger_acc_pct" in m:
                    a = m["finger_acc_pct"]
                    L.append(f"| {p['id']} | {side} | " + " | ".join(fmt(a[g]) for g in FINGERS) +
                             f" | {fmt(m['all_fingers_ok_pct'])} |")
        L.append("")
    # session aggregates
    L.append("## Aggregates (labelled sides)\n")
    L += ["| conf | mean tracked % | mean finger acc % | median jitter mm |", "|---|---|---|---|"]
    for n in names:
        tp, fa, jt = [], [], []
        for e in scored[n].values():
            for m in e["sides"].values():
                if not m["labelled"]:
                    continue
                tp.append(m["tracked_pct"])
                if m.get("finger_acc_mean_pct") is not None:
                    fa.append(m["finger_acc_mean_pct"])
                if m["jitter_mm"] is not None:
                    jt.append(m["jitter_mm"])
        L.append(f"| {n} | {fmt(sum(tp) / len(tp) if tp else None)} | {fmt(sum(fa) / len(fa) if fa else None)} | "
                 f"{fmt(median(jt), '{:.1f}')} |")
    if notes:
        L.append("\n## Confusion notes\n")
        L += notes
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", required=True)
    ap.add_argument("--conf", action="append", default=[], help="handtracking.conf (repeatable): runs fht_replay for each")
    ap.add_argument("--results", action="append", default=[], help="existing fht_replay CSV (repeatable)")
    ap.add_argument("--out-dir", default=None, help="default: <session>/scores")
    ap.add_argument("--replay", default=os.environ.get("FHT_REPLAY", os.path.join(HERE, "build", "fht_replay")))
    ap.add_argument("--pose")
    ap.add_argument("--map", help="node=role,... passed to fht_replay")
    ap.add_argument("--models", help="passed to fht_replay")
    a = ap.parse_args(argv)
    if not a.conf and not a.results:
        ap.error("give at least one --conf or --results")
    with open(os.path.join(a.session, "manifest.json")) as f:
        manifest = json.load(f)
    dev_models = os.path.join(a.session, "device", "models")
    if not a.models and os.path.isdir(dev_models):
        a.models = dev_models  # the headset's own model files, copied by the recorder
    out_dir = a.out_dir or os.path.join(a.session, "scores")
    os.makedirs(out_dir, exist_ok=True)
    runs = []  # (name, csv path)
    for i, c in enumerate(a.conf):
        name = os.path.splitext(os.path.basename(c))[0]
        if any(name == r[0] for r in runs):
            name = f"{name}_{i}"
        csv_path = os.path.join(out_dir, f"{name}.results.csv")
        cmd = [a.replay, "--session", a.session, "--conf", c, "--out", csv_path,
               "--stats", os.path.join(out_dir, f"{name}.stats.json")]
        for flag, val in (("--pose", a.pose), ("--map", a.map), ("--models", a.models)):
            if val:
                cmd += [flag, val]
        print("running:", " ".join(cmd), file=sys.stderr)
        subprocess.run(cmd, check=True)
        runs.append((name, csv_path))
    for r in a.results:
        runs.append((os.path.splitext(os.path.basename(r))[0].replace(".results", ""), r))
    scored = {n: score_session(manifest, read_results(p)) for n, p in runs}
    names = [n for n, _ in runs]
    md = markdown(names, scored, manifest)
    with open(os.path.join(out_dir, "report.md"), "w") as f:
        f.write(md)
    with open(os.path.join(out_dir, "report.json"), "w") as f:
        json.dump(dict(session=a.session, thresholds=dict(curl_up_max_deg=CURL_UP_MAX_DEG,
                                                          thumb_up_min_ratio=THUMB_UP_MIN_RATIO), confs=scored), f, indent=1)
    print(md)
    print(f"wrote {out_dir}/report.md and report.json", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
