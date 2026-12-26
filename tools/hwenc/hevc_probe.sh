#!/bin/bash
# Trolli Tools: READ-ONLY HEVC probe of the Frame encoder (no encode, no frames). Headset on the desk.
#   bash hevc_probe.sh | tee hevc-probe.txt
E=/dev/video-enc0
sec() { printf '\n##### %s\n' "$*"; }
sec "HEVC-related controls (names, ranges, defaults)"
v4l2-ctl -d $E -L 2>&1 | grep -iE -A8 'hevc|sequence_header_mode|bitrate|frame_level|b_frames|gop|prepend|min_qp|max_qp' | head -120
sec "coded formats offered"; v4l2-ctl -d $E --list-formats 2>&1
sec "raw formats and sizes"; v4l2-ctl -d $E --list-formats-out-ext 2>&1 | head -20
sec "ffmpeg hevc_v4l2m2m: controls it would set (source: libavcodec/v4l2_m2m_enc.c sets only header_mode=SEPARATE, bitrate, rate control on, gop for HEVC; no profile/tier/level)"
ffmpeg -hide_banner -h encoder=hevc_v4l2m2m 2>&1 | head -20
sec "debuggers available for the segfault backtrace"; command -v gdb valgrind catchsegv coredumpctl
sec "recent ffmpeg core dumps"; coredumpctl list --no-pager 2>&1 | tail -5
echo; echo HEVC-PROBE-DONE
