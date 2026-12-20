#!/usr/bin/env python3
"""Bulk finger labelling with WiLoR (+ RTMPose agreement), resumable and shareable between machines (PC + laptop). Needs the WiLoR checkout
as cwd (same as wilor_probe.py), MANO + weights present, weights_only stays on (load_wilor only).

Unit of work = one take. For every take with a box file the runner
  1. claims it (claims dir: file <session>__<take>.claim, created with O_EXCL, mtime refreshed while working; a claim older than
     --stale seconds is taken over, so a killed runner leaves nothing blocked),
  2. labels up to --per-take hand crops (evenly spread over the take),
  3. writes <out>/<session>/<take>.jsonl.tmp then renames it to .jsonl and drops <session>__<take>.done into the claims dir.
Any take with a .done file (in the claims dir or as an existing output) is skipped. Kill it any time (Ctrl-C / pkill -f wilor_label):
a half-written take is discarded and re-claimed after --stale. Two machines can share one claims dir (NAS) or two copies synced with
rsync; --order rev makes the second machine start from the other end of the queue, so they meet in the middle (a rare duplicate is harmless).

Rules built in: only role "hand" boxes (no box = unknown, nothing is invented); sessions named *_bench* (frozen test set) are never labelled;
--exclude drops bystander time spans; Dec 19 living-room sessions (TV) need --tv-filter DIR (tv_filter.py): hands centred on a lit TV are dropped, SKIP_TAKES left out whole.

Output line (one hand crop): {session, take, node, track, frame, side, box[4], x0, y0, s,
  wilor[21][2], rtm[21][2], rtm_score (RTMPose mean SimCC peak; low = probably not a hand), dist (mean point distance / crop side), tier ("keep" <2%, "weak" 2-5%, "drop" >5%)}   points in PICTURE pixels.

    cd ~/finger/WiLoR && PYTHONPATH=$PWD PYOPENGL_PLATFORM=egl nice -n 10 python /path/train/wilor_label.py ROOT --boxes B1 [B2..] \
        --out OUT --claims CLAIMS --rtmpose model.onnx [--order rev] [--rot180] [--max-takes N]
"""
import argparse
import json
import os
import re
import socket
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finger_probe as fp

TIERS = ((0.02, "keep"), (0.05, "weak"))


def tier(d):
    for lim, name in TIERS:
        if d < lim:
            return name
    return "drop"


BENCH_RE = re.compile(r"_bench[a-z0-9]*(_|$)")
TV_SESSION = ("20261219", "livingroom")


# takes whose boxes sit tight on the fingers (palm missed): widen the box before cropping (hand-finder thread, Dec 20)
BOX_SCALE = {("20261219_145102", "cross_right_first_2"): 1.6}


def box_scale(session, take):
    return next((v for (s, t), v in BOX_SCALE.items() if session.startswith(s) and take == t), 1.0)


def load_tv_filter(path):
    """train/tv_filter.py from the hand-finder branch (claude/rim-and-bedtime); imported from the given folder, not copied."""
    sys.path.insert(0, path)
    import tv_filter
    return tv_filter


def make_keep(session, take, exclude=None, tv=None):
    """Box filter for finger_probe.collect (called with the picture): bystander time spans (exclude.json {session: {take: [[from_s, to_s]]}});
    on Dec 19 living-room sessions (tv = the tv_filter module) the window-aware blob rule of tv_filter (a hand box centred on a lit screen is
    dropped) and tv_filter.SKIP_TAKES (whole takes). Dropped = unknown, never "no hand"."""
    spans = (exclude or {}).get(session, {}).get(take) or []
    use_tv = tv is not None and is_tv_session(session)
    if use_tv and take in tv.SKIP_TAKES.get(session, ()):
        return lambda r, d, sec, img=None: False
    cache = {}

    def keep(r, d, sec, img=None):
        if any(a <= sec <= b for a, b in spans):
            return False
        if use_tv and img is not None:
            k = (r["node"], r["frame"])
            if k not in cache:
                cache.clear()
                cache[k] = tv.tv_blobs(img, tv.WINDOW.get(r["role"]))
            if tv.box_on_tv(img, d["box"], cache[k], frac=1.0):  # frac 1.0 = saturation rule off (it dropped real hands)
                return False
        return True
    return keep


def is_tv_session(session):
    return all(t in session for t in TV_SESSION)


def queue(boxes_dirs, sessions=None, tv_ok=False):
    """[(session, take, box_file)] over all box dirs, rejected takes skipped, sorted; a session in several dirs: the first dir wins."""
    seen, out = set(), []
    for bd in boxes_dirs:
        for s in sorted(os.listdir(bd)):
            sd = os.path.join(bd, s)
            if s in seen or not os.path.isdir(sd) or (sessions and not any(x in s for x in sessions)):
                continue
            if BENCH_RE.search(s) or (is_tv_session(s) and not tv_ok):  # test set never labelled; TV sessions only with a TV region
                continue
            seen.add(s)
            for n in sorted(os.listdir(sd)):
                if n.endswith(".jsonl") and not n.startswith("rejected_"):
                    out.append((s, n[:-6], os.path.join(sd, n)))
    return out


class Claims:
    def __init__(self, d, stale=900):
        self.d, self.stale = d, stale
        os.makedirs(d, exist_ok=True)

    def path(self, s, t, ext):
        return os.path.join(self.d, f"{s}__{t}.{ext}")

    def done(self, s, t):
        return os.path.exists(self.path(s, t, "done"))

    def claim(self, s, t):
        p = self.path(s, t, "claim")
        for _ in range(2):
            try:
                fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{socket.gethostname()} {os.getpid()}\n".encode())
                os.close(fd)
                return True
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(p) < self.stale:
                        return False
                    os.remove(p)  # stale: the owner died
                except FileNotFoundError:
                    pass
        return False

    def touch(self, s, t):
        try:
            os.utime(self.path(s, t, "claim"))
        except FileNotFoundError:
            pass

    def finish(self, s, t):
        open(self.path(s, t, "done"), "w").write(f"{socket.gethostname()} {time.strftime('%F %T')}\n")
        try:
            os.remove(self.path(s, t, "claim"))
        except FileNotFoundError:
            pass


def done_keys(path):
    """{(node, track, frame)} already labelled in an earlier pass's file for the same take (missing file -> empty)."""
    keys = set()
    if path and os.path.isfile(path):
        with open(path) as f:
            for ln in f:
                if ln.strip():
                    r = json.loads(ln)
                    keys.add((str(r["node"]), str(r["track"]), r["frame"]))
    return keys


def label_take(root, session, take, boxfile, wilor, rtm, out, per_take, touch=lambda: None, keep=None, scale=1.0, skip_dir=None):
    """Write <out>/<session>/<take>.jsonl atomically. Returns the number of labelled crops."""
    boxes_dir = os.path.dirname(os.path.dirname(boxfile))
    items = fp.collect(root, boxes_dir, session, [take], per_take, geom=True, keep=keep, box_scale=scale)
    skip = done_keys(os.path.join(skip_dir, session, take + ".jsonl")) if skip_dir else set()
    rows = []
    for tid, fr, crop, g in items:
        _, node_, track_ = tid.split(":", 2)
        if (node_, track_, fr) in skip:
            continue
        ref, rsc = rtm(crop)
        pts, _, side, _ = wilor(crop, g, ref)
        d = float(np.mean(np.linalg.norm(pts - ref, axis=1)) / fp.CROP)
        k = g["s"] / fp.CROP
        full = lambda p: (p * k + np.array([g["x0"], g["y0"]])).round(1).tolist()
        _, node, track = tid.split(":", 2)
        rows.append(dict(session=session, take=take, node=node, track=track, frame=fr, side="right" if side else "left",
                         box=[round(float(v), 1) for v in g["box"]], x0=g["x0"], y0=g["y0"], s=g["s"],
                         wilor=full(pts), rtm=full(ref), rtm_score=round(float(rsc), 3), dist=round(d, 4), tier=tier(d)))
        touch()
    od = os.path.join(out, session)
    os.makedirs(od, exist_ok=True)
    tmp = os.path.join(od, take + ".jsonl.tmp")
    with open(tmp, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    os.replace(tmp, os.path.join(od, take + ".jsonl"))
    return len(rows)


def work(root, q, out, claims, wilor, rtm, per_take, max_takes=None, log=print, exclude=None, tv=None, skip_dir=None):
    done_n = 0
    for s, t, bf in q:
        if max_takes is not None and done_n >= max_takes:
            break
        if claims.done(s, t) or os.path.exists(os.path.join(out, s, t + ".jsonl")):
            continue
        if not claims.claim(s, t):
            continue
        t0 = time.time()
        try:
            n = label_take(root, s, t, bf, wilor, rtm, out, per_take, touch=lambda: claims.touch(s, t),
                           keep=make_keep(s, t, exclude, tv), scale=box_scale(s, t), skip_dir=skip_dir)
        except FileNotFoundError as e:  # recording not reachable on this machine (not copied): release, someone else may have it
            log(f"skip {s}/{t}: {e}")
            try:
                os.remove(claims.path(s, t, "claim"))
            except FileNotFoundError:
                pass
            continue
        claims.finish(s, t)
        done_n += 1
        log(f"{s}/{t}: {n} crops {time.time() - t0:.0f} s")
    return done_n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--boxes", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--claims", required=True)
    ap.add_argument("--rtmpose", required=True)
    ap.add_argument("--order", choices=("fwd", "rev"), default="fwd")
    ap.add_argument("--per-take", type=int, default=60)
    ap.add_argument("--stale", type=int, default=900)
    ap.add_argument("--sessions", nargs="*", help="only sessions whose name contains one of these texts")
    ap.add_argument("--max-takes", type=int)
    ap.add_argument("--exclude", help="reviewed bystander exclude.json ({session: {take: [[from_s, to_s]]}})")
    ap.add_argument("--tv-filter", metavar="DIR", help="folder with tv_filter.py (hand-finder branch claude/rim-and-bedtime, PR 32); without it Dec 19 living-room sessions are skipped")
    ap.add_argument("--skip-from", metavar="OUTDIR", help="dense pass: do not redo crops already in this earlier output (give the first-pass out dir; repeat the run per out dir)")
    ap.add_argument("--rot180", action="store_true")
    ap.add_argument("--device")
    a = ap.parse_args(argv)
    import wilor_probe as wp
    rtm = fp.RTMPose(a.rtmpose)
    if a.rot180:
        rtm = fp.Rot180(rtm)
    w = wp.WiLoR(device=a.device)
    w.rot180 = a.rot180
    tv = load_tv_filter(a.tv_filter) if a.tv_filter else None
    q = queue(a.boxes, a.sessions, tv_ok=tv is not None)
    exclude = json.load(open(a.exclude)) if a.exclude else None
    if a.order == "rev":
        q.reverse()
    n = work(a.root, q, a.out, Claims(a.claims, a.stale), w, rtm, a.per_take, a.max_takes, exclude=exclude, tv=tv, skip_dir=a.skip_from)
    print(f"done: {n} takes")


if __name__ == "__main__":
    main()
