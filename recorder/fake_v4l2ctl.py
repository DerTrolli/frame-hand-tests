#!/usr/bin/env python3
"""Stand-in for `v4l2-ctl` on the iris encoder, for tests off the headset (encode_session.py hevc_hw_qp26).

Understands only what encode_session.py sends: --set-fmt-video-out (+ --get-fmt-video-out: prints the layout the
iris driver reports), and a stream run (--stream-from NV12 file -> --stream-to HEVC), done with ffmpeg's libx265 at
the requested fixed QP. Like the hardware, Y goes in as is (no range squeeze) and the stream keeps the padded size.
Size Image is rounded up to 4 KiB like the iris driver (640x480: 462,848, not 460,800). The stream run reads its
input the way the real v4l2-ctl does (v4l2-ctl-streaming.cpp fill_buffer_from_file): with an output crop rectangle
(the default here) crop width x height NV12 per frame with no gaps; with FAKE_V4L2_NO_CROP=1 one whole buffer
(Size Image) per frame. A file written at the wrong frame size so encodes shifted, broken pictures.
FAKE_V4L2_FAIL=1 makes a stream run fail; FAKE_V4L2_LAYOUT=<bytes per line> reports another layout;
FAKE_V4L2_SIZE=<bytes> reports another Size Image; FAKE_V4L2_SLEEP=<s> makes each stream run take that long.
"""
import os
import re
import subprocess
import sys


def main(argv):
    a = " ".join(argv)
    m = re.search(r"--set-fmt-video-out=width=(\d+),height=(\d+)", a)
    w, h = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    bpl = int(os.environ.get("FAKE_V4L2_LAYOUT") or w)
    size = int(os.environ.get("FAKE_V4L2_SIZE") or -(-bpl * h * 3 // 2 // 4096) * 4096)
    crop = not os.environ.get("FAKE_V4L2_NO_CROP")
    if "--get-fmt-video-out" in argv:
        print(f"Format Video Output:\n\tWidth/Height      : {w}/{h}\n\tPixel Format      : 'NV12'\n"
              f"\tBytes per Line    : {bpl}\n\tSize Image        : {size}")
        return 0
    if any(x.startswith("--get-selection-output") for x in argv):
        if not crop:
            print("VIDIOC_G_SELECTION: failed: Inappropriate ioctl for device", file=sys.stderr)
            return 1
        print(f"Selection Video Output: crop, Left 0, Top 0, Width {w}, Height {h}, Flags: ")
        return 0
    src = re.search(r"--stream-from=(\S+)", a)
    dst = re.search(r"--stream-to=(\S+)", a)
    qp = re.search(r"hevc_i_frame_qp_value=(\d+)", a)
    if not (src and dst and qp):
        print("fake v4l2-ctl: unsupported call", file=sys.stderr)
        return 2
    if os.environ.get("FAKE_V4L2_SLEEP"):
        import time
        time.sleep(float(os.environ["FAKE_V4L2_SLEEP"]))
    if os.environ.get("FAKE_V4L2_FAIL"):
        print("VIDIOC_STREAMON returned -1 (Device or resource busy)", file=sys.stderr)
        return 1
    nv12 = w * h * 3 // 2
    step = nv12 if crop else size            # bytes v4l2-ctl takes from the file per frame
    tight = dst.group(1) + ".nv12"
    with open(src.group(1), "rb") as f, open(tight, "wb") as o:
        while True:
            b = f.read(step)
            if len(b) < step:
                break
            o.write(b[:nv12])                     # what the encoder sees of each buffer (stride = width here)
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "nv12", "-s", f"{w}x{h}",
                        "-i", tight, "-c:v", "libx265", "-x265-params", f"qp={qp.group(1)}:log-level=error",
                        "-f", "hevc", dst.group(1)])
    os.remove(tight)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
