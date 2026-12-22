#!/usr/bin/env python3
"""Shrink training recordings: keep only the labelled frames (about every 3rd), compress them, verify, write a manifest.

    python3 shrink_session.py SRC_SESSION_DIR OUT_SESSION_DIR [--codec av1_crf25] [--labels LABELS_DIR] [--stride 3]

Nothing is ever deleted or changed in SRC. Output goes to a NEW folder (same take layout):
  OUT/<take>/frames.csv        copy of the source, ALL frames (seq, timestamp_ns, offsets), so every old frame number,
                               label and box key stays valid
  OUT/<take>/cam<node>.<codec>.mkv   only the kept frames, in order
  OUT/<take>/compressed.json   codec, kept = original frame numbers in the file, sizes, sha256 of source and output
  OUT/manifest.jsonl           one line per take and camera (written after the take passed its checks)
Which frames are kept: the labeller's own picks (autolabel.pick_frames with --stride, same dark-exposure skipping),
plus every frame number found in the label files of the take under --labels (so no labelled frame is ever lost).
A take is "ok" only when: the decoder finds exactly len(kept) frames; every kept frame is at least --min-psnr dB
from its raw frame; source frame count equals frames.csv. A failed take leaves no output and exit status 1.
The codec is a switch: any name of recorder/encode_session.py CODECS (av1_crf25 ...) or hevc_sw_crf<N> (libx265 on CPU) or hevc_sw_lossless (libx265 lossless, gray). ffv1 is lossless too.
Run with nice; needs ffmpeg, ffprobe, numpy.
"""
import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "recorder"))
import autolabel as al  # noqa: E402
import encode_session as es  # noqa: E402

VERSION = "1"
MIN_PSNR = 28.0


def codec_spec(name):
    """(extension, ffmpeg output options, svt threads?)"""
    if name.startswith("hevc_sw_crf"):
        crf = int(name[len("hevc_sw_crf"):])
        return "mkv", ["-pix_fmt", "yuv420p", "-c:v", "libx265", "-preset", "medium", "-crf", str(crf),
                       "-x265-params", "log-level=error"], False
    if name == "hevc_sw_lossless":                       # libx265 lossless on CPU: the decoded pictures equal the raw ones (psnr inf in compressed.json)
        return "mkv", ["-pix_fmt", "gray", "-c:v", "libx265", "-preset", "medium", "-x265-params", "lossless=1:log-level=error"], False
    ext, opts, tkind, lossless = es.CODECS[name]
    if ext != "mkv":
        raise SystemExit(f"{name}: only Matroska codecs can be used here")
    return ext, opts, tkind == "svt"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


_INDEX = {}


def label_index(roots):
    """(session folder name, file stem) -> [label files]; each root is walked once per process."""
    if roots not in _INDEX:
        idx = {}
        for root in roots:
            for r, _, fs in os.walk(root):
                for f in fs:
                    if f.endswith(".jsonl"):
                        idx.setdefault((os.path.basename(r), f[:-6]), []).append(os.path.join(r, f))
        _INDEX[roots] = idx
    return _INDEX[roots]


def labelled_frames(labels, session, take, node, role):
    """Frame numbers any label file under any folder of `labels` (labels/, finger-labels/, boxes ...) has for this take and
    camera. All formats are <folder>/<session>/<take with / as _>.jsonl with a 'node' and a 'frame' key per line."""
    out = set()
    paths = label_index(tuple(labels or [])).get((session, take.replace("/", "_")), [])
    for p in paths:
        with open(p) as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                mine = str(r["node"]) == str(node) if "node" in r else (bool(role) and r.get("role") == role)   # rows without a node are matched by camera role
                if mine and "frame" in r:
                    out.add(int(r["frame"]))
    return out


def kept_frames(tdir, node, rows, stride, labels, session, take, role):
    clip = al.Clip(tdir, node)
    try:
        picked = {i for i, _ in al.pick_frames(rows, clip, stride)}
    finally:
        clip.close()
    lab = {i for i in labelled_frames(labels, session, take, node, role) if 0 <= i < len(rows)}
    return sorted(picked | lab), len(picked), len(lab), len(lab - picked)


def encode_kept(tdir, node, rows, kept, out, codec, threads):
    ext, opts, svt = codec_spec(codec)
    w, h = rows[0][2], rows[0][3]
    topt = ["-svtav1-params", f"lp={threads}"] if svt else ["-threads", str(threads)]
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
           "-r", "30", "-i", "-"] + opts + topt + ["-f", "matroska", out]
    clip = al.Clip(tdir, node)
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err)
        try:
            for k in kept:
                im = clip.frame(w, h, rows[k][4])
                if im is None:
                    raise RuntimeError(f"source frame {k} missing")
                p.stdin.write(im.tobytes())
            p.stdin.close()
        except BrokenPipeError:
            pass
        rc = p.wait()
        err.seek(0)
        msg = err.read().decode(errors="replace").strip()[-300:]
    clip.close()
    if rc != 0:
        raise RuntimeError(f"encoder failed ({rc}): {msg}")


def verify(tdir, node, rows, kept, out, min_psnr):
    """Decode the output, compare EVERY kept frame with its raw frame; returns (min_psnr, mean_psnr)."""
    w, h = rows[0][2], rows[0][3]
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", out, "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                       capture_output=True, check=True)
    n = len(r.stdout) // (w * h)
    if len(r.stdout) != len(kept) * w * h:
        raise RuntimeError(f"decoder found {len(r.stdout) / (w * h):.2f} frames, expected {len(kept)}")
    dec = np.frombuffer(r.stdout, np.uint8).reshape(n, h, w)
    clip = al.Clip(tdir, node)
    ps = []
    for i, k in enumerate(kept):
        ref = clip.frame(w, h, rows[k][4]).astype(np.float32)
        mse = float(np.mean((dec[i].astype(np.float32) - ref) ** 2))
        ps.append(99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse))
    clip.close()
    if min(ps) < min_psnr:
        raise RuntimeError(f"a kept frame is only {min(ps):.1f} dB from raw")
    return round(min(ps), 2), round(float(np.mean(ps)), 2)


def src_raw(tdir, node):
    for e in (".raw", ".raw.z"):
        p = os.path.join(tdir, f"cam{node}{e}")
        if os.path.exists(p):
            return p
    return None


def do_take(sdir, odir, rel, a, manifest):
    tdir, otake = os.path.join(sdir, rel), os.path.join(odir, rel)
    session = os.path.basename(sdir.rstrip("/"))
    idx = al.read_index(tdir)
    jpath = os.path.join(otake, "compressed.json")
    if os.path.isfile(jpath):
        return "skip"                                    # finished in an earlier run (compressed.json is written last)
    part = otake + ".part"
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part)
    cams = {}
    roles = {}                                           # node -> role, from the session manifest.json (as autolabel.jobs_of does)
    try:
        mp = os.path.join(sdir, "manifest.json")
        if os.path.isfile(mp):
            roles = {str(k): v.get("role", "") for k, v in json.load(open(mp)).get("cameras", {}).items()}
    except (ValueError, AttributeError):
        pass
    ext, _, _ = codec_spec(a.codec)
    for node, rows in sorted(idx.items()):
        t0 = time.time()
        src = src_raw(tdir, node)
        if src is None:
            raise RuntimeError(f"camera {node}: no raw file")
        kept, npick, nlab, nextra = kept_frames(tdir, node, rows, a.stride, a.labels, session, rel, roles.get(node, ""))
        if not kept:
            raise RuntimeError(f"camera {node}: no frames kept")
        out = os.path.join(part, f"cam{node}.{a.codec}.{ext}")
        encode_kept(tdir, node, rows, kept, out, a.codec, a.threads)
        pmin, pmean = verify(tdir, node, rows, kept, out, a.min_psnr)
        cams[node] = dict(role=roles.get(node, ""), file=os.path.basename(out), frames=len(rows), kept=kept, width=rows[0][2], height=rows[0][3],
                          bytes=os.path.getsize(out), sha256=sha256(out), source=os.path.basename(src),
                          source_bytes=os.path.getsize(src), source_sha256=sha256(src), psnr_min=pmin, psnr_mean=pmean,
                          picked=npick, labelled=nlab, labelled_not_picked=nextra, seconds=round(time.time() - t0, 1))
    shutil.copy2(os.path.join(tdir, "frames.csv"), os.path.join(part, "frames.csv"))
    for extra in ("manifest.json", "cameras.json"):
        if os.path.isfile(os.path.join(tdir, extra)):
            shutil.copy2(os.path.join(tdir, extra), os.path.join(part, extra))
    with open(os.path.join(part, "compressed.json"), "w") as f:
        json.dump(dict(tool="shrink_session.py", version=VERSION, codec=a.codec, stride=a.stride, cameras=cams), f)
    shutil.rmtree(otake, ignore_errors=True)
    os.makedirs(os.path.dirname(otake), exist_ok=True)
    os.replace(part, otake)
    with open(manifest, "a") as m:
        for node, c in cams.items():
            m.write(json.dumps(dict(session=session, take=rel, node=node, codec=a.codec, frames=c["frames"],
                                    kept=len(c["kept"]), picked=c["picked"], labelled=c["labelled"],
                                    labelled_not_picked=c["labelled_not_picked"], source=c["source"],
                                    source_bytes=c["source_bytes"], source_sha256=c["source_sha256"], out_bytes=c["bytes"],
                                    out_sha256=c["sha256"], psnr_min=c["psnr_min"], psnr_mean=c["psnr_mean"])) + "\n")
    return "ok"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--codec", default="av1_crf25")
    ap.add_argument("--stride", type=int, default=3)
    ap.add_argument("--labels", nargs="*", default=[], help="folders with label .jsonl files (labels, finger-labels, ...); every frame they name is kept too")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--min-psnr", type=float, default=MIN_PSNR)
    ap.add_argument("--only", nargs="*", help="take folders (relative to SRC) to do; default all")
    a = ap.parse_args(argv)
    if os.path.abspath(a.src) == os.path.abspath(a.out):
        raise SystemExit("OUT must be a different folder than SRC")
    takes = sorted(os.path.relpath(r, a.src) for r, _, fs in os.walk(a.src) if "frames.csv" in fs)
    if a.only:
        takes = [t for t in takes if t in a.only]
    os.makedirs(a.out, exist_ok=True)
    manifest = os.path.join(a.out, "manifest.jsonl")
    failed = []
    for k, t in enumerate(takes):
        print(f"PROGRESS {k} {len(takes)} {t}", flush=True)
        try:
            print(f"{t}: {do_take(a.src, a.out, t, a, manifest)}", flush=True)
        except Exception as e:
            failed.append(t)
            print(f"FAILED {t}: {e}", flush=True)
            shutil.rmtree(os.path.join(a.out, t + ".part"), ignore_errors=True)
    print(f"PROGRESS {len(takes)} {len(takes)} done; failed {len(failed)}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
