# Copy of gaze/trollimode.py (frame-hand-tests PR 2): keep the two in step. The Trolli Tools tab writes the mode.
"""The shared input mode, as umeframe/trolli_mode.h reads it.

The mode is two switches: bit 0 gaze select, bit 1 touch. Gaze and touch can be on together; with both off
it is the normal hand laser (0). So 0 hand, 1 gaze, 2 touch, 3 gaze + touch (user, 2026-12-14: the hand
laser never shows while gaze or touch is on).

/dev/shm/trolli-mode, 16 bytes, little-endian, seqlocked: magic 'TRM1', seq, mode, previous mode.
The choice is also kept in ~/.config/trolli-tools/mode, so it survives restarts.
"""
from __future__ import annotations

import mmap
import os
import struct

SHM = "/dev/shm/trolli-mode"
MAGIC = 0x314D5254
HAND, GAZE, TOUCH, GAZE_TOUCH = 0, 1, 2, 3
NAMES = {HAND: "hand", GAZE: "gaze", TOUCH: "touch", GAZE_TOUCH: "gaze+touch"}


def gaze_on(mode: int) -> bool:
    return 0 <= mode <= 3 and bool(mode & GAZE)


def touch_on(mode: int) -> bool:
    return 0 <= mode <= 3 and bool(mode & TOUCH)


def env(new: str, *old: str, default: str = "") -> str:
    """An environment setting under its TT_ name, then under the old names, then the default."""
    for name in (new, *old):
        if os.environ.get(name):
            return os.environ[name]
    return default


def config_dir(*old_env: str) -> str:
    """Our settings folder: $TT_CONFIG, then the old variables (TROLLI_CONFIG, plus any in old_env), then the default."""
    for name in ("TT_CONFIG", "TROLLI_CONFIG", *old_env):
        if os.environ.get(name):
            return os.environ[name]
    return os.path.expanduser("~/.config/trolli-tools")


def overridden(*old_env: str) -> bool:
    """True when some variable moves the settings folder (then the old default folders are not looked at)."""
    return any(os.environ.get(n) for n in ("TT_CONFIG", "TROLLI_CONFIG", *old_env))


def find_setting(new_name: str, old_name: str, old_default_dir: str, *old_env: str) -> str:
    """The file to read for a setting. New name in the settings folder first, then the old name in the same
    folder (a folder set by an old variable), then the old default folder. None there: the new path, to write."""
    d = config_dir(*old_env)
    cands = [os.path.join(d, new_name), os.path.join(d, old_name)]
    if not overridden(*old_env):
        cands.append(os.path.join(os.path.expanduser(old_default_dir), old_name))
    return next((c for c in cands if os.path.exists(c)), cands[0])


PERSIST = os.path.join(config_dir(), "mode")


class TrolliMode:
    def __init__(self, path: str = SHM, persist: str = PERSIST):
        self.path, self.persist = path, persist
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            new = os.fstat(fd).st_size < 16
            if new:
                os.ftruncate(fd, 16)
            self.m = mmap.mmap(fd, 16)
        finally:
            os.close(fd)
        if new or struct.unpack_from("<I", self.m, 0)[0] != MAGIC:
            mode = self._load_persisted()
            struct.pack_into("<IIII", self.m, 0, MAGIC, 0, mode, mode & ~GAZE)

    def _load_persisted(self) -> int:
        try:
            with open(self.persist) as f:
                name = f.read().strip()
            return {v: k for k, v in NAMES.items()}.get(name, HAND)
        except OSError:
            return HAND

    def read(self) -> tuple[int, int]:
        for _ in range(8):
            s1 = struct.unpack_from("<I", self.m, 4)[0]
            if s1 & 1:
                continue
            mode, prev = struct.unpack_from("<II", self.m, 8)
            if struct.unpack_from("<I", self.m, 4)[0] == s1:
                return mode, prev
        return struct.unpack_from("<II", self.m, 8)

    def set(self, mode: int):
        cur, _ = self.read()
        if mode == cur or not 0 <= mode <= 3:
            return
        seq = struct.unpack_from("<I", self.m, 4)[0] & ~1
        struct.pack_into("<I", self.m, 4, seq + 1)
        struct.pack_into("<II", self.m, 8, mode, cur)
        struct.pack_into("<I", self.m, 4, seq + 2)
        try:
            os.makedirs(os.path.dirname(self.persist), exist_ok=True)
            with open(self.persist + ".tmp", "w") as f:
                f.write(NAMES.get(mode, "hand") + "\n")
            os.replace(self.persist + ".tmp", self.persist)
        except OSError:
            pass

    def toggle_gaze(self) -> int:
        """Double blink: gaze select on or off; touch stays as it was."""
        mode, _ = self.read()
        new = (mode if 0 <= mode <= 3 else HAND) ^ GAZE
        self.set(new)
        return new

    def press(self, button: int) -> int:
        """A menu button: 0 hand laser (gaze and touch off), 1 toggles gaze, 2 toggles touch."""
        mode, _ = self.read()
        mode = mode if 0 <= mode <= 3 else HAND
        new = HAND if button == 0 else mode ^ (GAZE if button == 1 else TOUCH)
        self.set(new)
        return new
