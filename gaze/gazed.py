#!/usr/bin/env python3
"""gazed: the calibrated gaze ray for UmeFrame's gaze aim.

Reads SteamVR's eye tracker (read-only), applies the calibration from gazecal.py, steadies
fixations, holds the ray through blinks, and publishes it in /dev/shm/gazepinch-ray for the
UmeFrame driver (gaze_aim in driver.txt).

  python3 -I gazed.py            # runs until stopped; logs one status line every 10 s
  python3 -I gazed.py --print    # also print every published sample

/dev/shm/gazepinch-ray, 32 bytes, little-endian (a seqlock: seq is odd while a write is under way):
  0  u32 magic 'GZP1' (0x31505a47)
  4  u32 seq
  8  f64 t      CLOCK_MONOTONIC_RAW seconds of the eye sample
  16 f32 yaw    degrees, head-relative, + = left
  20 f32 pitch  degrees, head-relative, + = up
  24 u32 flags  bit 0 valid (eyes seen), bit 1 held (blink: last good ray), bit 2 calibrated
  28 u32 reserved
"""
from __future__ import annotations

import argparse
import json
import math
import mmap
import shutil
import os
import signal
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eyemmap  # noqa: E402
import gazefit  # noqa: E402
import trollimode  # noqa: E402

RAY_PATH = "/dev/shm/gazepinch-ray"
MAGIC = 0x31505A47
SIZE = 32
# Settings in ~/.config/trolli-tools (TT_CONFIG); the old ~/.config/gazepinch files are still read. See docs/SETTINGS.md.
CONFIG_DIR = trollimode.config_dir("GAZEPINCH_CONFIG")
CALIB_PATH = os.path.join(CONFIG_DIR, "gaze-calibration.json")  # where gazecal saves
LESSONS_PATH = os.path.join(CONFIG_DIR, "gaze-lessons.jsonl")


def calib_read_path() -> str:
    """The calibration to load: the new file, else the old one (a copy of it is never written back)."""
    return trollimode.find_setting("gaze-calibration.json", "calibration.json", "~/.config/gazepinch", "GAZEPINCH_CONFIG")


def adopt_old_lessons(path: str = LESSONS_PATH) -> None:
    """The first start after the move: carry the old lessons over to the new file. The old one stays."""
    old = trollimode.find_setting("gaze-lessons.jsonl", "lessons.jsonl", "~/.config/gazepinch", "GAZEPINCH_CONFIG")
    if old != path and not os.path.exists(path) and os.path.exists(old):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copyfile(old, path)
        except OSError:
            pass

HOLD_S = 0.4  # keep the last good ray this long through a blink or a lost eye
LESSON_SHM = "/dev/shm/gazepinch-lesson"


class Lessons:
    """Learning from nudges: a correction field over the view, added on top of the dot calibration.

    The UmeFrame driver reports each middle-pinch nudge (where the cursor was, where the user moved it).
    Near a lesson the gaze moves by part of its correction: sum(w*d) / (1 + sum(w)), with w falling off
    over SIGMA_DEG and halving every HALF_LIFE_S. One lesson moves its spot halfway, two by 2/3, and so
    on, so a single bad nudge can't throw everything off. Recency matters because SteamVR restarts its
    eye model on every restart (2026-12-14: the error moved between runs), so new lessons outweigh old.
    """
    SIGMA_DEG = 12.0
    HALF_LIFE_S = 3600.0
    MAX = 60
    MAX_DELTA_DEG = 10.0  # a bigger "correction" was a drag or a different target, not a miss

    def __init__(self, path: str | None = None):
        self.path = path
        self.items: list = []  # (wall time, yaw, pitch, dyaw, dpitch)
        if path and os.path.exists(path):
            try:
                with open(path) as f:
                    for line in f:
                        d = json.loads(line)
                        self.items.append((d["t"], d["yaw"], d["pitch"], d["dyaw"], d["dpitch"]))
            except (OSError, ValueError, KeyError):
                self.items = []
            self.items = self.items[-self.MAX:]

    def add(self, raw, target, now: float | None = None) -> bool:
        dy, dp = target[0] - raw[0], target[1] - raw[1]
        if math.hypot(dy, dp) > self.MAX_DELTA_DEG or math.hypot(dy, dp) < 0.2:
            return False
        item = (now if now is not None else time.time(), raw[0], raw[1], dy, dp)
        self.items = (self.items + [item])[-self.MAX:]
        if self.path:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "a") as f:
                f.write(json.dumps(dict(zip(("t", "yaw", "pitch", "dyaw", "dpitch"), item))) + "\n")
        return True

    def correction(self, yaw, pitch, now: float | None = None):
        if not self.items:
            return 0.0, 0.0
        now = now if now is not None else time.time()
        sw = sy = sp = 0.0
        for t, ly, lp, dy, dp in self.items:
            d2 = ((yaw - ly) * math.cos(math.radians(pitch))) ** 2 + (pitch - lp) ** 2
            w = math.exp(-d2 / (2 * self.SIGMA_DEG ** 2)) * 0.5 ** (max(0.0, now - t) / self.HALF_LIFE_S)
            sw += w
            sy += w * dy
            sp += w * dp
        return sy / (1 + sw), sp / (1 + sw)

    def forget(self):
        self.items = []
        if self.path and os.path.exists(self.path):
            os.replace(self.path, self.path + ".old")


class LessonReader:
    """Reads the driver's lesson file (seqlocked, see gaze_ray.h)."""

    def __init__(self, path: str = LESSON_SHM):
        self.path = path
        self.seq = None

    def poll(self):
        try:
            with open(self.path, "rb") as f:
                b = f.read(32)
        except OSError:
            return None
        if len(b) < 32 or struct.unpack_from("<I", b, 0)[0] != 0x314C5A47:
            return None
        seq = struct.unpack_from("<I", b, 4)[0]
        if seq & 1:
            return None
        if self.seq is None:  # what was there before we started is old news
            self.seq = seq
            return None
        if seq == self.seq:
            return None
        self.seq = seq
        ry, rp, ty, tp = struct.unpack_from("<4f", b, 8)
        return (ry, rp), (ty, tp)


class DoubleBlink:
    """Two deliberate blinks in quick succession toggle gaze aim (user, 2026-12-14: "a double blink to
    activate the eye gaze, and another double blink to disable it").

    A blink counts when both eyes are closed for CLOSE_MIN..CLOSE_MAX s; the second must start within
    GAP_MAX s of the first one ending. Eye samples come at ~15 Hz, so a blink is 2-6 samples.
    """
    CLOSE_MIN, CLOSE_MAX, GAP_MAX, COOLDOWN = 0.12, 0.6, 0.6, 1.5

    def __init__(self):
        self.closed_since = None
        self.last_blink_end = None
        self.last_toggle = -1e9

    def update(self, t: float, closed: bool) -> bool:
        """Feed one sample; True when a double blink just completed."""
        if closed:
            if self.closed_since is None:
                self.closed_since = t
            return False
        if self.closed_since is None:
            return False
        dur = t - self.closed_since
        self.closed_since = None
        if not (self.CLOSE_MIN <= dur <= self.CLOSE_MAX):
            self.last_blink_end = None  # too quick (a twitch) or too long (eyes shut): start over
            return False
        start = t - dur
        if self.last_blink_end is not None and start - self.last_blink_end <= self.GAP_MAX \
                and t - self.last_toggle > self.COOLDOWN:
            self.last_blink_end = None
            self.last_toggle = t
            return True
        self.last_blink_end = t
        return False


def beep(on: bool):
    """A rising two-tone for on, falling for off, through PipeWire/Pulse if available. Never blocks."""
    import subprocess
    import tempfile
    import wave
    rate = 24000
    tones = (660, 990) if on else (990, 660)
    frames = bytearray()
    for f in tones:
        for i in range(int(rate * 0.09)):
            env = min(1.0, i / 200, (rate * 0.09 - i) / 200)
            frames += struct.pack("<h", int(9000 * env * math.sin(2 * math.pi * f * i / rate)))
    path = os.path.join(tempfile.gettempdir(), f"gazepinch-{'on' if on else 'off'}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    for player in ("pw-play", "paplay", "aplay"):
        try:
            subprocess.Popen([player, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            continue


class Steady:
    """Fixation lock: the ray holds still while the eyes stay within LOCK_DEG of where it settled, and
    jumps on as soon as they look clearly elsewhere.

    User, 2026-12-14 (v3 test): a cursor that drifts near the target "automatically attracts my eye", and
    looking at it makes it "drift even further". Tracker error is ~1-2 deg, so a looked-at cursor reads
    ~1-2 deg off itself: inside the lock it doesn't move, which breaks that chase. The landing spot is the
    average of the first SETTLE samples of a new fixation (one sample alone is ~1 deg noisy).
    """
    LOCK_DEG = 2.0
    SETTLE = 3

    def __init__(self, lock_deg: float = LOCK_DEG):
        self.lock_deg = lock_deg
        self.v = None
        self.settling: list = []

    def __call__(self, yaw, pitch):
        if self.v is not None:
            d = math.hypot((yaw - self.v[0]) * math.cos(math.radians(pitch)), pitch - self.v[1])
            if d <= self.lock_deg:
                if self.settling and len(self.settling) < self.SETTLE:
                    self.settling.append((yaw, pitch))
                    n = len(self.settling)
                    self.v = (sum(p[0] for p in self.settling) / n, sum(p[1] for p in self.settling) / n)
                return self.v
        self.v = (yaw, pitch)  # a new fixation: jump there, then settle on its first few samples
        self.settling = [(yaw, pitch)]
        return self.v


class RayFile:
    def __init__(self, path=RAY_PATH):
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            os.ftruncate(fd, SIZE)
            self.m = mmap.mmap(fd, SIZE)
        finally:
            os.close(fd)
        self.seq = 0
        struct.pack_into("<II", self.m, 0, MAGIC, 0)

    def publish(self, t, yaw, pitch, flags):
        self.seq += 1  # odd: writing
        struct.pack_into("<I", self.m, 4, self.seq)
        struct.pack_into("<dffII", self.m, 8, t, yaw, pitch, flags, 0)
        self.seq += 1  # even: done
        struct.pack_into("<I", self.m, 4, self.seq)

    def invalidate(self):
        self.publish(0.0, 0.0, 0.0, 0)


def load_correction():
    """{'comb','left','right'} -> Correction (missing ones left out), and whether any was found."""
    out = {}
    try:
        with open(calib_read_path()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return out, False
    for k in ("comb", "left", "right"):
        try:
            c = d[k]["correction"]
            out[k] = gazefit.Correction(a=c["a"], b=c["b"])
        except (KeyError, TypeError):
            pass
    return out, "comb" in out


def gaze_of(s, corr: dict, source: str):
    """The corrected gaze. "avg": each eye through its own correction, averaged (run 2: 1.54 deg
    leave-one-out against 1.75 for the combined gaze); one eye alone while the other is lost."""
    if source in ("avg", "left", "right") and "left" in corr and "right" in corr:
        eyes = [e for e in (("left",) if source == "left" else ("right",) if source == "right" else ("left", "right"))
                if s.tracked(e)]
        if eyes:
            pts = [corr[e].apply(*s.eye(e)) for e in eyes]
            return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
    return corr.get("comb", gazefit.Correction()).apply(*s.combined)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--print", action="store_true")
    ap.add_argument("--lock-deg", type=float, default=Steady.LOCK_DEG,
                    help="fixation lock radius: the ray holds still while the eyes stay this close (0 = off)")
    ap.add_argument("--on", action="store_true", help="switch to gaze select at start (default: as last left)")
    ap.add_argument("--mode-file", default=trollimode.env("TT_MODE_FILE", "TROLLI_MODE_FILE", default=trollimode.SHM))
    ap.add_argument("--no-blink-toggle", action="store_true", help="ignore double blinks")
    ap.add_argument("--source", choices=("avg", "comb", "left", "right"), default="avg",
                    help="which gaze to use (default: both eyes, each calibrated on its own)")
    ap.add_argument("--eye-file", default=trollimode.env("TT_EYE_FILE", "GAZEPINCH_EYE_FILE", default=eyemmap.EYE_SERVER))
    ap.add_argument("--ray-file", default=RAY_PATH)
    a = ap.parse_args()

    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))

    ray = RayFile(a.ray_file)
    corr, calibrated = load_correction()
    calib_mtime = os.path.getmtime(calib_read_path()) if calibrated else 0
    print(f"gazed: {'calibrated' if calibrated else 'NOT calibrated (run gazecal.py)'}; writing {a.ray_file}", flush=True)
    ef = eyemmap.EyeFile(a.eye_file)
    steady = Steady(a.lock_deg)
    # The input mode is shared with Trolli Tools and the driver: gaze aim is on while gaze select is on.
    mode = trollimode.TrolliMode(a.mode_file)
    if a.on:
        mode.set(mode.read()[0] | trollimode.GAZE)
    enabled = trollimode.gaze_on(mode.read()[0])
    toggle = DoubleBlink()
    adopt_old_lessons()
    lessons = Lessons(LESSONS_PATH)
    lesson_in = LessonReader()
    print(f"gazed: {len(lessons.items)} nudge lessons loaded", flush=True)
    print(f"gazed: gaze aim {'ON' if enabled else 'off'} (double blink toggles)", flush=True)
    last_good = None  # (t, yaw, pitch)
    last_t = None
    stats_t, n_pub, n_held = time.monotonic(), 0, 0
    while not stop:
        if ef.shift is None:
            if ef.detect(timeout=1.0) is None:
                ray.invalidate()
                time.sleep(1.0)  # tracker idle (headset off): check again later
                continue
            print(f"gazed: eye tracker found (layout shift {ef.shift})", flush=True)
        s = ef.read()
        if s is None or s.t == last_t:  # the counter ticks faster than the eye samples (~15 Hz): go by time
            time.sleep(0.003)
            if time.monotonic() - stats_t > 10:
                if last_good and time.clock_gettime(time.CLOCK_MONOTONIC_RAW) - last_good[0] > 2:
                    ef.shift = None  # no samples for 2 s: re-detect (SteamVR restarted?)
                stats_t = time.monotonic()
            continue
        last_t = s.t
        closed = max(s.openness) < 0.3 or not (s.tracked("left") or s.tracked("right"))
        if not a.no_blink_toggle and toggle.update(s.t, closed):
            new = mode.toggle_gaze()
            beep(trollimode.gaze_on(new))
            print(f"gazed: double blink: mode {trollimode.NAMES[new]}", flush=True)
        now_on = trollimode.gaze_on(mode.read()[0])  # the menu may have changed it too
        if now_on != enabled:
            enabled = now_on
            steady.v = None
            print(f"gazed: gaze aim {'ON' if enabled else 'off'}", flush=True)
        ok = not closed
        flags = 4 if calibrated else 0
        if not enabled:  # published as not valid: the driver keeps the hand's own laser
            ray.publish(s.t, 0.0, 0.0, flags)
            continue
        if ok:
            got = lesson_in.poll()
            if got and lessons.add(*got):
                print(f"gazed: lesson {got[0][0]:.1f},{got[0][1]:.1f} -> {got[1][0]:.1f},{got[1][1]:.1f} "
                      f"({len(lessons.items)} kept)", flush=True)
                steady.v = None  # take the new correction at once
            gy, gp = gaze_of(s, corr, a.source)
            cy, cp = lessons.correction(gy, gp)
            yaw, pitch = steady(gy + cy, gp + cp)
            last_good = (s.t, yaw, pitch)
            ray.publish(s.t, yaw, pitch, flags | 1)
            n_pub += 1
        elif last_good and s.t - last_good[0] < HOLD_S:
            ray.publish(s.t, last_good[1], last_good[2], flags | 1 | 2)
            n_held += 1
        else:
            ray.publish(s.t, 0.0, 0.0, flags)
        if a.print:
            r = struct.unpack_from("<dffI", ray.m, 8)
            print(json.dumps({"t": round(r[0], 3), "yaw": round(r[1], 2), "pitch": round(r[2], 2), "flags": r[3]}))
        if time.monotonic() - stats_t > 10:
            print(f"gazed: {n_pub} rays, {n_held} held through blinks in the last 10 s", flush=True)
            n_pub = n_held = 0
            stats_t = time.monotonic()
            if os.path.exists(calib_read_path()) and os.path.getmtime(calib_read_path()) != calib_mtime:
                corr, calibrated = load_correction()
                calib_mtime = os.path.getmtime(calib_read_path())
                print("gazed: calibration reloaded", flush=True)
    ray.invalidate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
