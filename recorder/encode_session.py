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
  hevc_hw_qp22  the Frame's hardware HEVC encoder through ffmpeg's hevc_v4l2m2m. DO NOT USE: on the Frame (Dec 16) it
              ignored the QP and its pictures decoded wrong (PSNR 12 dB); ffmpeg's HEVC wrapper also crashes (PR 54).
  hevc_hw_qp26  the Frame's iris encoder DIRECTLY (v4l2-ctl, no ffmpeg; frame-hand-tests PR 54): fixed QP 26 = AV1 crf25
              on finger labels and PSNR (docs/HEVC-HW-RESEARCH.md sections 7-8). Frames are padded to the encoder's
              layout (width x128, height x32), Y as is; the stream then gets crop + full range in its header
              (hevc_metadata), so any decoder gives back the original w x h grey picture. The default for training
              takes from Dec 22 (thinned, see below).
  hevc_sw_crf22 libx265 medium crf 22 on the CPU: the training archive's codec (train/shrink_session.py). On the PC for
              thinned takes whose hardware encode failed on the headset.

Thinned takes (record_shots.py --keep-every 3, Dec 22): frames.csv lists every recorded frame, cam<node>.kept.raw holds
only the kept ones and thinned.json names them. The output is the training archive's format (train/shrink_session.py,
docs/STORAGE-PLAN.md): one stream of the kept frames, compressed.json cameras[node] = {file, frames, kept, width,
height, ...}. EVERY kept frame is compared with its raw frame (ffmpeg psnr, at least --min-psnr) and counted before
the take is done; kept.raw is deleted afterwards unless --keep-raw.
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
import threading
import time
import zlib

VERSION = "2"           # 2 (Dec 22): thinned takes, hevc_hw_qp26 / hevc_sw_crf22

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
    "hevc_hw_qp26": ("hevc", None, "v4l2", False),          # encode_hw(): v4l2-ctl on the iris encoder
    "hevc_sw_crf22": ("hevc", ["-pix_fmt", "yuv420p", "-c:v", "libx265", "-preset", "medium", "-crf", "22",
                               "-x265-params", "log-level=error"], None, False),
}
HW_QP = {"hevc_hw_qp26": 26}
HW_DEV = "/dev/video-enc0"
HW_CHUNK = 150          # frames per encoder run: the padded NV12 input of one run is a file (~265 MB at 1152x1024)
THINNED = "thinned.json"


def thinned(tdir):
    """node -> thinned.json camera entry ({file, frames, kept, width, height}), {} for a take with all its frames."""
    try:
        with open(os.path.join(tdir, THINNED)) as f:
            return json.load(f).get("cameras", {})
    except (OSError, ValueError):
        return {}


def align(v, a):
    return (v + a - 1) // a * a


def v4l2ctl():
    return os.environ.get("V4L2_CTL", "v4l2-ctl"), os.environ.get("HEVC_ENC_DEV", HW_DEV)


def hw_layout(aw, ah):
    """Ask the encoder for its NV12 input layout at aw x ah and say how many bytes one frame takes in the file given
    to v4l2-ctl --stream-from. v4l2-ctl (v4l2-ctl-streaming.cpp, fill_buffer_from_file) reads a frame one of two ways:
    - "crop": the driver reports an output crop rectangle. v4l2-ctl reads crop width x height NV12 with no gaps and
      puts the rows at the driver's stride and the chroma plane at stride x height itself (read_write_padded_frame).
      The driver's own padding (iris rounds Size Image up to 4 KiB: 462,848 for 640x480, Dec 22 headset selftest)
      is not in the file.
    - "whole": no crop rectangle. v4l2-ctl reads one whole buffer (Size Image) per frame, so each frame in the file
      carries the padding after its chroma plane.
    Returns dict(mode, frame, size_image, bytes_per_line). Any other layout is refused: a frame written at the wrong
    size shifts every later frame."""
    import re
    exe, dev = v4l2ctl()
    fmt = f"--set-fmt-video-out=width={aw},height={ah},pixelformat=NV12"
    r = subprocess.run([exe, "-d", dev, fmt, "--get-fmt-video-out"], capture_output=True, text=True, timeout=30)
    si, bpl = re.search(r"Size Image\s*:\s*(\d+)", r.stdout), re.search(r"Bytes per Line\s*:\s*(\d+)", r.stdout)
    if r.returncode or not si or not bpl:
        raise RuntimeError(f"hardware encoder not available ({dev}): {(r.stderr or r.stdout).strip()[-200:]}")
    si, bpl = int(si.group(1)), int(bpl.group(1))
    nv12 = aw * ah * 3 // 2
    bad = f"encoder layout {si} bytes / {bpl} per line, not {aw}x{ah} NV12"
    # the same set-fmt in the same call: the format belongs to the open device handle, as in the stream run
    c = subprocess.run([exe, "-d", dev, fmt, "--get-selection-output=target=crop"], capture_output=True, text=True,
                       timeout=30)
    crop = re.search(r"crop, Left (\d+), Top (\d+), Width (\d+), Height (\d+)", c.stdout, re.I)
    if not c.returncode and crop:
        if tuple(int(x) for x in crop.groups()) != (0, 0, aw, ah):
            raise RuntimeError(bad + f" (crop {crop.group(0)})")
        if bpl < aw or si < bpl * ah * 3 // 2:
            raise RuntimeError(bad)
        return dict(mode="crop", frame=nv12, size_image=si, bytes_per_line=bpl)
    if bpl != aw or not nv12 <= si < nv12 + 4096:
        raise RuntimeError(bad + " (no crop rectangle)")
    return dict(mode="whole", frame=si, size_image=si, bytes_per_line=bpl)


def encode_hw(src, w, h, n, out, qp, timeout=None):
    """Hardware HEVC (docs/HEVC-HW-RESEARCH.md): pad to the encoder's layout, chunks of HW_CHUNK frames through
    v4l2-ctl (each chunk starts with its own headers and an IDR picture, so the chunks join into one valid stream), then
    crop + full range written into the stream's headers. Y goes in as is (no range squeeze)."""
    aw, ah = align(w, 128), align(h, 32)
    lay = hw_layout(aw, ah)
    exe, dev = v4l2ctl()
    pad, below, chroma = bytes(aw - w), bytes(aw * (ah - h)), bytes([128]) * (aw * ah // 2)
    tail = bytes(lay["frame"] - aw * ah * 3 // 2)          # "whole" mode: the driver's padding after the chroma
    joined, inp, piece = out + ".hw.part", out + ".in.part", out + ".chunk.part"
    sent = 0
    try:
        with open(joined, "wb") as jo:
            frames = raw_frames(src, n, w * h)
            while sent < n:
                k = 0
                with open(inp, "wb") as o:
                    for b in frames:
                        o.write(b"".join(b[r * w:(r + 1) * w] + pad for r in range(h)) + below + chroma + tail)
                        k += 1
                        if k == HW_CHUNK:
                            break
                if not k:
                    break
                if os.path.exists(piece):
                    os.remove(piece)
                cmd = [exe, "-d", dev, f"--set-fmt-video-out=width={aw},height={ah},pixelformat=NV12",
                       f"--set-fmt-video=width={aw},height={ah},pixelformat=HEVC",
                       "--set-ctrl=" + ",".join(["sequence_header_mode=0", "video_b_frames=0", "video_gop_size=60",
                                                 "frame_level_rate_control_enable=0", f"hevc_i_frame_qp_value={qp}",
                                                 f"hevc_p_frame_qp_value={qp}"]),
                       "--stream-mmap=4", "--stream-out-mmap=4", f"--stream-from={inp}", f"--stream-to={piece}"]
                # timeout None (the headset's queue: the run gets paused with SIGSTOP): no wall-clock kill here, the
                # queue's own watchdog counts only time that is neither paused nor asleep (handrec/compress.py)
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
                if r.returncode or not os.path.isfile(piece) or not os.path.getsize(piece):
                    raise RuntimeError(f"hardware encoder failed ({r.returncode}): {(r.stderr or r.stdout).strip()[-200:]}")
                with open(piece, "rb") as pc:
                    shutil.copyfileobj(pc, jo)
                sent += k
                print(f"ALIVE {sent} {n}", flush=True)      # the queue's watchdog: still moving
        if sent != n:
            raise RuntimeError(f"raw file has {sent} of {n} frames")
        r = subprocess.run([ffmpeg()[0], "-hide_banner", "-nostdin", "-v", "error", "-y", "-i", joined, "-c", "copy",
                            "-bsf:v", f"hevc_metadata=crop_right={aw - w}:crop_bottom={ah - h}:video_full_range_flag=1",
                            "-f", "hevc", out], capture_output=True, text=True, timeout=600)
        if r.returncode:
            raise RuntimeError(f"stream header fix failed ({r.returncode}): {r.stderr.strip()[-200:]}")
    finally:
        for p in (joined, inp, piece):
            if os.path.exists(p):
                os.remove(p)


def check_all(out, src, w, h, n, min_psnr):
    """Every frame: decode out, compare with the raw frames (ffmpeg psnr, one line per frame). Returns (min, mean,
    mean signed difference of three spot frames: decoded - raw, so a small brightness offset shows; shrink thread)."""
    with tempfile.NamedTemporaryFile(suffix=".psnr", delete=False) as t:
        stats = t.name
    try:
        r = subprocess.run([ffmpeg()[0], "-hide_banner", "-nostdin", "-v", "error", "-i", out, "-f", "rawvideo",
                            "-pix_fmt", "gray", "-s", f"{w}x{h}", "-i", src, "-lavfi",
                            f"[0:v]format=gray,settb=1/30,setpts=N[a];[1:v]format=gray,settb=1/30,setpts=N[b];"
                            f"[a][b]psnr=stats_file={stats}:shortest=1",
                            "-f", "null", "-"], capture_output=True, text=True, timeout=3600)
        if r.returncode:
            raise RuntimeError(f"check decode failed ({r.returncode}): {r.stderr.strip()[-200:]}")
        ps = []
        for line in open(stats):
            m = dict(kv.split(":", 1) for kv in line.split() if ":" in kv)
            v = m.get("psnr_y", m.get("psnr_avg"))
            ps.append(99.0 if v in (None, "inf") else min(99.0, float(v)))
    finally:
        os.remove(stats)
    got = count_frames(out)
    if got != n or len(ps) != n:
        raise RuntimeError(f"decoder finds {got} frames ({len(ps)} compared), expected {n}")
    if min(ps) < min_psnr:
        raise RuntimeError(f"frame {ps.index(min(ps))} is too far from raw (PSNR {min(ps):.1f} dB)")
    spots, diff = sorted({0, n // 2, n - 1}), []
    want = {k: b for k, b in enumerate(raw_frames(src, n, w * h)) if k in spots}
    for k in spots:
        dec = decoded_frame(out, k, w, h)
        if dec is None:
            raise RuntimeError(f"frame {k} does not decode")
        diff.append(sum(dec[i] - want[k][i] for i in range(0, w * h, 7)) / len(range(0, w * h, 7)))
    return round(min(ps), 2), round(sum(ps) / n, 2), round(sum(diff) / len(diff), 3)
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
    for p in (f"cam{node}.kept.raw", f"cam{node}.raw", f"cam{node}.raw.z"):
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
    if tkind == "v4l2":
        return encode_hw(src, w, h, n, out, HW_QP[codec], timeout)
    topt = {"svt": ["-svtav1-params", f"lp={threads}"], "ff": ["-threads", str(threads)], None: []}[tkind]
    if codec == "hevc_sw_crf22":
        topt = ["-threads", str(threads)]
    cmd = [ffmpeg()[0], "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray",
           "-s", f"{w}x{h}", "-r", "30", "-i", "-"] + opts + topt + ["-f", {"mkv": "matroska", "hevc": "hevc"}[ext], out]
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
        msg = err.read().decode(errors="replace").strip()[-300:]
    if rc != 0:
        raise RuntimeError(f"encoder failed ({rc}): {msg}")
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
    r = subprocess.run([ffmpeg()[0], "-v", "error", "-nostdin", "-i", path, "-vf", f"select=eq(n\\,{k})", "-frames:v", "1",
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


class WorkClock:
    """Time this process really worked on a camera (Dec 23: "seconds" of 683.8 included a suspend and the pauses of
    the headset's queue). CLOCK_MONOTONIC does not run while the system is suspended; a ticker thread that misses its
    0.25 s beat by more than a second was stopped (SIGSTOP pauses the whole process): that gap is not counted.
    cpu = CPU seconds of this process and its children (ffmpeg, v4l2-ctl) in that time."""
    BEAT, GAP = 0.25, 1.0

    def __init__(self):
        import resource
        self._res = resource
        self.t0 = self.last = time.monotonic()
        self.stopped = 0.0
        self.cpu0 = self._cpu()
        self.done = threading.Event()
        threading.Thread(target=self._tick, daemon=True).start()

    def _cpu(self):
        r = self._res
        return sum(getattr(r.getrusage(w), a) for w in (r.RUSAGE_SELF, r.RUSAGE_CHILDREN) for a in ("ru_utime", "ru_stime"))

    def _tick(self):
        while not self.done.wait(self.BEAT):
            now = time.monotonic()
            if now - self.last > self.GAP:
                self.stopped += now - self.last - self.BEAT
            self.last = now

    def stop(self):
        self.done.set()
        now = time.monotonic()
        if now - self.last > self.GAP:
            self.stopped += now - self.last - self.BEAT
        return round(max(0.0, now - self.t0 - self.stopped), 1), round(self._cpu() - self.cpu0, 1)


def fsync_file(path):
    with open(path, "rb") as f:
        os.fsync(f.fileno())


def fsync_dir(d):
    fd = os.open(d, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def do_take(tdir, a):
    """True when the take is compressed and checked (raw removed unless --keep-raw). Safe to stop at any point (power
    off, suspend, SIGTERM): outputs are written as .part and renamed only after their check; compressed.json names
    a camera only once its file is on disk (fsync); raw files go only after that, and a rerun finishes what is left
    (a camera whose file and sha256 match compressed.json is not encoded again, its raw file is removed)."""
    for f in os.listdir(tdir):            # left by a run that was cut off (power, SIGKILL): never a finished file
        if f.endswith(".part"):
            os.remove(os.path.join(tdir, f))
    idx = read_index(tdir)
    thin = thinned(tdir)
    jpath = os.path.join(tdir, "compressed.json")
    info = json.load(open(jpath)) if os.path.isfile(jpath) else None
    if info and info.get("codec") != a.codec:
        raise RuntimeError(f"already compressed as {info.get('codec')}")
    ext = CODECS[a.codec][0]
    cams = (info or {}).get("cameras", {})
    if CODECS[a.codec][2] == "v4l2" and not thin:
        raise RuntimeError("hardware HEVC is for thinned takes only (record_shots.py --keep-every)")
    for node, (w, h, n) in sorted(idx.items()):
        out = os.path.join(tdir, f"cam{node}.{a.codec}.{ext}")
        src = raw_path(tdir, node)
        if (node in cams and os.path.isfile(out) and os.path.getsize(out) == cams[node]["bytes"]
                and cams[node].get("sha256") in (None, sha256(out))):
            continue                                              # done in an earlier run
        if src is None:
            raise RuntimeError(f"camera {node}: no raw file and no finished output")
        t0 = time.time()
        clock = WorkClock()
        part = out + ".part"
        if node in thin:        # only the kept frames, one after another (record_poses.Receiver keep_every)
            kept = list(thin[node].get("kept", []))
            if not src.endswith(".kept.raw"):
                raise RuntimeError(f"camera {node}: thinned.json names kept frames but {os.path.basename(src)} is no kept.raw")
            if kept != sorted(set(kept)) or (kept and not 0 <= kept[0] <= kept[-1] < n):
                raise RuntimeError(f"camera {node}: kept frame list does not fit frames.csv ({n} frames)")
            m = len(kept)
            if os.path.getsize(src) != m * w * h:
                raise RuntimeError(f"camera {node}: kept.raw holds {os.path.getsize(src) / (w * h):.2f} frames, "
                                   f"thinned.json names {m}")
            encode(src, w, h, m, part, a.codec, a.threads, a.cpus, max(120, m * a.timeout_per_frame) if a.timeout_per_frame else None)
            pmin, pmean, mdiff = check_all(part, src, w, h, m, a.min_psnr)
            fsync_file(part)
            os.replace(part, out)
            cams[node] = dict(file=os.path.basename(out), frames=n, kept=kept, width=w, height=h, bytes=os.path.getsize(out),
                              sha256=sha256(out), source=os.path.basename(src), source_bytes=os.path.getsize(src),
                              source_sha256=sha256(src), psnr_min=pmin, psnr_mean=pmean, mean_diff=mdiff,
                              seconds=round(time.time() - t0, 1))      # wall time, pauses and suspends included
            cams[node]["work_seconds"], cams[node]["cpu_seconds"] = clock.stop()
        else:
            encode(src, w, h, n, part, a.codec, a.threads, a.cpus, max(120, n * a.timeout_per_frame) if a.timeout_per_frame else None)
            spot = check(part, src, w, h, n, CODECS[a.codec][3], a.min_psnr)
            fsync_file(part)
            os.replace(part, out)
            cams[node] = dict(file=os.path.basename(out), frames=n, width=w, height=h, bytes=os.path.getsize(out),
                              raw_bytes=n * w * h, sha256=sha256(out), spot_psnr=spot, seconds=round(time.time() - t0, 1))
            cams[node]["work_seconds"], cams[node]["cpu_seconds"] = clock.stop()
        info = dict(tool="encode_session.py", version=VERSION, codec=a.codec, cameras=cams)
        if thin:
            info["stride"] = json.load(open(os.path.join(tdir, THINNED))).get("stride")
        tmp = jpath + ".part"
        with open(tmp, "w") as f:
            json.dump(info, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, jpath)
        fsync_dir(tdir)                   # the renames are on disk before any raw file goes
    if not a.keep_raw:
        for node in idx:
            src = raw_path(tdir, node)
            if src:
                os.remove(src)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("session")
    ap.add_argument("--codec", default="av1_crf35", choices=list(CODECS))
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--cpus", help="run the encoder on these CPUs only (taskset list, e.g. 0-3)")
    ap.add_argument("--keep-raw", action="store_true")
    ap.add_argument("--min-psnr", type=float, default=MIN_PSNR)
    ap.add_argument("--timeout-per-frame", type=float, default=1.0,
                    help="kill a stuck encoder after max(120 s, frames x this); 0 = never (use when the run gets paused)")
    a = ap.parse_args(argv)
    takes = sorted(os.path.relpath(r, a.session) for r, _, fs in os.walk(a.session) if "frames.csv" in fs)
    if not takes:
        print(f"no takes in {a.session}", file=sys.stderr)
        return 1
    failed = []
    for k, t in enumerate(takes):
        print(f"PROGRESS {k} {len(takes)} {t}", flush=True)
        try:
            do_take(os.path.join(a.session, t), a)
        except Exception as e:            # keep the raw files of this take, go on with the others
            failed.append(t)
            print(f"FAILED {t}: {e}", flush=True)
            for f in os.listdir(os.path.join(a.session, t)):
                if f.endswith(".part"):
                    os.remove(os.path.join(a.session, t, f))
    print(f"PROGRESS {len(takes)} {len(takes)} done", flush=True)
    if failed:
        print(f"{len(failed)} of {len(takes)} takes failed and keep their raw files: {', '.join(failed)}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
