#!/usr/bin/env python3
"""Hand boxes for every recorded take from the OWLv2 teacher, cleaned with what the shot sheet knows. PC + GPU only.

The teacher probe (Dec 15) showed: OWLv2 asked for "a photo of a human hand" lands on the hands in Frame pictures but
with low scores and some false boxes (light strip, furniture); Grounding DINO and the difference to the no-hands shot
do not work. So this pass takes OWLv2's raw boxes and keeps only what holds up over time:

  1. raw boxes per analysed frame (low threshold, size limits, overlap removal)
  2. boxes of neighbouring frames are linked into tracks; a real hand in a 5 s hold is there in most frames, a false
     box flickers
  3. per take and camera the strongest tracks are kept, as many as the shot has hands; other long tracks are written
     as "other" (for example the resting hand in the lap), not thrown away

Output: <out>/<session>/<take>.jsonl (one line per frame: kept boxes with role "hand" or "other", and all raw boxes),
<out>/<session>/overlay/*.jpg, <out>/summary.md + summary.json. A one-hand shot's box gets the hand's side from the
sheet; for two-hand shots the side is left open here.

    python3 owl_label.py /var/home/trolli/hand-shots --out /var/home/trolli/hand-boxes
"""
import argparse
import json
import re
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al

MIN_AREA, MAX_AREA = 0.0008, 0.12     # of the picture: 0.08% is a 30 px hand in a 1056 px picture, 12% a hand at the nose


def clean(raw, w, h, nms=0.5, max_area=MAX_AREA):
    """Raw [x0, y0, x1, y1, score] boxes -> plausible sizes only, overlapping ones merged to the best."""
    ok = []
    for b in sorted(raw, key=lambda b: -b[4]):
        area = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) / (w * h)
        if MIN_AREA <= area <= max_area and all(al.iou(b, k) < nms for k in ok):
            ok.append(b)
    return ok


def clean_keep(raw, nms=0.5):
    """Overlap removal only (tile pieces: a hand cut by a tile edge shows twice), no size limit."""
    ok = []
    for b in sorted(raw, key=lambda b: -b[4]):
        if all(al.iou(b, k) < nms for k in ok):
            ok.append(b)
    return ok


def link(frames, min_iou=0.25, max_gap=3, idx=None, max_gap_frames=None):
    """frames: list (in time order) of lists of boxes. Returns tracks: lists of (frame position, box).
    A box continues the track whose last box it overlaps most, if that track ended at most max_gap frames ago.
    With idx (the original frame number of every position) and max_gap_frames the gap is counted in ORIGINAL frames, so the filter
    does not change meaning when the analysed frames are 3 apart instead of 2 (default off: positions, as before)."""
    tracks = []
    for t, boxes in enumerate(frames):
        used = set()
        for b in sorted(boxes, key=lambda b: -b[4]):
            best, best_iou = None, min_iou
            for k, tr in enumerate(tracks):
                lt, lb = tr[-1]
                if k in used or lt == t or (t - lt > max_gap if max_gap_frames is None else idx[t] - idx[lt] > max_gap_frames):
                    continue
                v = al.iou(b, lb)
                if v >= best_iou:
                    best, best_iou = k, v
            if best is None:
                tracks.append([(t, b)])
                used.add(len(tracks) - 1)
            else:
                tracks[best].append((t, b))
                used.add(best)
    return tracks


def choose(tracks, n_frames, want, min_cover=0.4):
    """Tracks present in at least min_cover of the frames, strongest first (coverage x mean score).
    Returns (hand tracks: at most `want`, other long tracks)."""
    good = []
    for tr in tracks:
        cover = len(tr) / max(1, n_frames)
        if cover >= min_cover:
            good.append((cover * float(np.mean([b[4] for _, b in tr])), tr))
    good.sort(key=lambda g: -g[0])
    return [g[1] for g in good[:want]], [g[1] for g in good[want:]]


def label_take(job, det, a):
    import cv2
    sdir, tdir, name, hands, cams, out, _ = job
    session = os.path.basename(sdir.rstrip("/"))
    odir = os.path.join(out, session)
    os.makedirs(os.path.join(odir, "overlay"), exist_ok=True)
    want = len(hands)
    side = next(iter(hands)) if want == 1 else None
    row = dict(session=session, take=name, hands=hands, cameras={})
    t0 = time.time()
    with open(os.path.join(odir, name.replace("/", "_") + ".jsonl"), "w") as jf:
        for node, rows in sorted(al.read_index(tdir).items()):
            role = cams.get(node, {}).get("role", "") or f"node{node}"
            if a.cameras and not any(role.startswith(c) for c in a.cameras):
                continue
            clip = al.Clip(tdir, node)
            try:
                if getattr(a, "frames_map", None) is not None:       # exactly these frames (see tools/shrink/frames_file.py), no picking
                    want_idx = a.frames_map.get(session, {}).get(name, {}).get(str(node), [])
                    frames = []
                    for i in want_idx:
                        if i < len(rows):
                            _, _, fw, fh, off = rows[i]
                            im = clip.frame(fw, fh, off)
                            if im is not None:
                                frames.append((i, im))
                else:
                    frames = al.pick_frames(rows, clip, a.stride)
            finally:
                clip.close()
            if not frames:
                continue
            h, w = frames[0][1].shape
            many = getattr(a, "det_many", None)
            if many is not None and a.batch > 1:                  # same pictures, one model call per a.batch of them (default off)
                dets = []
                for k in range(0, len(frames), a.batch):
                    dets += many([im for _, im in frames[k:k + a.batch]], a.thr)
            else:
                dets = [det(im, a.thr) for _, im in frames]
            raw = [clean(d_, w, h, max_area=a.max_area) for d_ in dets]
            tracks = link(raw, a.link_iou, 3, [i for i, _ in frames], a.max_gap_frames)
            hand_tr, other_tr = (choose(tracks, len(frames), want, a.min_cover) if want
                                 else ([], choose(tracks, len(frames), 9, a.min_cover)[0]))
            kept = [[] for _ in frames]
            for kind, trs in (("hand", hand_tr), ("other", other_tr)):
                for k, tr in enumerate(trs):
                    for t, b in tr:
                        kept[t].append(dict(box=b[:4], score=b[4], role=kind, track=k, side=side if kind == "hand" else None))
            n_hand = [sum(1 for d in ks if d["role"] == "hand") for ks in kept]
            st = dict(frames=len(frames), raw_any=sum(bool(r) for r in raw), all_hands=sum(n >= max(1, want) for n in n_hand) if want else 0,
                      hand_tracks=len(hand_tr), other_tracks=len(other_tr),
                      mean_score=round(float(np.mean([b[4] for tr in hand_tr for _, b in tr])), 3) if hand_tr else 0.0)
            row["cameras"][role] = st
            for (i, _), ks, r in zip(frames, kept, raw):
                jf.write(json.dumps(dict(node=node, role=role, frame=i, seq=rows[i][0], timestamp_ns=rows[i][1], width=w, height=h,
                                         boxes=ks, raw=r)) + "\n")
            for n in sorted({len(frames) // 6, len(frames) // 2, (5 * len(frames)) // 6})[:a.overlays]:
                o = cv2.cvtColor(frames[n][1], cv2.COLOR_GRAY2BGR)
                for b in raw[n]:
                    cv2.rectangle(o, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])), (90, 90, 90), 1)
                for d in kept[n]:
                    col = (0, 255, 0) if d["role"] == "hand" else (0, 160, 255)
                    x0, y0, x1, y1 = [int(v) for v in d["box"]]
                    cv2.rectangle(o, (x0, y0), (x1, y1), col, 3)
                    cv2.putText(o, f"{d['side'] or d['role']} {d['score']:.2f}", (x0, max(20, y0 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, col, 2)
                o = cv2.resize(o, (528, int(528 * h / w)))
                cv2.putText(o, f"{session[9:]} {name} {role}", (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
                cv2.imwrite(os.path.join(odir, "overlay", f"{name.replace('/', '_')}_{role}_{frames[n][0]:04d}.jpg"), o,
                            [cv2.IMWRITE_JPEG_QUALITY, 80])
    row["seconds"] = round(time.time() - t0, 1)
    return row


def write_summary(out, rows):
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(rows, f, indent=1)
    lines = ["# OWLv2 teacher boxes after the time filter", "",
             "labelled = frames in which every hand of the shot has a kept box; raw = frames with any raw box.", "",
             "| Session | Take | Hands | Camera | Frames | Raw | Labelled | Hand tracks | Other tracks | Mean score |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    tot = {}
    for r in sorted(rows, key=lambda r: (r["session"], r["take"])):
        for role, st in sorted(r["cameras"].items()):
            lines.append(f"| {r['session']} | {r['take']} | {'+'.join(sorted(r['hands'])) or 'none'} | {role} | {st['frames']} | "
                         f"{al.pct(st['raw_any'], st['frames'])} | {al.pct(st['all_hands'], st['frames']) if r['hands'] else '-'} | "
                         f"{st['hand_tracks']} | {st['other_tracks']} | {st['mean_score']} |")
            if r["hands"]:
                t = tot.setdefault(role, [0, 0])
                t[0] += st["frames"]
                t[1] += st["all_hands"]
    lines += ["", "## Totals (shots with hands)", "", "| Camera | Frames | Labelled |", "|---|---|---|"]
    lines += [f"| {role} | {t[0]} | {al.pct(t[1], t[0])} |" for role, t in sorted(tot.items())]
    with open(os.path.join(out, "summary.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    return lines


def all_rows(out, rows, part_file):
    """Without --part: this run's rows. With it: saves this part's rows and returns the rows of every part found in
    <out>/parts (a take labelled twice counts once, the newest file wins), so the last part to finish writes a
    complete summary."""
    if not part_file:
        return rows
    tmp = part_file + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rows, f)
    os.replace(tmp, part_file)
    merged = {}
    pdir = os.path.dirname(part_file)
    for name in sorted((n for n in os.listdir(pdir) if n.endswith(".json")), key=lambda n: os.path.getmtime(os.path.join(pdir, n))):
        try:
            with open(os.path.join(pdir, name)) as f:
                for r in json.load(f):
                    merged[(r["session"], r["take"])] = r
        except (OSError, ValueError):
            pass
    return list(merged.values())


def main(argv=None, det=None, det_many=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out", required=True)
    ap.add_argument("--sessions", nargs="*")
    ap.add_argument("--takes", nargs="*", help="only takes whose name contains one of these texts")
    ap.add_argument("--cameras", nargs="*", default=["slam"])
    ap.add_argument("--stride", type=int, default=3)
    ap.add_argument("--thr", type=float, default=0.12)
    ap.add_argument("--min-cover", type=float, default=0.4,
                    help="a box must last this share of a take's frames; use about 0.15 for sweep takes, where the hand "
                         "leaves a camera's view for part of the take")
    ap.add_argument("--max-area", type=float, default=MAX_AREA,
                    help="largest box as a share of the picture (default 0.12; close hands in the lower cameras can be bigger)")
    ap.add_argument("--overlays", type=int, default=3)
    ap.add_argument("--model", default=None, help="another OWLv2 checkpoint, e.g. google/owlv2-large-patch14-ensemble")
    ap.add_argument("--fp16", action="store_true", help="half precision on the GPU (faster; compare with compare_labels.py first)")
    ap.add_argument("--device", default=None)
    ap.add_argument("--frames-file", default=None, help="JSON {session: {take: {node: [frame indexes]}}}: label exactly these frames of each camera "
                    "instead of picking every --stride-th (ablation tests: tools/shrink/frames_file.py)")
    ap.add_argument("--link-iou", type=float, default=0.25, help="time filter: smallest overlap that continues a track between two analysed frames")
    ap.add_argument("--max-gap-frames", type=int, default=None, help="time filter: count the gap a track may bridge in ORIGINAL frame numbers (default: 3 analysed frames, "
                    "which is 6 original frames at stride 2 but 9 at stride 3)")
    ap.add_argument("--batch", type=int, default=1, help="OWL: this many pictures per model call (1 = as before; check with compare_labels.py before using more)")
    ap.add_argument("--resume", action="store_true", help="with --part: skip takes already in this part's rows file and keep those rows (resumable runs)")
    ap.add_argument("--limit", type=int, default=0, help="label at most this many takes in this run (with --resume: slices a long run so it can be paused between slices); prints REMAINING <n>")
    ap.add_argument("--part", default=None, metavar="K/N",
                    help="label only every N-th take, starting at the K-th (1..N). Start N of these side by side, same "
                         "--out, to share one GPU: the picture preparation runs on the CPU and is the slow part. "
                         "Each writes its rows to <out>/parts/ and the summary is rebuilt from all of them.")
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    a.det_many = det_many
    a.frames_map = json.load(open(a.frames_file)) if a.frames_file else None
    jobs = al.jobs_of(a.root, a)
    if a.takes:
        jobs = [j for j in jobs if any(t in j[2] for t in a.takes)]
    part_file = None
    if a.part:
        try:
            k, n = (int(x) for x in a.part.split("/"))
            assert 1 <= k <= n
        except (ValueError, AssertionError):
            ap.error("--part wants K/N with 1 <= K <= N, e.g. 2/4")
        jobs = jobs[k - 1::n]
        os.makedirs(os.path.join(a.out, "parts"), exist_ok=True)
        tag = re.sub(r"[^A-Za-z0-9_.-]+", "_", "-".join(a.sessions or ["all"]))
        if len(tag) > 80:                                   # many sessions: a short stable name
            import hashlib
            tag = "grp" + hashlib.sha1(tag.encode()).hexdigest()[:12]
        part_file = os.path.join(a.out, "parts", f"{tag}_{k}of{n}.json")
    if not jobs:
        print("no takes found under " + a.root, file=sys.stderr)
        return 1
    if det is None:
        import torch
        import teacher_probe as tp
        d = tp.Detector(a.model or tp.OWL, a.device or ("cuda" if torch.cuda.is_available() else "cpu"), fp16=a.fp16)
        det = d.boxes
        a.det_many = d.boxes_many
        print(f"{d.name} on {d.device}", flush=True)
    rows, failed = [], 0
    if a.resume and part_file and os.path.isfile(part_file):
        try:
            rows = json.load(open(part_file))
        except (OSError, ValueError):
            rows = []
    have = {(r["session"], r["take"]) for r in rows}
    todo = [j for j in jobs if (os.path.basename(j[0].rstrip("/")), j[2]) not in have]
    if a.limit:
        todo = todo[:a.limit]
    remaining = len([j for j in jobs if (os.path.basename(j[0].rstrip("/")), j[2]) not in have]) - len(todo)
    jobs = todo
    for n, j in enumerate(jobs, 1):
        try:
            r = label_take(j, det, a)
            rows.append(r)
            print(f"[{n}/{len(jobs)}] {r['session']} {r['take']}: {r['seconds']} s", flush=True)
        except Exception as e:      # one broken take must not stop the night's run
            failed += 1
            print(f"[{n}/{len(jobs)}] FAILED {j[1]}: {e!r}", flush=True)
        write_summary(a.out, all_rows(a.out, rows, part_file))
    lines = write_summary(a.out, all_rows(a.out, rows, part_file))
    print("\n".join(lines[-4:]))
    print(f"REMAINING {remaining}")
    print(f"done: {len(rows)} takes labelled, {failed} failed. Summary: {os.path.join(a.out, 'summary.md')}")
    if failed:
        print(f"{failed} take(s) FAILED: exit status 2, so a queue does not count this session as done", file=sys.stderr)
    return 0 if rows and not failed else (2 if rows else 1)


if __name__ == "__main__":
    sys.exit(main())
