#!/usr/bin/env python3
"""First pass over the recorded shots (record_shots.py sessions), run on the PC, never on the headset.

For every kept and rejected take it reads the camera frames, runs MediaPipe's hand landmark model on the whole picture
and on overlapping tiles (a hand held low is too small for the model in the whole fisheye picture), and writes

    <out>/<session>/<take>.jsonl     one line per analysed frame: the hands found (box, 21 points, score, MediaPipe's side)
    <out>/<session>/overlay/*.jpg    a few frames per take with the boxes drawn, to look at
    <out>/summary.md, summary.json   per take: in how many frames a hand was found, and how often MediaPipe's left/right
                                     agrees with the side that the shot sheet says

This is a teacher's first guess, not ground truth: the summary says where it can be trusted (label yield per pose) and
gives the baseline number for "how often does today's finder see the hand at all" on Frame pictures.

    python3 autolabel.py /var/home/trolli/hand-shots --out /var/home/trolli/hand-labels --model hand_landmarker.task
"""
import argparse
import csv
import json
import os
import sys
import time
import zlib
from concurrent.futures import ProcessPoolExecutor, as_completed

import numpy as np

ROTS = (0, 90, 180, 270)
_LM = None


def landmarker(model, min_conf):
    global _LM
    if _LM is None:
        import mediapipe as mp
        from mediapipe.tasks import python as mpp
        from mediapipe.tasks.python import vision
        _LM = (mp, vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
            base_options=mpp.BaseOptions(model_asset_path=model), num_hands=2, running_mode=vision.RunningMode.IMAGE,
            min_hand_detection_confidence=min_conf, min_hand_presence_confidence=min_conf)))
    return _LM


def read_index(tdir):
    """node -> [(seq, timestamp_ns, width, height, file_offset)]"""
    rows = {}
    with open(os.path.join(tdir, "frames.csv")) as f:
        for r in csv.DictReader(f):
            rows.setdefault(r["node"], []).append(
                (int(r["seq"]), int(r["timestamp_ns"]), int(r["width"]), int(r["height"]), int(r["file_offset"])))
    return rows


def compressed_cameras(tdir):
    """node -> entry of compressed.json (recorder/encode_session.py) for a take compressed on the headset."""
    p = os.path.join(tdir, "compressed.json")
    if not os.path.isfile(p):
        return {}
    with open(p) as f:
        return json.load(f).get("cameras", {})


def decode_compressed(tdir, node):
    """The camera as raw grey bytes. A full take: the recorder's layout (frame k at k * width * height). A thinned take
    (compressed.json entry has "kept", see train/shrink_session.py): only the kept frames, one after another;
    Clip.frame maps the original frame offset to its place."""
    import subprocess
    cam = compressed_cameras(tdir).get(str(node))
    if not cam:
        raise FileNotFoundError(f"{tdir}: no raw or compressed file for camera {node}")
    # decode to a FILE, never through a pipe: on the PC ffmpeg runs on the host through distrobox-host-exec (FFMPEG=wrapper script) and a pipe
    # through that relay deadlocked a long encode before (codec_files.py)
    import tempfile
    want = len(cam["kept"] if "kept" in cam else range(cam["frames"])) * cam["width"] * cam["height"]
    tmp = tempfile.NamedTemporaryFile(dir=os.environ.get("CODEC_TMP") or None, suffix=".raw", delete=False)
    tmp.close()
    try:
        r = subprocess.run([os.environ.get("FFMPEG", "ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", os.path.join(tdir, cam["file"]),
                            "-f", "rawvideo", "-pix_fmt", "gray", tmp.name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, timeout=float(os.environ.get("CODEC_LIMIT_S", "1800")))
        if r.returncode:
            raise RuntimeError(f"{tdir} camera {node}: ffmpeg exit {r.returncode}: {r.stderr.decode(errors='replace')[-300:]}")
        got = os.path.getsize(tmp.name)
        if got != want:
            raise ValueError(f"{tdir} camera {node}: decoded {got} bytes, expected {want}")
        with open(tmp.name, "rb") as f:
            return f.read()
    finally:
        os.remove(tmp.name)


class Clip:
    """One camera's frames of one take; unpacked (.raw) clips are read frame by frame, packed ones (.raw.z) whole."""

    def __init__(self, tdir, node):
        raw = os.path.join(tdir, f"cam{node}.raw")
        self.fh, self.data, self.pos = None, None, None
        if os.path.exists(raw):
            self.fh = open(raw, "rb")
        elif os.path.exists(raw + ".z"):
            with open(raw + ".z", "rb") as f:
                self.data = zlib.decompress(f.read())
        else:
            self.data = decode_compressed(tdir, node)
            kept = compressed_cameras(tdir).get(str(node), {}).get("kept")
            if kept is not None:                       # thinned take: original frame index -> place in the decoded stream
                self.pos = {k: i for i, k in enumerate(kept)}

    def frame(self, w, h, off):
        if self.fh:
            self.fh.seek(off)
            b = self.fh.read(w * h)
        else:
            if self.pos is not None:
                i = self.pos.get(off // (w * h))
                if i is None or off % (w * h):
                    return None                        # a frame that was thinned out is not stored
                off = i * w * h
            b = self.data[off:off + w * h]
        if len(b) != w * h:
            return None
        return np.frombuffer(b, np.uint8).reshape(h, w)

    def close(self):
        if self.fh:
            self.fh.close()


def tiles_of(w, h, tile):
    """Whole picture first, then overlapping square tiles (x0, y0, x1, y1)."""
    out = [(0, 0, w, h)]
    if tile and min(w, h) > tile:
        xs = sorted({0, (w - tile) // 2, w - tile})
        ys = sorted({0, (h - tile) // 2, h - tile})
        out += [(x, y, x + tile, y + tile) for y in ys for x in xs]
    return out


def unrotate(px, py, rot, w, h):
    """Point in a picture turned by rot degrees (np.rot90 k = rot / 90, counter-clockwise) back to the unturned picture
    of size w x h."""
    if rot == 0:
        return px, py
    if rot == 90:
        return w - 1 - py, px
    if rot == 180:
        return w - 1 - px, h - 1 - py
    return py, h - 1 - px


def detect(img, rot, tile_list, model, min_conf):
    """Hands in one grey picture: list of dicts in the picture's own pixel coordinates."""
    mp, lm = landmarker(model, min_conf)
    found = []
    for ti, (x0, y0, x1, y1) in enumerate(tile_list):
        crop = img[y0:y1, x0:x1]
        ch, cw = crop.shape
        turned = np.ascontiguousarray(np.rot90(crop, rot // 90))
        rgb = np.repeat(turned[:, :, None], 3, axis=2)
        res = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
        th, tw = turned.shape
        for pts, handed in zip(res.hand_landmarks, res.handedness):
            xy = []
            for p in pts:
                ux, uy = unrotate(p.x * tw, p.y * th, rot, cw, ch)
                xy.append((round(float(ux) + x0, 1), round(float(uy) + y0, 1)))
            xs, ys = [p[0] for p in xy], [p[1] for p in xy]
            found.append(dict(box=[min(xs), min(ys), max(xs), max(ys)], points=xy, score=round(handed[0].score, 3),
                              mp_side=handed[0].category_name.lower(), tile=ti, rot=rot))
    return merge(found)


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def merge(found, thr=0.4):
    """The same hand seen in several tiles: keep the larger tile-relative one (a tile detection has the finer points)."""
    keep = []
    for d in sorted(found, key=lambda d: (d["tile"] == 0, -d["score"])):
        if all(iou(d["box"], k["box"]) < thr for k in keep):
            keep.append(d)
    return keep


def bright(img):
    return float(img[::16, ::16].mean())


def pick_frames(rows, clip, stride):
    """Every stride-th frame, skipping the cameras' short dark exposures (the frame clearly darker than its clip)."""
    cand = []
    for i in range(0, len(rows), 1):
        cand.append(i)
    levels = {}
    for i in cand[:: max(1, len(cand) // 40)]:
        _, _, w, h, off = rows[i]
        im = clip.frame(w, h, off)
        if im is not None:
            levels[i] = bright(im)
    floor = 0.6 * float(np.median(list(levels.values()))) if levels else 0.0
    out, since = [], stride
    for i in cand:
        since += 1
        if since < stride:
            continue
        _, _, w, h, off = rows[i]
        im = clip.frame(w, h, off)
        if im is None or bright(im) < floor:
            continue          # dark exposure or cut frame: take the next one instead
        out.append((i, im))
        since = 0
    return out


def best_rotation(frames, tl, model, min_conf, probe=6):
    """The picture rotation in which the model finds hands most often for this camera (tested on a few frames)."""
    step = max(1, len(frames) // probe)
    score = {r: 0.0 for r in ROTS}
    for _, im in frames[::step][:probe]:
        for r in ROTS:
            score[r] += sum(d["score"] for d in detect(im, r, tl, model, min_conf))
    best = max(ROTS, key=lambda r: score[r])
    return (best if score[best] > 0 else None), score


def draw(path, img, dets, text):
    import cv2
    out = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    for d in dets:
        x0, y0, x1, y1 = [int(v) for v in d["box"]]
        col = (0, 200, 255) if d["mp_side"] == "left" else (255, 160, 0)
        cv2.rectangle(out, (x0, y0), (x1, y1), col, 2)
        for x, y in d["points"]:
            cv2.circle(out, (int(x), int(y)), 2, col, -1)
        cv2.putText(out, f"{d['mp_side']} {d['score']:.2f}", (x0, max(12, y0 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1)
    cv2.putText(out, text, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cv2.imwrite(path, out, [cv2.IMWRITE_JPEG_QUALITY, 80])


def label_take(job):
    """One take (all its cameras). Returns its summary row."""
    sdir, tdir, name, hands, cams, out, a = job
    t0 = time.time()
    session = os.path.basename(sdir.rstrip("/"))
    odir = os.path.join(out, session)
    os.makedirs(odir, exist_ok=True)
    rows_by_node = read_index(tdir)
    want = len(hands)
    row = dict(session=session, take=name, hands=hands, cameras={})
    with open(os.path.join(odir, name.replace("/", "_") + ".jsonl"), "w") as jf:
        for node, rows in sorted(rows_by_node.items()):
            role = cams.get(node, {}).get("role", "") or f"node{node}"
            if a.cameras and not any(role.startswith(c) for c in a.cameras):
                continue
            clip = Clip(tdir, node)
            try:
                frames = pick_frames(rows, clip, a.stride)
                if not frames:
                    continue
                w, h = rows[0][2], rows[0][3]
                tl = tiles_of(w, h, a.tile)
                rot, rot_scores = best_rotation(frames, tl, a.model, a.min_conf)
                st = dict(frames=len(frames), any=0, enough=0, agree=0, sided=0, rot=rot,
                          rot_scores={str(k): round(v, 2) for k, v in rot_scores.items()})
                shown = 0
                for n, (i, im) in enumerate(frames):
                    dets = detect(im, rot, tl, a.model, a.min_conf) if rot is not None else []
                    st["any"] += bool(dets)
                    st["enough"] += len(dets) >= max(1, want)
                    if want == 1 and dets:
                        st["sided"] += 1
                        st["agree"] += dets[0]["mp_side"] == next(iter(hands))
                    jf.write(json.dumps(dict(node=node, role=role, frame=i, seq=rows[i][0], timestamp_ns=rows[i][1],
                                             width=w, height=h, hands=dets)) + "\n")
                    if a.overlays and shown < a.overlays and n % max(1, len(frames) // a.overlays) == 0:
                        draw(os.path.join(odir, "overlay", f"{name.replace('/', '_')}_{role}_{i:04d}.jpg"), im, dets,
                             f"{session} {name} {role} frame {i}")
                        shown += 1
                row["cameras"][role] = st
            finally:
                clip.close()
    row["seconds"] = round(time.time() - t0, 1)
    return row


def jobs_of(root, a):
    jobs = []
    for session in sorted(os.listdir(root)):
        sdir = os.path.join(root, session)
        mpath = os.path.join(sdir, "manifest.json")
        if not os.path.isfile(mpath) or (a.sessions and not any(s in session for s in a.sessions)):
            continue
        with open(mpath) as f:
            man = json.load(f)
        cams = man.get("cameras", {})
        takes = [(p["id"], p.get("extra", {}).get("hands", {})) for p in man.get("poses", [])]
        takes += [(r["dir"], r.get("hands", {})) for r in man.get("rejected", [])]
        for name, hands in takes:
            tdir = os.path.join(sdir, name)
            if os.path.isfile(os.path.join(tdir, "frames.csv")):
                jobs.append((sdir, tdir, name, hands, cams, a.out, a))
    return jobs


def pct(a, b):
    return f"{100 * a / b:.0f}%" if b else "-"


def write_summary(out, rows):
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(rows, f, indent=1)
    lines = ["# Automatic first labels: how often MediaPipe finds the hands in the recorded shots", "",
             "found = frames with at least one hand; all = frames with as many hands as the shot has; "
             "side ok = one-hand shots where MediaPipe's left/right equals the shot's hand.", "",
             "| Session | Take | Hands | Camera | Frames | Rotation | Found | All | Side ok |", "|---|---|---|---|---|---|---|---|---|"]
    tot = {}
    for r in sorted(rows, key=lambda r: (r["session"], r["take"])):
        for role, st in sorted(r["cameras"].items()):
            lines.append(f"| {r['session']} | {r['take']} | {'+'.join(sorted(r['hands'])) or 'none'} | {role} | {st['frames']} | "
                         f"{st['rot']} | {pct(st['any'], st['frames'])} | {pct(st['enough'], st['frames'])} | "
                         f"{pct(st['agree'], st['sided']) if len(r['hands']) == 1 else '-'} |")
            if r["hands"]:
                t = tot.setdefault(role, dict(frames=0, any=0, enough=0, agree=0, sided=0))
                for k in t:
                    t[k] += st[k]
            else:
                t = tot.setdefault(role + " (no-hands shots, found = false alarm)", dict(frames=0, any=0, enough=0, agree=0, sided=0))
                for k in t:
                    t[k] += st[k]
    lines += ["", "## Totals", "", "| Camera | Frames | Found | All | Side ok |", "|---|---|---|---|---|"]
    for role, t in sorted(tot.items()):
        lines.append(f"| {role} | {t['frames']} | {pct(t['any'], t['frames'])} | {pct(t['enough'], t['frames'])} | "
                     f"{pct(t['agree'], t['sided'])} |")
    with open(os.path.join(out, "summary.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    return lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root", help="folder with the recorded sessions (each has a manifest.json)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", required=True, help="MediaPipe hand_landmarker.task")
    ap.add_argument("--sessions", nargs="*", help="only sessions whose name contains one of these")
    ap.add_argument("--cameras", nargs="*", default=["slam"], help="camera roles to read (prefix); empty = all")
    ap.add_argument("--stride", type=int, default=3, help="analyse every n-th frame")
    ap.add_argument("--tile", type=int, default=640, help="tile size in pixels; 0 = whole picture only")
    ap.add_argument("--min-conf", type=float, default=0.3)
    ap.add_argument("--overlays", type=int, default=3, help="pictures with drawn boxes per take and camera")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    jobs = jobs_of(a.root, a)
    if not jobs:
        print("no takes found under " + a.root, file=sys.stderr)
        return 1
    print(f"{len(jobs)} takes, {a.workers} workers")
    rows, failed = [], 0
    if a.workers == 1:
        results = map(label_take, jobs)
        for n, r in enumerate(results, 1):
            rows.append(r)
            print(f"[{n}/{len(jobs)}] {r['session']} {r['take']}: {r['seconds']} s", flush=True)
    else:
        with ProcessPoolExecutor(a.workers) as ex:
            futs = {ex.submit(label_take, j): j for j in jobs}
            for n, fu in enumerate(as_completed(futs), 1):
                j = futs[fu]
                try:
                    r = fu.result()
                    rows.append(r)
                    print(f"[{n}/{len(jobs)}] {r['session']} {r['take']}: {r['seconds']} s", flush=True)
                except Exception as e:   # one broken take must not stop the night's run
                    failed += 1
                    print(f"[{n}/{len(jobs)}] FAILED {j[1]}: {e!r}", flush=True)
                write_summary(a.out, rows)
    lines = write_summary(a.out, rows)
    print("\n".join(lines[-(len([x for x in lines if x.startswith('|')]) and 8):]))
    print(f"done: {len(rows)} takes labelled, {failed} failed. Summary: {os.path.join(a.out, 'summary.md')}")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
