#!/bin/bash
# Trolli Tools: READ-ONLY probe of the Frame's hardware video encoder. Changes nothing, starts no encode.
#   bash probe.sh | tee hwenc-probe.txt        (headset on the desk; never needed while worn)
# Cheap: a handful of ls/cat/v4l2-ctl/ffmpeg -encoders calls, well under 5 s total.
sec() { printf '\n##### %s\n' "$*"; }
sec kernel;   uname -a; cat /etc/os-release 2>/dev/null | grep -E '^(NAME|VERSION|BUILD_ID|VARIANT_ID)='
sec nodes;    ls -l /dev/video* /dev/media* /dev/dri/* 2>&1
sec iris-modules; lsmod 2>/dev/null | grep -iE 'iris|venus|videobuf|v4l2|qcom' ; ls /sys/bus/platform/drivers 2>/dev/null | grep -iE 'iris|venus'
sec firmware; ls -l /lib/firmware/qcom/vpu* /lib/firmware/qcom/venus* 2>&1 | head -20
sec dmesg-video; (dmesg 2>/dev/null || journalctl -k -b --no-pager 2>/dev/null) | grep -iE 'iris|venus|vpu|video[0-9-]' | tail -15
sec v4l2-ctl-present; command -v v4l2-ctl v4l2-compliance gst-launch-1.0 ffmpeg ffprobe
for d in /dev/video-enc0 /dev/video-dec0 /dev/video0 /dev/video1; do
  [ -e "$d" ] || continue
  sec "v4l2-ctl $d --info"; v4l2-ctl -d "$d" --info 2>&1 | head -25
done
E=/dev/video-enc0; [ -e $E ] || E=$(for d in /dev/video*; do v4l2-ctl -d $d --info 2>/dev/null | grep -qi 'encoder' && echo $d && break; done)
echo "ENCODER NODE: ${E:-none found}"
if [ -n "$E" ]; then
  sec "formats (output = raw in, capture = coded out)"; v4l2-ctl -d $E --list-formats-out-ext 2>&1 | head -30; v4l2-ctl -d $E --list-formats-ext 2>&1 | head -30
  sec "current format";    v4l2-ctl -d $E --get-fmt-video-out 2>&1; v4l2-ctl -d $E --get-fmt-video 2>&1
  sec "ALL CONTROLS (rate control mode, QP min/max, bitrate, i-period, header mode)"; v4l2-ctl -d $E -L 2>&1
fi
sec "ffmpeg v4l2m2m encoders + options"; ffmpeg -hide_banner -encoders 2>/dev/null | grep -iE 'v4l2|vaapi|vulkan|svt|x265|x264|rav1e|libaom'
ffmpeg -hide_banner -h encoder=hevc_v4l2m2m 2>&1 | head -30; ffmpeg -hide_banner -h encoder=h264_v4l2m2m 2>&1 | grep -iE 'qmin|qmax|b:v|num_|options' | head
ffmpeg -hide_banner -version | head -1
sec "gstreamer v4l2 elements"; gst-inspect-1.0 2>/dev/null | grep -iE 'v4l2.*(enc|dec)|v4l2codecs' ; gst-inspect-1.0 v4l2h264enc 2>&1 | grep -iE 'extra-controls|device|Name' | head -5
gst-inspect-1.0 v4l2h265enc 2>&1 | head -3
sec "who holds the nodes right now (read-only)"; (fuser -v /dev/video-enc0 /dev/video-dec0 2>&1 || true) | head
sec "load now"; uptime; ps -eo pid,pcpu,comm --sort=-pcpu | head -6
echo; echo PROBE-DONE
