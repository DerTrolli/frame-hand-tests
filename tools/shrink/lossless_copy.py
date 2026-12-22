#!/usr/bin/env python3
"""Lossless copy of a session into a NEW folder: every camera stream as one lossless video, EVERY frame checked bit-exact against the raw file.

    python3 lossless_copy.py copy   SRC_SESSION OUT_SESSION [--codec ffv1|ffv1_ctx|x265_lossless] [--threads 2] [--only TAKE ...]
    python3 lossless_copy.py verify SRC_SESSION OUT_SESSION                 (decodes the copy again, also through autolabel.Clip, and compares with the source; writes nothing)

For every take (a folder with frames.csv) and camera (cam<node>.raw or cam<node>.raw.z): frames must lie one after another in frames.csv order.
copy: encode to <file>.part, decode it to a temp file and compare ALL bytes with the raw stream (sha256 too), rename, then write compressed.json
(autolabel.Clip / finder.py read it: cameras{node: file, width, height, frames, bytes, sha256, source_sha256, codec, lossless}). The other files of the take
(frames.csv, ...) and the session's files are copied byte for byte. Resumable (a take with compressed.json is skipped), never deletes, refuses OUT == SRC, and
a take that fails leaves no compressed.json. Frames are never thinned. Temp files live in $CODEC_TMP; ffmpeg runs by $FFMPEG; no pipes (host-exec deadlocks)."""
import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zlib

FFMPEG = os.environ.get("FFMPEG", "ffmpeg").split()
LIMIT = float(os.environ.get("CODEC_LIMIT_S", "7200"))
CODECS = {
    "ffv1": ["-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "4", "-slicecrc", "1"],
    "ffv1_ctx": ["-c:v", "ffv1", "-level", "3", "-g", "1", "-slices", "4", "-slicecrc", "1", "-coder", "1", "-context", "1"],
    "x265_lossless": ["-c:v", "libx265", "-preset", "medium", "-x265-params", "lossless=1:log-level=error"],
}
EXT = {"ffv1": "ffv1.mkv", "ffv1_ctx": "ffv1ctx.mkv", "x265_lossless": "x265ll.mkv"}


def tmpfile(suffix):
    d = os.environ.get("CODEC_TMP") or None
    if d:
        os.makedirs(d, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=d, suffix=suffix, delete=False)
    f.close()
    return f.name


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    return h.hexdigest()


def same_bytes(a, b):
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(1 << 24), fb.read(1 << 24)
            if x != y:
                return False
            if not x:
                return True


def index(tdir):
    rows = {}
    with open(os.path.join(tdir, "frames.csv")) as f:
        for r in csv.DictReader(f):
            rows.setdefault(r["node"], []).append((int(r["width"]), int(r["height"]), int(r["file_offset"])))
    out = {}
    for node, rs in rows.items():
        sizes = {(w, h) for w, h, _ in rs}
        if len(sizes) != 1:
            raise ValueError(f"camera {node}: frame size changes")
        w, h = sizes.pop()
        if any(off != k * w * h for k, (_, _, off) in enumerate(rs)):
            raise ValueError(f"camera {node}: frames are not stored one after another")
        out[node] = (w, h, len(rs))
    return out


def raw_stream(tdir, node):
    """(path of the plain raw stream, temp path to delete or None)"""
    p = os.path.join(tdir, f"cam{node}.raw")
    if os.path.exists(p):
        return p, None
    z = p + ".z"
    if not os.path.exists(z):
        raise FileNotFoundError(f"{tdir}: no raw file for camera {node}")
    t = tmpfile(".raw")
    d = zlib.decompressobj()
    with open(z, "rb") as fi, open(t, "wb") as fo:
        for b in iter(lambda: fi.read(1 << 22), b""):
            fo.write(d.decompress(b))
        fo.write(d.flush())
    return t, t


def run(cmd):
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=LIMIT)
    if r.returncode:
        raise RuntimeError(f"ffmpeg exit {r.returncode}: {r.stderr.decode(errors='replace')[-300:]}")


def decode_to(video, out):
    run(FFMPEG + ["-v", "error", "-nostdin", "-y", "-i", video, "-f", "rawvideo", "-pix_fmt", "gray", out])


def copy_take(src, dst, codec, threads):
    done = os.path.join(dst, "compressed.json")
    if os.path.exists(done):
        return "skipped"
    part = dst + ".part"
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part)
    cams = {}
    for node, (w, h, n) in sorted(index(src).items()):
        rawp, tmp = raw_stream(src, node)
        dec = tmpfile(".raw")
        try:
            if os.path.getsize(rawp) != n * w * h:
                raise ValueError(f"{src} camera {node}: raw file is {os.path.getsize(rawp)} bytes, frames.csv says {n * w * h}")
            name = f"cam{node}.{EXT[codec]}"
            run(FFMPEG + ["-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", "30", "-i", rawp,
                          "-threads", str(threads)] + CODECS[codec] + ["-pix_fmt", "gray", os.path.join(part, name)])
            decode_to(os.path.join(part, name), dec)
            if not same_bytes(rawp, dec):
                raise ValueError(f"{src} camera {node}: the decoded stream is NOT identical to the raw stream")
            cams[node] = dict(file=name, width=w, height=h, frames=n, bytes=os.path.getsize(os.path.join(part, name)),
                              sha256=sha(os.path.join(part, name)), source_sha256=sha(rawp), codec=codec, lossless=True,
                              source_bytes=os.path.getsize(rawp))
        finally:
            os.remove(dec)
            if tmp:
                os.remove(tmp)
    for f in os.listdir(src):
        p = os.path.join(src, f)
        if os.path.isfile(p) and not (f.startswith("cam") and (f.endswith(".raw") or f.endswith(".raw.z"))):
            shutil.copy2(p, os.path.join(part, f))
    with open(os.path.join(part, "compressed.json"), "w") as f:
        json.dump(dict(version=1, codec=codec, lossless=True, cameras=cams), f, indent=1)
    shutil.rmtree(dst, ignore_errors=True)               # only a leftover EMPTY or half-made OUT take can be here: it has no compressed.json
    os.rename(part, dst)
    return "done"


def takes_of(root):
    for d, _, files in os.walk(root):
        if "frames.csv" in files:
            yield os.path.relpath(d, root)


def verify_take(src, dst):
    cj = json.load(open(os.path.join(dst, "compressed.json")))["cameras"]
    for node, (w, h, n) in sorted(index(src).items()):
        c = cj.get(node)
        if not c or c["frames"] != n or (c["width"], c["height"]) != (w, h):
            return f"camera {node}: missing or different size/frames in compressed.json"
        if sha(os.path.join(dst, c["file"])) != c["sha256"]:
            return f"camera {node}: copy file changed since it was written (sha256)"
        rawp, tmp = raw_stream(src, node)
        dec = tmpfile(".raw")
        try:
            decode_to(os.path.join(dst, c["file"]), dec)
            if not same_bytes(rawp, dec):
                return f"camera {node}: decoded frames differ from the raw frames"
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "train"))
            import autolabel as al                          # the reader the labeller, finder prepare and the bench tools use
            clip = al.Clip(dst, node)
            try:
                if clip.data is None or len(clip.data) != n * w * h:
                    return f"camera {node}: autolabel.Clip does not return the whole stream"
                with open(rawp, "rb") as f:
                    for off in range(0, n * w * h, 1 << 24):
                        if clip.data[off:off + (1 << 24)] != f.read(1 << 24):
                            return f"camera {node}: autolabel.Clip pictures differ from the raw pictures"
            finally:
                clip.close()
        finally:
            os.remove(dec)
            if tmp:
                os.remove(tmp)
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["copy", "verify"])
    ap.add_argument("src"); ap.add_argument("out")
    ap.add_argument("--codec", default="ffv1", choices=list(CODECS))
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args(argv)
    if os.path.realpath(a.src) == os.path.realpath(a.out):
        sys.exit("OUT must not be SRC")
    bad = 0
    takes = [t for t in sorted(takes_of(a.src)) if not a.only or any(o in t for o in a.only)]
    for t in takes:
        src, dst = os.path.join(a.src, t), os.path.join(a.out, t)
        try:
            if a.mode == "copy":
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                print(f"{t}: {copy_take(src, dst, a.codec, a.threads)}", flush=True)
            else:
                why = verify_take(src, dst) if os.path.exists(os.path.join(dst, "compressed.json")) else "not copied"
                print(f"{t}: {'OK, every frame identical' if why is None else 'FAIL: ' + why}", flush=True)
                bad += why is not None
        except Exception as e:
            bad += 1
            print(f"{t}: FAILED {e!r}", flush=True)
    if a.mode == "copy":
        for f in os.listdir(a.src):
            p = os.path.join(a.src, f)
            if os.path.isfile(p):
                os.makedirs(a.out, exist_ok=True)
                shutil.copy2(p, os.path.join(a.out, f))
    print(f"{len(takes)} takes, {bad} failed")
    return 1 if bad or not takes else 0


if __name__ == "__main__":
    sys.exit(main())
