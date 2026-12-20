#!/usr/bin/env python3
"""Compress a recorded session on the headset, check the result, and only then remove the raw camera files.

    python3 encode_session.py SESSION_DIR [--codec av1_crf35] [--threads 2] [--cpus 0-3] [--keep-raw]

For every take folder (one with frames.csv) and every camera file in it (cam<node>.raw or cam<node>.raw.z):
  1. encode to cam<node>.<codec>.<ext>.part, then rename (a stopped run never leaves a file that looks finished)
  2. check: the decoder finds exactly as many frames as frames.csv lists for that camera, and three spot frames
     (first, middle, last) match the raw ones (PSNR at least --min-psnr; bit-exact for lossless codecs)
  3. write compressed.json in the take folder (codec, frames, sizes, sha256 of each output, spot PSNR)
  4. delete the raw camera files of that take, only if every camera of the take passed and --keep-raw is not given
A take that fails keeps its raw files and the run ends with exit status 1 (the other takes are still done).
A rerun skips takes that are finished and finishes takes that were stopped half way.

Progress lines for the app: "PROGRESS <done> <total> <take>" on stdout. Needs ffmpeg and ffprobe, no other modules.
Codecs (measured Dec 15-16, frame-hand-tests PR 8):
  av1_crf35   software AV1 (SVT, preset 10): about 170-250x smaller; hand finder trained on it scores like raw.
              Default. On the Frame (1056-wide slam camera): --threads 1 = 46 fps at ~115% CPU, --threads 2 = 119 fps
              at ~280% CPU, 4 threads 142 fps at ~420% (SVT uses some helper threads beyond lp).
  av1_crf30, av1_crf25, av1_crf20   the same, larger and closer to raw.
  ffv1        lossless, about 2.8x smaller; for keeping exact copies.
  hevc_hw_qp22  the Frame's hardware HEVC encoder (bare .hevc stream). DO NOT USE (HEVC crashes in ffmpeg, Dec 20). Use h264_hw_b16. On the Frame (Dec 16) it ignored the
              QP and its pictures decoded wrong (PSNR 12 dB), probably a stride/alignment problem; the spot check refuses it.
"""
import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zlib

VERSION = "1"

# name -> (extension, output options without threads, threads option or None, lossless)
CODECS = {
    "av1_crf35": ("mkv", ["-pix_fmt", "yuv420p", "-c:v", "libsvtav1", "-preset", "10", "-crf", "35"], "svt", False),
    "av1_crf30": ("mkv", ["-pix_fmt", "yuv420p", "-c:v", "libsvtav1", "-preset", "10", "-crf", "30"], "svt", False),
    "av1_crf25": ("mkv", ["-pix_fmt", "yuv420p", "-c:v", "libsvtav1", "-preset", "10", "-crf", "25"], "svt", False),
    "av1_crf20": ("mkv", ["-pix_fmt", "yuv420p", "-c:v", "libsvtav1", "-preset", "10", "-crf", "20"], "svt", False),
    "ffv1": ("mkv", ["-pix_fmt", "gray", "-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "4", "-slicecrc", "1"], "ff", True),
    # v4l2m2m gives no codec header, so the output must be a bare stream (Matroska fails and ffmpeg then hangs)
    "hevc_hw_qp22": ("hevc", ["-vf", "format=nv12", "-c:v", "hevc_v4l2m2m", "-qmin", "22", "-qmax", "22", "-b:v", "50M",
                              "-g", "60"], None, False),
}
for _mbps in (2, 4, 8, 16):   # iris wants NV12 stride 128 / scanlines 32 (docs/HW-ENCODER.md); decoders crop back; Frame only; H.264 only (HEVC crashes)
    CODECS[f"h264_hw_b{_mbps}"] = ("h264", ["-vf", "pad=ceil(iw/128)*128:ceil(ih/32)*32:0:0,format=nv12", "-c:v", "h264_v4l2m2m",
                                            "-b:v", f"{_mbps}M", "-g", "60"], None, False)
MIN_PSNR = 28.0          # AV1 crf 35 measured 33-34 dB on these cameras; a broken file is far below


def read_index(tdir):
    """node -> (width, height, frames) in file order; every frame of a camera has the same size."""
    rows = {}
    with open(os.path.join(tdir, "frames.csv")) as f:
        for r in csv.DictReader(f):
            rows.setdefault(r["node"], []).append((int(r["width"]), int(r["height"]), int(r["file_offset"])))
    out = {}
    for node, rs in rows.items():
        sizes = {(w, h) for w, h, _ in rs}
        if len(sizes) != 1:
            raise ValueError(f"camera {node}: frame size changes within the take")
        w, h = sizes.pop()
        if any(off != k * w * h for k, (_, _, off) in enumerate(rs)):
            raise ValueError(f"camera {node}: frames are not stored one after another")
        out[node] = (w, h, len(rs))
    return out


def raw_path(tdir, node):
    for p in (f"cam{node}.raw", f"cam{node}.raw.z"):
        if os.path.exists(os.path.join(tdir, p)):
            return os.path.join(tdir, p)
    return None


def raw_frames(path, n, size):
    """The raw camera frames, one at a time (a .raw.z is unpacked as a stream, never whole)."""
    with open(path, "rb") as f:
        if not path.endswith(".z"):
            for _ in range(n):
                b = f.read(size)
                if len(b) < size:
                    return
                yield b
            return
        d, buf = zlib.decompressobj(), b""
        while n:
            while len(buf) < size:
                chunk = f.read(1 << 20)
                if not chunk:
                    buf += d.flush()
                    break
                buf += d.decompress(chunk)
            if len(buf) < size:
                return
            yield buf[:size]
            buf, n = buf[size:], n - 1


def ffmpeg():
    return os.environ.get("FFMPEG", "ffmpeg"), os.environ.get("FFPROBE", "ffprobe")


def encode(src, w, h, n, out, codec, threads, cpus, timeout=None):
    ext, opts, tkind, _ = CODECS[codec]
    topt = {"svt": ["-svtav1-params", f"lp={threads}"], "ff": ["-threads", str(threads)], None: []}[tkind]
    cmd = [ffmpeg()[0], "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
           "-s", f"{w}x{h}", "-r", "30", "-i", "-"] + opts + topt + ["-f", {"mkv": "matroska", "hevc": "hevc", "h264": "h264"}[ext], out]
    if cpus and shutil.which("taskset"):
        cmd = ["taskset", "-c", cpus] + cmd
    with tempfile.TemporaryFile() as err:           # never a pipe: a full pipe would stall ffmpeg and us
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err)
        sent = 0
        try:
            for b in raw_frames(src, n, w * h):
                p.stdin.write(b)
                sent += 1
            p.stdin.close()
        except BrokenPipeError:
            pass
        try:
            rc = p.wait(timeout=timeout)             # None = no limit (the app pauses us with SIGSTOP while recording)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            rc = "timeout"
        err.seek(0)
        msg = err.read().decode(errors="replace").strip()[-4000:]      # the whole tail goes to encode.log; the app log shows 300 chars
    if rc != 0:
        raise RuntimeError(f"encoder failed ({rc}) after {sent} of {n} frames sent: {msg}")
    if sent != n:
        raise RuntimeError(f"raw file has {sent} of {n} frames")


def count_frames(path):
    r = subprocess.run([ffmpeg()[1], "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=600)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return -1


def decoded_frame(path, k, w, h):
    r = subprocess.run([ffmpeg()[0], "-v", "error", "-nostdin", "-i", path, "-vf", f"select=eq(n\\,{k}),crop={w}:{h}:0:0", "-frames:v", "1",
                        "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=600)
    return r.stdout if len(r.stdout) == w * h else None


def psnr(a, b, step=7):
    n, sq = 0, 0
    for i in range(0, len(a), step):
        d = a[i] - b[i]
        sq += d * d
        n += 1
    return 99.0 if sq == 0 else round(10 * math.log10(255 ** 2 * n / sq), 2)


def check(out, src, w, h, n, lossless, min_psnr):
    got = count_frames(out)
    if got != n:
        raise RuntimeError(f"decoder finds {got} frames, frames.csv lists {n}")
    spots = sorted({0, n // 2, n - 1})
    want = {}
    for k, b in enumerate(raw_frames(src, n, w * h)):
        if k in spots:
            want[k] = b
    res = []
    for k in spots:
        dec = decoded_frame(out, k, w, h)
        if dec is None:
            raise RuntimeError(f"frame {k} does not decode")
        if lossless and dec != want[k]:
            raise RuntimeError(f"frame {k} differs from raw in a lossless file")
        p = 99.0 if dec == want[k] else psnr(dec, want[k])
        if p < min_psnr:
            raise RuntimeError(f"frame {k} is too far from raw (PSNR {p} dB)")
        res.append(p)
    return res


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


STAGES = []     # per-camera cost lines for encode.log (where the CPU goes: docs/HW-ENCODER.md)


def _cpu():
    """CPU seconds of this process and its finished children (ffmpeg)."""
    t = os.times()
    return t.user + t.system + t.children_user + t.children_system


def do_take(tdir, a):
    """True when the take is compressed and checked (raw removed unless --keep-raw)."""
    idx = read_index(tdir)
    jpath = os.path.join(tdir, "compressed.json")
    info = json.load(open(jpath)) if os.path.isfile(jpath) else None
    if info and info.get("codec") != a.codec:
        raise RuntimeError(f"already compressed as {info.get('codec')}")
    ext = CODECS[a.codec][0]
    cams = (info or {}).get("cameras", {})
    for node, (w, h, n) in sorted(idx.items()):
        out = os.path.join(tdir, f"cam{node}.{a.codec}.{ext}")
        src = raw_path(tdir, node)
        if node in cams and os.path.isfile(out) and os.path.getsize(out) == cams[node]["bytes"]:
            continue                                              # done in an earlier run
        if src is None:
            raise RuntimeError(f"camera {node}: no raw file and no finished output")
        t0 = time.time()
        part = out + ".part"
        c0, w0 = _cpu(), time.time()
        encode(src, w, h, n, part, a.codec, a.threads, a.cpus, max(120, n * a.timeout_per_frame) if a.timeout_per_frame else None)
        c1, w1 = _cpu(), time.time()
        spot = check(part, src, w, h, n, CODECS[a.codec][3], a.min_psnr)
        c2, w2 = _cpu(), time.time()
        STAGES.append(f"cam{node} {n} frames: encode {w1 - w0:.1f}s wall {c1 - c0:.1f}s cpu ({1000 * (c1 - c0) / n:.1f} ms/frame; python+zlib+ffmpeg), "
                      f"check {w2 - w1:.1f}s wall {c2 - c1:.1f}s cpu ({1000 * (c2 - c1) / n:.1f} ms/frame; full decode + 3 spot decodes + raw re-read)")
        os.replace(part, out)
        cams[node] = dict(file=os.path.basename(out), frames=n, width=w, height=h, bytes=os.path.getsize(out),
                          raw_bytes=n * w * h, sha256=sha256(out), spot_psnr=spot, seconds=round(time.time() - t0, 1))
        info = dict(tool="encode_session.py", version=VERSION, codec=a.codec, cameras=cams)
        tmp = jpath + ".part"
        with open(tmp, "w") as f:
            json.dump(info, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, jpath)
    if not a.keep_raw:
        for node in idx:
            src = raw_path(tdir, node)
            if src:
                os.remove(src)
    return True


def _clean_partial(tdir, codec):
    """After a failed take: drop .part files, and the half-written compressed.json and outputs of THIS codec, so another codec may redo the take.
    Raw files are never touched here (a take only deletes them after it succeeded)."""
    for f in os.listdir(tdir):
        if f.endswith(".part"):
            os.remove(os.path.join(tdir, f))
    jp = os.path.join(tdir, "compressed.json")
    try:
        info = json.load(open(jp))
    except (OSError, ValueError):
        return
    if info.get("codec") == codec and any(raw_path(tdir, n) is None for n in read_index(tdir)):
        return                                                    # raw already gone for a camera: keep what exists
    if info.get("codec") == codec:
        os.remove(jp)
        ext = CODECS[codec][0]
        for f in os.listdir(tdir):
            if f.endswith(f".{codec}.{ext}"):
                os.remove(os.path.join(tdir, f))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    ap.add_argument("--codec", default="av1_crf35", choices=list(CODECS))
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--cpus", help="run the encoder on these CPUs only (taskset list, e.g. 0-3)")
    ap.add_argument("--keep-raw", action="store_true")
    ap.add_argument("--fallback", choices=list(CODECS), help="when a take fails with --codec, clean its partial outputs and redo it with this codec "
                    "(the raw files are still there: they are only removed after a take succeeds). Use av1_crf25 with a h264_hw_* codec.")
    ap.add_argument("--min-psnr", type=float, default=MIN_PSNR)
    ap.add_argument("--timeout-per-frame", type=float, default=1.0,
                    help="kill a stuck encoder after max(120 s, frames x this); 0 = never (use when the run gets paused)")
    a = ap.parse_args(argv)
    takes = sorted(os.path.relpath(r, a.session) for r, _, fs in os.walk(a.session) if "frames.csv" in fs)
    if not takes:
        print(f"no takes in {a.session}", file=sys.stderr)
        return 1
    failed = []
    log = os.path.join(a.session, "encode.log")        # always on: one block per attempt, with the full ffmpeg error text (docs/HW-ENCODER.md)

    def note(t, codec, attempt, ok, secs, err=""):
        with open(log, "a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} take={t} codec={codec} attempt={attempt} {'OK' if ok else 'FAILED'} {secs:.1f}s\n")
            if err:
                f.write("    " + str(err).replace("\n", "\n    ") + "\n")

    plan = [a.codec] + ([a.codec] if a.codec.startswith("h264_hw") else []) + ([a.fallback] if a.fallback and a.fallback != a.codec else [])
    for k, t in enumerate(takes):
        print(f"PROGRESS {k} {len(takes)} {t}", flush=True)
        tdir = os.path.join(a.session, t)
        ok = False
        for attempt, codec in enumerate(plan, 1):         # hardware codec: tried twice (it failed at random in ~3 % of takes, Dec 20), then the fallback
            t0 = time.time()
            try:
                do_take(tdir, argparse.Namespace(**{**vars(a), "codec": codec}))
                note(t, codec, attempt, True, time.time() - t0, "\n".join(STAGES))
                del STAGES[:]
                ok = True
                break
            except Exception as e:            # keep the raw files of this take, go on with the others
                note(t, codec, attempt, False, time.time() - t0, e)
                del STAGES[:]
                print(f"FAILED {t} ({codec}, attempt {attempt}): {str(e)[:300]}", flush=True)
                _clean_partial(tdir, codec)
                if attempt < len(plan):
                    print(f"RETRY {t} with {plan[attempt]}", flush=True)
        if not ok:
            failed.append(t)
    print(f"PROGRESS {len(takes)} {len(takes)} done", flush=True)
    if failed:
        print(f"{len(failed)} of {len(takes)} takes failed and keep their raw files: {', '.join(failed)}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
