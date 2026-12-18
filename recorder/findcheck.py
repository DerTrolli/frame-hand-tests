"""Live hand check during recordings (Trolli, Dec 18: "are the hands where the ghost hands are", 1-2 times a second).

The recorder owns the cameras while it records (the tracker is stopped). Twice a second, Watcher sends the newest lit
frame of each lower camera to `fht_findcheck` (our hand finder, a small C++ helper next to fht-trackerd, using the
tracker's ONNX Runtime) and writes what it saw to <session>/seen.json. For hands-above-the-head steps it also writes
small pictures of the upper (hands above) or lower (hands below the view) cameras (<session>/inset_<camera>.pgm) for the card's top-camera inset. Nothing here is
stored with the recording: seen.json and the insets are overwritten and deleted when the run ends.

Helper protocol (finder thread, PR 16, 3d307c1):
  start  -> "ready <px> <threshold> <model>"  (or "error ..." and exit 1)
  in     <- "frame <cam> <w> <h> [t]\\n" + w*h grey bytes
  out    -> "boxes <cam> <n> (x0 y0 x1 y1 score p_right gate)*n <ms>"
  gate bits: 1 = also in that camera's previous frame (count as found), 2 = still spot (> 5 s within 2 px; a hand
  held in the ghost is still, so the check accepts 3), 0 = new.
The check never gates a recording: info only.
"""
import json
import os
import select
import subprocess
import sys
import threading
import time

DEFAULT_HELPER = os.path.expanduser("~/.local/share/frame-hand-tracking/bin/fht_findcheck")
CHECK_HZ = 2.0          # each lower camera, twice a second
INSET_HZ = 3.0
INSET_W = 340           # the camera window's pictures: upper 320 x 240, lower 352 x 341 (Trolli, Dec 18: bigger)
ANSWER_S = 2.0          # the helper must answer a frame within this; else it is stopped for the run


def helper_path():
    """The helper, or None when it isn't installed (the check is then simply off)."""
    p = os.environ.get("FHT_FINDCHECK") or DEFAULT_HELPER
    return p if p and os.path.isfile(p) and os.access(p, os.X_OK) else None


def parse_boxes(line):
    """("cam", [box...], ms) from a "boxes" line; box = dict(x0, y0, x1, y1, score, p_right, gate). None if bad."""
    p = line.split()
    if len(p) < 3 or p[0] != "boxes":
        return None
    try:
        n = int(p[2])
        vals = [float(v) for v in p[3:]]
    except ValueError:
        return None
    if n < 0 or len(vals) != 7 * n + 1:
        return None
    boxes = []
    for k in range(n):
        x0, y0, x1, y1, sc, pr, g = vals[k * 7:k * 7 + 7]
        boxes.append(dict(x0=x0, y0=y0, x1=x1, y1=y1, score=sc, p_right=pr, gate=int(g)))
    return p[1], boxes, vals[-1]


class Helper:
    """One fht_findcheck process. ask() returns the boxes, or None once it has failed (then it stays off)."""

    def __init__(self, path, popen=subprocess.Popen, log=None, args=()):
        self.log = log or (lambda s: print("findcheck: " + s, file=sys.stderr, flush=True))
        self.proc, self.info = None, None
        try:
            self.proc = popen([path, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              bufsize=0)
            first = self._line()
        except OSError as e:
            self.fail(f"can't start {path}: {e}")
            return
        if not first or not first.startswith("ready"):
            self.fail(f"didn't start: {first!r}")
            return
        self.info = first
        self.log(first)

    @property
    def ok(self):
        return self.proc is not None

    def _line(self, timeout=10.0):
        out = self.proc.stdout
        buf = b""
        end = time.monotonic() + timeout
        while not buf.endswith(b"\n"):
            left = end - time.monotonic()
            if left <= 0:
                return None
            if hasattr(out, "fileno"):
                try:
                    r, _, _ = select.select([out], [], [], left)
                    if not r:
                        return None
                except (OSError, ValueError):
                    pass
            c = out.read(1)
            if not c:
                return buf.decode("ascii", "replace").strip() or None
            buf += c
        return buf.decode("ascii", "replace").strip()

    def ask(self, cam, w, h, img, t=None):
        if not self.proc:
            return None
        try:
            head = f"frame {cam} {w} {h}" + (f" {t:.3f}" if t is not None else "") + "\n"
            self.proc.stdin.write(head.encode() + bytes(img[:w * h]))
            self.proc.stdin.flush()
            line = self._line(ANSWER_S)
        except (OSError, ValueError) as e:
            self.fail(f"write failed: {e}")
            return None
        got = parse_boxes(line or "")
        if got is None or got[0] != str(cam):
            self.fail(f"bad answer: {line!r}")
            return None
        return got[1], got[2]

    def fail(self, why):
        self.log(why + " (live check off for this run)")
        self.close()

    def close(self):
        p, self.proc = self.proc, None
        if p is None:
            return
        try:
            p.stdin.close()
        except (OSError, ValueError, AttributeError):
            pass
        try:
            p.wait(timeout=2)
        except Exception:       # noqa: BLE001 (a hung helper is killed, whatever went wrong)
            try:
                p.kill()
            except Exception:   # noqa: BLE001
                pass


def downscale(w, h, img, tw=INSET_W):
    """(tw, th, bytes): a small grey copy, every k-th pixel, brightened so the 98th percentile sits at 230 (the
    upper cameras look dim on the card otherwise)."""
    k = max(1, int(round(w / tw)))
    tw, th = w // k, h // k
    rows = [bytes(img[y * w:y * w + tw * k:k]) for y in range(0, th * k, k)]
    data = b"".join(rows)
    sample = sorted(data[::37]) or [255]
    hi = max(sample[int(len(sample) * 0.98) - 1 if len(sample) > 1 else 0], 8)
    if hi < 230:
        lut = bytes(min(255, v * 230 // hi) for v in range(256))
        data = data.translate(lut)
    return tw, th, data


def write_pgm(path, w, h, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(b"P5\n%d %d\n255\n" % (w, h) + data)
    os.replace(tmp, path)


def read_pgm(path):
    """(w, h, bytes) or None."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    p = raw.split(b"\n", 3)
    if len(p) < 4 or p[0] != b"P5":
        return None
    try:
        w, h = (int(v) for v in p[1].split())
    except ValueError:
        return None
    return (w, h, p[3][:w * h]) if len(p[3]) >= w * h else None


class Watcher(threading.Thread):
    """Runs while the recorder runs. set(check=..., inset=[camera names]) says what to look at now (the recorder calls
    it on every status change); nothing is looked at while both are off. lower / upper: {camera name: node}, names as
    in the session's xrservice.json (slam_left, upper_right, ...)."""

    def __init__(self, snapshot, lower, upper, sdir, helper=None, clock=time.monotonic, sleep=time.sleep,
                 wall=time.time):
        super().__init__(daemon=True, name="findcheck")
        self.snapshot, self.lower, self.upper, self.sdir = snapshot, dict(lower), dict(upper), sdir
        self.helper, self.clock, self.sleep, self.wall = helper, clock, sleep, wall
        self.check, self.inset, self.stop_ev = False, [], threading.Event()
        self.rounds = self.found = 0
        self.lock = threading.Lock()

    def set(self, check=False, inset=()):
        with self.lock:
            self.check = bool(check) and bool(self.helper and self.helper.ok)
            self.inset = [n for n in inset if n in self.upper or n in self.lower]

    def look_once(self):
        """One check round: every lower camera through the helper -> seen.json."""
        cams = {}
        for cam, node in sorted(self.lower.items()):
            snap = self.snapshot(int(node))
            if not snap or not (self.helper and self.helper.ok):
                continue
            w, h, img = snap
            got = self.helper.ask(cam, w, h, img, t=self.clock())
            if got is None:
                break
            boxes, ms = got
            cams[cam] = dict(node=str(node), w=w, h=h, boxes=[[round(b[k], 1) for k in ("x0", "y0", "x1", "y1")] +
                                                    [round(b["score"], 3), round(b["p_right"], 3), b["gate"]]
                                                    for b in boxes], ms=round(ms, 1))
        self.rounds += 1
        self.found += any(int(b[6]) & 1 for c in cams.values() for b in c["boxes"])
        tmp = os.path.join(self.sdir, "seen.json.tmp")
        with open(tmp, "w") as f:
            json.dump(dict(time=self.wall(), round=self.rounds, cams=cams), f)
        os.replace(tmp, os.path.join(self.sdir, "seen.json"))

    def inset_once(self, nodes):
        for cam in nodes:
            snap = self.snapshot(int(self.upper.get(cam) or self.lower[cam]))
            if snap:
                write_pgm(os.path.join(self.sdir, f"inset_{cam}.pgm"), *downscale(*snap))

    def run(self):
        next_check = next_inset = 0.0
        while not self.stop_ev.is_set():
            with self.lock:
                check, inset = self.check, list(self.inset)
            now = self.clock()
            try:
                if check and now >= next_check:
                    next_check = now + 1.0 / CHECK_HZ
                    self.look_once()
                if inset and now >= next_inset:
                    next_inset = now + 1.0 / INSET_HZ
                    self.inset_once(inset)
            except OSError as e:
                print(f"findcheck: {e}", file=sys.stderr, flush=True)
            self.sleep(0.05)

    def close(self):
        self.stop_ev.set()
        if self.is_alive():
            self.join(timeout=3)
        if self.helper:
            self.helper.close()
        for f in os.listdir(self.sdir) if os.path.isdir(self.sdir) else ():
            if f == "seen.json" or (f.startswith("inset_") and f.endswith(".pgm")):
                try:
                    os.remove(os.path.join(self.sdir, f))
                except OSError:
                    pass
        if self.rounds:
            print(f"findcheck: {self.rounds} checks, a hand found in {self.found}", file=sys.stderr, flush=True)
