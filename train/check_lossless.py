#!/usr/bin/env python3
"""Is a lossless-compressed (FFV1) take bit-identical to the raw take it came from?

    python check_lossless.py RAW_TAKE_DIR COMPRESSED_TAKE_DIR

Per camera: decodes the compressed file with the ffmpeg on PATH (autolabel.decode_compressed) and compares it byte for byte with the raw
file (cam<N>.raw or .raw.z) of the original take. Prints the camera, the frame count, how many frames differ and the largest pixel difference;
exit 0 only if every camera is identical. Raw files are only read."""
import os
import sys
import zlib

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al  # noqa: E402


def raw_bytes(tdir, node):
    p = os.path.join(tdir, f"cam{node}.raw")
    if os.path.exists(p):
        return open(p, "rb").read()
    return zlib.decompress(open(p + ".z", "rb").read())


def compare(raw_dir, comp_dir):
    ok = True
    for node, cam in sorted(al.compressed_cameras(comp_dir).items()):
        a = np.frombuffer(raw_bytes(raw_dir, node), np.uint8)
        b = np.frombuffer(al.decode_compressed(comp_dir, node), np.uint8)
        n = cam["width"] * cam["height"]
        if a.size != b.size:
            print(f"cam{node}: size differs raw {a.size} decoded {b.size}")
            ok = False
            continue
        bad = (a != b).reshape(-1, n).any(axis=1)
        mx = int(np.abs(a.astype(int) - b.astype(int)).max()) if bad.any() else 0
        print(f"cam{node}: {a.size // n} frames, {int(bad.sum())} differ, max diff {mx}")
        ok &= not bad.any()
    return ok


if __name__ == "__main__":
    sys.exit(0 if compare(sys.argv[1], sys.argv[2]) else 1)
