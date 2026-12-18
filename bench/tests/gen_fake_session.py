#!/usr/bin/env python3
"""Writes a fake record_poses.py session: sample calibration, 2 nodes (4, 5 = slam_left, slam_right by ascending order),
1000x1000 luma frames, scene (bright noise) and dark (very short LED exposure) frames alternating at 30 + 30 Hz.

  gen_fake_session.py OUT_DIR [--seconds 2] [--poses a,b]
"""
import argparse, csv, json, os, shutil, sys, zlib
import os

import numpy as np

SAMPLE = os.path.join(os.environ.get("FHT_UME_SRC", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "..", "..", ".cache", "umeframe")), "tests", "data", "xrservice_sample.json")
W = H = 1000
PERIOD_NS = 33_333_333     # one scene + one dark frame per camera: 30 + 30 Hz
DARK_AFTER_NS = 8_333_333  # scene -> dark gap ~8.3 ms, dark -> next scene ~25 ms (the Frame's rhythm)


def frame(rng, bright):
    base = np.full((H, W), 100 if bright else 2, np.uint8)
    noise = rng.integers(0, 8, (H, W), dtype=np.uint8)
    return (base + noise).tobytes()


def write(out, seconds=2.0, poses=("fake_a", "fake_b"), nodes=(4, 5)):
    os.makedirs(out, exist_ok=True)
    shutil.copy(SAMPLE, os.path.join(out, "xrservice.json"))
    rng = np.random.default_rng(1)
    bright = [frame(rng, True) for _ in range(3)]
    dark = [frame(rng, False) for _ in range(3)]
    manifest = dict(tool="fake", version="1.0", seconds_per_pose=seconds,
                    cameras={str(n): dict(width=W, height=H, stride=W, pixelformat="NV12", num_planes=1) for n in nodes},
                    poses=[])
    for pi, pid in enumerate(poses):
        pdir = os.path.join(out, pid)
        os.makedirs(pdir, exist_ok=True)
        comp = {n: zlib.compressobj(1) for n in nodes}
        files = {n: open(os.path.join(pdir, f"cam{n}.raw.z"), "wb") for n in nodes}
        off = {n: 0 for n in nodes}
        rows, counts = [], {n: 0 for n in nodes}
        t0 = 5_000_000_000 + pi * 100_000_000_000
        k = 0
        while k * PERIOD_NS < seconds * 1e9:
            for kind, dt in (("S", 0), ("D", DARK_AFTER_NS)):
                ts = t0 + k * PERIOD_NS + dt
                for ni, n in enumerate(nodes):
                    img = (bright if kind == "S" else dark)[(k + ni) % 3]
                    files[n].write(comp[n].compress(img))
                    rows.append((n, counts[n], ts + ni * 200_000, W, H, off[n]))
                    off[n] += len(img)
                    counts[n] += 1
            k += 1
        for n in nodes:
            files[n].write(comp[n].flush())
            files[n].close()
        with open(os.path.join(pdir, "frames.csv"), "w", newline="") as f:
            wr = csv.writer(f)
            wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
            wr.writerows(rows)
        fingers = {g: "up" for g in ("thumb", "index", "middle", "ring", "pinky")}
        manifest["poses"].append(dict(id=pid, instruction="fake", hand="right", palm="cameras", fingers=fingers, extra={},
                                      frames={str(n): counts[n] for n in nodes}, total_frames=sum(counts.values()),
                                      start_timestamp_ns=t0, end_timestamp_ns=rows[-1][2]))
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seconds", type=float, default=2.0)
    ap.add_argument("--poses", default="fake_a,fake_b")
    a = ap.parse_args()
    write(a.out, a.seconds, a.poses.split(","))
