#!/bin/bash
# Trolli Tools: HEVC through the iris stateful encoder DIRECTLY (v4l2-ctl, no ffmpeg), like the upstream kernel tests.
# ENCODE TEST: announce first, headset unworn, ~1 min. Needs hevc_probe.sh output to confirm control names.
#   bash hevc_direct.sh [out_dir]
# Mirrors the settings of the working open-source Frame recorder framecorder (src/encoder.rs): header mode separate,
# no B-frames, GOP 2 s, HEVC profile Main, level/tier from size, VBR with peak 1.5x, or fixed QP with frame RC off.
set -u
E=/dev/video-enc0; O=${1:-$HOME/hevc-direct}; mkdir -p "$O"; cd "$O" || exit 1
# The iris encoder pads height to 32 lines (720 -> 736: v4l2-ctl said "61440 != 1413120"). Feed ALREADY ALIGNED sizes:
# 1280x736 and 1152x1024 (the slam camera layout, stride 1152, 1024 lines). Source is generated at that size.
W=${W:-1280}; H=${H:-736}; N=90; FPS=30
ffmpeg -hide_banner -loglevel error -y -f lavfi -i "testsrc2=size=${W}x${H}:rate=30" -frames:v $N -pix_fmt nv12 -f rawvideo in.nv12 || exit 1
run() { # name  extra --set-ctrl list
  local n=$1; shift
  rm -f "$n.hevc"; echo "== $n"
  timeout 60 v4l2-ctl -d $E \
    --set-fmt-video-out=width=$W,height=$H,pixelformat=NV12 \
    --set-fmt-video=width=$W,height=$H,pixelformat=HEVC \
    --set-ctrl=sequence_header_mode=0,video_b_frames=0,video_gop_size=60 "$@" \
    --stream-mmap=4 --stream-out-mmap=4 --stream-from=in.nv12 --stream-to="$n.hevc" 2>&1 | tail -6
  echo "rc=$? size=$(stat -c%s "$n.hevc" 2>/dev/null)"
}
run vbr8   --set-ctrl=video_bitrate_mode=0,video_bitrate=8000000
run vbr2   --set-ctrl=video_bitrate_mode=0,video_bitrate=2000000
run qp24   --set-ctrl=frame_level_rate_control_enable=0,hevc_i_frame_qp_value=24,hevc_p_frame_qp_value=24
run qp34   --set-ctrl=frame_level_rate_control_enable=0,hevc_i_frame_qp_value=34,hevc_p_frame_qp_value=34
# decode check on the CPU (also proves the stream is valid): PSNR vs source
for f in vbr8 vbr2 qp24 qp34; do [ -s $f.hevc ] && ffmpeg -hide_banner -loglevel error -y -i $f.hevc -f rawvideo -pix_fmt nv12 $f.dec.nv12 \
 && echo "$f frames=$(( $(stat -c%s $f.dec.nv12) / (W*H*3/2) ))/$N psnr: $(ffmpeg -hide_banner -f rawvideo -pix_fmt nv12 -s ${W}x${H} -i in.nv12 -f rawvideo -pix_fmt nv12 -s ${W}x${H} -i $f.dec.nv12 -lavfi psnr -f null - 2>&1 | grep -o 'average:[0-9.]*')"; done
echo HEVC-DIRECT-DONE W=$W H=$H
