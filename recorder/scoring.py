"""Hand-pose scoring shared by bench/score.py (offline replay) and recorder/record_poses.py (--live). Stdlib only.

Finger classification (per tracked frame; joints are OpenXR order, 26 per hand):
  non-thumb finger: FLEXION = sum of the three bend angles (deg) at the finger's joints, between consecutive bones
      metacarpal->proximal, proximal->intermediate, intermediate->distal, distal->tip   (3 angles).
      A straight finger sums to ~0-40, a fist to ~200-260. UP when flexion < CURL_UP_MAX_DEG (100).
  thumb: tip distance to the index proximal joint (index base) divided by hand length (wrist -> middle proximal).
      Extended thumb ~0.7-1.0, folded across the palm ~0.3-0.5. UP when ratio > THUMB_UP_MIN_RATIO (0.6).
Jitter: for consecutive tracked sets (<= 100 ms apart), the mean displacement over wrist + 5 fingertips; the median of
that over the pose, in mm ('jitter_mm'). Also reported separately for the wrist ('jitter_wrist_mm').
"""
import csv, gzip, math, os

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
        fingers = p.get("fingers")
        if not isinstance(fingers, dict):  # absent / "unknown" (e.g. a converted dataset): side only, no finger accuracy
            fingers = None
        entry = dict(hand=p["hand"], palm=p.get("palm"), labels=fingers, sides={})
        for side in ("left", "right"):
            frames = results[pid].get(side, [])
            entry["sides"][side] = score_side(frames, fingers if side in sides else None)
            entry["sides"][side]["labelled"] = side in sides
        if len(sides) == 1:  # one-hand pose: how often the hand came out as the other side, and how often it flipped
            mine, other = results[pid].get(sides[0], []), results[pid].get("left" if sides[0] == "right" else "right", [])
            wrong = flips = 0
            prev = None
            for a, b in zip(mine, other):
                state = "mine" if a["tracked"] else "other" if b["tracked"] else None
                if state == "other":
                    wrong += 1
                if state and prev and state != prev:
                    flips += 1
                if state:
                    prev = state
            n = min(len(mine), len(other))
            entry["sides"][sides[0]]["wrong_side_pct"] = 100.0 * wrong / n if n else None
            entry["sides"][sides[0]]["side_flips"] = flips
        out[pid] = entry
    return out




# ==========================================================================
# Live mode (record_poses.py --live): results CSV, report, side-by-side compare
# ==========================================================================
# live_results.csv.gz: one row per hand per packet (look-ahead and duplicate packets already dropped).
#   pose, ts_ns (sender's capture clock), side (left/right), tracked (0/1), conf, seq, flags (PacketFlags),
#   buttons, gestures (bit fields from include/fht/protocol.h), grip, pinch_index/middle/ring/pinky,
#   then 78 joint cells x0,y0,z0 .. x25,y25,z25 as integers in 0.01 mm (empty when not tracked).
LIVE_HEAD = (["pose", "ts_ns", "side", "tracked", "conf", "seq", "flags", "buttons", "gestures", "grip",
              "pinch_index", "pinch_middle", "pinch_ring", "pinch_pinky"] +
             [f"j{j}{a}" for j in range(26) for a in "xyz"])
LIVE_FIXED = 14
JOINT_UNIT_M = 1e-5       # 0.01 mm


def live_row(pose, ts, side, h, seq, flags):
    """CSV row for one decoded hand (fht_wire.decode()['hands'][k])."""
    row = [pose, ts, side, 1 if h["tracked"] else 0, "%.3f" % h["confidence"], seq, flags, h["buttons"], h["gestures"],
           "%.3f" % h["grip"]] + ["%.3f" % v for v in h["pinch"]]
    if h["tracked"]:
        for p in h["joints"]:
            row += [int(round(c / JOINT_UNIT_M)) for c in p]
    else:
        row += [""] * 78
    return row


def open_text(path, mode="rt"):
    return gzip.open(path, mode, newline="") if path.endswith(".gz") else open(path, mode, newline="")


def read_live_csv(path):
    """-> {pose_id: {side: [dict(ts, tracked, conf, joints, seq, flags, buttons, gestures, grip, pinch)]}}"""
    res = {}
    with open_text(path) as f:
        rd = csv.reader(f)
        next(rd)
        for r in rd:
            if len(r) < LIVE_FIXED + 78:
                continue
            tracked = r[3] == "1"
            joints = ([(int(r[LIVE_FIXED + 3 * j]) * JOINT_UNIT_M, int(r[LIVE_FIXED + 3 * j + 1]) * JOINT_UNIT_M,
                        int(r[LIVE_FIXED + 3 * j + 2]) * JOINT_UNIT_M) for j in range(26)] if tracked else None)
            res.setdefault(r[0], {}).setdefault(r[2], []).append(dict(
                ts=int(r[1]), tracked=tracked, conf=float(r[4]), joints=joints, seq=int(r[5]), flags=int(r[6]),
                buttons=int(r[7]), gestures=int(r[8]), grip=float(r[9]), pinch=[float(v) for v in r[10:14]]))
    return res


def fmt(v, spec="{:.0f}", none="-"):
    return none if v is None else spec.format(v)


def live_rows_for_report(meta, scored):
    """[(pose_id, side, instruction, metrics)] for the labelled sides, in pose order."""
    out = []
    for p in meta["poses"]:
        e = scored.get(p["id"])
        if not e:
            continue
        for side in ("left", "right"):
            m = e["sides"][side]
            if m["labelled"]:
                out.append((p["id"], side, p, m, e["sides"]["right" if side == "left" else "left"]))
    return out


def _notes(m, other):
    n = []
    if m["tracked"] == 0:
        n.append("NEVER TRACKED")
    if m.get("note"):
        n.append(m["note"])
    if (m.get("wrong_side_pct") or 0) >= 1:
        n.append(f"WRONG SIDE: only the other hand reported in {m['wrong_side_pct']:.0f}% of packets")
    if m.get("side_flips"):
        n.append(f"side flipped {m['side_flips']}x")
    if m["sets"] and not other["labelled"] and other["tracked"]:
        n.append(f"other hand also tracked {other['tracked_pct']:.0f}%")
    return "; ".join(n)


def settings_lines(meta):
    s = meta.get("settings", {})
    L = [f"- backend: {s.get('backend', '?')}   umetrack_model: {s.get('umetrack_model', '(default)')}   "
         f"umetrack_backbone: {s.get('umetrack_backbone', '(default)')}",
         f"- fast_hands: {s.get('fast_hands') if s.get('fast_hands') else '(file not present)'}"]
    sm = s.get("driver_smoothing") or {}
    L.append("- driver.txt smoothing: " + (", ".join(f"{k} = {v}" for k, v in sm.items()) if sm else "(none found)") +
             "  (applied by the SteamVR driver after the packets scored here, so NOT part of these numbers)")
    return L


def aggregates(scored):
    tp, fa, jt = [], [], []
    for e in scored.values():
        for m in e["sides"].values():
            if not m["labelled"]:
                continue
            tp.append(m["tracked_pct"])
            if m.get("finger_acc_mean_pct") is not None:
                fa.append(m["finger_acc_mean_pct"])
            if m["jitter_mm"] is not None:
                jt.append(m["jitter_mm"])
    return dict(tracked_pct=sum(tp) / len(tp) if tp else None, finger_acc_pct=sum(fa) / len(fa) if fa else None,
                jitter_mm=median(jt))


def live_report(meta, scored):
    L = [f"# Live tracking score{' - ' + meta['tag'] if meta.get('tag') else ''}\n",
         f"- run: {meta.get('started', '?')}, {meta.get('seconds', '?')} s per pose, tracker output read from "
         f"UDP 127.0.0.1:{meta.get('port', '?')} (packets {meta.get('packets_ok', 0)}, look-ahead dropped "
         f"{meta.get('packets_ahead', 0)}, duplicates dropped {meta.get('packets_dup', 0)}, undecodable "
         f"{meta.get('packets_bad', 0)})"] + settings_lines(meta)
    L.append(f"- scoring: flexion < {CURL_UP_MAX_DEG:.0f} deg = finger up; thumb up if ratio > {THUMB_UP_MIN_RATIO} "
             "(same code as bench/score.py). Time and jitter use the packets' own capture timestamps; joints are in "
             "the head or room frame as sent, so head movement adds to jitter.\n")
    L += ["| pose | side | pkts | tracked % | first track ms | finger acc % | jitter mm | notes |",
          "|---|---|---|---|---|---|---|---|"]
    rows = live_rows_for_report(meta, scored)
    for pid, side, p, m, other in rows:
        ttf = m["time_to_first_track_s"]
        L.append(f"| {pid} | {side} | {m['sets']} | {m['tracked_pct']:.0f} | {fmt(None if ttf is None else ttf * 1000)} | "
                 f"{fmt(m.get('finger_acc_mean_pct'))} | {fmt(m['jitter_mm'], '{:.2f}')} | {_notes(m, other)} |")
    L += ["", "## Per-finger accuracy % (up/down vs label)\n",
          "| pose | side | thumb | index | middle | ring | pinky | all ok |", "|---|---|---|---|---|---|---|---|"]
    for pid, side, p, m, _ in rows:
        if "finger_acc_pct" in m:
            a = m["finger_acc_pct"]
            L.append(f"| {pid} | {side} | " + " | ".join(fmt(a[g]) for g in FINGERS) + f" | {fmt(m['all_fingers_ok_pct'])} |")
    ag = aggregates(scored)
    L += ["", f"**Overall**: mean tracked {fmt(ag['tracked_pct'])} %, mean finger accuracy {fmt(ag['finger_acc_pct'])} %, "
              f"median jitter {fmt(ag['jitter_mm'], '{:.2f}')} mm over {len(rows)} labelled hands."]
    return "\n".join(L) + "\n"


def _cell(m):
    if m is None:
        return "n/a"
    ttf = m["time_to_first_track_s"]
    return (f"{m['tracked_pct']:.0f}% / {fmt(None if ttf is None else ttf * 1000)} ms / "
            f"{fmt(m.get('finger_acc_mean_pct'))}% / {fmt(m['jitter_mm'], '{:.2f}')}")


def compare_report(runs):
    """runs: [(name, meta, scored)] (two or more) -> markdown, one column per run."""
    names = [r[0] for r in runs]
    L = ["# Live runs compared\n", "Cells: tracked % / first track ms / mean finger acc % / jitter mm\n",
         "| | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    keys = ["backend", "umetrack_model", "umetrack_backbone", "fast_hands"]
    for k in keys:
        L.append(f"| {k} | " + " | ".join(str(r[1].get("settings", {}).get(k) or "-") for r in runs) + " |")
    L.append("| driver smoothing | " + " | ".join(
        ", ".join(f"{k}={v}" for k, v in (r[1].get("settings", {}).get("driver_smoothing") or {}).items()) or "-"
        for r in runs) + " |")
    L += ["", "| pose | side | " + " | ".join(names) + " |", "|---|---|" + "---|" * len(names)]
    seen = []
    for _, meta, _ in runs:
        for p in meta["poses"]:
            if p["id"] not in [s["id"] for s in seen]:
                seen.append(p)
    for p in seen:
        for side in ("left", "right"):
            if p["hand"] != "both" and p["hand"] != side:
                continue
            cells = []
            for _, _, scored in runs:
                e = scored.get(p["id"])
                cells.append(_cell(e["sides"][side] if e else None))
            L.append(f"| {p['id']} | {side} | " + " | ".join(cells) + " |")
    L += ["", "| overall | tracked % | finger acc % | median jitter mm |", "|---|---|---|---|"]
    for n, _, scored in runs:
        ag = aggregates(scored)
        L.append(f"| {n} | {fmt(ag['tracked_pct'])} | {fmt(ag['finger_acc_pct'])} | {fmt(ag['jitter_mm'], '{:.2f}')} |")
    return "\n".join(L) + "\n"
