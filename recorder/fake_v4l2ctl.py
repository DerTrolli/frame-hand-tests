#!/usr/bin/env python3
"""Stand-in for `v4l2-ctl` on the iris encoder, for tests off the headset (encode_session.py hevc_hw_qp26).

Understands only what encode_session.py sends: --set-fmt-video-out (+ --get-fmt-video-out: prints the layout the
iris driver reports), and a stream run (--stream-from NV12 file -> --stream-to HEVC), done with ffmpeg's libx265 at
the requested fixed QP. Like the hardware, Y goes in as is (no range squeeze) and the stream keeps the padded size.
FAKE_V4L2_FAIL=1 makes a stream run fail; FAKE_V4L2_LAYOUT=<bytes per line> reports another layout.
"""
import os
import re
import subprocess
import sys


def main(argv):
    a = " ".join(argv)
    m = re.search(r"--set-fmt-video-out=width=(\d+),height=(\d+)", a)
    w, h = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    if "--get-fmt-video-out" in argv:
        bpl = int(os.environ.get("FAKE_V4L2_LAYOUT") or w)
        print(f"Format Video Output:\n\tWidth/Height      : {w}/{h}\n\tPixel Format      : 'NV12'\n"
              f"\tBytes per Line    : {bpl}\n\tSize Image        : {bpl * h * 3 // 2}")
        return 0
    src = re.search(r"--stream-from=(\S+)", a)
    dst = re.search(r"--stream-to=(\S+)", a)
    qp = re.search(r"hevc_i_frame_qp_value=(\d+)", a)
    if not (src and dst and qp):
        print("fake v4l2-ctl: unsupported call", file=sys.stderr)
        return 2
    if os.environ.get("FAKE_V4L2_FAIL"):
        print("VIDIOC_STREAMON returned -1 (Device or resource busy)", file=sys.stderr)
        return 1
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "nv12", "-s", f"{w}x{h}",
                        "-i", src.group(1), "-c:v", "libx265", "-x265-params", f"qp={qp.group(1)}:log-level=error",
                        "-f", "hevc", dst.group(1)])
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
