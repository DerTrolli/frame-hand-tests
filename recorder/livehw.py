"""Live hardware-encoded recording: camera frames go straight into the headset's video encoder while a take runs, so no
raw files are written (raw recording was ~65 MB/s of disk writes and killed the compositor on Dec 14 and 15).

Status: TEST BRANCH, never run on the headset (docs/LIVE-HW-ENCODE.md has the research and the test plan). Off by default:
record_shots.py --live-hw turns it on, the app setting `record_mode` ("raw" default) will pass that flag.

How it works
- The slam cameras deliver NV12 with stride 1152 and height 1024 (1056 wide): already what the iris encoder wants (width x128,
  height x32). The upper cameras are GREY 640x480 (also aligned). Each frame is copied row by row into a padded NV12 buffer
  (padding columns zero, chroma constant 128 so it costs no bits) and written to one ffmpeg process per camera
  (rawvideo NV12 on stdin -> h264_v4l2m2m -> bare .h264).
- Y values are NOT squeezed to video range: the encoder carries them as they are and the decoders read them back as they are
  (compressed.json: "y_range": "as_is"; autolabel decodes with setparams=range=pc). A 0..255 ramp test is in the headset plan,
  because a hardware encoder could clip to 16..235.
- frames.csv is written exactly as for raw takes (same rows, virtual file_offset = k * width * height), so timestamps and
  sequence numbers stay frame-exact per camera: the encoder gets frames in the order the rows were written and drops none
  (a full queue drops the frame BEFORE its row is written and counts it; any drop beyond MAX_DROP_FRAC fails the take).
- The encoder lost its last frame once in 70 takes (Dec 20): the last frame is sent twice, so n or n+1 packets are fine.
- Any failure (encoder died, packet count wrong, spot check below MIN_PSNR, too many drops) fails the TAKE with a reason; the
  caller retakes it, and after two failures the run switches to raw for the rest (Receiver.live_disabled).
- A few frames are kept in memory (reservoir) so the take check and previews work without a raw file.
"""
import hashlib
import json
import os
import queue
import shutil
import subprocess
import threading
import time

VERSION = "1"
MIN_PSNR = 28.0
MAX_DROP_FRAC = 0.01
QUEUE_FRAMES = 6
CODEC = "h264_live"


def align(v, a):
    return (v + a - 1) // a * a


def ffmpeg_bin():
    return os.environ.get("FFMPEG", "ffmpeg")


def ffprobe_bin():
    return os.environ.get("FFPROBE", "ffprobe")


def encoder_args(bitrate):
    """The encoder part of the ffmpeg command. FHT_LIVE_ENCODER_ARGS replaces it (tests use libx264)."""
    env = os.environ.get("FHT_LIVE_ENCODER_ARGS")
    if env:
        return env.split()
    return ["-c:v", "h264_v4l2m2m", "-b:v", bitrate, "-g", "60"]


def padded_frame(mm, o, w, h, st, cw, ch, template):
    """One NV12 frame of cw x ch from a camera buffer: Y rows (w wide, rest zero), constant chroma. Returns a bytearray."""
    buf = bytearray(template)
    for y in range(h):
        buf[y * cw:y * cw + w] = mm[o + y * st:o + y * st + w]
    return buf


def psnr(a, b):
    import math
    n = min(len(a), len(b))
    if not n:
        return 0.0
    se = sum((x - y) * (x - y) for x, y in zip(a[:n:7], b[:n:7]))
    m = se / len(a[:n:7])
    return 99.0 if m == 0 else 10 * math.log10(255 * 255 / m)


class _NoEncoder:
    """Stands in for an encoder process that could not be started (Dec 20: without ffmpeg the receiver thread
    raised and the whole run ended)."""
    returncode = 127

    class stdin:
        @staticmethod
        def close():
            pass

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        pass


class _Cam:
    def __init__(self, node, w, h, tdir, codec, bitrate, pairs):
        self.node, self.w, self.h = node, w, h
        self.cw, self.ch = align(w, 128), align(h, 32)
        self.template = bytes(self.cw * self.ch) + b"\x80" * (self.cw * self.ch // 2)
        self.name = f"cam{node}.{codec}.h264"
        self.path = os.path.join(tdir, self.name)
        cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-v", "warning", "-y", "-f", "rawvideo", "-pix_fmt", "nv12",
               "-s", f"{self.cw}x{self.ch}", "-r", "30", "-i", "-"] + encoder_args(bitrate) + \
              ["-fps_mode", "passthrough", "-f", "h264", self.path + ".part"]
        self.err = open(self.path + ".err", "wb+")
        self.failed = None
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=self.err)
        except OSError as e:        # no ffmpeg, or the encoder cannot start: the take fails, the run goes on
            self.proc, self.failed = _NoEncoder(), f"encoder did not start ({e})"
        self.q = queue.Queue(int(os.environ.get("FHT_LIVE_QUEUE", QUEUE_FRAMES)))   # env: tests only
        self.sent = 0
        self.dropped = 0
        self.last = None
        self.t0 = time.time()
        self.pairs, self.stride, self.samples, self.index = pairs, 1, [], 0     # reservoir: frames idx % stride in (0, 1)
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.thread.start()

    def _work(self):
        while True:
            b = self.q.get()
            if b is None:
                break
            if self.failed:
                continue
            try:
                self.proc.stdin.write(b)
                self.sent += 1
            except (BrokenPipeError, OSError, ValueError) as e:
                self.failed = f"encoder pipe closed ({e})"
        try:
            self.proc.stdin.close()
        except OSError:
            pass

    def submit(self, mm, o, st):
        if self.failed or self.proc.poll() is not None:
            self.failed = self.failed or f"encoder exited ({self.proc.returncode})"
            return False
        buf = padded_frame(mm, o, self.w, self.h, st, self.cw, self.ch, self.template)
        try:
            self.q.put_nowait(buf)
        except queue.Full:
            self.dropped += 1
            return False
        self.last = buf
        k = self.index
        self.index += 1
        if k % self.stride in (0, 1):
            y = b"".join(bytes(buf[y0 * self.cw:y0 * self.cw + self.w]) for y0 in range(self.h))
            self.samples.append((k, y))
            if len(self.samples) > 2 * self.pairs:
                self.stride *= 2
                self.samples = [s for s in self.samples if s[0] % self.stride in (0, 1)]
        return True

    def finish(self, sentinel):
        if sentinel and self.last is not None and not self.failed:
            try:
                self.q.put(self.last, timeout=5)
            except queue.Full:
                self.failed = "encoder queue stuck at the end"
        try:
            self.q.put(None, timeout=5)
        except queue.Full:                          # the worker is stuck writing to a frozen encoder: kill it so the write fails
            self.failed = self.failed or "encoder stopped taking frames (killed)"
            self.proc.kill()
            while True:
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    break
            self.q.put(None)
        self.thread.join(timeout=60)
        try:
            rc = self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            rc = self.proc.wait()
            self.failed = self.failed or "encoder did not finish (killed)"
        self.err.seek(0)
        self.err_text = self.err.read().decode(errors="replace").strip()[-4000:]
        self.err.close()
        os.unlink(self.path + ".err")
        if rc != 0 and not self.failed:
            self.failed = f"encoder exited {rc}: {self.err_text[-300:]}"
        return rc


def count_packets(path):
    r = subprocess.run([ffprobe_bin(), "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=120)
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return -1


def decode_frame(path, k, w, h):
    """Frame k of a live stream as Y bytes (cropped, as stored): the same filter chain the readers use."""
    r = subprocess.run([ffmpeg_bin(), "-v", "error", "-nostdin", "-i", path, "-vf",
                        f"select=eq(n\\,{k}),crop={w}:{h}:0:0,setparams=range=pc,format=gray", "-frames:v", "1",
                        "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=300)
    return r.stdout if len(r.stdout) == w * h else None


class LiveTake:
    """All cameras of one take. submit() is called from the receiver thread for every kept frame."""

    def __init__(self, tdir, bitrate="16M", pairs=12, sentinel=True):
        self.tdir, self.bitrate, self.pairs, self.sentinel = tdir, bitrate, pairs, sentinel
        self.codec = f"{CODEC}_b{bitrate.rstrip('M')}" if bitrate.endswith("M") else CODEC
        self.cams = {}
        self.t0 = time.time()

    def submit(self, node, w, h, st, o, mm):
        """True when the frame was accepted (the caller then writes its frames.csv row)."""
        c = self.cams.get(node)
        if c is None:
            c = self.cams[node] = _Cam(node, w, h, self.tdir, self.codec, self.bitrate, self.pairs)
        return c.submit(mm, o, st)

    def finish(self, counts):
        """Closes the encoders, checks them and writes compressed.json. -> dict(ok, reason, samples, bytes, codec).
        counts: node -> frames accepted (rows written)."""
        problems, cams, samples, total = [], {}, {}, 0
        for node, c in sorted(self.cams.items()):
            c.finish(self.sentinel)
            n = counts.get(node, c.index)
            if c.dropped and c.dropped > MAX_DROP_FRAC * max(1, n + c.dropped):
                problems.append(f"camera {node}: encoder too slow, {c.dropped} of {n + c.dropped} frames dropped")
            if c.failed:
                problems.append(f"camera {node}: {c.failed}")
                continue
            pk = count_packets(c.path + ".part")
            if pk < n or pk > n + 1:
                problems.append(f"camera {node}: {pk} packets for {n} frames")
                continue
            spot = []
            for k, y in c.samples[:2]:
                got = decode_frame(c.path + ".part", k, c.w, c.h)
                p = psnr(y, got) if got else 0.0
                spot.append(round(p, 1))
                if p < MIN_PSNR:
                    problems.append(f"camera {node}: frame {k} decodes {p:.1f} dB from what was sent (needs {MIN_PSNR})")
            if problems:
                continue
            os.replace(c.path + ".part", c.path)
            h = hashlib.sha256()
            with open(c.path, "rb") as f:
                for b in iter(lambda: f.read(1 << 20), b""):
                    h.update(b)
            size = os.path.getsize(c.path)
            total += size
            cams[str(node)] = dict(file=c.name, frames=n, width=c.w, height=c.h, bytes=size, raw_bytes=n * c.w * c.h,
                                   sha256=h.hexdigest(), spot_psnr=spot, seconds=round(time.time() - c.t0, 1),
                                   y_range="as_is", coded=[c.cw, c.ch], packets=pk, dropped=c.dropped)
            samples[node] = (c.w, c.h, [y for _, y in c.samples])
        for c in self.cams.values():
            if os.path.exists(c.path + ".part"):
                os.unlink(c.path + ".part")
        ok = not problems
        if ok and cams:
            tmp = os.path.join(self.tdir, "compressed.json.part")
            with open(tmp, "w") as f:
                json.dump(dict(tool="livehw.py", version=VERSION, codec=self.codec, live=True, cameras=cams), f, indent=1)
            os.replace(tmp, os.path.join(self.tdir, "compressed.json"))
        elif not ok:
            for c in self.cams.values():
                for p in (c.path, c.path + ".part"):
                    if os.path.exists(p):
                        os.unlink(p)
        return dict(ok=ok, reason="; ".join(problems), samples=samples, bytes=total, codec=self.codec,
                    dropped={n: c.dropped for n, c in self.cams.items() if c.dropped})
