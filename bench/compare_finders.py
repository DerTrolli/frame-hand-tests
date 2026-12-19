#!/usr/bin/env python3
"""Two (or more) hand finder models on the SAME recorded frames: what each would hand the tracker, side by side.

    python3 compare_finders.py SESSION_DIR --model r3_all=PATH.onnx --model shards2=PATH.onnx [--thr 0.40]
                               [--cameras slam_left slam_right] [--search-s 0.14] [--threads 1] [--out DIR]

For every take of the session and every chosen camera it runs each model the way the tracker's finder does
(patch 0007: whole picture squeezed with INTER_AREA, boxes decoded at the threshold, at most 4), at the tracker's
search pace (one search per camera every --search-s seconds), and applies the tracker's gate: a box counts only if
the same camera's previous search had a box there (centres closer than half the box) and it is not a still spot
(within 2 px for more than 5 s). --gate RADIUS:BACK tries other gates (e.g. 1.0:2 = within one box, against the
last 2 searches) on the same model runs, as MODEL@RADIUSxBACK. No tracker, no MediaPipe: this compares the models, not the whole tracker.

Per take, camera and model: searches, searches with a box, with a gated box, left/right split of sure boxes
(side >= 0.8 either way), side flips (a gated box whose sure side differs from its sure match in the previous
search), and model ms per picture on this machine. The "ref" take is the no-hands shot: every box there is a false
box. Plus agreement between the first two models (searches where both, only one, neither found a gated box).

Writes DIR/compare.json and DIR/compare.md (no pictures). Benchmark sessions may be read here (it trains nothing).
Needs numpy, opencv-python-headless, onnxruntime.
"""
import argparse
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "train"))
sys.path.insert(0, os.path.join(REPO, "umeframe", "finder"))
import autolabel as al  # noqa: E402
import reference as ref  # noqa: E402

SIDE_MIN = 0.8
DEFAULT_GATE = (0.5, 1)  # the tracker's gate: half the box, the previous search only
STILL_PX, STILL_S = 2.0, 5.0


def centre(b):
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def long_side(b):
    return max(b[2] - b[0], b[3] - b[1])


def match(prev, b, radius=0.5):
    """The previous search's box over this one (finder_core.h Gate: centres closer than radius x the longer box), or None."""
    cx, cy = centre(b)
    best = None
    for p in prev:
        px, py = centre(p)
        d = math.hypot(px - cx, py - cy)
        if d < radius * max(long_side(b), long_side(p)) and (best is None or d < best[0]):
            best = (d, p)
    return best[1] if best else None


def sure_side(b):
    return None if abs(b[5] - 0.5) < SIDE_MIN - 0.5 else (b[5] > 0.5)


class Onnx:
    def __init__(self, path, threads):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = threads
        o.inter_op_num_threads = 1
        self.sess = ort.InferenceSession(path, o, providers=["CPUExecutionProvider"])
        self.size = int(self.sess.get_inputs()[0].shape[2])

    def __call__(self, img):
        return self.sess.run(["out"], {"image": ref.squeeze(img, self.size)[None, None]})[0][0]


def search_frames(rows, every_s):
    """Indices of the frames a search would take: the first frame at or after each step of every_s."""
    out, nxt = [], None
    for i, r in enumerate(rows):
        t = r[1] / 1e9
        if nxt is None or t >= nxt - 1e-6:
            out.append(i)
            nxt = t + every_s
    return out


def variant_name(model, gate, gates):
    return model if gates == [DEFAULT_GATE] else f"{model}@{gate[0]:g}x{gate[1]}"


def run_camera(clip, rows, models, thr, every_s, gates=None):
    """models: {name: callable(img) -> 6 x g x g}; gates: [(radius, searches back)], default the tracker's (0.5, 1).
    Each model runs once per search; every gate is applied to its boxes. Returns {variant: stats} and per-search
    gated flags per variant (for agreement)."""
    gates = gates or [DEFAULT_GATE]
    var = [(variant_name(n, g, gates), n, g) for n in models for g in gates]
    stats = {v: dict(searches=0, boxed=0, gated=0, boxes=0, left=0, right=0, flips=0, ms=0.0) for v, _, _ in var}
    gated_flags = {v: [] for v, _, _ in var}
    hist = {n: [] for n in models}    # last searches' boxes per model (newest last)
    still = {n: [] for n in models}   # [cx, cy, since_t]
    for i in search_frames(rows, every_s):
        seq, ts, w, h, off = rows[i]
        img = clip.frame(w, h, off)
        if img is None:
            continue
        t = ts / 1e9
        for n, m in models.items():
            t0 = time.perf_counter()
            out = m(img)
            ms = (time.perf_counter() - t0) * 1000
            boxes = ref.decode(out, thr, w, h)
            new_still, since_of = [], []
            for b in boxes:
                cx, cy = centre(b)
                since = t
                for s in still[n]:
                    if math.hypot(s[0] - cx, s[1] - cy) <= STILL_PX:
                        since = s[2]
                        break
                new_still.append([cx, cy, since])
                since_of.append(since)
            for v, vn, (radius, back) in var:
                if vn != n:
                    continue
                st = stats[v]
                st["ms"] += ms
                st["searches"] += 1
                st["boxes"] += len(boxes)
                st["boxed"] += bool(boxes)
                any_gated = False
                for b, since in zip(boxes, since_of):
                    p = None
                    for prev in reversed(hist[n][-back:]):
                        p = match(prev, b, radius)
                        if p is not None:
                            break
                    if p is None or t - since > STILL_S:
                        continue
                    any_gated = True
                    s = sure_side(b)
                    if s is not None:
                        st["right" if s else "left"] += 1
                        ps = sure_side(p)
                        if ps is not None and ps != s:
                            st["flips"] += 1
                st["gated"] += any_gated
                gated_flags[v].append(any_gated)
            hist[n] = (hist[n] + [boxes])[-4:]
            still[n] = new_still
    for st in stats.values():
        st["ms"] = round(st["ms"] / st["searches"], 2) if st["searches"] else 0.0
    return stats, gated_flags


def session_takes(sdir):
    with open(os.path.join(sdir, "manifest.json")) as f:
        man = json.load(f)
    cams = man.get("cameras", {})
    takes = [p["id"] for p in man.get("poses", [])]
    return cams, [t for t in takes if os.path.isfile(os.path.join(sdir, t, "frames.csv"))]


def no_hands_take(take):
    """The ref shot and the No hands group (none_look_*): every box there is a false box."""
    return take == "ref" or take.startswith("none_")


def compare(sdir, models, thr, cameras, every_s, log=print, gates=None):
    cams, takes = session_takes(sdir)
    gates = gates or [DEFAULT_GATE]
    names = [variant_name(n, g, gates) for n in models for g in gates]
    res = []
    for take in takes:
        tdir = os.path.join(sdir, take)
        idx = al.read_index(tdir)
        for node, rows in sorted(idx.items()):
            role = cams.get(str(node), {}).get("role", "") or f"node{node}"
            if cameras and not any(role.startswith(c) for c in cameras):
                continue
            clip = al.Clip(tdir, node)
            try:
                stats, flags = run_camera(clip, rows, models, thr, every_s, gates)
            finally:
                clip.close()
            agree = None
            if len(names) >= 2:
                a, b = flags[names[0]], flags[names[1]]
                agree = dict(both=sum(x and y for x, y in zip(a, b)), only_first=sum(x and not y for x, y in zip(a, b)),
                             only_second=sum(y and not x for x, y in zip(a, b)), neither=sum(not x and not y for x, y in zip(a, b)))
            res.append(dict(take=take, camera=role, no_hands=no_hands_take(take), models=stats, agree=agree))
            log(f"{take} {role}: " + ", ".join(f"{n} {s['gated']}/{s['searches']} gated, {s['flips']} flips, {s['ms']} ms"
                                               for n, s in stats.items()), flush=True)
    return res


def totals(res, names, no_hands):
    tot = {n: dict(searches=0, boxed=0, gated=0, boxes=0, left=0, right=0, flips=0) for n in names}
    for r in res:
        if r["no_hands"] != no_hands:
            continue
        for n in names:
            for k in tot[n]:
                tot[n][k] += r["models"][n][k]
    return tot


def pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "-"


def markdown(sdir, res, names, thr, every_s, threads):
    ms = {n: [r["models"][n]["ms"] for r in res if r["models"][n]["searches"]] for n in names}
    lines = [f"# Finder models on the same frames: {os.path.basename(sdir.rstrip('/'))}", "",
             f"Threshold {thr}, one search per camera every {every_s} s, gate as in the tracker, {threads} thread(s). "
             "Gated = a box the tracker would try as a hand.", "",
             "## Takes with hands", "",
             "| Model | Searches | Box | Gated box | Sure left / right | Side flips (of sure gated) | ms per picture here |",
             "|---|---|---|---|---|---|---|"]
    t = totals(res, names, False)
    for n in names:
        s = t[n]
        sure = s["left"] + s["right"]
        lines.append(f"| {n} | {s['searches']} | {pct(s['boxed'], s['searches'])} | {pct(s['gated'], s['searches'])} | "
                     f"{s['left']} / {s['right']} | {s['flips']} ({pct(s['flips'], sure)}) | "
                     f"{round(float(np.median(ms[n])), 1) if ms[n] else '-'} |")
    f = totals(res, names, True)
    if any(f[n]["searches"] for n in names):
        lines += ["", "## No-hands takes (ref, none_*): every box is false", "", "| Model | Searches | Box | Gated box |", "|---|---|---|---|"]
        for n in names:
            s = f[n]
            lines.append(f"| {n} | {s['searches']} | {s['boxed']} | {s['gated']} |")
    lines += ["", "## Per take and camera", "", "| Take | Camera | " + " | ".join(f"{n} gated, flips" for n in names) +
              (" | both / only first / only second" if len(names) >= 2 else "") + " |",
              "|---|---|" + "---|" * (len(names) + (1 if len(names) >= 2 else 0))]
    for r in res:
        cells = [f"{pct(r['models'][n]['gated'], r['models'][n]['searches'])}, {r['models'][n]['flips']}" for n in names]
        if r["agree"]:
            g = r["agree"]
            cells.append(f"{g['both']} / {g['only_first']} / {g['only_second']}")
        lines.append(f"| {r['take']} | {r['camera']} | " + " | ".join(cells) + " |")
    lines += ["", "No ground truth here: more gated boxes is better only where the hands were in view. For finds, "
              "boxes and side against labels, label the session (teacher + eye check) and score with finder.py eval."]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    ap.add_argument("--model", action="append", required=True, metavar="NAME=PATH")
    ap.add_argument("--thr", type=float, default=0.40)
    ap.add_argument("--cameras", nargs="*", default=["slam_left", "slam_right"])
    ap.add_argument("--search-s", type=float, default=0.14, help="seconds between two searches of one camera")
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--gate", action="append", metavar="RADIUS:BACK",
                    help="try a gate: match within RADIUS x the box, against the last BACK searches (tracker: 0.5:1); "
                         "repeat to compare several on the same model runs")
    ap.add_argument("--out", default=".")
    a = ap.parse_args(argv)
    models = {}
    for spec in a.model:
        name, _, path = spec.partition("=")
        if not path or not os.path.isfile(path):
            ap.error(f"--model {spec}: want NAME=PATH to an existing .onnx")
        models[name] = Onnx(path, a.threads)
    gates = []
    for g in a.gate or []:
        r, _, n = g.partition(":")
        try:
            gates.append((float(r), int(n or 1)))
        except ValueError:
            ap.error(f"--gate {g}: want RADIUS:BACK, e.g. 1.0:2")
        if not (0 < gates[-1][0] <= 5 and 1 <= gates[-1][1] <= 4):
            ap.error(f"--gate {g}: radius 0-5, back 1-4")
    gates = gates or [DEFAULT_GATE]
    res = compare(a.session, models, a.thr, a.cameras, a.search_s, gates=gates)
    if not res:
        print("no takes with the chosen cameras", file=sys.stderr)
        return 1
    os.makedirs(a.out, exist_ok=True)
    names = [variant_name(n, g, gates) for n in models for g in gates]
    with open(os.path.join(a.out, "compare.json"), "w") as f:
        json.dump(dict(session=os.path.basename(a.session.rstrip("/")), thr=a.thr, search_s=a.search_s, threads=a.threads,
                       results=res), f, indent=1)
    md = markdown(a.session, res, names, a.thr, a.search_s, a.threads)
    with open(os.path.join(a.out, "compare.md"), "w") as f:
        f.write(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
