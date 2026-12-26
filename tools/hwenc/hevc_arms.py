#!/usr/bin/env python3
"""Trolli Tools: software arms + finger/box-test arms for the HEVC-vs-AV1 check. PC only (numpy, ffmpeg with libx265/libsvtav1). Copies only.

  1) more arms on the SAME every-3rd pictures (software HEVC x265 and AV1 crf35/40), size + PSNR table next to the headset's hardware HEVC:
       python3 -I hevc_arms.py sw TAKE_DIR --node 0 --every 3 --max 150 --hevc-dir HEVC_DIR --out OUT
  2) turn one stream into a take folder the finger/box tools can label (see docs/HEVC-HW-RESEARCH.md section 7):
       python3 -I hevc_arms.py build TAKE_DIR --node 0 --every 3 --max 150 --stream OUT/qp26.hevc --kind hw --arm-dir ARMS/hevc_qp26/SESSION/TAKE
     The arm take has the SAME frames.csv and frame count as the original; the pictures at frame numbers 0, 3, 6 ... (below 3*max) are the DECODED
     ones, all other pictures are the original ones (identical in every arm, so they must be left out of the comparison: use `compare`).
  3) compare two label dirs only on the decoded frames:
       python3 -I hevc_arms.py compare REF_OUT TEST_OUT --every 3 --max 150 --train-dir WT/train
"""
import argparse, json, os, shutil, subprocess, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hevc_take_test as T


def decode_y(path, kind, w, h):
    if kind == "hw":                                   # encoder layout: padded width/height, nv12, Y plane only
        aw, ah = T.align(w, 128), T.align(h, 32)
        o = path + ".dec.nv12"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-f", "rawvideo", "-pix_fmt", "nv12", o], check=True)
        fs = aw * ah * 3 // 2; d = np.fromfile(o, np.uint8); os.remove(o); k = len(d) // fs
        return d[:k * fs].reshape(k, fs)[:, :aw * ah].reshape(k, ah, aw)[:, :h, :w]
    o = path + ".dec.gray"                             # our own encodes of the gray pictures (as the recorder's AV1)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", o], check=True)
    d = np.fromfile(o, np.uint8).reshape(-1, h, w); os.remove(o); return d


def sw(a):
    w, h, _ = T.index(a.take, a.node)
    ref = list(T.frames(a.take, a.node, w, h, a.every, a.max)); n = len(ref)
    os.makedirs(a.out, exist_ok=True)
    gray = os.path.join(a.out, "ref.gray"); open(gray, "wb").write(b"".join(ref))
    refy = np.stack([np.frombuffer(b, np.uint8).reshape(h, w) for b in ref]); raw = n * w * h
    rows = []
    def add(name, f, kind):
        y = decode_y(f, kind, w, h); m = min(len(y), n)
        d = (refy[:m].astype(np.float32) - y[:m].astype(np.float32)) ** 2
        per = 10 * np.log10(255 ** 2 / np.maximum(d.mean(axis=(1, 2)), 1e-9))
        rows.append((name, os.path.getsize(f), round(raw / os.path.getsize(f), 1), len(y), round(float(np.median(per)), 2), round(float(per.min()), 2)))
    for s in ("qp22", "qp26", "qp30", "qp34", "vbr8"):
        f = os.path.join(a.hevc_dir, s + ".hevc")
        if os.path.exists(f): add("hw_hevc_" + s, f, "hw")
    base = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", "10", "-i", gray, "-pix_fmt", "yuv420p"]
    for crf in (25, 30, 35, 40, 45):
        f = os.path.join(a.out, f"av1_crf{crf}.mkv"); subprocess.run(base + ["-c:v", "libsvtav1", "-preset", "10", "-crf", str(crf), f], check=True); add(f"sw_av1_crf{crf}", f, "gray")
    for crf in (20, 24, 28, 32, 36):
        f = os.path.join(a.out, f"x265_crf{crf}.mkv"); subprocess.run(base + ["-c:v", "libx265", "-preset", "medium", "-x265-params", "log-level=error", "-crf", str(crf), f], check=True); add(f"sw_x265_m_crf{crf}", f, "gray")
    f = os.path.join(a.out, "x265_veryslow_crf28.mkv"); subprocess.run(base + ["-c:v", "libx265", "-preset", "veryslow", "-x265-params", "log-level=error", "-crf", "28", f], check=True); add("sw_x265_vslow_crf28", f, "gray")
    print(f"{n} pictures {w}x{h}, raw gray {raw} B"); print(f"{'arm':22s} {'bytes':>10s} {'ratio':>7s} {'frames':>6s} {'p50dB':>6s} {'min':>6s}")
    for r in sorted(rows, key=lambda r: -r[1]): print(f"{r[0]:22s} {r[1]:>10d} {r[2]:>6}x {r[3]:>6d} {r[4]:>6} {r[5]:>6}")
    json.dump(rows, open(os.path.join(a.out, "sw_arms.json"), "w"))


def enc(a):
    """One software arm on the same pictures: --codec x265 (preset medium) or av1, --crf N, --stream OUT.mkv (gray -> yuv420p as the recorder)."""
    w, h, _ = T.index(a.take, a.node)
    os.makedirs(os.path.dirname(os.path.abspath(a.stream)), exist_ok=True)
    gray = a.stream + ".ref.gray"
    with open(gray, "wb") as g:
        for b in T.frames(a.take, a.node, w, h, a.every, a.max): g.write(b)
    c = (["-c:v", "libx265", "-preset", "medium", "-x265-params", "log-level=error"] if a.codec == "x265" else ["-c:v", "libsvtav1", "-preset", "10"]) + ["-crf", str(a.crf)]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", "10", "-i", gray, "-pix_fmt", "yuv420p"] + c + [a.stream], check=True)
    os.remove(gray); print(a.stream, os.path.getsize(a.stream), "B")


def check(a):
    """Arm folder sanity: cam<node>.raw must be exactly rows x w x h bytes of frames.csv (works whatever the original was, raw or raw.z)."""
    w, h, rows = T.index(a.take, a.node)
    p = os.path.join(a.take, f"cam{a.node}.raw"); got = os.path.getsize(p) if os.path.exists(p) else -1
    print(("OK      " if got == len(rows) * w * h else "MISMATCH"), a.take, got, "expected", len(rows) * w * h)


def build(a):
    w, h, rows = T.index(a.take, a.node)
    y = decode_y(a.stream, a.kind, w, h); n = len(y)
    os.makedirs(a.arm_dir, exist_ok=True)
    for fn in os.listdir(a.take):
        if fn.startswith(f"cam{a.node}.") or fn.startswith("compressed"):
            continue
        s, d = os.path.join(a.take, fn), os.path.join(a.arm_dir, fn)
        if not os.path.exists(d): (os.symlink(os.path.abspath(s), d) if os.path.isfile(s) else shutil.copytree(s, d))
    out = open(os.path.join(a.arm_dir, f"cam{a.node}.raw"), "wb"); k = 0
    for i, orig in enumerate(T.frames(a.take, a.node, w, h, 1, 10 ** 9)):
        if i % a.every == 0 and i // a.every < n: out.write(y[i // a.every].tobytes()); k += 1
        else: out.write(orig)
    out.close(); print(f"{a.arm_dir}: {k} decoded pictures of {n}, frames in take {i + 1}")


def compare(a):
    sys.path.insert(0, a.train_dir); import finger_codec_compare as F
    keep = lambda r: {k: v for k, v in r.items() if k[4] % a.every == 0 and (a.max == 0 or k[4] < a.every * a.max)}
    ref, test = keep(F.load(a.ref)), keep(F.load(a.test))
    print(json.dumps(F.compare(ref, test), indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("mode", choices=("sw", "build", "compare", "enc", "check")); ap.add_argument("take", nargs="?")
    ap.add_argument("--node", default="0"); ap.add_argument("--every", type=int, default=3); ap.add_argument("--max", type=int, default=150)
    ap.add_argument("--hevc-dir"); ap.add_argument("--out"); ap.add_argument("--stream"); ap.add_argument("--kind", choices=("hw", "gray"), default="hw")
    ap.add_argument("--codec", default="x265"); ap.add_argument("--crf", type=int, default=22); ap.add_argument("--arm-dir"); ap.add_argument("--train-dir"); ap.add_argument("test", nargs="?")
    a = ap.parse_args()
    if a.mode == "compare": a.ref, a.test = a.take, a.test or a.out
    {"sw": sw, "build": build, "compare": compare, "enc": enc, "check": check}[a.mode](a)
