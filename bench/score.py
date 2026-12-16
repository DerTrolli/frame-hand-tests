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
sys.path.insert(0, os.path.join(HERE, "..", "recorder"))
# The scoring logic itself (curl classifier, thresholds, tracked %, time to first track, jitter, confusion note) lives
# in recorder/scoring.py so the recorder's --live mode scores exactly the same way.
from scoring import (CURL_UP_MAX_DEG, THUMB_UP_MIN_RATIO, FINGERS, WRIST, PALM, CHAINS, TIPS, THUMB_TIP,  # noqa: E402,F401
                     INDEX_PROX, MIDDLE_PROX, _sub, _norm, _dot, _angle_deg, finger_flexion_deg, thumb_ratio,
                     classify_fingers, median, score_side, score_session)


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


def find_models(listing, folders=None):
    """The model folder whose files match a session's device/models.json (name + sha256). Looked for in
    $FHT_MODELS, then ~/.local/share/frame-hand-tracking/models, then ~/hand-models/*."""
    import glob, hashlib
    with open(listing) as f:
        want = json.load(f)["files"]
    home = os.path.expanduser("~")
    folders = folders if folders is not None else [p for p in [os.environ.get("FHT_MODELS"),
                                                              os.path.join(home, ".local/share/frame-hand-tracking/models")]
                                                   if p] + sorted(glob.glob(os.path.join(home, "hand-models", "*")))
    for d in folders:
        ok = True
        for name, v in want.items():
            fp = os.path.join(d, name)
            if not os.path.isfile(fp) or os.path.getsize(fp) != v["bytes"]:
                ok = False
                break
            h = hashlib.sha256()
            with open(fp, "rb") as fh:
                for b in iter(lambda: fh.read(1 << 20), b""):
                    h.update(b)
            if h.hexdigest() != v["sha256"]:
                ok = False
                break
        if ok:
            return d
    raise SystemExit(f"no model folder matches {listing}: copy the headset's models to ~/hand-models/<name>/ "
                     "or pass --models")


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
        a.models = dev_models  # older sessions: the headset's own model files, copied by the recorder
    elif not a.models and os.path.isfile(dev_models + ".json"):
        a.models = find_models(dev_models + ".json")   # newer sessions list them by sha256 (no copy per session)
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
