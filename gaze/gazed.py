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
import os
import signal
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eyemmap  # noqa: E402
import gazefit  # noqa: E402

RAY_PATH = "/dev/shm/gazepinch-ray"
MAGIC = 0x31505A47
SIZE = 32
CALIB_PATH = os.environ.get("GAZEPINCH_CONFIG", os.path.expanduser("~/.config/gazepinch")) + "/calibration.json"

FIX_DEG = 1.5  # within this of the steadied ray it's the same fixation: smooth it
FIX_ALPHA = 0.35  # smoothing weight of a new sample inside a fixation (15 Hz samples)
HOLD_S = 0.4  # keep the last good ray this long through a blink or a lost eye


class Steady:
    """Fixation filter: smooth small moves, follow saccades at once."""

    def __init__(self):
        self.v = None

    def __call__(self, yaw, pitch):
        if self.v is None:
            self.v = (yaw, pitch)
            return self.v
        d = math.hypot((yaw - self.v[0]) * math.cos(math.radians(pitch)), pitch - self.v[1])
        if d > FIX_DEG:
            self.v = (yaw, pitch)
        else:
            a = FIX_ALPHA
            self.v = (self.v[0] + a * (yaw - self.v[0]), self.v[1] + a * (pitch - self.v[1]))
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
        with open(CALIB_PATH) as f:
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
    ap.add_argument("--source", choices=("avg", "comb", "left", "right"), default="avg",
                    help="which gaze to use (default: both eyes, each calibrated on its own)")
    ap.add_argument("--eye-file", default=os.environ.get("GAZEPINCH_EYE_FILE", eyemmap.EYE_SERVER))
    ap.add_argument("--ray-file", default=RAY_PATH)
    a = ap.parse_args()

    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))

    ray = RayFile(a.ray_file)
    corr, calibrated = load_correction()
    calib_mtime = os.path.getmtime(CALIB_PATH) if calibrated else 0
    print(f"gazed: {'calibrated' if calibrated else 'NOT calibrated (run gazecal.py)'}; writing {a.ray_file}", flush=True)
    ef = eyemmap.EyeFile(a.eye_file)
    steady = Steady()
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
        ok = s.tracked("left") or s.tracked("right")
        ok = ok and max(s.openness) > 0.25
        flags = 4 if calibrated else 0
        if ok:
            yaw, pitch = steady(*gaze_of(s, corr, a.source))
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
            if os.path.exists(CALIB_PATH) and os.path.getmtime(CALIB_PATH) != calib_mtime:
                corr, calibrated = load_correction()
                calib_mtime = os.path.getmtime(CALIB_PATH)
                print("gazed: calibration reloaded", flush=True)
    ray.invalidate()
    return 0


if __name__ == "__main__":
    sys.exit(main())
