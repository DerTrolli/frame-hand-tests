#!/usr/bin/env python3
"""How small can a hand recording get, and does the hand finder still see the same hands in it?

Works on COPIES only: it reads takes from the recordings folder and writes everything into a new --out folder.
Each camera of a take is split into two streams by frame parity, because the Frame's cameras alternate a normal and
a very short exposure (a video codec predicts each frame from the one before; mixing the two wastes most of that).

    encode  takes -> one file per stream and codec: size, encode speed, fidelity (PSNR, largest pixel error),
            and the finder-size pictures (--size, 384 px) decoded from every codec, for `score`
    dump    takes -> the plain parity streams as .gray files (to encode them somewhere else, e.g. on the Frame)
    import  encoded files made elsewhere (named like the dumped streams) -> same measurements as `encode`
    score   finder model (best.pt from a run that never trained on these takes) on every codec's pictures vs raw:
            the usual scores against the teacher's boxes, and how often the detections are the same as on raw
    cache   one codec's decoded pictures -> a normal finder training cache (finder.py train works on it)
    eval    a trained model on one cache's check pictures (to test a model trained on compressed pictures on raw)

Several encode runs (one codec each) can share one --out folder; finished streams are skipped on a rerun.

    P=~/handtrain/venv/bin/python
    $P codec_test.py encode /var/home/trolli/hand-shots --session sitting-g1 --takes ref l_palm both_backs --out OUT
    $P codec_test.py score  /var/home/trolli/hand-shots /var/home/trolli/hand-boxes-large OUT \
         --model /var/home/trolli/hand-runs/lo_sitting-g1/best.pt

Needs ffmpeg (libx265, libsvtav1, ffv1, libjxl are used when present; missing encoders are skipped and reported).
"""
import argparse
import csv
import json
import math
import os
import resource
import subprocess
import sys
import time
import zlib

import numpy as np

FFMPEG = os.environ.get("FFMPEG", "ffmpeg").split()
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# name -> (ffmpeg encoder, output pixel format, extension, extra args, lossless?)
# "jxl" is an image codec with no video container: one file per frame in a folder.
# Threads are capped at 4 (PC rule: at most 4 workers while training runs).
CODECS = {
    "ffv1": ("ffv1", "gray", "mkv", ["-level", "3", "-g", "1", "-slices", "4", "-slicecrc", "1", "-threads", "4"], True),
    "jxl_lossless": ("libjxl", "gray", "jxl", ["-distance", "0", "-effort", "3", "-threads", "4"], True),
    "x265_lossless": ("libx265", "gray", "mkv", ["-preset", "medium", "-x265-params", "lossless=1:pools=4:log-level=error"], True),
}
for crf in (4, 10, 16, 22, 28):
    CODECS[f"x265_crf{crf}"] = ("libx265", "gray", "mkv",
                                ["-preset", "medium", "-crf", str(crf), "-x265-params", "pools=4:log-level=error"], False)
for crf in (10, 20, 30, 40):
    # SVT-AV1 takes 4:2:0 only; the grey picture goes into Y and the empty colour planes cost almost nothing
    CODECS[f"av1_crf{crf}"] = ("libsvtav1", "yuv420p", "mkv",
                               ["-preset", "8", "-crf", str(crf), "-svtav1-params", "lp=4"], False)
# The Frame's hardware HEVC (Qualcomm iris, v4l2m2m) emulated with x265: Main 8-bit 4:2:0 (it takes NV12 only), a fixed
# QP (the Frame sets qmin = qmax; it has no constant-quality mode), no B-frames (it allows 0 or 1), a key frame every 60.
# Picture damage at a given QP is close to the hardware's; the hardware's files are usually larger (measure on the Frame).
for qp in (16, 22, 26, 30, 34):
    CODECS[f"hevc_hw_qp{qp}"] = ("libx265", "yuv420p", "mkv",
                                 ["-preset", "ultrafast", "-x265-params",
                                  f"qp={qp}:bframes=0:keyint=60:min-keyint=60:scenecut=0:pools=4:log-level=error"], False)
# Software AV1 at a fast preset: what the Frame's CPU could run after a session ("compress and send")
for crf in (20, 30, 35, 40, 45):
    CODECS[f"av1_p10_crf{crf}"] = ("libsvtav1", "yuv420p", "mkv",
                                   ["-preset", "10", "-crf", str(crf), "-svtav1-params", "lp=4"], False)
PY_CODECS = ("zlib1", "zstd19")          # byte compressors on the plain stream (zlib 1 = the recorder's --compress)
DEFAULT = ["raw", "zlib1", "zstd19", "ffv1", "jxl_lossless", "x265_lossless", "x265_crf4", "x265_crf10", "x265_crf16",
           "x265_crf22", "x265_crf28", "av1_crf10", "av1_crf20", "av1_crf30", "av1_crf40"]


# --------------------------------------------------------------------------
# reading takes
# --------------------------------------------------------------------------
def read_index(tdir):
    """node -> [(width, height, file_offset)] in file order"""
    rows = {}
    with open(os.path.join(tdir, "frames.csv")) as f:
        for r in csv.DictReader(f):
            rows.setdefault(r["node"], []).append((int(r["width"]), int(r["height"]), int(r["file_offset"])))
    return rows


class Source:
    """One camera of one take, frame by frame (raw) or unpacked once (.raw.z)."""

    def __init__(self, tdir, node):
        raw = os.path.join(tdir, f"cam{node}.raw")
        self.fh, self.data = None, None
        if os.path.exists(raw):
            self.fh = open(raw, "rb")
        else:
            with open(raw + ".z", "rb") as f:
                self.data = zlib.decompress(f.read())

    def frame(self, w, h, off):
        if self.fh:
            self.fh.seek(off)
            b = self.fh.read(w * h)
        else:
            b = self.data[off:off + w * h]
        return b if len(b) == w * h else None

    def close(self):
        if self.fh:
            self.fh.close()


def find_takes(shots, session, takes):
    sess = sorted(d for d in os.listdir(shots) if session in d and os.path.isdir(os.path.join(shots, d)))
    if len(sess) != 1:
        raise SystemExit(f"--session {session!r} matches {sess or 'nothing'} in {shots}; it must match exactly one")
    out = []
    for t in takes:
        tdir = os.path.join(shots, sess[0], t)
        if not os.path.isfile(os.path.join(tdir, "frames.csv")):
            raise SystemExit(f"no take {t} in {sess[0]} (no frames.csv)")
        out.append((sess[0], t, tdir))
    return out


def box_rows(boxes):
    with open(os.path.join(boxes, "summary.json")) as f:
        return json.load(f)


def select_takes(a):
    """[(session, take, tdir)]: one session's named takes, or every labelled take of a boxes folder (filtered)."""
    if not a.boxes:
        if not (a.session and a.takes):
            raise SystemExit("give --session and --takes, or --boxes")
        return find_takes(a.shots, a.session, a.takes)
    skip = {r["session"] for r in box_rows(a.not_in)} if a.not_in else set()
    by = {}
    for r in box_rows(a.boxes):
        if r["session"] in skip or (a.sessions and not any(x in r["session"] for x in a.sessions)):
            continue
        by.setdefault(r["session"], []).append(r["take"])
    out = []
    for session, takes in sorted(by.items()):
        takes = sorted(set(takes))
        if a.max_takes and len(takes) > a.max_takes:
            rest = [t for t in takes if t != "ref"]
            n = a.max_takes - ("ref" in takes)
            takes = (["ref"] if "ref" in takes else []) + [rest[round(k * (len(rest) - 1) / max(1, n - 1))] for k in range(n)]
        for t in takes:
            tdir = os.path.join(a.shots, session, t)
            if os.path.isfile(os.path.join(tdir, "frames.csv")):
                out.append((session, t, tdir))
            else:
                print(f"no recording for {session} {t}", flush=True)
    if not out:
        raise SystemExit("no takes selected")
    return out


def label_nodes(boxes, session, take):
    """Camera nodes the teacher labelled in a take (the only ones training uses)."""
    nodes = set()
    with open(os.path.join(boxes, session, take.replace("/", "_") + ".jsonl")) as f:
        for ln in f:
            nodes.add(str(json.loads(ln)["node"]))
    return nodes


def streams(tdir, split=True, nodes=None):
    """[(node, parity, w, h, [offsets])]: one stream per camera and exposure (parity of the frame in its camera)."""
    out = []
    for node, rows in sorted(read_index(tdir).items()):
        if nodes and node not in nodes:
            continue
        sizes = {(w, h) for w, h, _ in rows}
        if len(sizes) != 1:
            raise SystemExit(f"{tdir} camera {node}: frame size changes within the take {sorted(sizes)}")
        w, h = sizes.pop()
        for p in ((0, 1) if split else (None,)):
            offs = [off for k, (_, _, off) in enumerate(rows) if p is None or k % 2 == p]
            if offs:
                out.append((node, p, w, h, offs))
    return out


def stream_name(session, take, node, parity):
    return f"{session}__{take.replace('/', '_')}__cam{node}" + ("" if parity is None else f"_p{parity}")


# --------------------------------------------------------------------------
# measuring one encoded stream
# --------------------------------------------------------------------------
class Meter:
    """Compares decoded frames with the source one at a time and keeps the finder-size pictures."""

    def __init__(self, size, every=1):
        self.every, self.seen = max(1, every), 0
        self.size, self.sq, self.sq_small, self.px, self.px_small = size, 0.0, 0.0, 0, 0
        self.maxerr, self.frames, self.bad, self.smalls, self.changed = 0, 0, 0, [], 0

    def add(self, src, dec, w, h):
        import cv2
        a = np.frombuffer(src, np.uint8).reshape(h, w)
        if dec is None:
            self.bad += 1
            self.smalls.append(np.zeros((self.size, self.size), np.uint8))
            return
        b = np.frombuffer(dec, np.uint8).reshape(h, w)
        self.seen += 1
        if (self.seen - 1) % self.every == 0:
            d = a.astype(np.int16) - b.astype(np.int16)
            self.sq += float(np.square(d, dtype=np.int32).sum())
            self.px += d.size
            self.maxerr = max(self.maxerr, int(np.abs(d).max()))
            self.changed += int(np.count_nonzero(d))
        sa = cv2.resize(a, (self.size, self.size), interpolation=cv2.INTER_AREA)
        sb = cv2.resize(b, (self.size, self.size), interpolation=cv2.INTER_AREA)
        ds = sa.astype(np.int16) - sb.astype(np.int16)
        self.sq_small += float(np.square(ds, dtype=np.int32).sum())
        self.px_small += ds.size
        self.smalls.append(sb)
        self.frames += 1

    def result(self):
        def psnr(sq, n):
            if n == 0:
                return None
            mse = sq / n
            return 99.0 if mse == 0 else round(10 * math.log10(255 ** 2 / mse), 2)
        return dict(psnr=psnr(self.sq, self.px), psnr_small=psnr(self.sq_small, self.px_small), max_err=self.maxerr,
                    changed_px=round(self.changed / max(1, self.px), 6), frames_ok=self.frames, frames_bad=self.bad)


def frames_pattern(path):
    return os.path.join(path, "%06d.jxl") if path.endswith(".jxl") else path


def file_bytes(path):
    if os.path.isdir(path):
        return sum(os.path.getsize(os.path.join(path, f)) for f in os.listdir(path))
    return os.path.getsize(path)


def child_cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def encode_ffmpeg(codec, src, w, h, offs, path):
    enc, pix, _, extra, _ = CODECS[codec]
    cmd = FFMPEG + ["-hide_banner", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
           "-r", "30", "-i", "-", "-c:v", enc, "-pix_fmt", pix] + extra + [frames_pattern(path)]
    if os.path.splitext(path)[1] == ".jxl":
        os.makedirs(path, exist_ok=True)
    c0, t0 = child_cpu(), time.time()
    # ffmpeg's messages go to a file, not a pipe: a full stderr pipe would block ffmpeg while we block on its stdin
    # (that hung one encode for 6 h on the PC, Dec 16)
    import tempfile
    with tempfile.TemporaryFile() as errf:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errf)
        try:
            for off in offs:
                p.stdin.write(src.frame(w, h, off) or bytes(w * h))
            p.stdin.close()
        except BrokenPipeError:
            pass
        rc = p.wait()
        errf.seek(0)
        err = errf.read().decode(errors="replace")
    if rc != 0:
        raise RuntimeError(f"{codec}: ffmpeg exit {rc}: {err.strip()[-400:]}")
    return time.time() - t0, child_cpu() - c0


def decode_ffmpeg(path, w, h):
    """Yields decoded grey frames (bytes); only the Y plane is kept."""
    # a live take (recorder/livehw.py) is padded to the encoder's alignment and holds Y unscaled: crop and keep the range
    vf = ["-vf", f"crop={w}:{h}:0:0,setparams=range=pc,format=gray"] if ".h264_live" in os.path.basename(path) else []
    p = subprocess.Popen(FFMPEG + ["-hide_banner", "-v", "error", "-i", frames_pattern(path)] + vf + ["-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n = w * h
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        yield b
    p.stdout.close()
    p.wait()


def measure_file(path, src, w, h, offs, size, every=1):
    m = Meter(size, every)
    dec = decode_ffmpeg(path, w, h)
    for off in offs:
        m.add(src.frame(w, h, off), next(dec, None), w, h)
    extra = sum(1 for _ in dec)
    r = m.result()
    r["frames_extra"] = extra
    return r, m.smalls


def py_compress(codec, src, w, h, offs):
    t0, c0 = time.time(), time.process_time()
    if codec == "zlib1":
        co = zlib.compressobj(1)
        n = sum(len(co.compress(src.frame(w, h, off) or b"")) for off in offs) + len(co.flush())
    elif codec == "zstd19":
        import zstandard
        co = zstandard.ZstdCompressor(level=19, threads=4).compressobj()
        n = sum(len(co.compress(src.frame(w, h, off) or b"")) for off in offs) + len(co.flush())
    else:
        raise KeyError(codec)
    return n, time.time() - t0, time.process_time() - c0


def available(codecs):
    try:
        out = subprocess.run(FFMPEG + ["-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        out = ""
    have, missing = [], []
    for c in codecs:
        if c == "zstd19":
            try:
                import zstandard  # noqa: F401  (only checks it is there)
                have.append(c)
            except ImportError:
                missing.append(c)
        elif c in PY_CODECS or c == "raw":
            have.append(c)
        elif c in CODECS and f" {CODECS[c][0]} " in out:
            have.append(c)
        else:
            missing.append(c)
    return have, missing


def save_smalls(out, codec, name, smalls):
    d = os.path.join(out, "small", codec)
    os.makedirs(d, exist_ok=True)
    np.save(os.path.join(d, name + ".npy"), np.stack(smalls))


def write_report(out):
    rows = []
    with open(os.path.join(out, "streams.jsonl")) as f:
        for ln in f:
            rows.append(json.loads(ln))
    agg = {}
    for r in rows:
        a = agg.setdefault(r["codec"], dict(bytes=0, raw=0, frames=0, wall=0.0, cpu=0.0, sq=0.0, px=0, sqs=0.0, pxs=0,
                                            max_err=0, bad=0, where=r.get("where", "PC")))
        a["bytes"] += r["bytes"]; a["raw"] += r["raw_bytes"]; a["frames"] += r["frames"]
        a["wall"] += r["encode_s"]; a["cpu"] += r["encode_cpu_s"]; a["bad"] += r.get("frames_bad", 0)
        if r.get("psnr") is not None:
            n = r["raw_bytes"]
            a["sq"] += n * 255 ** 2 / 10 ** (r["psnr"] / 10) if r["psnr"] < 99 else 0
            a["px"] += n
            a["max_err"] = max(a["max_err"], r["max_err"])
        if r.get("psnr_small") is not None:
            n = r["frames"]
            a["sqs"] += n * 255 ** 2 / 10 ** (r["psnr_small"] / 10) if r["psnr_small"] < 99 else 0
            a["pxs"] += n
    summary = {}
    for c, a in agg.items():
        ps = lambda sq, n: None if not n else (99.0 if sq == 0 else round(10 * math.log10(255 ** 2 / (sq / n)), 2))
        summary[c] = dict(ratio=round(a["raw"] / max(1, a["bytes"]), 2), bytes=a["bytes"], raw_bytes=a["raw"],
                          frames=a["frames"], encode_fps=round(a["frames"] / max(1e-9, a["wall"]), 1),
                          cpu_ms_per_frame=round(a["cpu"] / max(1, a["frames"]) * 1000, 1),
                          psnr=ps(a["sq"], a["px"]), psnr_small=ps(a["sqs"], a["pxs"]), max_err=a["max_err"],
                          frames_bad=a["bad"], where=a["where"])
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    lines = ["| codec | size vs raw | GB per 80 GB raw | encode fps | CPU ms/frame | PSNR dB | PSNR at finder size | "
             "largest pixel error | where |", "|---|---|---|---|---|---|---|---|---|"]
    for c, s in sorted(summary.items(), key=lambda kv: kv[1]["ratio"]):
        lines.append(f"| {c} | {s['ratio']}x | {80 / s['ratio']:.1f} | {s['encode_fps']} | {s['cpu_ms_per_frame']} | "
                     f"{'lossless' if s['psnr'] == 99.0 else s['psnr']} | {s['psnr_small']} | {s['max_err']} | {s['where']} |")
    with open(os.path.join(out, "summary.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def cmd_encode(a):
    os.makedirs(a.out, exist_ok=True)
    codecs, missing = available(a.codecs)
    if missing:
        print(f"skipped (encoder not available here): {', '.join(missing)}", flush=True)
    if "raw" not in codecs:            # the raw finder pictures are the yardstick; made once per --out folder
        codecs = ["raw"] + codecs
    takes = select_takes(a)
    tj = os.path.join(a.out, "takes.json")
    old = json.load(open(tj)) if os.path.isfile(tj) else {}
    known = [tuple(x) for x in old.get("takes", [])]
    allt = known + [(s, t) for s, t, _ in takes if (s, t) not in known]
    with open(tj, "w") as f:
        json.dump(dict(shots=a.shots, takes=[list(x) for x in allt], size=a.size, split=not a.no_split,
                       codecs=sorted(set(old.get("codecs", [])) | set(codecs)), skipped=missing), f, indent=1)
    sp = os.path.join(a.out, "streams.jsonl")
    done = set()
    if os.path.isfile(sp):                    # a stopped run picks up where it was
        with open(sp) as f:
            done = {(r["codec"], r["stream"]) for r in map(json.loads, f)}
    log = open(sp, "a")
    t_start, n_take = time.time(), 0
    for session, take, tdir in takes:
        n_take += 1
        nodes = a.nodes or (label_nodes(a.boxes, session, take) if a.boxes else None)
        srcs = {}
        for node, par, w, h, offs in streams(tdir, not a.no_split, nodes):
            name = stream_name(session, take, node, par)
            todo = [c for c in codecs if (c, name) not in done and not (c == "raw" and
                    os.path.isfile(os.path.join(a.out, "small", "raw", name + ".npy")))]
            if not todo:
                continue
            for k in [k for k in srcs if k != node]:
                srcs.pop(k).close()
            if node not in srcs:
                srcs[node] = Source(tdir, node)
            src = srcs[node]
            # brightness of the stream, to show whether the parity split separates two exposures
            bright = round(float(np.mean([np.frombuffer(src.frame(w, h, o) or bytes(1), np.uint8)[::997].mean()
                                          for o in offs[:: max(1, len(offs) // 20)]])), 1)
            for codec in todo:
                if codec == "raw":
                    save_smalls(a.out, "raw", name, [_small(src.frame(w, h, o), w, h, a.size) for o in offs])
                    continue
                base = dict(codec=codec, stream=name, session=session, take=take, node=node, parity=par, w=w, h=h,
                            frames=len(offs), raw_bytes=len(offs) * w * h, mean_brightness=bright, where="PC")
                if codec in PY_CODECS:
                    n, wall, cpu = py_compress(codec, src, w, h, offs)
                    row = dict(base, bytes=n, encode_s=round(wall, 3), encode_cpu_s=round(cpu, 3), psnr=99.0,
                               psnr_small=99.0, max_err=0)
                else:
                    path = os.path.join(a.out, "enc", codec, f"{name}.{CODECS[codec][2]}")
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    try:
                        wall, cpu = encode_ffmpeg(codec, src, w, h, offs, path)
                    except RuntimeError as e:
                        print(f"  {name} {codec}: FAILED {e}", flush=True)
                        continue
                    fid, smalls = measure_file(path, src, w, h, offs, a.size, a.psnr_every)
                    save_smalls(a.out, codec, name, smalls)
                    row = dict(base, bytes=file_bytes(path), encode_s=round(wall, 3), encode_cpu_s=round(cpu, 3), **fid)
                    if CODECS[codec][4] and fid["max_err"] != 0:
                        row["warning"] = "lossless codec changed pixels"
                row["ratio"] = round(row["raw_bytes"] / max(1, row["bytes"]), 2)
                log.write(json.dumps(row) + "\n")
                log.flush()
                print(f"  [{n_take}/{len(takes)} {(time.time() - t_start) / 60:.0f} min] {name} {codec}: {row['ratio']}x, "
                      f"{row['frames'] / max(1e-9, row['encode_s']):.1f} fps, psnr {row.get('psnr')}, max err {row.get('max_err')}",
                      flush=True)
        for v in srcs.values():
            v.close()
    log.close()
    if os.path.getsize(sp):
        write_report(a.out)
    print(f"encode done: {len(takes)} takes, {', '.join(codecs)}, {(time.time() - t_start) / 60:.0f} min", flush=True)
    return 0


def _small(b, w, h, size):
    import cv2
    return cv2.resize(np.frombuffer(b or bytes(w * h), np.uint8).reshape(h, w), (size, size), interpolation=cv2.INTER_AREA)


def cmd_dump(a):
    """Plain grey streams + list.tsv (name, width, height, frames) to encode elsewhere."""
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "list.tsv"), "w") as lst:
        for session, take, tdir in select_takes(a):
            for node, par, w, h, offs in streams(tdir, not a.no_split, a.nodes):
                name = stream_name(session, take, node, par)
                src = Source(tdir, node)
                with open(os.path.join(a.out, name + ".gray"), "wb") as f:
                    for o in offs[: a.max_frames or None]:
                        f.write(src.frame(w, h, o) or bytes(w * h))
                src.close()
                lst.write(f"{name}\t{w}\t{h}\t{min(len(offs), a.max_frames or len(offs))}\n")
    print(f"streams in {a.out}, list in {a.out}/list.tsv")
    return 0


def cmd_import(a):
    """Encoded files from elsewhere: <dir>/<stream name>.<ext>, timing from an optional times.tsv (name, wall s, cpu s)."""
    info = json.load(open(os.path.join(a.out, "takes.json")))
    times = {}
    tp = os.path.join(a.dir, "times.tsv")
    if os.path.isfile(tp):
        for ln in open(tp):
            p = ln.split()
            if len(p) >= 3:
                times[p[0]] = (float(p[1]), float(p[2]))
    files = {os.path.splitext(f)[0]: os.path.join(a.dir, f) for f in os.listdir(a.dir) if not f.endswith((".tsv", ".txt", ".gray"))}
    log = open(os.path.join(a.out, "streams.jsonl"), "a")
    for session, take in info["takes"]:
        tdir = os.path.join(info["shots"], session, take)
        for node, par, w, h, offs in streams(tdir, info["split"], a.nodes):
            name = stream_name(session, take, node, par)
            if name not in files:
                continue
            offs = offs[: a.max_frames or None]
            src = Source(tdir, node)
            fid, smalls = measure_file(files[name], src, w, h, offs, info["size"])
            src.close()
            if fid["frames_bad"]:
                print(f"  {name}: {fid['frames_bad']} frames missing after decoding", flush=True)
            save_smalls(a.out, a.codec, name, smalls)
            wall, cpu = times.get(name, (0.0, 0.0))
            row = dict(codec=a.codec, stream=name, session=session, take=take, node=node, parity=par, w=w, h=h,
                       frames=len(offs), raw_bytes=len(offs) * w * h, bytes=file_bytes(files[name]), encode_s=wall,
                       encode_cpu_s=cpu, where=a.where, **fid)
            row["ratio"] = round(row["raw_bytes"] / max(1, row["bytes"]), 2)
            log.write(json.dumps(row) + "\n")
            print(f"  {name} {a.codec}: {row['ratio']}x, psnr {row['psnr']}, max err {row['max_err']}", flush=True)
    log.close()
    write_report(a.out)
    return 0


def boxes_subset(out, boxes, takes):
    """A boxes folder with only these takes, plus each session's ref take (its boxes give the rest spots)."""
    bdir = os.path.join(out, "boxes")
    want = {tuple(x) for x in takes}
    sessions = {x[0] for x in want}
    sub = [r for r in box_rows(boxes) if (r["session"], r["take"]) in want or (r["session"] in sessions and r["take"] == "ref")]
    if not sub:
        raise SystemExit("none of the takes has teacher boxes")
    for r in sub:
        d = os.path.join(bdir, r["session"])
        os.makedirs(d, exist_ok=True)
        fn = r["take"].replace("/", "_") + ".jsonl"
        if not os.path.lexists(os.path.join(d, fn)):
            os.symlink(os.path.join(os.path.abspath(boxes), r["session"], fn), os.path.join(d, fn))
    with open(os.path.join(bdir, "summary.json"), "w") as f:
        json.dump(sub, f)
    return bdir


def small_clip_class(out, info):
    class SmallClip:
        """Stands in for autolabel.Clip: hands finder.prepare the decoded finder-size picture of the current codec.
        Frames that were not encoded (other cameras, takes left out) come back as None, so prepare skips them."""
        codec = "raw"

        def __init__(self, tdir, node):
            session, take = os.path.relpath(tdir, info["shots"]).split(os.sep, 1)
            idx = read_index(tdir)[node]
            self.pos = {}
            for par in ((0, 1) if info["split"] else (None,)):
                name = stream_name(session, take, node, par)
                fn = os.path.join(out, "small", SmallClip.codec, name + ".npy")
                if not os.path.isfile(fn):
                    continue
                arr = np.load(fn, mmap_mode="r")
                ks = [k for k in range(len(idx)) if par is None or k % 2 == par]
                for j, k in enumerate(ks[: len(arr)]):
                    self.pos[idx[k][2]] = (arr, j)

        def frame(self, w, h, off):
            hit = self.pos.get(off)
            return None if hit is None else np.array(hit[0][hit[1]])

        def close(self):
            pass
    return SmallClip


def build_cache(out, info, bdir, codec, cache, exclude=None, quiet=True):
    """finder.prepare on the decoded pictures of one codec -> a normal training cache folder."""
    import autolabel
    import finder
    if os.path.isfile(os.path.join(cache, "index.json")):
        return
    SmallClip = small_clip_class(out, info)
    SmallClip.codec = codec
    real, autolabel.Clip = autolabel.Clip, SmallClip
    try:
        ns = argparse.Namespace(shots=info["shots"], boxes=bdir, out=cache, size=info["size"], exclude=exclude)
        if quiet:
            with open(os.devnull, "w") as dn:
                so, sys.stdout = sys.stdout, dn
                try:
                    finder.prepare(ns)
                finally:
                    sys.stdout = so
        else:
            finder.prepare(ns)
    finally:
        autolabel.Clip = real


def cmd_cache(a):
    info = json.load(open(os.path.join(a.out, "takes.json")))
    bdir = boxes_subset(a.out, a.boxes, info["takes"])
    build_cache(a.out, info, bdir, a.codec, a.cache, a.exclude, quiet=False)
    print(f"cache for {a.codec} in {a.cache}")
    return 0


def cmd_eval(a):
    """A trained model on the check pictures of one cache (same split or holdout as in training)."""
    import torch
    import finder
    torch.set_num_threads(a.threads)
    ck = torch.load(a.model, map_location="cpu")
    model = finder.build_model(ck.get("width", 1.0))
    model.load_state_dict(ck["model"])
    device = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
    model.to(device)
    size, items = finder.load_cache(a.cache, None, a.holdout)
    va = items if a.all else [it for it in items if it["val"]]
    table, _ = finder.evaluate(model, va, size, device, (float(ck["thr"]),))
    m = table[str(float(ck["thr"]))]
    res = dict(model=a.model, cache=a.cache, holdout=a.holdout, all=a.all, threshold=float(ck["thr"]),
               **{k: m[k] for k in ("recall", "precision", "side_acc", "f1", "frames", "empty_frames", "empty_alarm")})
    os.makedirs(os.path.dirname(os.path.abspath(a.out_json)), exist_ok=True)
    with open(a.out_json, "w") as f:
        json.dump(res, f, indent=1)
    print(json.dumps(res))
    return 0


def cmd_score(a):
    import torch
    import finder
    torch.set_num_threads(a.threads)
    info = json.load(open(os.path.join(a.out, "takes.json")))
    size = info["size"]
    bdir = boxes_subset(a.out, a.boxes, info["takes"])
    codecs = sorted(c for c in os.listdir(os.path.join(a.out, "small")) if c != "raw")
    if a.codecs:
        codecs = [c for c in codecs if c in a.codecs]
    return _score(a, info, size, bdir, codecs, finder, torch)


def _score(a, info, size, bdir, codecs, finder, torch):
    ck = torch.load(a.model, map_location="cpu")
    model = finder.build_model(ck.get("width", 1.0))
    model.load_state_dict(ck["model"])
    thr = float(ck["thr"])
    if ck.get("size", size) != size:
        raise SystemExit(f"model expects {ck['size']} px pictures, encode made {size}")

    results, raw_dets = {}, None
    for codec in ["raw"] + codecs:
        cache = os.path.join(a.out, "cache", codec)
        build_cache(a.out, info, bdir, codec, cache)
        _, items = finder.load_cache(cache)
        items.sort(key=lambda it: (it["session"], it["take"], it["role"], it["frame"]))
        for it in items:
            it["val"] = True
        table, out = finder.evaluate(model, items, size, "cpu", (thr,))
        m = table[str(thr)]
        dets = finder.decode(out, thr) if out is not None else []
        keyed = {(it["session"], it["take"], it["role"], it["frame"]): d for it, d in zip(items, dets)}
        r = dict(frames=m["frames"], recall=m["recall"], precision=m["precision"], side_acc=m["side_acc"], f1=m["f1"],
                 false_alarm_empty=f"{m['empty_alarm']}/{m['empty_frames']}")
        if codec == "raw":
            raw_dets = keyed
        else:
            same, n, shift = 0, 0, []
            for k, d0 in raw_dets.items():
                d1 = keyed.get(k)
                if d1 is None:
                    continue
                n += 1
                same += int(same_dets(d0, d1))
                for x in d0:
                    best = max((iou(x, y) for y in d1), default=0.0)
                    shift.append(best)
            r["same_as_raw"] = round(same / max(1, n), 4)
            r["box_iou_vs_raw"] = round(float(np.mean(shift)) if shift else 1.0, 4)
        results[codec] = r
        print(json.dumps({codec: r}), flush=True)

    with open(os.path.join(a.out, "finder_scores.json"), "w") as f:
        json.dump(dict(model=a.model, threshold=thr, results=results), f, indent=1)
    summ = {}
    if os.path.isfile(os.path.join(a.out, "summary.json")):
        summ = json.load(open(os.path.join(a.out, "summary.json")))
    base = results["raw"]
    lines = [f"Finder {a.model} (threshold {thr}) on {base['frames']} pictures. Scores are against the teacher's boxes; "
             "'same as raw' = same number of hands, each box overlapping (IoU >= 0.5) and same side as on raw.", "",
             "| codec | size vs raw | finds | boxes right | side right | same as raw | box overlap with raw |",
             "|---|---|---|---|---|---|---|"]
    for c, r in results.items():
        ratio = "1x" if c == "raw" else f"{summ.get(c, {}).get('ratio', '?')}x"
        d = lambda k: "" if c == "raw" else f" ({(r[k] - base[k]) * 100:+.1f})"
        lines.append(f"| {c} | {ratio} | {r['recall'] * 100:.1f}%{d('recall')} | {r['precision'] * 100:.1f}%{d('precision')} | "
                     f"{r['side_acc'] * 100:.1f}%{d('side_acc')} | {r.get('same_as_raw', 1) * 100:.1f}% | {r.get('box_iou_vs_raw', 1):.3f} |")
    with open(os.path.join(a.out, "finder_scores.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


def cmd_agree(a):
    """Without teacher boxes: does the finder see the same hands on the compressed takes as on the raw ones?
    Raw takes in RAW_ROOT/<session>/<take>, compressed ones (encode_session.py) in COMP_ROOT/<session>/<take>."""
    import cv2
    import torch
    import finder
    torch.set_num_threads(a.threads)
    ck = torch.load(a.model, map_location="cpu")
    model = finder.build_model(ck.get("width", 1.0))
    model.load_state_dict(ck["model"])
    model.eval()
    thr, size = float(ck["thr"]), int(ck.get("size", 384))
    results = {}

    def run(batch):
        x = torch.from_numpy(np.stack(batch)).float().div(255)[:, None]
        with torch.no_grad():
            return finder.decode(model(x), thr)

    for session in a.sessions:
        tot = dict(frames=0, same=0, raw_hands=0, comp_hands=0, lost=0, extra=0, side_flip=0, iou=[], sq=0.0, px=0, maxerr=0,
                   raw_bytes=0, comp_bytes=0)
        sdir = os.path.join(a.comp_root, session)
        takes = sorted(os.path.relpath(r, sdir) for r, _, fs in os.walk(sdir) if "compressed.json" in fs)
        for take in takes:
            cdir, rdir = os.path.join(sdir, take), os.path.join(a.raw_root, session, take)
            info = json.load(open(os.path.join(cdir, "compressed.json")))
            idx = read_index(rdir)
            for node, cam in sorted(info["cameras"].items()):
                w, h, n = cam["width"], cam["height"], cam["frames"]
                tot["raw_bytes"] += cam["raw_bytes"]
                tot["comp_bytes"] += cam["bytes"]
                src = Source(rdir, node)
                dec = decode_ffmpeg(os.path.join(cdir, cam["file"]), w, h)
                rb, cb = [], []

                def flush():
                    if not rb:
                        return
                    for d0, d1 in zip(run(rb), run(cb)):
                        tot["frames"] += 1
                        tot["same"] += int(same_dets(d0, d1))
                        tot["raw_hands"] += len(d0)
                        tot["comp_hands"] += len(d1)
                        tot["lost"] += max(0, len(d0) - len(d1))
                        tot["extra"] += max(0, len(d1) - len(d0))
                        for x in d0:
                            m = max(d1, key=lambda y: iou(x, y), default=None)
                            tot["iou"].append(iou(x, m) if m else 0.0)
                            if m and iou(x, m) >= 0.5 and (x[5] >= 0.5) != (m[5] >= 0.5):
                                tot["side_flip"] += 1
                    rb.clear()
                    cb.clear()

                for k, (_, _, off) in enumerate(idx[node][:n]):
                    d = next(dec, None)
                    if d is None:
                        break
                    if k % a.every:
                        continue
                    r = src.frame(w, h, off)
                    if r is None:
                        continue
                    ra, da = np.frombuffer(r, np.uint8).reshape(h, w), np.frombuffer(d, np.uint8).reshape(h, w)
                    if k % (a.every * 10) == 0:
                        diff = ra.astype(np.int16) - da.astype(np.int16)
                        tot["sq"] += float(np.square(diff, dtype=np.int32).sum())
                        tot["px"] += diff.size
                        tot["maxerr"] = max(tot["maxerr"], int(np.abs(diff).max()))
                    rb.append(cv2.resize(ra, (size, size), interpolation=cv2.INTER_AREA))
                    cb.append(cv2.resize(da, (size, size), interpolation=cv2.INTER_AREA))
                    if len(rb) == 64:
                        flush()
                flush()
                for _ in dec:
                    pass
                src.close()
            print(f"  {session} {take}: {tot['frames']} pictures so far", flush=True)
        n = max(1, tot["frames"])
        results[session] = dict(
            frames=tot["frames"], ratio=round(tot["raw_bytes"] / max(1, tot["comp_bytes"]), 1),
            same_as_raw=round(tot["same"] / n, 4), hands_per_picture_raw=round(tot["raw_hands"] / n, 3),
            hands_per_picture_compressed=round(tot["comp_hands"] / n, 3),
            lost_hands=round(tot["lost"] / max(1, tot["raw_hands"]), 4), extra_hands=round(tot["extra"] / max(1, tot["raw_hands"]), 4),
            side_flips=round(tot["side_flip"] / max(1, tot["raw_hands"]), 4),
            box_iou=round(float(np.mean(tot["iou"])) if tot["iou"] else 1.0, 4),
            psnr=None if not tot["px"] else (99.0 if tot["sq"] == 0 else round(10 * math.log10(255 ** 2 * tot["px"] / tot["sq"]), 2)),
            max_err=tot["maxerr"])
        print(json.dumps({session: results[session]}), flush=True)
    with open(a.out_json, "w") as f:
        json.dump(dict(model=a.model, threshold=thr, every=a.every, results=results), f, indent=1)
    lines = [f"Finder {a.model} on raw vs compressed (every {a.every}. frame). No teacher boxes: this compares the finder "
             "with itself. 'Lost' and 'extra' are hands found on raw but not on compressed, and the other way round.", "",
             "| session | size vs raw | pictures | same as raw | lost hands | extra hands | side flips | box overlap | PSNR dB | largest error |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for s_, r in results.items():
        lines.append(f"| {s_} | {r['ratio']}x | {r['frames']} | {r['same_as_raw'] * 100:.1f}% | {r['lost_hands'] * 100:.1f}% | "
                     f"{r['extra_hands'] * 100:.1f}% | {r['side_flips'] * 100:.1f}% | {r['box_iou']:.3f} | {r['psnr']} | {r['max_err']} |")
    with open(os.path.splitext(a.out_json)[0] + ".md", "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    i = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i
    return i / u if u > 0 else 0.0


def same_dets(d0, d1, thr=0.5):
    if len(d0) != len(d1):
        return False
    used = set()
    for x in d0:
        k = next((k for k, y in enumerate(d1) if k not in used and iou(x, y) >= thr and (x[5] >= 0.5) == (y[5] >= 0.5)), None)
        if k is None:
            return False
        used.add(k)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("encode", "dump"):
        p = sp.add_parser(name)
        p.add_argument("shots")
        p.add_argument("--session", help="part of the session folder name; must match one session (with --takes)")
        p.add_argument("--takes", nargs="+")
        p.add_argument("--boxes", help="instead of --session/--takes: every take this owl_label.py folder labelled "
                       "(cameras: the labelled ones)")
        p.add_argument("--sessions", nargs="*", help="with --boxes: only sessions whose name contains one of these")
        p.add_argument("--not-in", help="with --boxes: leave out sessions this other boxes folder has (= only new ones)")
        p.add_argument("--max-takes", type=int, default=0, help="with --boxes: at most N takes per session (ref + spread)")
        p.add_argument("--out", required=True)
        p.add_argument("--nodes", nargs="*", help="only these camera nodes")
        p.add_argument("--no-split", action="store_true", help="one stream per camera instead of one per exposure")
        if name == "encode":
            p.add_argument("--codecs", nargs="+", default=DEFAULT, choices=["raw"] + list(CODECS) + list(PY_CODECS))
            p.add_argument("--size", type=int, default=384)
            p.add_argument("--psnr-every", type=int, default=1, help="full-size error on every Nth frame (speed)")
        else:
            p.add_argument("--max-frames", type=int, default=0, help="first N frames of each stream only")
    p = sp.add_parser("import")
    p.add_argument("dir", help="folder with <stream name>.<ext> files and optional times.tsv")
    p.add_argument("out", help="the encode --out folder")
    p.add_argument("--codec", required=True, help="name for this encoding, e.g. frame_hevc_qp20")
    p.add_argument("--where", default="Frame")
    p.add_argument("--nodes", nargs="*")
    p.add_argument("--max-frames", type=int, default=0)
    p = sp.add_parser("score")
    p.add_argument("shots")
    p.add_argument("boxes", help="owl_label.py output used for the model's training (hand-boxes-large)")
    p.add_argument("out", help="the encode --out folder")
    p.add_argument("--model", required=True, help="best.pt of a run that never trained on these takes")
    p.add_argument("--codecs", nargs="*")
    p.add_argument("--threads", type=int, default=4)
    p = sp.add_parser("cache", help="a finder training cache from one codec's decoded pictures")
    p.add_argument("boxes")
    p.add_argument("out", help="the encode --out folder")
    p.add_argument("--codec", required=True, help="raw or a codec that encode ran")
    p.add_argument("--cache", required=True, help="new folder for the cache")
    p.add_argument("--exclude", help="bystander.py exclude.json (reviewed)")
    p = sp.add_parser("eval", help="a trained model on one cache's check pictures")
    p.add_argument("model")
    p.add_argument("cache", nargs="+")
    p.add_argument("--holdout", nargs="*")
    p.add_argument("--all", action="store_true", help="every picture, not only the check ones")
    p.add_argument("--out-json", required=True)
    p.add_argument("--device")
    p.add_argument("--threads", type=int, default=4)
    p = sp.add_parser("agree", help="finder on raw vs encode_session.py output, no teacher boxes needed")
    p.add_argument("raw_root")
    p.add_argument("comp_root")
    p.add_argument("--sessions", nargs="+", required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--every", type=int, default=1, help="every Nth frame")
    p.add_argument("--out-json", required=True)
    p.add_argument("--threads", type=int, default=4)
    a = ap.parse_args(argv)
    return dict(encode=cmd_encode, agree=cmd_agree, dump=cmd_dump, score=cmd_score, cache=cmd_cache, eval=cmd_eval,
                **{"import": cmd_import})[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
