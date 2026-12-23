#!/usr/bin/env python3
"""Round 1 of the Frame's own hand finder: a small network that marks each hand in a camera picture and says
left or right. Trained on the PC from the teacher's boxes (owl_label.py); the headset only ever runs the result.

    prepare  recordings + teacher boxes -> small training pictures in a cache folder (once per label set)
    train    cache -> model (best.pt, model.onnx), metrics.json, sheets with predictions to look at

What the numbers mean: the model is scored on takes it never saw in training (every fifth take), against the TEACHER's
boxes, not against hand-checked truth. Left/right is scored on one-hand shots only, where the shot sheet knows the side.

    python3 finder.py prepare /var/home/trolli/hand-shots /var/home/trolli/hand-boxes --out /var/home/trolli/hand-cache
    python3 finder.py train /var/home/trolli/hand-cache --out /var/home/trolli/hand-runs/r1
"""
import argparse
import json
import re
from every_map import every_for, parse_every_map
import math
import os
import sys
import time
import zlib

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

STRIDE = 8
SIDES = {"left": 0, "right": 1}


# --------------------------------------------------------------------------
# prepare
# --------------------------------------------------------------------------
FIRST_LEAD = 8       # labelled frames the first hand must be in view before the other one (about half a second)
REST_DIST = 0.12     # of the picture: a box this close to where a hand rested in the no-hands shot is that resting hand


def track_centres(lines):
    """{(role, track): median box centre (0..1) and median box} over one camera's lines of a take."""
    acc = {}
    for ln in lines:
        w, h = ln["width"], ln["height"]
        for b in ln["boxes"]:
            x0, y0, x1, y1 = b["box"]
            acc.setdefault((b["role"], b["track"]), []).append([x0 / w, y0 / h, x1 / w, y1 / h])
    out = {}
    for k, v in acc.items():
        m = np.median(np.array(v), axis=0)
        out[k] = ((float(m[0] + m[2]) / 2, float(m[1] + m[3]) / 2), [float(x) for x in m])
    return out


def take_plan(lines, hands, rest_spots, first=None):
    """Decides for one camera of one take what each lasting box is. Returns {(role, track): side} with side
    0 left, 1 right, -1 a hand of unknown side, None = do not judge (ignore), and the key of the box every usable frame
    must have (or None).

    One-hand shot: the teacher's lasting boxes are the shot's hand and often the other hand resting in the lap, and its
    stronger box is not always the shot's hand. The no-hands shot of the session shows where hands rest. So a box near a
    rest spot is the resting hand (it is the OTHER side), and if exactly one box is away from all rest spots, that is the
    shot's hand. If that cannot be told, the strongest box is kept as a hand of unknown side and the rest is not judged."""
    tr = track_centres(lines)
    want = len(hands)
    plan = {}
    if want == 0:
        return {k: -1 for k in tr}, None                     # hands resting in a no-hands shot: hands, side unknown
    if want >= 2:
        plan = {k: (-1 if k[0] == "hand" else None) for k in tr}
        # "First hand" takes: the shot tells one hand to be in view alone and the other to come in later. The box that
        # is there first is that hand, the later one is the other. This is the only way a two-hand take gives sides:
        # the teacher does not know left from right, and guessing from the picture half would teach exactly the
        # "left side of the picture = left hand" shortcut.
        if first in SIDES and want == 2 and ("hand", 0) in tr and ("hand", 1) in tr:
            start = {}
            for n, ln in enumerate(lines):
                for b in ln["boxes"]:
                    start.setdefault((b["role"], b["track"]), n)
            a, b = sorted([("hand", 0), ("hand", 1)], key=lambda k: start[k])
            if start[b] - start[a] >= FIRST_LEAD:
                plan[a], plan[b] = SIDES[first], 1 - SIDES[first]
        return plan, "all"
    side = SIDES[next(iter(hands))]
    if len(tr) == 1 and ("hand", 0) in tr and not any(math.dist(tr[("hand", 0)][0], r) < REST_DIST for r in rest_spots):
        return {("hand", 0): side}, ("hand", 0)
    is_rest = {k: any(math.dist(c, r) < REST_DIST for r in rest_spots) for k, (c, _) in tr.items()}
    posed = [k for k, r in is_rest.items() if not r]
    rest = [k for k, r in is_rest.items() if r]
    if len(posed) == 1:
        plan[posed[0]] = side
        for k in rest:
            plan[k] = (1 - side) if len(rest) == 1 else -1
        return plan, posed[0]
    # Sweep takes: the hand leaves the camera's view and comes back, so the teacher follows it as several boxes one
    # after the other. Boxes that are never in the same frame are the same hand.
    together = any(sum(1 for b in ln["boxes"] if (b["role"], b["track"]) in posed) > 1 for ln in lines)
    if len(posed) > 1 and not together:
        for k in posed:
            plan[k] = side
        for k in rest:
            plan[k] = (1 - side) if len(rest) == 1 else -1
        return plan, tuple(posed)
    for k in tr:
        plan[k] = -1 if k == ("hand", 0) else None
    return plan, (("hand", 0) if ("hand", 0) in tr else None)


def _inside(a, b):
    """Share of box a's area that lies inside box b."""
    iw = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    ih = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    return iw * ih / max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))


def sweep_labels(lines, hands, first=None, min_score=0.25, min_len=8, lead=FIRST_LEAD, margin=0.02):
    """Labels for one camera of a SWEEP take, straight from the teacher's raw boxes. One entry per line:
    (hand boxes [x0, y0, x1, y1, side] in 0..1, ignore boxes) or None when the frame has no sure hand.

    Why not the plan used for held poses: in a sweep the hands leave the picture and come back many times over a
    minute or two, so "the two longest-lasting boxes of the take" keeps a fraction of the frames (3 to 40% on the
    first sweep sessions). Here every frame keeps its up to len(hands) strongest separate boxes, and the boxes are
    followed over time only to carry the sides:
      - one-hand take: every kept box is the shot's hand; a frame with a second separate strong box (the hidden
        hand showed) gets no side.
      - two-hand take with a first hand: the box that is alone in view at the start is that hand. A box that
        appears while exactly one box of known side is in view is the other hand. Sides stop counting for two
        boxes from the frame they touch (the following may swap them), and a box that appears while nothing of
        known side is in view has no side.
    Everything else the teacher saw becomes an ignore area."""
    import autolabel as al
    import owl_label as ol
    want = len(hands)
    cands, seps = [], []
    for ln in lines:
        strong = sorted((r for r in ln.get("raw", []) if r[4] >= min_score),
                        key=lambda r: -(r[2] - r[0]) * (r[3] - r[1]))
        sep = []
        for r in strong:                                  # biggest first: a finger box inside a hand box goes
            if all(_inside(r, k) <= 0.5 and _inside(k, r) <= 0.5 for k in sep):
                sep.append(r)
        seps.append(len(sep))
        cands.append(sorted(sep, key=lambda r: -r[4])[:want])
    tracks = [tr for tr in ol.link(cands) if len(tr) >= min_len]
    tracks.sort(key=lambda tr: tr[0][0])
    at = [dict(tr) for tr in tracks]
    side = [-1] * len(tracks)
    nosure = set()                                        # (track, frame position): no side in this frame
    if want == 1:
        side = [SIDES[next(iter(hands))]] * len(tracks)
    elif want == 2 and first in SIDES and tracks:
        def touch(p, q, ln):
            mx, my = margin * ln["width"], margin * ln["height"]
            return p[0] - mx < q[2] and q[0] - mx < p[2] and p[1] - my < q[3] and q[1] - my < p[3]
        # Cut every followed box where it may have been mixed up with another one: the part after that is a new
        # piece whose side has to be found again.
        cuts = [set() for _ in tracks]
        for t, ln in enumerate(lines):
            here = [k for k in range(len(tracks)) if t in at[k]]
            for i in range(len(here)):
                for j in range(i + 1, len(here)):
                    p, q = at[here[i]][t], at[here[j]][t]
                    # Boxes that only come close cannot be mixed up by the following (it needs overlap). Real
                    # overlap can, and so can a box that begins or ends right next to another one: that is two
                    # hands merging into one box or coming apart again.
                    ends = any(t in (tracks[k][0][0], tracks[k][-1][0]) for k in (here[i], here[j]))
                    if al.iou(p, q) > 0.1 or (ends and touch(p, q, ln)):
                        cuts[here[i]].add(t)
                        cuts[here[j]].add(t)
                        nosure.add((here[i], t))
                        nosure.add((here[j], t))
        piece_of, pieces = {}, []                         # (track, frame position) -> piece number
        for k, tr in enumerate(tracks):
            cur = None
            for t, _ in tr:
                if t in cuts[k]:
                    cur = None
                    continue
                if cur is None:
                    cur = len(pieces)
                    pieces.append([k, t, t])
                pieces[cur][2] = t
                piece_of[(k, t)] = cur
        # Two pieces in the same frame are the two hands: opposite sides. Start from the first hand's piece (alone
        # in view at the start) and carry sides across all such pairs. Three pieces that are pairwise together
        # cannot be two hands (a false box or another person): that group gets no sides.
        together = {}
        for t in range(len(lines)):
            ps = sorted({piece_of[(k, t)] for k in range(len(tracks)) if (k, t) in piece_of})
            for i in range(len(ps)):
                for j in range(i + 1, len(ps)):
                    together[(ps[i], ps[j])] = together.get((ps[i], ps[j]), 0) + 1
        nb = {}
        for (p, q), n in together.items():
            if n >= 3:
                nb.setdefault(p, set()).add(q)
                nb.setdefault(q, set()).add(p)
        pside = {}
        order = sorted(range(len(pieces)), key=lambda p: pieces[p][1])
        if order:
            p0 = order[0]
            alone = len(order) == 1 or pieces[order[1]][1] - pieces[p0][1] >= lead
            if alone:
                pside[p0] = SIDES[first]
                todo, bad = [p0], False
                while todo:
                    p = todo.pop()
                    for q in nb.get(p, ()):
                        if q not in pside:
                            pside[q] = 1 - pside[p]
                            todo.append(q)
                        elif pside[q] == pside[p]:
                            bad = True
                if bad:
                    pside = {}
        for (k, t), p in piece_of.items():
            if p not in pside:
                nosure.add((k, t))
        side = [None] * len(tracks)                       # per frame below
    def side_at(k, t):
        if want == 2:
            p = piece_of.get((k, t)) if (first in SIDES and tracks) else None
            return pside.get(p, -1) if p is not None and (k, t) not in nosure else -1
        return side[k]
    out = []
    for t, ln in enumerate(lines):
        w, h = ln["width"], ln["height"]
        norm = lambda b: [b[0] / w, b[1] / h, b[2] / w, b[3] / h]
        kept = [(at[k][t], side_at(k, t)) for k in range(len(tracks)) if t in at[k]]
        if not kept:
            out.append(None)
            continue
        if want == 1 and seps[t] > 1:
            kept = [(b, -1) for b, _ in kept]
        pos = [norm(b) + [s] for b, s in kept]
        ign = [norm(r) for r in ln.get("raw", []) if all(al.iou(r, b) < 0.3 for b, _ in kept)]
        out.append((pos, ign))
    return out


def side_cutoff(lines, margin=0.02):
    """Frame number from which a two-hand take's sides are no longer trusted: the first frame in which the two hand
    boxes touch (with a small margin). From there the teacher's box-following may have swapped the hands."""
    for ln in lines:
        hb = [b["box"] for b in ln["boxes"] if b["role"] == "hand"]
        if len(hb) == 2:
            mx, my = margin * ln["width"], margin * ln["height"]
            (a0, b0, a1, b1), (c0, d0, c1, d1) = hb
            if a0 - mx < c1 and c0 - mx < a1 and b0 - my < d1 and d0 - my < b1:
                return ln["frame"]
    return None


def first_hand(shots, session, take):
    """The hand a two-hand shot asks to be in view first ("right"/"left"), from the session's shot list, or None."""
    try:
        with open(os.path.join(shots, session, "manifest.json")) as f:
            man = json.load(f)
    except (OSError, ValueError):
        return None
    pid = re.sub(r"_take\d+$", "", take.split("/")[-1])
    for p in man.get("poses", []):
        if p.get("id") == pid:
            return (p.get("extra") or {}).get("first")
    return None


def frame_labels(line, plan, must, want, medians):
    """One owl_label line -> (hand boxes [x0, y0, x1, y1, side] in 0..1, ignore boxes) or None if the frame is unusable.
    Usable: the box the plan requires is there (all hand boxes for a two-hand shot). What the teacher saw besides
    becomes an 'ignore' area, where the model is neither rewarded nor punished; so does the usual place of a planned
    box that is missing in this frame."""
    import autolabel as al
    w, h = line["width"], line["height"]
    norm = lambda b: [b[0] / w, b[1] / h, b[2] / w, b[3] / h]
    have = {(b["role"], b["track"]): b for b in line["boxes"]}
    if must == "all":
        if sum(1 for k in have if k[0] == "hand") != want:
            return None
    elif isinstance(must, tuple) and len(must) > 1 and not isinstance(must[0], str):
        if not any(k in have for k in must):
            return None
    elif must is not None and must not in have:
        return None
    elif must is None and want >= 1:
        return None       # the teacher found no lasting hand box in this camera: unknown, never a no-hands negative
    pos, ign = [], []
    for k, s in plan.items():
        if k in have and s is not None:
            pos.append(norm(have[k]["box"]) + [s])
        elif k in have:
            ign.append(norm(have[k]["box"]))
        elif k in medians and not (isinstance(must, tuple) and k in must):
            ign.append(medians[k][1])
    kept = [have[k]["box"] for k, s in plan.items() if k in have and s is not None]
    ign += [norm(r) for r in line.get("raw", []) if all(al.iou(r, b) < 0.3 for b in kept)]
    return pos, ign


def read_lines(path):
    by_role = {}
    with open(path) as f:
        for raw in f:
            ln = json.loads(raw)
            by_role.setdefault(ln["role"], []).append(ln)
    return by_role


KEEP_EMPTY = ("none_look",)       # reviewed no-hands takes (sheets checked by eye): their clutter boxes are the hard negatives


def skip_empty_take(r, st, keep=None):
    """True for a no-hands take of which the teacher saw something in many frames but nothing lasting. Takes whose id
    starts with one of `keep` (default none_look: group 15 No hands, sheet-reviewed) are never skipped."""
    if len(r["hands"]) != 0 or any(r["take"].startswith(k) for k in (KEEP_EMPTY if keep is None else keep)):
        return False
    return st.get("other_tracks", 0) == 0 and st.get("raw_any", 0) > 0.3 * max(1, st.get("frames", 0))


HAND_TAKE_RE = re.compile(r"(^|/)(r|l|both)_[a-z]")


def hand_take_without_hands(r):
    """True for a take whose shot id says a hand is shown (r_point, l_turn, both_palms ...) but whose manifest row lists no hands.
    Such a take would be read as a no-hands take and teach "this plainly visible hand is not a hand" (hand-shards-r3, 20261214_222623_C_sitting-noceil-g4: r_point 110 and
    r_turn 11 pictures, slam_left). prepare leaves it out and says so."""
    return len(r["hands"]) == 0 and bool(HAND_TAKE_RE.search(r["take"]))


BENCH_RE = re.compile(r"_bench[a-z0-9]*(_|$)")


def is_benchmark(session):
    """Sessions recorded in a benchmark room (room slug starts with "bench", e.g. benchroom) are the frozen test set:
    never prepared for, loaded by, or trained on. Only eval and baseline may read them (docs/BENCHMARK.md)."""
    return bool(BENCH_RE.search(session))


def prepare(a):
    import cv2
    import autolabel as al
    with open(os.path.join(a.boxes, "summary.json")) as f:
        rows = json.load(f)
    os.makedirs(a.out, exist_ok=True)
    jp = lambda r: os.path.join(a.boxes, r["session"], r["take"].replace("/", "_") + ".jsonl")
    rest = {}                                                 # (session, camera role) -> rest spots from the no-hands shot
    for r in rows:
        if r["take"] == "ref" and os.path.isfile(jp(r)):
            for role, lines in read_lines(jp(r)).items():
                rest[(r["session"], role)] = [c for c, _ in track_centres(lines).values()]
    exclude = {}
    if getattr(a, "exclude", None):
        with open(a.exclude) as f:
            exclude = json.load(f)                            # bystander.py: {session: {take: [[from_s, to_s], ...]}}
    left_out = 0
    index, total, skipped, stats = [], 0, 0, dict(side_known=0, side_open=0, rest_hands=0, two_side_known=0, two_side_open=0, sweep_frames=0, sweep_side_frames=0)
    bench = [r for r in rows if is_benchmark(r["session"])]
    if bench and len(bench) != len(rows):
        print(f"refusing: {len(bench)} of {len(rows)} takes are benchmark-room sessions mixed with training ones "
              f"(prepare benchmark sessions into their own cache, boxes folder with only them)", file=sys.stderr)
        return 2
    for n, r in enumerate(sorted(rows, key=lambda r: (r["session"], r["take"])), 1):
        tdir = os.path.join(a.shots, r["session"], r["take"])
        if not (os.path.isfile(jp(r)) and os.path.isfile(os.path.join(tdir, "frames.csv"))):
            print(f"[{n}/{len(rows)}] missing files for {r['session']} {r['take']}", flush=True)
            continue
        if hand_take_without_hands(r):
            print(f"[{n}/{len(rows)}] LEFT OUT {r['session']} {r['take']}: the shot id names a hand but the manifest lists no hands (would be read as a no-hands take)", flush=True)
            continue
        idx = al.read_index(tdir)
        want = len(r["hands"])
        imgs, labels, clips = [], [], {}
        spans = exclude.get(r["session"], {}).get(r["take"])
        by_role = read_lines(jp(r))
        t0 = min((ln["timestamp_ns"] for lines in by_role.values() for ln in lines), default=0) if spans else 0
        try:
            for role, lines in sorted(by_role.items()):
                st = r.get("cameras", {}).get(role, {})
                # A no-hands shot in which the teacher sees something in many frames but nothing lasting: hands or
                # clutter it cannot pin down. It must not teach "this is not a hand", so it is left out.
                if skip_empty_take(r, st, getattr(a, "keep_empty", None)):
                    skipped += len(lines)
                    continue
                sweep = want >= 1 and any(x in r["session"] for x in (getattr(a, "sweep", None) or ["sweep"]))
                if sweep:
                    labs = sweep_labels(lines, r["hands"], first_hand(a.shots, r["session"], r["take"]) if want == 2 else None)
                    known = sum(1 for lb in labs if lb and any(p[4] in (0, 1) for p in lb[0]))
                    stats["sweep_frames"] += sum(1 for lb in labs if lb)
                    stats["sweep_side_frames"] += known
                plan, must = take_plan(lines, r["hands"], rest.get((r["session"], role), []),
                                       first_hand(a.shots, r["session"], r["take"]) if want == 2 else None)
                cut = side_cutoff(lines) if want == 2 and any(s in (0, 1) for s in plan.values()) else None
                if want == 2 and not sweep:
                    stats["two_side_known" if any(s in (0, 1) for s in plan.values()) else "two_side_open"] += 1
                medians = track_centres(lines)
                if want == 1 and not sweep:
                    first = must[0] if isinstance(must, tuple) and must and not isinstance(must[0], str) else must
                    stats["side_known" if first is not None and plan.get(first) in (0, 1) else "side_open"] += 1
                    stats["rest_hands"] += sum(1 for k, s in plan.items() if s is not None and s != plan.get(first))
                for li, line in enumerate(lines):
                    # somebody else was in the room (bystander.py): not training data, in neither camera
                    if spans and any(x <= (line["timestamp_ns"] - t0) / 1e9 <= y for x, y in spans):
                        left_out += 1
                        continue
                    lab = labs[li] if sweep else frame_labels(line, plan, must, want, medians)
                    if lab is None:
                        skipped += 1
                        continue
                    if not sweep and cut is not None and line["frame"] >= cut:
                        lab = ([p[:4] + [-1] for p in lab[0]], lab[1])
                    node = line["node"]
                    if node not in clips:
                        clips[node] = al.Clip(tdir, node)
                    _, _, w, h, off = idx[node][line["frame"]]
                    im = clips[node].frame(w, h, off)
                    if im is None:
                        skipped += 1
                        continue
                    imgs.append(cv2.resize(im, (a.size, a.size), interpolation=cv2.INTER_AREA))
                    labels.append(dict(pos=lab[0], ign=lab[1], role=line["role"], frame=line["frame"]))
        finally:
            for c in clips.values():
                c.close()
        if not imgs:
            print(f"[{n}/{len(rows)}] {r['session']} {r['take']}: no usable frame", flush=True)
            continue
        name = f"{r['session']}__{r['take'].replace('/', '_')}.npz"
        np.savez(os.path.join(a.out, name), imgs=np.stack(imgs), labels=json.dumps(labels))
        index.append(dict(file=name, session=r["session"], take=r["take"], hands=r["hands"], frames=len(imgs)))
        total += len(imgs)
        print(f"[{n}/{len(rows)}] {r['session']} {r['take']}: {len(imgs)} frames", flush=True)
    with open(os.path.join(a.out, "index.json"), "w") as f:
        json.dump(dict(size=a.size, takes=index, stats=stats, benchmark=bool(bench)), f, indent=1)
    print(f"done: {total} frames from {len(index)} takes in {a.out} ({skipped} frames skipped: a hand without a box). "
          f"One-hand shots per camera: side known {stats['side_known']}, side left open {stats['side_open']}, "
          f"resting hands used {stats['rest_hands']}. Two-hand shots per camera: sides known "
          f"{stats['two_side_known']}, open {stats['two_side_open']}. Sweep takes: {stats['sweep_frames']} labelled frames per camera, "
          f"{stats['sweep_side_frames']} with a side. Left out for other people in the room: {left_out} frames")
    return 0 if total else 1


# --------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------
def is_val(session, take):
    """Every fifth take, chosen by name so that the split never changes between runs."""
    return zlib.crc32(f"{session}/{take}".encode()) % 5 == 0


def cache_bytes(cache):
    """Picture bytes the caches hold once loaded (frames x size x size), read from their index.json files."""
    if not isinstance(cache, str):
        return sum(cache_bytes(c) for c in cache)
    with open(os.path.join(cache, "index.json")) as f:
        index = json.load(f)
    if index.get("npy"):
        return 0                                              # memory-mapped: not held in RAM
    return sum(t.get("frames", 0) for t in index["takes"]) * index["size"] ** 2


def mem_available_bytes():
    try:
        with open("/proc/meminfo") as f:
            for ln in f:
                if ln.startswith("MemAvailable:"):
                    return int(ln.split()[1]) * 1024
    except OSError:
        pass
    return 0


def shardify(a):
    """Rewrites npz caches as one .npy per take (+ labels .json) so training can memory-map them: RAM no longer limits
    how many pictures a run sees. One take in memory at a time."""
    os.makedirs(a.out, exist_ok=True)
    takes, size, total = [], None, 0
    for cache in a.cache:
        with open(os.path.join(cache, "index.json")) as f:
            index = json.load(f)
        if size not in (None, index["size"]):
            raise SystemExit(f"{cache}: picture size differs")
        size = index["size"]
        for t in index["takes"]:
            base = f"{os.path.basename(os.path.normpath(cache))}__{os.path.splitext(t['file'])[0]}"
            z = np.load(os.path.join(cache, t["file"]))
            np.save(os.path.join(a.out, base + ".npy"), z["imgs"])
            with open(os.path.join(a.out, base + ".json"), "w") as f:
                f.write(str(z["labels"]))
            takes.append(dict(t, file=base + ".npy", labels_file=base + ".json"))
            total += t.get("frames", 0)
    with open(os.path.join(a.out, "index.json"), "w") as f:
        json.dump(dict(size=size, npy=True, takes=takes), f)
    print(f"done: {total} pictures, {len(takes)} takes, {total * size * size / 1e9:.1f} GB in {a.out}")
    return 0


def load_cache(cache, only=None, holdout=None, every=1, allow_benchmark=False, every_map=None):
    """One cache folder or a list of them (same picture size), e.g. the first recordings plus a later set.
    every_map (see parse_every_map) gives single sessions their own 'every'; other sessions use `every`.
    Rows with no hand box in a hand-named take (HAND_TAKE_RE) are skipped after the every-n slice: old shards kept box-less frames of
    r_point/r_turn (hand-shards-r3, 20261214_222623) as negatives, which would teach "a plainly visible hand is not a hand"."""
    if not isinstance(cache, str):
        size, items = None, []
        for c in cache:
            s, it = load_cache(c, only, holdout, every, allow_benchmark, every_map)
            if size not in (None, s):
                raise SystemExit(f"{c}: picture size {s} differs from {size}")
            size, items = s, items + it
        return size, items
    every_base = every
    with open(os.path.join(cache, "index.json")) as f:
        index = json.load(f)
    items = []
    if not allow_benchmark and (index.get("benchmark") or any(is_benchmark(t["session"]) for t in index["takes"])):
        raise SystemExit(f"{cache}: benchmark-room sessions are the frozen test set and can never be trained on (docs/BENCHMARK.md)")
    for t in index["takes"]:
        if only and not any(s in t["session"] for s in only):
            continue
        every = every_for(t["session"], every_base, every_map)
        if index.get("npy"):                                  # shardify output: pictures stay on the SSD, read through the page cache
            imgs = np.load(os.path.join(cache, t["file"]), mmap_mode="r")
            with open(os.path.join(cache, t["labels_file"])) as f:
                labels = json.load(f)
            if every > 1:
                imgs, labels = imgs[::every], labels[::every]
        else:
            z = np.load(os.path.join(cache, t["file"]))
            labels = json.loads(str(z["labels"]))
            imgs = z["imgs"]
        if every > 1 and not index.get("npy"):                                         # neighbouring frames are near copies: keep every n-th, free the rest
            imgs = np.ascontiguousarray(imgs[::every])
            labels = labels[::every]
        expect = bool(HAND_TAKE_RE.search(t["take"]))
        for k, lab in enumerate(labels):
            if expect and not lab["pos"]:                    # a hand-named take (r_point, both_palms ...): an empty row can only be an old-prepare leftover, never a negative
                continue
            items.append(dict(img=imgs[k], pos=lab["pos"], ign=lab["ign"], session=t["session"], take=t["take"],
                              role=lab["role"], frame=lab["frame"],
                              val=any(h in t["session"] for h in holdout) if holdout else is_val(t["session"], t["take"])))
    return index["size"], items


def warp_boxes(boxes, m, size):
    """Axis-aligned boxes (0..1) through a 2x3 pixel transform; returns (new box, kept fraction of its area) pairs."""
    out = []
    for b in boxes:
        x0, y0, x1, y1 = [v * size for v in b[:4]]
        pts = np.array([[x0, y0, 1], [x1, y0, 1], [x1, y1, 1], [x0, y1, 1]], np.float32) @ m.T
        nx0, ny0, nx1, ny1 = pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()
        full = max(1e-6, (nx1 - nx0) * (ny1 - ny0))
        cx0, cy0, cx1, cy1 = max(0, nx0), max(0, ny0), min(size, nx1), min(size, ny1)
        frac = max(0, cx1 - cx0) * max(0, cy1 - cy0) / full
        out.append(([cx0 / size, cy0 / size, cx1 / size, cy1 / size] + list(b[4:]), frac))
    return out


def paste_lights(img, pos, ign, rng, n_max=2, margin=0.02):
    """Paste 1..n_max synthetic overexposed light sources (a saturated ellipse of radius 2-10% of the picture, or a thin strip) with a soft glow into a copy of
    the grey picture. Never touches a hand box (pos), an ignore area (ign; a hand the teacher saw but did not keep) or the `margin` around them: candidate
    places are tested with the whole blob plus glow against every box, 20 tries, otherwise that light is dropped. Pixels inside those boxes are
    therefore unchanged. No label is added, so a light is a plain negative. A hand nobody boxed cannot be known here; the example sheet is for checking that by eye."""
    import cv2
    size = img.shape[0]
    out = np.ascontiguousarray(img).copy()
    boxes = [list(b[:4]) for b in list(pos) + list(ign)]
    for _ in range(int(rng.integers(1, n_max + 1))):
        for _try in range(20):
            cx, cy = rng.uniform(0.05, 0.95, 2)
            strip = rng.random() < 0.3
            if strip:
                length, wid, ang = rng.uniform(0.15, 0.40), rng.uniform(0.01, 0.03), rng.uniform(0, np.pi)
                hx, hy = abs(np.cos(ang)) * length / 2 + wid, abs(np.sin(ang)) * length / 2 + wid
            else:
                r = rng.uniform(0.02, 0.10)
                hx = hy = r
            glow = rng.uniform(0.01, 0.03)
            ex = hx + 3 * glow + margin                       # box around blob + glow + margin, in 0..1
            ey = hy + 3 * glow + margin
            x0, y0, x1, y1 = cx - ex, cy - ey, cx + ex, cy + ey
            if any(x0 < b[2] and b[0] < x1 and y0 < b[3] and b[1] < y1 for b in boxes):
                continue
            core = np.zeros((size, size), np.float32)
            if strip:
                dx, dy = np.cos(ang) * length / 2 * size, np.sin(ang) * length / 2 * size
                cv2.line(core, (int(cx * size - dx), int(cy * size - dy)), (int(cx * size + dx), int(cy * size + dy)), 1.0, max(1, int(wid * size)))
            else:
                cv2.ellipse(core, (int(cx * size), int(cy * size)), (max(1, int(r * size)), max(1, int(r * size * rng.uniform(0.6, 1.0)))), rng.uniform(0, 180), 0, 360, 1.0, -1)
            sig = max(0.5, glow * size)
            m = np.maximum(core, np.clip(cv2.GaussianBlur(core, (0, 0), sig) * 1.5, 0, 1))
            out = np.clip(out.astype(np.float32) * (1 - m) + 255.0 * m, 0, 255).astype(np.uint8)
            break
    return out


def augment(img, pos, ign, rng, shift=0.08, turn=15.0, noise_sigma=0.0, light_p=0.0):
    """Mirror (left and right swap with it), turn/zoom/shift, brightness, contrast curve, noise, blur.
    shift: how far the picture may be moved, as a share of its size. A large shift puts hands in places where the
    recordings never had them, so that the side cannot be read from the position alone.
    noise_sigma (gray levels, 0 = off): Gaussian noise added to the picture BEFORE the turn/zoom and brightness, where sensor noise is. For pictures that
    went through a codec, which removes some of it (measure it with twin_stats.py on the training takes: extra_sigma).
    light_p (0 = off): chance per picture of pasting synthetic overexposed lights away from every hand and ignore box (paste_lights), before the mirror and turn."""
    import cv2
    size = img.shape[0]
    pos, ign = [list(p) for p in pos], [list(g) for g in ign]
    if light_p > 0 and rng.random() < light_p:
        img = paste_lights(img, pos, ign, rng)
    if rng.random() < 0.5:
        img = img[:, ::-1]
        pos = [[1 - p[2], p[1], 1 - p[0], p[3], {0: 1, 1: 0}.get(p[4], -1)] for p in pos]
        ign = [[1 - g[2], g[1], 1 - g[0], g[3]] for g in ign]
    ang, sc = rng.uniform(-turn, turn), rng.uniform(0.8, 1.25)
    m = cv2.getRotationMatrix2D((size / 2, size / 2), ang, sc)
    m[:, 2] += rng.uniform(-shift, shift, 2) * size
    img = np.ascontiguousarray(img)
    if noise_sigma > 0:
        img = np.clip(img.astype(np.float32) + rng.normal(0, noise_sigma, img.shape).astype(np.float32), 0, 255)
    img = cv2.warpAffine(img, m, (size, size), flags=cv2.INTER_LINEAR, borderValue=0)
    m = m.astype(np.float32)
    ign = [b for b, frac in warp_boxes(ign, m, size) if frac > 0.05]
    new_pos = []
    for b, frac in warp_boxes(pos, m, size):
        if frac >= 0.6:
            new_pos.append(b)
        elif frac > 0.05:
            ign.append(b[:4])            # a hand mostly pushed out of the picture: do not judge that spot
    x = img.astype(np.float32) / 255.0
    x = np.clip(x * rng.uniform(0.6, 1.5), 0, 1) ** rng.uniform(0.7, 1.4)
    if rng.random() < 0.3:
        k = int(rng.choice([3, 5]))
        x = cv2.GaussianBlur(x, (k, k), 0)
    x = np.clip(x + rng.normal(0, rng.uniform(0, 0.025), x.shape).astype(np.float32), 0, 1)
    return x, new_pos, ign


def targets(pos, ign, size):
    """Training targets on the output grid: heat (1), side (1), box size and centre offset (4), and their masks."""
    g = size // STRIDE
    heat = np.zeros((g, g), np.float32)
    reg = np.zeros((4, g, g), np.float32)
    side = np.zeros((g, g), np.float32)
    pos_mask = np.zeros((g, g), np.float32)
    side_mask = np.zeros((g, g), np.float32)
    ignore = np.zeros((g, g), np.float32)
    for b in ign:
        x0, y0, x1, y1 = [int(np.clip(v * g, 0, g)) for v in (b[0], b[1], b[2] + 1.0 / g, b[3] + 1.0 / g)]
        ignore[y0:y1, x0:x1] = 1
    ys, xs = np.mgrid[0:g, 0:g].astype(np.float32)
    for b in pos:
        cx, cy = (b[0] + b[2]) / 2 * g, (b[1] + b[3]) / 2 * g
        bw, bh = max(1e-3, (b[2] - b[0]) * g), max(1e-3, (b[3] - b[1]) * g)
        ix, iy = int(np.clip(cx, 0, g - 1)), int(np.clip(cy, 0, g - 1))
        sigma = max(0.8, 0.18 * math.sqrt(bw * bh))
        heat = np.maximum(heat, np.exp(-((xs - ix) ** 2 + (ys - iy) ** 2) / (2 * sigma * sigma)))
        ignore[max(0, iy - 1):iy + 2, max(0, ix - 1):ix + 2] = 0
        pos_mask[iy, ix] = 1
        reg[:, iy, ix] = (math.log(bw), math.log(bh), cx - ix - 0.5, cy - iy - 0.5)
        if b[4] in (0, 1):
            side[iy, ix], side_mask[iy, ix] = b[4], 1
    return heat, reg, side, pos_mask, side_mask, ignore


def make_dataset(items, size, train, seed, shift=0.08, turn=15.0, noise_sigma=0.0, light_p=0.0):
    import torch

    class DS(torch.utils.data.Dataset):
        def __len__(self):
            return len(items)

        def __getitem__(self, i):
            it = items[i]
            if train:
                rng = np.random.default_rng((seed, i, int(torch.randint(0, 2 ** 31, (1,)).item())))
                x, pos, ign = augment(it["img"], it["pos"], it["ign"], rng, shift, turn, noise_sigma, light_p)
            else:
                x, pos, ign = it["img"].astype(np.float32) / 255.0, it["pos"], it["ign"]
            t = targets(pos, ign, size)
            return (torch.from_numpy(np.ascontiguousarray(x))[None],) + tuple(torch.from_numpy(v) for v in t) + (i,)

    return DS()


# --------------------------------------------------------------------------
# model
# --------------------------------------------------------------------------
def build_model(width=1.0):
    import torch.nn as nn
    import torch.nn.functional as F

    def c(v):
        return max(8, int(round(v * width / 8)) * 8)

    def conv(i, o, s=1):
        return nn.Sequential(nn.Conv2d(i, o, 3, s, 1, bias=False), nn.BatchNorm2d(o), nn.ReLU6(inplace=True))

    def ds(i, o, s=1):
        return nn.Sequential(nn.Conv2d(i, i, 3, s, 1, groups=i, bias=False), nn.BatchNorm2d(i), nn.ReLU6(inplace=True),
                             nn.Conv2d(i, o, 1, bias=False), nn.BatchNorm2d(o), nn.ReLU6(inplace=True))

    class Finder(nn.Module):
        """Input: grey picture 1 x S x S in 0..1. Output: 6 x S/8 x S/8 = hand heat, side (right), log w, log h, dx, dy."""

        def __init__(self):
            super().__init__()
            self.s2 = conv(1, c(16), 2)
            self.s4 = nn.Sequential(ds(c(16), c(32), 2), ds(c(32), c(32)))
            self.s8 = nn.Sequential(ds(c(32), c(64), 2), ds(c(64), c(64)), ds(c(64), c(64)))
            self.s16 = nn.Sequential(ds(c(64), c(128), 2), ds(c(128), c(128)), ds(c(128), c(128)), ds(c(128), c(128)))
            self.s32 = nn.Sequential(ds(c(128), c(128), 2), ds(c(128), c(128)))
            self.l16 = nn.Conv2d(c(128), c(64), 1)
            self.l32 = nn.Conv2d(c(128), c(64), 1)
            self.mix = nn.Sequential(ds(c(64), c(64)), ds(c(64), c(64)))
            self.head = nn.Conv2d(c(64), 6, 1)
            nn.init.constant_(self.head.bias, 0)
            self.head.bias.data[0] = -4.0          # start with "no hand anywhere"

        def forward(self, x):
            f8 = self.s8(self.s4(self.s2(x)))
            f16 = self.s16(f8)
            f32 = self.s32(f16)
            up = lambda t: F.interpolate(t, size=f8.shape[-2:], mode="nearest")
            return self.head(self.mix(f8 + up(self.l16(f16)) + up(self.l32(f32))))

    return Finder()


def loss_fn(out, heat, reg, side, pos_mask, side_mask, ignore):
    import torch
    import torch.nn.functional as F
    out = out.float()
    p = torch.sigmoid(out[:, 0]).clamp(1e-4, 1 - 1e-4)
    is_pos = heat.eq(1) & pos_mask.bool()
    keep = 1 - ignore
    pos_l = -(torch.log(p) * (1 - p) ** 2) * is_pos
    neg_l = -(torch.log(1 - p) * p ** 2 * (1 - heat) ** 4) * (~is_pos) * keep
    npos = pos_mask.sum().clamp(min=1)
    l_heat = (pos_l.sum() + neg_l.sum()) / npos
    l_reg = (F.l1_loss(out[:, 2:6], reg, reduction="none") * pos_mask[:, None]).sum() / npos
    l_side = (F.binary_cross_entropy_with_logits(out[:, 1], side, reduction="none") * side_mask).sum() / side_mask.sum().clamp(min=1)
    return l_heat + 0.5 * l_reg + l_side, dict(heat=float(l_heat.detach()), reg=float(l_reg.detach()), side=float(l_side.detach()))


def load_teachers(runs, size, device, ckpt="best.pt"):
    """Finished runs as frozen teachers (eval mode, no gradients). They must use the same picture size as the student."""
    import torch
    teachers = []
    rng_state = torch.get_rng_state()          # build_model draws random initial weights: without restoring the generator, the student's shuffling and augmentation would differ
    for run in runs:
        ck = torch.load(os.path.join(run, ckpt), map_location=device)
        if ck["size"] != size:
            raise SystemExit(f"teacher {run}: picture size {ck['size']} differs from {size}")
        t = build_model(ck["width"]).to(device)
        t.load_state_dict(ck["model"])
        t.eval()
        for q in t.parameters():
            q.requires_grad_(False)
        teachers.append(t)
    torch.set_rng_state(rng_state)
    return teachers


def teacher_targets(teachers, x):
    """Soft targets for ONE batch x (the batch the student sees, after augmentation, so picture and target always move together): the mean over the teachers
    of the heat probability and of the side probability, each B x g x g, no gradient."""
    import torch
    with torch.no_grad():
        outs = [t(x).float() for t in teachers]
        return torch.stack([torch.sigmoid(o[:, 0]) for o in outs]).mean(0), torch.stack([torch.sigmoid(o[:, 1]) for o in outs]).mean(0)


def soft_loss(out, q_heat, q_side, pos_mask):
    """Loss against the teachers' averaged outputs, scaled like the label loss.
    Heat: quality focal loss (Li et al., Generalized Focal Loss, NeurIPS 2020, built for soft targets): -|q - p|^2 (q log p + (1 - q) log(1 - p)) summed over cells and divided by the
    number of labelled hands in the batch (pos_mask.sum(), at least 1), exactly the normalisation of the label heat loss. It is 0 where the student equals the teachers, so the teachers' own
    entropy is not in it, and easy empty cells weigh as little as in the label loss.
    Side: cross-entropy against the soft side minus the teachers' own entropy (a KL, 0 when equal), only where the soft heat is above 0.5, averaged over those cells."""
    import torch
    import torch.nn.functional as F
    out = out.float()
    p = torch.sigmoid(out[:, 0]).clamp(1e-4, 1 - 1e-4)
    l_heat = (-((q_heat - p).abs() ** 2) * (q_heat * torch.log(p) + (1 - q_heat) * torch.log(1 - p))).sum() / pos_mask.sum().clamp(min=1)
    w = (q_heat > 0.5).float()
    qs = q_side.clamp(1e-6, 1 - 1e-6)
    ent = -(qs * torch.log(qs) + (1 - qs) * torch.log(1 - qs))
    l_side = ((F.binary_cross_entropy_with_logits(out[:, 1], q_side, reduction="none") - ent) * w).sum() / w.sum().clamp(min=1)
    return l_heat + l_side, dict(soft_heat=float(l_heat.detach()), soft_side=float(l_side.detach()))


def decode(out, thr, top=4):
    """Network output (B x 6 x g x g, torch) -> per picture a list of [x0, y0, x1, y1, score, p_right] in 0..1."""
    import torch
    import torch.nn.functional as F
    out = out.float()
    p = torch.sigmoid(out[:, 0])
    peak = (F.max_pool2d(p[:, None], 3, 1, 1)[:, 0] == p) & (p >= thr)
    g = p.shape[-1]
    res = []
    for b in range(p.shape[0]):
        ys, xs = torch.nonzero(peak[b], as_tuple=True)
        sc = p[b, ys, xs]
        order = torch.argsort(sc, descending=True)[:top]
        dets = []
        for k in order.tolist():
            y, x = int(ys[k]), int(xs[k])
            lw, lh, dx, dy = out[b, 2:6, y, x].tolist()
            cx, cy, bw, bh = x + 0.5 + dx, y + 0.5 + dy, math.exp(min(lw, 6)), math.exp(min(lh, 6))
            dets.append([(cx - bw / 2) / g, (cy - bh / 2) / g, (cx + bw / 2) / g, (cy + bh / 2) / g, float(sc[k]),
                         float(torch.sigmoid(out[b, 1, y, x]))])
        res.append(dets)
    return res


# --------------------------------------------------------------------------
# scoring
# --------------------------------------------------------------------------
def inside(cx, cy, b):
    return b[0] <= cx <= b[2] and b[1] <= cy <= b[3]


def score_frame(dets, pos, ign):
    """Counts for one picture: hands found, hands missed, false boxes, side right, side judged."""
    used, tp, fp, side_ok, side_n = set(), 0, 0, 0, 0
    for d in dets:
        cx, cy = (d[0] + d[2]) / 2, (d[1] + d[3]) / 2
        hit = next((k for k, b in enumerate(pos) if k not in used and inside(cx, cy, b)), None)
        if hit is not None:
            used.add(hit)
            tp += 1
            if pos[hit][4] in (0, 1):
                side_n += 1
                side_ok += int((d[5] >= 0.5) == (pos[hit][4] == 1))
        elif not any(inside(cx, cy, b) for b in list(ign) + [p[:4] for p in pos]):
            fp += 1
    return tp, len(pos) - tp, fp, side_ok, side_n


def evaluate(model, items, size, device, thrs, batch=64):
    import torch
    model.eval()
    outs = []
    with torch.no_grad():
        for k in range(0, len(items), batch):
            x = torch.from_numpy(np.stack([it["img"] for it in items[k:k + batch]])).float().div(255)[:, None].to(device)
            outs.append(model(x).float().cpu())
    out = torch.cat(outs) if outs else None
    return score_outputs(out, items, thrs), out


def score_outputs(out, items, thrs):
    """Scores network outputs (B x 6 x g x g, one per item) at each threshold: {str(thr): totals with f1, recall, precision, side_acc, per-group rows}."""
    table = {}
    for thr in thrs:
        dets = decode(out, thr) if out is not None else []
        tot = dict(tp=0, fn=0, fp=0, side_ok=0, side_n=0, frames=0, empty_frames=0, empty_alarm=0)
        groups = {}
        for it, d in zip(items, dets):
            tp, fn, fp, so, sn = score_frame(d, it["pos"], it["ign"])
            g = groups.setdefault(it["session"].split("_", 2)[-1], dict(tp=0, fn=0, fp=0, side_ok=0, side_n=0, frames=0))
            for t in (tot, g):
                t["tp"] += tp; t["fn"] += fn; t["fp"] += fp; t["side_ok"] += so; t["side_n"] += sn; t["frames"] += 1
            if not it["pos"]:
                tot["empty_frames"] += 1
                tot["empty_alarm"] += int(fp > 0)
        for t in [tot] + list(groups.values()):
            t["recall"] = round(t["tp"] / max(1, t["tp"] + t["fn"]), 4)
            t["precision"] = round(t["tp"] / max(1, t["tp"] + t["fp"]), 4)
            t["side_acc"] = round(t["side_ok"] / max(1, t["side_n"]), 4)
        tot["f1"] = round(2 * tot["recall"] * tot["precision"] / max(1e-9, tot["recall"] + tot["precision"]), 4)
        tot["groups"] = groups
        table[str(thr)] = tot
    return table


def sheets(path, items, out, thr, size, n=48, seed=0):
    import cv2
    rng = np.random.default_rng(seed)
    pick = sorted(rng.choice(len(items), size=min(n, len(items)), replace=False).tolist())
    dets = decode(out[pick], thr)
    pics = []
    for i, d in zip(pick, dets):
        it = items[i]
        o = cv2.cvtColor(cv2.resize(it["img"], (384, 384)), cv2.COLOR_GRAY2BGR)
        px = lambda b: tuple(int(v * 384) for v in b[:4])
        for b in it["ign"]:
            x0, y0, x1, y1 = px(b)
            cv2.rectangle(o, (x0, y0), (x1, y1), (110, 110, 110), 1)
        for b in it["pos"]:
            x0, y0, x1, y1 = px(b)
            cv2.rectangle(o, (x0, y0), (x1, y1), (255, 255, 255), 1)
        for b in d:
            x0, y0, x1, y1 = px(b)
            col = (255, 160, 0) if b[5] >= 0.5 else (0, 200, 255)
            cv2.rectangle(o, (x0, y0), (x1, y1), col, 2)
            cv2.putText(o, f"{'R' if b[5] >= 0.5 else 'L'} {b[4]:.2f}", (x0, max(12, y0 - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1)
        cv2.putText(o, f"{it['session'][-10:]} {it['take']} {it['role'][5:]}", (4, 380), cv2.FONT_HERSHEY_SIMPLEX, 0.35, (255, 255, 255), 1)
        pics.append(o)
    for k in range(0, len(pics), 24):
        chunk = pics[k:k + 24] + [np.zeros_like(pics[0])] * (-len(pics[k:k + 24]) % 6)
        cv2.imwrite(f"{path}_{k // 24}.jpg", np.vstack([np.hstack(chunk[r:r + 6]) for r in range(0, len(chunk), 6)]),
                    [cv2.IMWRITE_JPEG_QUALITY, 80])


# --------------------------------------------------------------------------
# progress page
# --------------------------------------------------------------------------
def svg_chart(title, series, width=560, height=220, ymax=None):
    """series: {name: [(x, y)]}. A small line chart as inline SVG, no libraries."""
    pts = [p for v in series.values() for p in v]
    if not pts:
        return ""
    x1 = max(1, max(p[0] for p in pts))
    y1 = ymax or max(1e-6, max(p[1] for p in pts))
    cols = ["#2563eb", "#dc2626", "#059669", "#d97706"]
    out = [f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
           f'<text x="40" y="16" font-size="14" font-weight="600">{title}</text>',
           f'<rect x="40" y="24" width="{width - 50}" height="{height - 50}" fill="none" stroke="#bbb"/>',
           f'<text x="4" y="32" font-size="11">{y1:.2f}</text><text x="4" y="{height - 26}" font-size="11">0</text>',
           f'<text x="{width - 40}" y="{height - 8}" font-size="11">epoch {x1}</text>']
    for k, (name, v) in enumerate(series.items()):
        if not v:
            continue
        xy = " ".join(f"{40 + (x / x1) * (width - 50):.1f},{24 + (1 - min(y, y1) / y1) * (height - 50):.1f}" for x, y in v)
        out.append(f'<polyline points="{xy}" fill="none" stroke="{cols[k % 4]}" stroke-width="2"/>')
        out.append(f'<text x="{50 + 130 * k}" y="{height - 8}" font-size="12" fill="{cols[k % 4]}">{name}: {v[-1][1]:.3f}</text>')
    return "".join(out) + "</svg>"


def write_progress(out, history, epochs, info, done=None):
    """progress.html in the run folder: reloads itself every 10 s while training runs."""
    ev = [r for r in history if "recall" in r]
    last = history[-1] if history else {}
    charts = svg_chart("Training error (lower is better)", {k: [(r["epoch"], r[k]) for r in history] for k in ("heat", "reg", "side")})
    charts += svg_chart("Check on unseen takes (higher is better)",
                        {n: [(r["epoch"], r[k]) for r in ev] for n, k in (("hands found", "recall"), ("boxes correct", "precision"),
                                                                          ("side right", "side_acc"))}, ymax=1.0)
    pics = "".join(f'<img src="{n}?e={len(ev)}" style="max-width:100%;margin-top:8px">'
                   for n in sorted(os.listdir(out)) if n.startswith("live_") and n.endswith(".jpg"))
    state = done or f"epoch {last.get('epoch', 0)} of {epochs}, {last.get('minutes', 0)} min so far"
    html = (f'<!doctype html><meta charset="utf-8">{"" if done else "<meta http-equiv=refresh content=10>"}'
            f'<title>Hand finder training</title><body style="font-family:sans-serif;margin:16px;background:#fafafa">'
            f'<h2 style="margin:0">Hand finder training: {state}</h2><p style="color:#555">{info}</p>{charts}'
            f'<p style="color:#555">Pictures from takes the model never trained on. White box = teacher, blue = model says '
            f'right hand, yellow = model says left hand, grey = area not judged.</p>{pics}</body>')
    tmp = os.path.join(out, "progress.html.tmp")
    with open(tmp, "w") as f:
        f.write(html)
    os.replace(tmp, os.path.join(out, "progress.html"))


# --------------------------------------------------------------------------
# train
# --------------------------------------------------------------------------
def train(a):
    import torch
    try:
        import cv2
        cv2.setNumThreads(0)
    except ImportError:
        pass
    torch.manual_seed(a.seed)
    np.random.seed(a.seed)
    os.makedirs(a.out, exist_ok=True)
    need = cache_bytes(a.cache)
    every = max(1, a.every)
    if not a.every and need > a.mem_gb * 1e9:
        every = int(-(-need // (a.mem_gb * 1e9)))
        print(f"pictures would take {need / 1e9:.1f} GB (limit {a.mem_gb} GB): keeping every {every}th frame of each take", flush=True)
    need //= every
    have = mem_available_bytes()
    if have and need > have:
        print(f"not enough free memory for the caches: about {need / 1e9:.1f} GB of pictures against {have / 1e9:.1f} GB "
              f"available. Use fewer caches (or --sessions) or free memory.", file=sys.stderr)
        return 1
    if have and need > have - 3e9:
        print(f"WARNING: the caches need about {need / 1e9:.1f} GB of {have / 1e9:.1f} GB available; the loader workers "
              f"and the graphics driver need more. Watch for swapping.", flush=True)
    size, items = load_cache(a.cache, a.sessions, a.holdout, every, every_map=parse_every_map(a.every_map))
    tr = [it for it in items if not it["val"]]
    va = [it for it in items if it["val"]]
    if not tr or not va:
        print(f"not enough data: {len(tr)} training and {len(va)} check pictures", file=sys.stderr)
        return 1
    device = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
    model = build_model(a.width).to(device)
    params = sum(p.numel() for p in model.parameters())
    print(f"{len(tr)} training pictures, {len(va)} check pictures (takes never trained on), picture {size} px, "
          f"{params / 1e3:.0f}k weights, {device}", flush=True)
    info = f"{len(tr)} training pictures, {len(va)} check pictures, {params / 1e3:.0f}k weights, on {device}"
    write_progress(a.out, [], a.epochs, info)
    dl = torch.utils.data.DataLoader(make_dataset(tr, size, True, a.seed, a.shift, a.turn, a.noise_sigma, a.light_aug), batch_size=a.batch, shuffle=True, drop_last=len(tr) > a.batch,
                                     num_workers=a.workers, persistent_workers=a.workers > 0, pin_memory=device == "cuda", multiprocessing_context=("fork" if a.workers > 0 and "fork" in __import__("multiprocessing").get_all_start_methods() else None))
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
    steps = max(1, a.epochs * len(dl))
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=steps, pct_start=0.1)
    scaler = torch.amp.GradScaler(device, enabled=device == "cuda")
    teachers = load_teachers(a.teachers, size, device) if a.teachers else []
    if teachers:
        print(f"{len(teachers)} frozen teachers ({', '.join(os.path.basename(r.rstrip('/')) for r in a.teachers)}), soft loss weight {a.soft_weight}: label loss + {a.soft_weight} x loss against their "
              f"averaged outputs on the same augmented pictures (training pictures only)", flush=True)
    ema = None
    if a.ema > 0:
        import copy
        ema = copy.deepcopy(model).to(device)
        for q in ema.parameters():
            q.requires_grad_(False)
        print(f"EMA of the weights, decay {a.ema} per step: horizon about {1 / (1 - a.ema) / max(1, len(dl)):.2f} epochs of {len(dl)} steps; ema.pt = the EMA at the last epoch", flush=True)
    thrs = (0.2, 0.3, 0.4, 0.5, 0.6)
    best, history, t0 = None, [], time.time()
    for ep in range(1, a.epochs + 1):
        model.train()
        agg, nb, t_ep = {}, 0, time.time()
        for x, heat, reg, side, pm, sm, ign, _ in dl:
            x, heat, reg, side, pm, sm, ign = [t.to(device, non_blocking=True) for t in (x, heat, reg, side, pm, sm, ign)]
            with torch.autocast(device, enabled=device == "cuda"):
                out = model(x)
            loss, parts = loss_fn(out, heat, reg, side, pm, sm, ign)
            if teachers:
                with torch.autocast(device, enabled=device == "cuda"):
                    q_heat, q_side = teacher_targets(teachers, x)
                l_soft, sparts = soft_loss(out, q_heat, q_side, pm)
                loss = loss + a.soft_weight * l_soft
                parts = {**parts, **sparts}
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            scaler.step(opt)
            scaler.update()
            sched.step()
            if ema is not None:
                with torch.no_grad():
                    torch._foreach_mul_(list(ema.parameters()), a.ema)
                    torch._foreach_add_(list(ema.parameters()), [q.detach() for q in model.parameters()], alpha=1 - a.ema)
                    for be, b in zip(ema.buffers(), model.buffers()):
                        be.copy_(b)
            for k, v in parts.items():
                agg[k] = agg.get(k, 0.0) + v
            nb += 1
        row = dict(epoch=ep, **{k: round(v / max(1, nb), 4) for k, v in agg.items()}, minutes=round((time.time() - t0) / 60, 1))
        row["train_seconds"], row["steps"] = round(time.time() - t_ep, 2), nb          # training part of the epoch only (before the check evaluation)
        if device == "cuda":
            row["gpu_mb"] = int(torch.cuda.max_memory_allocated() / 2 ** 20)
        if ep % a.eval_every == 0 or ep == a.epochs:
            table, vout = evaluate(model, va, size, device, thrs)
            thr, m = max(table.items(), key=lambda kv: kv[1]["f1"])
            sheets(os.path.join(a.out, "live"), va, vout, float(thr), size, n=24, seed=a.seed)
            # one number to pick the epoch: finding hands counts fully, naming the side half (later epoch wins a tie)
            row.update(thr=float(thr), recall=m["recall"], precision=m["precision"], side_acc=m["side_acc"], f1=m["f1"],
                       pick=round(m["f1"] + 0.5 * m["side_acc"] - a.pick_alarm * m["empty_alarm"] / max(1, m["empty_frames"]), 4))
            if best is None or row["pick"] >= best["pick"]:
                best = dict(row)
                torch.save(dict(model=model.state_dict(), width=a.width, size=size, thr=float(thr)), os.path.join(a.out, "best.pt"))
        history.append(row)
        print(json.dumps(row), flush=True)
        with open(os.path.join(a.out, "history.json"), "w") as f:
            json.dump(history, f, indent=1)
        write_progress(a.out, history, a.epochs, info)
    ema_info = None
    if ema is not None:                                    # the averaged weights at the last epoch: no checkpoint choice, so no choice noise
        table_e, _ = evaluate(ema, va, size, device, thrs)
        thr_e, m_e = max(table_e.items(), key=lambda kv: kv[1]["f1"])
        torch.save(dict(model=ema.state_dict(), width=a.width, size=size, thr=float(thr_e)), os.path.join(a.out, "ema.pt"))
        ema_info = dict(threshold=float(thr_e), check=m_e)
        print(f"ema.pt: threshold {thr_e}, check f1 {m_e['f1']}, side {m_e['side_acc']}, false alarm in {m_e['empty_alarm']}/{m_e['empty_frames']} no-hands pictures", flush=True)
    ck = torch.load(os.path.join(a.out, "best.pt"), map_location=device)
    model.load_state_dict(ck["model"])
    table, out = evaluate(model, va, size, device, thrs)
    train_table, _ = evaluate(model, tr[:: max(1, len(tr) // 3000)], size, device, (ck["thr"],))
    sheets(os.path.join(a.out, "check"), va, out, ck["thr"], size, seed=a.seed)
    model.eval().cpu()
    x1 = torch.rand(1, 1, size, size)
    torch.set_num_threads(1)
    with torch.no_grad():
        for _ in range(3):
            model(x1)
        t = time.time()
        for _ in range(20):
            model(x1)
    cpu_ms = round((time.time() - t) / 20 * 1000, 2)
    onnx_note = "written"
    try:
        torch.onnx.export(model, x1, os.path.join(a.out, "model.onnx"), input_names=["image"], output_names=["out"], opset_version=17,
                          dynamo=False)
    except Exception as e:
        onnx_note = f"not written: {e!r}"
    metrics = dict(best_epoch=best["epoch"], threshold=ck["thr"], check=table[str(ck["thr"])], check_by_threshold=table,
                   train_sample=train_table[str(ck["thr"])], weights=params, picture=size, pc_cpu_ms_one_thread=cpu_ms,
                   ema=ema_info, training_pictures=len(tr), check_pictures=len(va), onnx=onnx_note, minutes=round((time.time() - t0) / 60, 1),
                   args={k: v for k, v in vars(a).items() if k != "fn"})
    with open(os.path.join(a.out, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=1)
    m = metrics["check"]
    write_progress(a.out, history, a.epochs, info, done=f"finished, best epoch {best['epoch']}: finds {m['recall'] * 100:.1f}% of hands, "
                   f"side right {m['side_acc'] * 100:.1f}%")
    print(f"done: best epoch {best['epoch']}, threshold {ck['thr']}: finds {m['recall'] * 100:.1f}% of the teacher's hands, "
          f"{m['precision'] * 100:.1f}% of its boxes are hands, side right in {m['side_acc'] * 100:.1f}% of one-hand shots, "
          f"false alarm in {m['empty_alarm']}/{m['empty_frames']} no-hands pictures. {params / 1e3:.0f}k weights, "
          f"{cpu_ms} ms per picture on one PC core. onnx {onnx_note}. Results: {a.out}")
    return 0


def evaluate_run(a):
    """Scores a finished training run on other pictures, without training again: e.g. a model trained on reviewed
    sessions, checked on a new person's sessions. One row per session."""
    import torch
    device = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(os.path.join(a.run, a.ckpt), map_location=device)
    size, items = load_cache(a.cache, a.sessions, None, allow_benchmark=True)
    if not items:
        print("no pictures match", file=sys.stderr)
        return 1
    if size != ck["size"]:
        print(f"the run wants {ck['size']} px pictures, the cache has {size}", file=sys.stderr)
        return 1
    model = build_model(ck["width"]).to(device)
    model.load_state_dict(ck["model"])
    thrs = tuple(a.thr) if a.thr else (ck["thr"],)
    table, out = evaluate(model, items, size, device, thrs)
    m = table[str(ck["thr"])] if not a.thr else table[str(thrs[0])]
    if a.thr:                                              # diagnosis only: how much of a score difference is the threshold. Never to choose a threshold on a test room.
        for t in thrs:
            g = table[str(t)]
            print(f"DIAGNOSIS threshold {t} (checkpoint's own {ck['thr']}): f1 {g['f1']}, finds {g['recall']:.3f}, boxes right {g['precision']:.3f}, side right {g['side_acc']:.3f}, "
                  f"false boxes {g['fp']}, empty alarms {g['empty_alarm']}/{g['empty_frames']}")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(dict(run=a.run, threshold=(thrs[0] if a.thr else ck["thr"]), pictures=len(items), all=m, **(dict(by_threshold={str(t): table[str(t)] for t in thrs}, diagnosis_only=True) if a.thr else {})), f, indent=1)
    if a.sheets:
        sheets(a.sheets, items, out, ck["thr"], size)
    rows = [("all", m)] + sorted(m["groups"].items())
    for name, g in rows:
        print(f"{name}: {g['frames']} pictures, finds {g['recall'] * 100:.1f}%, boxes right {g['precision'] * 100:.1f}%, "
              f"side right {g['side_acc'] * 100:.1f}% of {g['side_n']} sided hands")
    print(f"done: {a.out}")
    return 0


def baseline(a):
    """Scores MediaPipe's boxes (autolabel.py output) with the same yardstick, on the same check pictures as a run."""
    size, items = load_cache(a.cache, None, a.holdout, allow_benchmark=True)
    va = [it for it in items if it["val"]]
    cache = {}
    out = {}
    for flip in (False, True):
        tot = dict(tp=0, fn=0, fp=0, side_ok=0, side_n=0, frames=0, missing=0, empty_frames=0, empty_alarm=0)
        for it in va:
            key = (it["session"], it["take"])
            if key not in cache:
                path = os.path.join(a.labels, it["session"], it["take"].replace("/", "_") + ".jsonl")
                cache[key] = {}
                if os.path.isfile(path):
                    with open(path) as f:
                        for raw in f:
                            ln = json.loads(raw)
                            cache[key][(ln["role"], ln["frame"])] = ln
            ln = cache[key].get((it["role"], it["frame"]))
            if ln is None:
                tot["missing"] += 1
                continue
            w, h = ln["width"], ln["height"]
            dets = [[d["box"][0] / w, d["box"][1] / h, d["box"][2] / w, d["box"][3] / h, d["score"],
                     float((d["mp_side"] == "right") != flip)] for d in ln["hands"]]
            tp, fn, fp, so, sn = score_frame(dets, it["pos"], it["ign"])
            tot["tp"] += tp; tot["fn"] += fn; tot["fp"] += fp; tot["side_ok"] += so; tot["side_n"] += sn; tot["frames"] += 1
            if not it["pos"]:
                tot["empty_frames"] += 1
                tot["empty_alarm"] += int(fp > 0)
        tot["recall"] = round(tot["tp"] / max(1, tot["tp"] + tot["fn"]), 4)
        tot["precision"] = round(tot["tp"] / max(1, tot["tp"] + tot["fp"]), 4)
        tot["side_acc"] = round(tot["side_ok"] / max(1, tot["side_n"]), 4)
        out["side_as_given" if not flip else "side_mirrored"] = tot
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    g = out["side_as_given"]
    print(f"done: MediaPipe on {g['frames']} check pictures ({g['missing']} without a MediaPipe line): finds "
          f"{g['recall'] * 100:.1f}% of the teacher's hands, {g['precision'] * 100:.1f}% of its boxes are hands, side right "
          f"{g['side_acc'] * 100:.1f}% as given / {out['side_mirrored']['side_acc'] * 100:.1f}% mirrored. {a.out}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("shots")
    p.add_argument("boxes")
    p.add_argument("--out", required=True)
    p.add_argument("--size", type=int, default=384)
    p.add_argument("--sweep", nargs="*", default=["sweep"],
                   help="sessions whose name contains one of these are moving takes and use the sweep label rules")
    p.add_argument("--exclude", help="exclude.json from bystander.py: time spans with other people in the room")
    p.add_argument("--keep-empty", nargs="*", default=None,
                   help="take-id starts of no-hands takes that are never skipped for teacher boxes (default none_look)")
    p.set_defaults(fn=prepare)
    sh = sub.add_parser("shardify", help="npz caches -> memory-mappable .npy takes (no RAM limit when training)")
    sh.add_argument("cache", nargs="+")
    sh.add_argument("--out", required=True)
    sh.set_defaults(fn=shardify)
    t = sub.add_parser("train")
    t.add_argument("cache", nargs="+", help="one or more prepare folders")
    t.add_argument("--out", required=True)
    t.add_argument("--sessions", nargs="*", help="only sessions whose name contains one of these")
    t.add_argument("--holdout", nargs="*", help="check on these whole sessions (name contains) instead of every fifth take")
    t.add_argument("--epochs", type=int, default=60)
    t.add_argument("--batch", type=int, default=64)
    t.add_argument("--lr", type=float, default=2e-3)
    t.add_argument("--width", type=float, default=1.0)
    t.add_argument("--shift", type=float, default=0.08, help="largest picture shift in training, share of the picture")
    t.add_argument("--turn", type=float, default=15.0, help="largest picture turn in training, degrees")
    t.add_argument("--workers", type=int, default=8)
    t.add_argument("--every", type=int, default=0, help="keep every n-th picture of each take (0 = automatic, only when the pictures exceed --mem-gb)")
    t.add_argument("--noise-sigma", type=float, default=0.0, help="extra Gaussian noise (gray levels, 0..255) added to training pictures before turn and brightness; 0 = off. Value: twin_stats.py extra_sigma of the TRAINING takes")
    t.add_argument("--light-aug", type=float, default=0.0, help="chance per training picture of pasting 1-2 synthetic overexposed lights (negatives) away from all hand and ignore boxes; 0 = off (docs/STABILITY-TEST.md)")
    t.add_argument("--teachers", nargs="*", default=None, help="finished run folders (best.pt) used as frozen teachers: the student also learns the average of their outputs on the same augmented training pictures (docs/STABILITY-TEST.md, step 2)")
    t.add_argument("--soft-weight", type=float, default=0.5, help="weight of the soft loss against the teachers (label loss + weight x soft loss)")
    t.add_argument("--ema", type=float, default=0.0, help="keep an exponential moving average of the weights (decay per step, e.g. 0.999; 0 = off) and write it as ema.pt next to best.pt; "
                   "best.pt is unchanged, so one run gives both models")
    t.add_argument("--pick-alarm", type=float, default=0.0, help="choose the epoch by f1 + 0.5 side - W * (false alarms / no-hands pictures) on the check pictures; 0 = old rule")
    t.add_argument("--every-map", default="", help="own --every per session: 'REGEX=N;REGEX=N' on the session name, first match wins, others use --every")
    t.add_argument("--mem-gb", type=float, default=12.0, help="most GB of pictures to hold in memory (loader workers and the driver need the rest)")
    t.add_argument("--eval-every", type=int, default=5)
    t.add_argument("--seed", type=int, default=1)
    t.add_argument("--device", default=None)
    t.set_defaults(fn=train)
    e = sub.add_parser("eval", help="score a finished run on other pictures, no training")
    e.add_argument("run", help="training run folder with best.pt")
    e.add_argument("cache", nargs="+")
    e.add_argument("--out", required=True, help="json file to write")
    e.add_argument("--sessions", nargs="*", help="only sessions whose name contains one of these")
    e.add_argument("--sheets", help="file name start for pictures with the model's boxes, e.g. <folder>/check")
    e.add_argument("--ckpt", default="best.pt", help="checkpoint file of the run folder (ema.pt = the averaged weights of a run trained with --ema)")
    e.add_argument("--thr", type=float, nargs="*", default=None, help="DIAGNOSIS ONLY: score at these thresholds instead of the checkpoint's own (chosen on the check set). Never use it to pick a threshold on a test room")
    e.add_argument("--device", default=None)
    e.set_defaults(fn=evaluate_run)
    b = sub.add_parser("baseline")
    b.add_argument("cache")
    b.add_argument("labels", help="autolabel.py output folder (MediaPipe)")
    b.add_argument("--out", required=True, help="json file to write")
    b.add_argument("--holdout", nargs="*")
    b.set_defaults(fn=baseline)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
