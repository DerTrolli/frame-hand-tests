"""Read-only reader for SteamVR's eye tracker shared memory on the Steam Frame.

SteamVR's eye tracking process writes /dev/shm/eye-server.mmap for the headset driver.
The layout is undocumented. The offsets below come from Frametop's ft-gaze.cpp
(github.com/DeeJanuz/frametop, MIT, (c) 2026 DeeJanuz), which worked them out by reading
the file. SteamOS 0.4 moved every field from the timestamp on by 5 bytes, so the live
layout is detected at run time and other small shifts are tried too.

The file is ONLY ever opened read-only: its other half carries calibration clicks to the
eye tracker and must never be written.

Directions are unit vectors in head space, -Z forward, +X right, +Y up.
"""
from __future__ import annotations

import math
import mmap
import os
import struct
import time
from dataclasses import dataclass

EYE_SERVER = "/dev/shm/eye-server.mmap"

COUNTER = 0x38  # u32, one per sample, never shifts
TIME = 0x157  # f64, CLOCK_MONOTONIC_RAW seconds
LEFT1, RIGHT1 = 0x15F, 0x16B  # set 1: filtered, both eyes share one pitch
FIX1 = 0x18F  # set 1 fixation point; length = vergence distance (m)
LEFT2, RIGHT2 = 0x19B, 0x1A7  # set 2: each eye's own reading
VAR1, VAR2 = 0x177, 0x1B3  # six floats after each set: per-eye variance
OPEN = 0x1CB  # two floats 0..1, probably openness
NEED = 0x1F3 + 16

KNOWN_SHIFTS = (0, 5)  # SteamOS 0.3, 0.4
SCAN_SHIFTS = tuple(range(-8, 17))  # tried if neither known layout fits


def yaw_pitch(v: tuple[float, float, float]) -> tuple[float, float]:
    """Degrees. Yaw positive to the left, pitch positive up (as Frametop reports them)."""
    x, y, z = v
    yaw = math.degrees(math.atan2(-x, -z))
    pitch = math.degrees(math.atan2(y, math.hypot(x, z)))
    return yaw, pitch


def from_yaw_pitch(yaw: float, pitch: float) -> tuple[float, float, float]:
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    return (-sy * cp, sp, -cy * cp)


def _unit(v) -> bool:
    n = v[0] * v[0] + v[1] * v[1] + v[2] * v[2]
    return 0.81 < n < 1.21


@dataclass
class Sample:
    counter: int
    t: float  # tracker time, CLOCK_MONOTONIC_RAW s
    age_ms: float  # how old the sample was when read
    left1: tuple
    right1: tuple
    left2: tuple
    right2: tuple
    var1: tuple  # left, right (first of each eye's three)
    var2: tuple
    openness: tuple
    vergence_m: float

    @property
    def combined(self) -> tuple[float, float]:
        """Set 1, both eyes averaged, as yaw/pitch degrees."""
        v = [(a + b) / 2 for a, b in zip(self.left1, self.right1)]
        return yaw_pitch(tuple(v))

    def eye(self, which: str) -> tuple[float, float]:
        return yaw_pitch(self.left2 if which == "left" else self.right2)

    def tracked(self, which: str, limit: float = 0.008) -> bool:
        """The tracker's variance jumps from ~0.001 to ~0.02 when it loses an eye."""
        v = self.var2[0 if which == "left" else 1]
        return 0 <= v < limit


class EyeFile:
    """mmap of eye-server.mmap, read-only, with layout detection."""

    def __init__(self, path: str = EYE_SERVER):
        self.path = path
        self.shift: int | None = None
        self._f = None
        self._m: mmap.mmap | None = None

    def open(self) -> bool:
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_CLOEXEC)
        except OSError:
            return False
        try:
            size = os.fstat(fd).st_size
            if size < NEED:
                return False
            self._m = mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ)
        finally:
            os.close(fd)
        return True

    def close(self):
        if self._m is not None:
            self._m.close()
            self._m = None

    # raw access
    def _f64(self, off):
        return struct.unpack_from("<d", self._m, off)[0]

    def _u32(self, off):
        return struct.unpack_from("<I", self._m, off)[0]

    def _v3(self, off):
        return struct.unpack_from("<3f", self._m, off)

    def _fits(self, s: int, now: float) -> bool:
        try:
            t = self._f64(TIME + s)
            return (now - 2 < t <= now + 2) and _unit(self._v3(LEFT1 + s)) and _unit(self._v3(RIGHT1 + s))
        except struct.error:
            return False

    def detect(self, timeout: float = 1.0) -> int | None:
        """Find the live layout: timestamp near the clock, unit set-1 vectors, and the
        timestamp must move on within `timeout`. Known shifts first, then a scan."""
        if self._m is None and not self.open():
            return None
        for shifts in (KNOWN_SHIFTS, SCAN_SHIFTS):
            now = time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
            cands = {s: self._f64(TIME + s) for s in shifts if self._fits(s, now)}
            end = time.monotonic() + timeout
            while cands and time.monotonic() < end:
                time.sleep(0.01)
                now = time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
                for s, t0 in cands.items():
                    if self._f64(TIME + s) > t0 and self._fits(s, now):
                        self.shift = s
                        return s
        return None

    def counter(self) -> int:
        return self._u32(COUNTER) if self._m is not None else 0

    def read(self) -> Sample | None:
        if self._m is None or self.shift is None:
            return None
        s = self.shift
        now = time.clock_gettime(time.CLOCK_MONOTONIC_RAW)
        t = self._f64(TIME + s)
        v1 = struct.unpack_from("<6f", self._m, VAR1 + s)
        v2 = struct.unpack_from("<6f", self._m, VAR2 + s)
        fix = self._v3(FIX1 + s)
        return Sample(
            counter=self.counter(),
            t=t,
            age_ms=(now - t) * 1000.0,
            left1=self._v3(LEFT1 + s),
            right1=self._v3(RIGHT1 + s),
            left2=self._v3(LEFT2 + s),
            right2=self._v3(RIGHT2 + s),
            var1=(v1[0], v1[3]),
            var2=(v2[0], v2[3]),
            openness=struct.unpack_from("<2f", self._m, OPEN + s),
            vergence_m=math.sqrt(sum(c * c for c in fix)),
        )

    def hexdump(self, start: int = 0, length: int = 0x220) -> str:
        if self._m is None and not self.open():
            return "(no file)"
        b = self._m[start:start + length]
        rows = []
        for i in range(0, len(b), 16):
            chunk = b[i:i + 16]
            rows.append(f"{start + i:04x}  {chunk.hex(' ')}")
        return "\n".join(rows)
