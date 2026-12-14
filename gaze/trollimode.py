"""The shared input mode (hand laser / gaze select / touch), as umeframe/trolli_mode.h reads it.

/dev/shm/trolli-mode, 16 bytes, little-endian, seqlocked: magic 'TRM1', seq, mode, previous mode.
The choice is also kept in ~/.config/trolli-tools/mode, so it survives restarts.
"""
from __future__ import annotations

import mmap
import os
import struct

SHM = "/dev/shm/trolli-mode"
MAGIC = 0x314D5254
HAND, GAZE, TOUCH = 0, 1, 2
NAMES = {HAND: "hand", GAZE: "gaze", TOUCH: "touch"}
PERSIST = os.path.join(os.environ.get("TROLLI_CONFIG", os.path.expanduser("~/.config/trolli-tools")), "mode")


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
            struct.pack_into("<IIII", self.m, 0, MAGIC, 0, mode, mode if mode != GAZE else HAND)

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
        if mode == cur:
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
        """Double blink: into gaze select, or back to the mode before it."""
        mode, prev = self.read()
        new = (prev if prev != GAZE else HAND) if mode == GAZE else GAZE
        self.set(new)
        return new
