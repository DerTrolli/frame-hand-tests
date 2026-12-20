#!/bin/bash
# Trolli Tools: unworn test kit for the Frame's hardware video encoder (Qualcomm iris, V4L2). Headset on the desk, NOT worn.
#   cd ~/codec-test && bash hwtest.sh [steps]      steps: A B C D E (default: A B C D). Each ffmpeg is killed after TMO s (default 40).
# Needs ~/codec-test/dump1 from `codec_test.py dump` (list.tsv: name<TAB>w<TAB>h<TAB>frames; <name>.gray raw 8-bit).
# Output: summary lines "RESULT step setting size psnr fps cpu%" (grep RESULT). Light: one job at a time, nice 19, <=2 threads of anything.
# Why these steps (docs/HW-ENCODER.md): iris aligns the NV12 input to stride 128 / scanlines 32 (iris_venc_s_fmt_input), our camera width 1056
# is not a multiple of 128 -> ffmpeg writes rows at 1056 but the driver reads 1152 -> garbage (PSNR 12.5 dB seen Dec 16). 1280x720 is aligned.
set -u
STEPS=${*:-A B C D}; TMO=${TMO:-40}; OUT=${OUT:-hwtest-out}; DUMP=${DUMP:-dump1}
mkdir -p "$OUT"
IFS=$'\t' read -r NAME W H N < "$DUMP/list.tsv"; FRAMES=${FRAMES:-90}
[ "$N" -lt "$FRAMES" ] && FRAMES=$N
W128=$(( (W + 127) / 128 * 128 )); H32=$(( (H + 31) / 32 * 32 ))
echo "take $NAME ${W}x${H}, using $FRAMES frames; aligned size ${W128}x${H32}"
run() { # label, then ffmpeg args; prints time/cpu line, sets LAST_FPS LAST_CPU
  local label=$1; shift
  local log; log=$(timeout -s KILL "$TMO" nice -n 19 ffmpeg -hide_banner -nostdin -benchmark -y "$@" 2>&1); local rc=$?
  local b ut st rt
  b=$(printf '%s\n' "$log" | grep -o 'utime=[0-9.]*s stime=[0-9.]*s rtime=[0-9.]*s' | tail -1)
  if [ $rc -ne 0 ] || [ -z "$b" ]; then echo "  $label: FAILED rc=$rc"; printf '%s\n' "$log" | grep -iE 'error|invalid|fail|not' | tail -3; LAST_FPS=-; LAST_CPU=-; return 1; fi
  ut=${b#utime=}; ut=${ut%%s*}; st=${b#*stime=}; st=${st%%s*}; rt=${b#*rtime=}; rt=${rt%s}
  LAST_FPS=$(awk -v n=$FRAMES -v r=$rt 'BEGIN{printf "%.0f", n/r}'); LAST_CPU=$(awk -v u=$ut -v s=$st -v r=$rt 'BEGIN{printf "%.0f", 100*(u+s)/r}')
}
psnr() { # coded bare stream, source gray file -> mean PSNR (dB). Decodes to a RAW file first so both sides are plain frame
  # sequences compared by index (the Dec 20 version compared bare-stream timestamps and gave 29/38/44 dB for the same file).
  # Also prints frames decoded vs expected on stderr: a hardware rate controller may drop frames.
  local dec=$1 ref=$2 raw=$OUT/_dec.gray
  rm -f $raw
  timeout -s KILL 90 nice -n 19 ffmpeg -hide_banner -nostdin -threads 2 -r 30 -i "$dec" -vf "crop=${W}:${H}:0:0,format=gray" -fps_mode passthrough -f rawvideo $raw 2>/dev/null
  local got=$(( $(stat -c %s $raw 2>/dev/null || echo 0) / (W * H) ))
  [ "$got" -ne "$FRAMES" ] && echo "  (frames decoded $got, expected $FRAMES)" >&2
  timeout -s KILL 90 nice -n 19 ffmpeg -hide_banner -nostdin -f rawvideo -pix_fmt gray -s ${W}x${H} -framerate 30 -i $raw \
    -f rawvideo -pix_fmt gray -s ${W}x${H} -framerate 30 -i "$ref" -lavfi "[0:v][1:v]psnr" -frames:v $got -f null - 2>&1 | grep -o 'average:[0-9.inf]*' | tail -1 | cut -d: -f2
}
res() { printf 'RESULT %s %s size=%s psnr=%s fps=%s cpu=%s%%\n' "$1" "$2" "$3" "$4" "$LAST_FPS" "$LAST_CPU"; }
SRC="-f rawvideo -pix_fmt gray -s ${W}x${H} -r 30 -i $DUMP/$NAME.gray -frames:v $FRAMES"

if [[ " $STEPS " == *" A "* ]]; then
  echo "== A: known-good size 1280x720 (multiple of 128): does the encoder round-trip at all? (Frame Cord's shape)"
  for c in h264 hevc; do
    run A-$c -f lavfi -i "testsrc2=size=1280x720:rate=30" -frames:v 60 -pix_fmt nv12 -c:v ${c}_v4l2m2m -b:v 8M $OUT/A.$c
    p=$(timeout 60 ffmpeg -hide_banner -nostdin -i $OUT/A.$c -f lavfi -i "testsrc2=size=1280x720:rate=30" -lavfi "[0:v]format=yuv420p[a];[1:v]format=yuv420p,trim=end_frame=60[b];[a][b]psnr" -frames:v 60 -f null - 2>&1 | grep -o 'average:[0-9.inf]*' | tail -1 | cut -d: -f2)
    res A $c "$(stat -c %s $OUT/A.$c 2>/dev/null)" "${p:-?}"
  done
fi

if [[ " $STEPS " == *" B "* ]]; then
  echo "== B: THE STRIDE TEST. Our take padded to ${W128} wide (x128) and ${H32} high (x32), decoded and cropped back. Before: PSNR ~12.5 dB. Good: > 35 dB"
  for c in h264 hevc; do
    for pad in "pad=${W128}:${H}:0:0" "pad=${W128}:${H32}:0:0"; do
      tag=$(echo $pad | tr ':=' '__')
      run B-$c-$tag $SRC -vf "$pad,format=nv12" -c:v ${c}_v4l2m2m -b:v 8M $OUT/B.$tag.$c
      p=$(psnr $OUT/B.$tag.$c "$DUMP/$NAME.gray")
      res B $c-$pad "$(stat -c %s $OUT/B.$tag.$c 2>/dev/null)" "${p:-?}"
    done
  done
  echo "-- control: the UNPADDED take (reproduces the old failure; expected ~12 dB)"
  run B-ctrl $SRC -vf "format=nv12" -c:v hevc_v4l2m2m -b:v 8M $OUT/B.unpadded.hevc
  p=$(psnr $OUT/B.unpadded.hevc "$DUMP/$NAME.gray"); res B hevc-unpadded "$(stat -c %s $OUT/B.unpadded.hevc 2>/dev/null)" "${p:-?}"
fi

# best padding from B (default: width x128, height x32 = the iris alignment)
PAD="pad=${W128}:${H32}:0:0"
if [[ " $STEPS " == *" C "* ]]; then
  echo "== C: does anything control quality? same take at several bitrates, then qmin/qmax (Dec 16: qp14/20/26 gave identical size)"
  for c in h264 hevc; do
    for br in 1M 4M 16M 60M; do
      run C-$c-$br $SRC -vf "$PAD,format=nv12" -c:v ${c}_v4l2m2m -b:v $br $OUT/C.$br.$c
      p=$(psnr $OUT/C.$br.$c "$DUMP/$NAME.gray"); res C $c-b$br "$(stat -c %s $OUT/C.$br.$c 2>/dev/null)" "${p:-?}"
    done
    for q in 16 28 40; do
      run C-$c-q$q $SRC -vf "$PAD,format=nv12" -c:v ${c}_v4l2m2m -b:v 60M -qmin $q -qmax $q $OUT/C.q$q.$c
      p=$(psnr $OUT/C.q$q.$c "$DUMP/$NAME.gray"); res C $c-qp$q "$(stat -c %s $OUT/C.q$q.$c 2>/dev/null)" "${p:-?}"
    done
  done
fi

if [[ " $STEPS " == *" D "* ]]; then
  echo "== D: cost of a whole take (all frames) at the chosen setting: CPU, fps, size. Set BR=... CODEC=h264|hevc (default hevc 16M)"
  FRAMES=$N; CODEC=${CODEC:-hevc}; BR=${BR:-16M}; TMO=${TMO_D:-300}
  run D $SRC -vf "$PAD,format=nv12" -c:v ${CODEC}_v4l2m2m -b:v $BR $OUT/D.$CODEC
  res D $CODEC-$BR "$(stat -c %s $OUT/D.$CODEC 2>/dev/null)" "$(psnr $OUT/D.$CODEC "$DUMP/$NAME.gray")"
  echo "   raw size: $(( W * H * N )) bytes"
fi

if [[ " $STEPS " == *" E "* ]]; then
  echo "== E: GStreamer v4l2h265enc/v4l2h264enc with explicit rate control (ffmpeg cannot set bitrate_mode). Needs the names from probe.sh -L."
  ffmpeg -hide_banner -nostdin -y $SRC -vf "$PAD,format=nv12" -f rawvideo $OUT/E.nv12 2>/dev/null
  for enc in v4l2h264enc v4l2h265enc; do
    for ctl in "video_bitrate_mode=1,video_bitrate=8000000" "video_bitrate_mode=0,video_bitrate=8000000" "video_bitrate_mode=2"; do
      f=$OUT/E.$enc.$(echo $ctl | tr -c 'a-z0-9\n' _)
      t0=$(date +%s.%N)
      timeout -s KILL $TMO nice -n 19 gst-launch-1.0 -q filesrc location=$OUT/E.nv12 ! rawvideoparse format=nv12 width=${W128} height=${H32} framerate=30/1 ! \
        $enc extra-controls="controls,$ctl" ! filesink location=$f 2>&1 | tail -2
      echo "RESULT E $enc $ctl size=$(stat -c %s $f 2>/dev/null) secs=$(awk -v a=$t0 -v b=$(date +%s.%N) 'BEGIN{printf "%.1f", b-a}')"
    done
  done
fi
if [[ " $STEPS " == *" F "* ]]; then
  echo "== F: ENCODER-ONLY cost. The padded NV12 file is made first (not counted); then the hardware encoder reads it as is, with no pad/convert in ffmpeg"
  FRAMES=$N; CODEC=${CODEC:-h264}; BR=${BR:-16M}
  ffmpeg -hide_banner -nostdin -y -f rawvideo -pix_fmt gray -s ${W}x${H} -r 30 -i $DUMP/$NAME.gray -vf "pad=${W128}:${H32}:0:0,format=nv12" -f rawvideo $OUT/F.nv12 2>/dev/null
  run F -f rawvideo -pix_fmt nv12 -s ${W128}x${H32} -r 30 -i $OUT/F.nv12 -c:v ${CODEC}_v4l2m2m -b:v $BR $OUT/F.$CODEC
  res F $CODEC-$BR "$(stat -c %s $OUT/F.$CODEC 2>/dev/null)" "$(psnr $OUT/F.$CODEC "$DUMP/$NAME.gray")"
  echo "   (compare cpu with D: the difference is ffmpeg's pad+convert, not the encoder)"
fi
echo HWTEST-DONE
