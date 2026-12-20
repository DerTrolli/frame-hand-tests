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

VERSION = "2"
MIN_PSNR = 28.0
MAX_DROP_FRAC = 0.01
STARTUP_GRACE_S = 1.5       # frames refused while the encoder is still opening are lost frames, but do not fail the take
QUEUE_FRAMES = 12
FINISH_S = 15.0             # one shared deadline for all encoders to finish; then they are killed
CHECK_NICE = 15
ENC_NICE = 10
CODEC = "h264_live"


def align(v, a):
    return (v + a - 1) // a * a


def ffmpeg_bin():
    return os.environ.get("FFMPEG", "ffmpeg")


def ffprobe_bin():
    return os.environ.get("FFPROBE", "ffprobe")


def _nice(n):
    def f():
        try:
            os.nice(n)
        except OSError:
            pass
    return f


def encoder_args(bitrate):
    """The encoder part of the ffmpeg command. FHT_LIVE_ENCODER_ARGS replaces it (tests use libx264)."""
    env = os.environ.get("FHT_LIVE_ENCODER_ARGS")
    if env:
        return env.split()
    return ["-c:v", "h264_v4l2m2m", "-b:v", bitrate, "-g", "60"]


def psnr(a, b):
    import math
    n = min(len(a), len(b))
    if not n:
        return 0.0
    sa, sb = a[:n:7], b[:n:7]
    se = sum((x - y) * (x - y) for x, y in zip(sa, sb))
    m = se / len(sa)
    return 99.0 if m == 0 else 10 * math.log10(255 * 255 / m)


class _Cam:
    """One camera: a pool of padded NV12 buffers, a bounded queue, one writer thread, one ffmpeg."""

    def __init__(self, node, w, h, tdir, codec, bitrate, pairs):
        self.node, self.w, self.h = node, w, h
        self.cw, self.ch = align(w, 128), align(h, 32)
        self.name = f"cam{node}.{codec}.h264"
        self.path = os.path.join(tdir, self.name)
        self.q = queue.Queue(int(os.environ.get("FHT_LIVE_QUEUE", QUEUE_FRAMES)))
        self.free = queue.SimpleQueue()                       # buffers: padding columns stay zero, chroma constant, only Y rows are rewritten
        tmpl = bytes(self.cw * self.ch) + b"\x80" * (self.cw * self.ch // 2)
        for _ in range(self.q.maxsize + 3):
            self.free.put(bytearray(tmpl))
        self.sent = self.dropped = self.startup_dropped = self.index = 0
        self.failed = None
        self.sentinel = False
        self.err = None
        self.proc = None
        self.t0 = self.first = time.time()
        self.first_frame_t = None
        self.pairs, self.stride, self.samples = pairs, 1, []   # reservoir: frames with index % stride in (0, 1)
        cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-v", "warning", "-y", "-f", "rawvideo", "-pix_fmt", "nv12",
               "-s", f"{self.cw}x{self.ch}", "-r", "30", "-i", "-"] + encoder_args(bitrate) + \
              ["-fps_mode", "passthrough", "-f", "h264", self.path + ".part"]
        self.err = open(self.path + ".err", "wb+")
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=self.err, preexec_fn=_nice(ENC_NICE))
        except BaseException:
            self.err.close()
            try:
                os.unlink(self.path + ".err")
            except OSError:
                pass
            raise
        self.thread = threading.Thread(target=self._work, daemon=True)
        self.thread.start()

    def _work(self):
        prev = None                                           # the buffer written last: kept (not reused) until the next one is written, for the sentinel
        while True:
            b = self.q.get()
            if b is None:
                break
            if not self.failed:
                try:
                    self.proc.stdin.write(b)
                    self.sent += 1
                except (BrokenPipeError, OSError, ValueError) as e:
                    self.failed = f"encoder pipe closed ({e})"
            if prev is not None:
                self.free.put(prev)
            prev = b
        if self.sentinel and prev is not None and not self.failed:
            try:                                              # the last frame twice: the encoder's drain bug swallows the final packet
                self.proc.stdin.write(prev)
                self.sent += 1
            except (BrokenPipeError, OSError, ValueError) as e:
                self.failed = f"encoder pipe closed ({e})"
        try:
            self.proc.stdin.close()
        except OSError:
            pass

    def submit(self, mm, o, st, w, h):
        if self.failed:
            return False
        if self.proc.poll() is not None:
            self.failed = f"encoder exited ({self.proc.returncode}) during the take"
            return False
        if (w, h) != (self.w, self.h):
            self.failed = f"frame size changed from {self.w}x{self.h} to {w}x{h}"
            return False
        try:
            buf = self.free.get_nowait()
        except queue.Empty:
            return self._drop()
        mv, src = memoryview(buf), memoryview(mm)
        cw = self.cw
        for y in range(h):
            mv[y * cw:y * cw + w] = src[o + y * st:o + y * st + w]
        try:
            self.q.put_nowait(buf)
        except queue.Full:
            self.free.put(buf)
            return self._drop()
        if self.first_frame_t is None:
            self.first_frame_t = time.time()
        k = self.index
        self.index += 1
        if k % self.stride in (0, 1):
            self.samples.append((k, b"".join(bytes(mv[y * cw:y * cw + w]) for y in range(h))))
            if len(self.samples) > 2 * self.pairs:
                self.stride *= 2
                self.samples = [x for x in self.samples if x[0] % self.stride in (0, 1)]
        return True

    def _drop(self):
        if self.first_frame_t is None or time.time() - self.first_frame_t < STARTUP_GRACE_S:
            self.startup_dropped += 1
        else:
            self.dropped += 1
        return False

    def begin_finish(self, sentinel):
        """End marker (the writer thread sends the sentinel frame itself), without ever blocking for long."""
        self.sentinel = bool(sentinel)
        try:
            self.q.put(None, timeout=2)
        except queue.Full:
            self.failed = self.failed or "encoder stopped taking frames"
            self.kill()
            while True:
                try:
                    self.q.get_nowait()
                except queue.Empty:
                    break
            self.q.put(None)

    def kill(self):
        try:
            self.proc.kill()
        except OSError:
            pass

    def end_finish(self, deadline):
        self.thread.join(timeout=max(0.1, deadline - time.time()))
        try:
            rc = self.proc.wait(timeout=max(0.1, deadline - time.time()))
        except subprocess.TimeoutExpired:
            self.kill()
            rc = self.proc.wait()
            self.failed = self.failed or "encoder did not finish in time (killed)"
        self.thread.join(timeout=5)
        self.err.seek(0)
        self.err_text = self.err.read().decode(errors="replace").strip()[-4000:]
        if rc != 0 and not self.failed:
            self.failed = f"encoder exited {rc}: {self.err_text[-300:]}"

    def cleanup(self):
        if self.proc is not None and self.proc.poll() is None:
            self.kill()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        for f in (self.err,):
            try:
                if f:
                    f.close()
            except OSError:
                pass
        for p in (self.path + ".err",):
            try:
                os.unlink(p)
            except OSError:
                pass


def count_packets(path):
    r = subprocess.run([ffprobe_bin(), "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries",
                        "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30,
                       preexec_fn=_nice(CHECK_NICE))
    try:
        return int(r.stdout.strip().split(",")[0])
    except ValueError:
        return -1


def decode_frames(path, idx, w, h):
    """{k: Y bytes} of the listed frames of a live stream, in ONE pass, decoded the way the readers do (crop, unscaled range)."""
    sel = "+".join(f"eq(n\\,{k})" for k in idx)
    r = subprocess.run([ffmpeg_bin(), "-v", "error", "-nostdin", "-threads", "2", "-i", path, "-vf",
                        f"select={sel},crop={w}:{h}:0:0,setparams=range=pc,format=gray", "-fps_mode", "passthrough",
                        "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, timeout=120, preexec_fn=_nice(CHECK_NICE))
    out, ks = {}, sorted(idx)
    for j, k in enumerate(ks):
        b = r.stdout[j * w * h:(j + 1) * w * h]
        if len(b) == w * h:
            out[k] = b
    return out


def decode_frame(path, k, w, h):
    return decode_frames(path, [k], w, h).get(k)


class LiveTake:
    """All cameras of one take. submit() is called from the receiver thread for every kept frame."""

    def __init__(self, tdir, bitrate="16M", pairs=12, sentinel=True, cameras=None):
        """cameras: {node: (w, h)} to start every encoder NOW (before frames flow); others start on their first frame."""
        self.tdir, self.bitrate, self.pairs, self.sentinel = tdir, bitrate, pairs, sentinel
        self.codec = f"{CODEC}_b{bitrate.rstrip('M')}" if bitrate.endswith("M") else CODEC
        self.cams, self.errors = {}, []
        self.t0 = time.time()
        try:                    # leftovers of a take that was killed hard (SIGKILL, power): never mistaken for this take's files
            for f in os.listdir(tdir):
                if f.startswith("cam") and f.endswith((".part", ".err", ".ok")):
                    os.unlink(os.path.join(tdir, f))
        except OSError:
            pass
        for node, (w, h) in (cameras or {}).items():
            self._open(node, w, h)

    def _open(self, node, w, h):
        try:
            self.cams[node] = _Cam(node, w, h, self.tdir, self.codec, self.bitrate, self.pairs)
        except Exception as e:            # ffmpeg missing, out of handles ...: the take fails, the receiver thread must survive
            self.errors.append(f"camera {node}: cannot start the encoder ({e})")
            return None
        return self.cams[node]

    def dead(self):
        """A reason once any encoder is known to be dead during the take (the caller may stop the take early), else None."""
        if self.errors:
            return self.errors[0]
        for c in self.cams.values():
            if c.failed:
                return f"camera {c.node}: {c.failed}"
            if c.proc.poll() is not None:
                c.failed = f"encoder exited ({c.proc.returncode}) during the take"
                return f"camera {c.node}: {c.failed}"
        return None

    def submit(self, node, w, h, st, o, mm):
        """True when the frame was accepted (the caller then writes its frames.csv row). Never raises."""
        try:
            c = self.cams.get(node)
            if c is None and not self.errors:
                c = self._open(node, w, h)
            if c is None:
                return False
            return c.submit(mm, o, st, w, h)
        except Exception as e:
            self.errors.append(f"camera {node}: {e}")
            return False

    def finish(self, counts):
        """Closes the encoders, checks them and writes compressed.json. -> dict(ok, reason, samples, bytes, codec, dropped).
        counts: node -> frames accepted (rows written). Always leaves no process and no temp file behind."""
        problems, cams, samples, total = list(self.errors), {}, {}, 0
        try:
            for c in self.cams.values():
                c.begin_finish(self.sentinel)
            deadline = time.time() + FINISH_S
            for c in self.cams.values():
                c.end_finish(deadline)
            for node, c in sorted(self.cams.items()):
                try:
                    self._check(node, c, counts, problems, cams, samples)
                except Exception as e:
                    problems.append(f"camera {node}: check failed ({type(e).__name__}: {e})")
            for node, cam in cams.items():
                total += cam["bytes"]
        finally:
            for c in self.cams.values():
                c.cleanup()
                for p in (c.path + ".part",):
                    if os.path.exists(p):
                        try:
                            os.unlink(p)
                        except OSError:
                            pass
        ok = not problems
        if ok and cams:
            for node, cam in cams.items():
                os.replace(os.path.join(self.tdir, cam["file"] + ".ok"), os.path.join(self.tdir, cam["file"]))
            tmp = os.path.join(self.tdir, "compressed.json.part")
            with open(tmp, "w") as f:
                json.dump(dict(tool="livehw.py", version=VERSION, codec=self.codec, live=True, cameras=cams), f, indent=1)
            os.replace(tmp, os.path.join(self.tdir, "compressed.json"))
        else:
            for c in self.cams.values():
                for p in (c.path, c.path + ".ok"):
                    if os.path.exists(p):
                        os.unlink(p)
        return dict(ok=ok, reason="; ".join(problems), samples=samples if ok else {}, bytes=total, codec=self.codec,
                    dropped={n: c.dropped for n, c in self.cams.items() if c.dropped},
                    startup_dropped={n: c.startup_dropped for n, c in self.cams.items() if c.startup_dropped})

    def _check(self, node, c, counts, problems, cams, samples):
        n = counts.get(node, c.index)
        if c.dropped > MAX_DROP_FRAC * max(1, n + c.dropped):
            problems.append(f"camera {node}: encoder too slow, {c.dropped} of {n + c.dropped} frames dropped")
        if c.failed:
            problems.append(f"camera {node}: {c.failed}")
            return
        if n < 1:
            problems.append(f"camera {node}: no frames")
            return
        part = c.path + ".part"
        pk = count_packets(part)
        if pk < n or pk > n + 1:
            problems.append(f"camera {node}: {pk} packets for {n} frames")
            return
        # frames the take check compares with what was sent: the first, middle and last pair of the kept samples, decoded in ONE pass
        sm = c.samples
        picks = sorted({0, (len(sm) // 4) * 2, max(0, len(sm) - 2)} & set(range(len(sm))) | {min(len(sm) - 1, 1)}) if sm else []
        want = sorted({sm[i][0] for i in picks})
        got = decode_frames(part, want, c.w, c.h) if want else {}
        byk = dict(sm)
        spot = []
        for k in want:
            p = psnr(byk[k], got[k]) if k in got else 0.0
            spot.append(round(p, 1))
            if p < MIN_PSNR:
                problems.append(f"camera {node}: frame {k} decodes {p:.1f} dB from what was sent (needs {MIN_PSNR})")
                continue
            for j in (k - 1, k + 1):                          # a shifted stream looks like the neighbour: the right frame must fit best
                if j in byk and k in got and psnr(byk[k], byk[j]) < 40 and psnr(got[k], byk[j]) > p:
                    problems.append(f"camera {node}: frame {k} matches frame {j} better than itself (stream shifted?)")
        if any(f"camera {node}:" in x for x in problems):
            return
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        os.replace(part, c.path + ".ok")
        size = os.path.getsize(c.path + ".ok")
        cams[str(node)] = dict(file=c.name, frames=n, width=c.w, height=c.h, bytes=size, raw_bytes=n * c.w * c.h,
                               sha256=h.hexdigest(), spot_psnr=spot, seconds=round(time.time() - c.t0, 1),
                               y_range="as_is", coded=[c.cw, c.ch], packets=pk, dropped=c.dropped,
                               startup_dropped=c.startup_dropped)
        samples[node] = (c.w, c.h, [y for _, y in sm])
