#!/usr/bin/env python3
"""codec_test.py without pipes to ffmpeg: frames go through files.

    python codec_files.py <any codec_test.py arguments>

Why: on the PC ffmpeg runs on the host through `distrobox-host-exec` (host-spawn). A pipe through that relay deadlocked
tonight's encode after 10 of 75 takes (Dec 18 03:25 CET, nothing moved for 9 h). Here the raw frames are written to a
temporary file, ffmpeg reads it by path (stdin closed) and writes its decoded pictures to a file again, and every run
has a time limit, so a stuck ffmpeg ends with an error instead of hanging the chain. The temporary files live in
$CODEC_TMP (default ~/handtrain/tmp; it must be visible to the host too: the home folder is) and are deleted
after each stream. Needs codec_test.py (frame-hand-tests PR 8) next to this file."""
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import codec_test as ct  # noqa: E402

LIMIT = float(os.environ.get("CODEC_LIMIT_S", "1800"))      # seconds per ffmpeg run


def _tmp(suffix):
    d = os.environ.get("CODEC_TMP", os.path.expanduser("~/handtrain/tmp"))
    os.makedirs(d, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=d, suffix=suffix, delete=False)
    return f


def encode_ffmpeg(codec, src, w, h, offs, path):
    enc, pix, _, extra, _ = ct.CODECS[codec]
    f = _tmp(".y")
    try:
        with f:
            for off in offs:
                f.write(src.frame(w, h, off) or bytes(w * h))
        cmd = ct.FFMPEG + ["-hide_banner", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
                           "-r", "30", "-i", f.name, "-c:v", enc, "-pix_fmt", pix] + extra + [ct.frames_pattern(path)]
        if os.path.splitext(path)[1] == ".jxl":
            os.makedirs(path, exist_ok=True)
        c0, t0 = ct.child_cpu(), time.time()
        with tempfile.TemporaryFile() as errf:
            try:
                rc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errf, timeout=LIMIT).returncode
            except subprocess.TimeoutExpired:
                raise RuntimeError(f"{codec}: ffmpeg ran longer than {LIMIT:.0f} s and was stopped")
            errf.seek(0)
            err = errf.read().decode(errors="replace")
        if rc != 0:
            raise RuntimeError(f"{codec}: ffmpeg exit {rc}: {err.strip()[-400:]}")
        return time.time() - t0, ct.child_cpu() - c0
    finally:
        try:
            os.remove(f.name)
        except OSError:
            pass


def decode_ffmpeg(path, w, h):
    """Yields decoded grey frames (bytes); only the Y plane is kept."""
    f = _tmp(".raw")
    f.close()
    try:
        vf = ["-vf", f"crop={w}:{h}:0:0,setparams=range=pc,format=gray"] if ".h264_live" in os.path.basename(path) else []
        cmd = ct.FFMPEG + ["-hide_banner", "-v", "error", "-y", "-i", ct.frames_pattern(path)] + vf + ["-f", "rawvideo",
                           "-pix_fmt", "gray", f.name]
        try:
            subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=LIMIT)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"decode of {path}: ffmpeg ran longer than {LIMIT:.0f} s and was stopped")
        n = w * h
        with open(f.name, "rb") as g:
            while True:
                b = g.read(n)
                if len(b) < n:
                    break
                yield b
    finally:
        try:
            os.remove(f.name)
        except OSError:
            pass


ct.encode_ffmpeg = encode_ffmpeg
ct.decode_ffmpeg = decode_ffmpeg

if __name__ == "__main__":
    sys.exit(ct.main())
