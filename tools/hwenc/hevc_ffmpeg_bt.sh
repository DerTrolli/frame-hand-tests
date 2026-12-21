#!/bin/bash
# Trolli Tools: backtrace of the hevc_v4l2m2m segfault. ENCODE TEST (one 30-frame run, unworn). Needs gdb or coredumpctl.
mkdir -p ~/hevc-bt && cd ~/hevc-bt
ffmpeg -hide_banner -loglevel error -y -f lavfi -i testsrc2=size=1280x720:rate=30 -frames:v 30 -pix_fmt nv12 -f rawvideo in.nv12
CMD=(ffmpeg -hide_banner -loglevel debug -f rawvideo -pix_fmt nv12 -s 1280x720 -r 30 -i in.nv12 -c:v hevc_v4l2m2m -b:v 8M -y out.mp4)
if command -v gdb >/dev/null; then gdb -batch -ex run -ex bt -ex "info registers" --args "${CMD[@]}" 2>&1 | tail -60
else "${CMD[@]}" 2>&1 | tail -40; coredumpctl info --no-pager 2>&1 | tail -30; fi
echo HEVC-BT-DONE
