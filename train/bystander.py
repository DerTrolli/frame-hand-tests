#!/usr/bin/env python3
"""Find the moments when somebody else was in the room, so their hands never become training data.

    python3 bystander.py scan SHOTS BOXES --out DIR [--sessions TEXT ...]

Reads the recordings and the teacher's boxes (owl_label.py output). No model runs here: it is light work.
For every take and camera it writes a contact sheet, one picture per second, with the boxes training would use in
green and every other hand-like box in red. A second is FLAGGED (red frame, "!" in the caption) when the teacher saw
a hand-like box that belongs to none of the take's own hands. Flags are hints only: a person is found by looking at
the sheets. People who walk in are usually small and near the top of the lower cameras' pictures.

It also writes DIR/exclude.json with the flagged spans (one second of margin on each side). Edit it after looking
at the sheets: {"<session>": {"<take>": [[from_s, to_s], ...]}}, seconds from the start of the take; [[0, 999]]
drops a whole take. Then: finder.py prepare SHOTS BOXES --out CACHE --exclude DIR/exclude.json

The sheets show the room and possibly other people: they stay on the PC / in the project files, never in git.
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al  # noqa: E402

FLAG_SCORE = 0.15     # a box nobody asked for counts from this teacher score
MARGIN_S = 1.0


def stray_boxes(line, min_score=FLAG_SCORE):
    """Teacher boxes of one labelled frame that are none of the take's own (kept) boxes."""
    kept = [b["box"] for b in line["boxes"]]
    return [r for r in line.get("raw", []) if r[4] >= min_score and all(al.iou(r[:4], k) < 0.1 for k in kept)]


def spans_of(seconds, margin=MARGIN_S):
    """Sorted flagged seconds -> merged [from, to] spans with a margin."""
    out = []
    for s in sorted(seconds):
        a, b = max(0.0, s - margin), s + 1 + margin
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [[round(a, 1), round(b, 1)] for a, b in out]


def take_seconds(by_role):
    """{role: [(second from the take's start, line)]}; all cameras share the take's first time stamp as zero."""
    t0 = min(ln["timestamp_ns"] for lines in by_role.values() for ln in lines)
    return {role: [((ln["timestamp_ns"] - t0) / 1e9, ln) for ln in lines] for role, lines in by_role.items()}


def excluded(spans, second):
    return any(a <= second <= b for a, b in spans or [])


def third_boxes(line, min_score=0.25):
    """For moving takes: the separate strong boxes of a frame beyond the two strongest (a third hand?)."""
    import finder as fd
    strong = sorted((r for r in line.get("raw", []) if r[4] >= min_score), key=lambda r: -(r[2] - r[0]) * (r[3] - r[1]))
    sep = []
    for r in strong:
        if all(fd._inside(r, k) <= 0.5 and fd._inside(k, r) <= 0.5 for k in sep):
            sep.append(r)
    return sorted(sep, key=lambda r: -r[4])[2:]


def sheet(tdir, lines, title, tile=264, cols=8, labs=None):
    """One tile per second of one camera: (picture, set of flagged seconds). labs: finder.sweep_labels output for
    these lines (moving takes); then the green boxes are those labels, with L, R or ? for the side."""
    import cv2
    idx = al.read_index(tdir)
    per_sec, flagged = {}, set()
    lab_of = {id(ln): lb for (_, ln), lb in zip(lines, labs)} if labs is not None else None
    for sec, ln in lines:
        s = int(sec)
        stray = third_boxes(ln) if labs is not None else stray_boxes(ln)
        if stray:
            flagged.add(s)
        if s not in per_sec or (stray and not per_sec[s][1]):
            per_sec[s] = (ln, stray)                 # show a flagged frame of that second if there is one
    tiles, clips = [], {}
    try:
        for s in sorted(per_sec):
            ln, stray = per_sec[s]
            node = ln["node"]
            if node not in clips:
                clips[node] = al.Clip(tdir, node)
            _, _, w, h, off = idx[node][ln["frame"]]
            im = clips[node].frame(w, h, off)
            if im is None:
                continue
            o = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
            if lab_of is not None:
                for p in (lab_of[id(ln)] or ([], []))[0]:
                    x0, y0, x1, y1 = int(p[0] * w), int(p[1] * h), int(p[2] * w), int(p[3] * h)
                    cv2.rectangle(o, (x0, y0), (x1, y1), (0, 255, 0), 4)
                    cv2.putText(o, {0: "L", 1: "R"}.get(p[4], "?"), (x0 + 6, max(70, y0 + 70)), cv2.FONT_HERSHEY_SIMPLEX,
                                3.0, (0, 255, 255), 8)
            else:
                for b in ln["boxes"]:
                    x0, y0, x1, y1 = [int(v) for v in b["box"]]
                    cv2.rectangle(o, (x0, y0), (x1, y1), (0, 255, 0), 4)
            for r in ln.get("raw", []):
                if r in stray:
                    cv2.rectangle(o, (int(r[0]), int(r[1])), (int(r[2]), int(r[3])), (0, 0, 255), 6)
            o = cv2.resize(o, (tile, int(tile * h / w)), interpolation=cv2.INTER_AREA)
            cv2.putText(o, f"{s} s" + (" !" if s in flagged else ""), (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                        (0, 0, 255) if s in flagged else (255, 255, 255), 2)
            if s in flagged:
                cv2.rectangle(o, (0, 0), (o.shape[1] - 1, o.shape[0] - 1), (0, 0, 255), 4)
            tiles.append(o)
    finally:
        for c in clips.values():
            c.close()
    if not tiles:
        return None, flagged
    th, tw = tiles[0].shape[:2]
    rows = (len(tiles) + cols - 1) // cols
    out = np.zeros((rows * th + 26, cols * tw, 3), np.uint8)
    cv2.putText(out, title, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
    for n, t in enumerate(tiles):
        r, c = divmod(n, cols)
        out[26 + r * th: 26 + (r + 1) * th, c * tw:(c + 1) * tw] = t[:th, :tw]
    return out, flagged


def scan(a):
    import cv2
    import finder as fd
    with open(os.path.join(a.boxes, "summary.json")) as f:
        rows = json.load(f)
    os.makedirs(a.out, exist_ok=True)
    exclude, report = {}, []
    for r in sorted(rows, key=lambda r: (r["session"], r["take"])):
        if a.sessions and not any(s in r["session"] for s in a.sessions):
            continue
        jp = os.path.join(a.boxes, r["session"], r["take"].replace("/", "_") + ".jsonl")
        tdir = os.path.join(a.shots, r["session"], r["take"])
        if not (os.path.isfile(jp) and os.path.isfile(os.path.join(tdir, "frames.csv"))):
            continue
        by_role = {}
        with open(jp) as f:
            for raw in f:
                ln = json.loads(raw)
                by_role.setdefault(ln["role"], []).append(ln)
        if not by_role:
            continue
        flagged = set()
        sweep = bool(r["hands"]) and any(x in r["session"] for x in (a.sweep or []))
        first = fd.first_hand(a.shots, r["session"], r["take"]) if len(r["hands"]) == 2 else None
        for role, lines in sorted(take_seconds(by_role).items()):
            labs = fd.sweep_labels([ln for _, ln in lines], r["hands"], first) if sweep else None
            img, fl = sheet(tdir, lines, f"{r['session']}  {r['take']}  {role}   green = used for training (L, R, ? = side), "
                            f"red = other hand-like box" + (f"   first hand: {first}" if sweep and len(r["hands"]) == 2 else ""),
                            labs=labs)
            flagged |= fl
            if img is not None:
                name = f"{r['session']}__{r['take'].replace('/', '_')}__{role}.jpg"
                cv2.imwrite(os.path.join(a.out, name), img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        sp = spans_of(flagged)
        if sp:
            exclude.setdefault(r["session"], {})[r["take"]] = sp
        report.append(f"| {r['session']} | {r['take']} | {len(flagged)} | {sp if sp else ''} |")
        print(f"{r['session']} {r['take']}: {len(flagged)} flagged seconds", flush=True)
    with open(os.path.join(a.out, "exclude.json"), "w") as f:
        json.dump(exclude, f, indent=1)
    with open(os.path.join(a.out, "flags.md"), "w") as f:
        f.write("# Seconds with a hand-like box that is none of the take's own hands\n\n"
                "Hints only. Look at the sheets; a person can be in the picture without any flag.\n\n"
                "| Session | Take | Flagged seconds | Spans left out (s) |\n|---|---|---|---|\n" + "\n".join(report) + "\n")
    print(f"done: {len(report)} takes, sheets and exclude.json in {a.out}")
    return 0 if report else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("shots")
    s.add_argument("boxes")
    s.add_argument("--out", required=True)
    s.add_argument("--sessions", nargs="*")
    s.add_argument("--sweep", nargs="*", default=["sweep"],
                   help="sessions whose name contains one of these are moving takes (labels as finder.py makes them)")
    a = ap.parse_args(argv)
    return scan(a)


if __name__ == "__main__":
    sys.exit(main())
