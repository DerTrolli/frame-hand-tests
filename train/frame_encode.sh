#!/bin/bash
# Encode the grey streams from `codec_test.py dump` ON THE FRAME, to measure its encoders' size, speed and CPU load.
#   bash frame_encode.sh DUMPDIR OUTROOT [settings...]
# Writes OUTROOT/<setting>/<stream>.mkv and OUTROOT/<setting>/times.tsv (stream, wall s, CPU s), then
# copy OUTROOT back to the PC and run `codec_test.py import OUTROOT/<setting> RUN --codec frame_<setting>`.
# Light: one ffmpeg at a time, nice 19, software encoders capped at 4 threads. Never while the headset is worn.
set -u
DUMP=$1; OUT=$2; shift 2
SETTINGS=${*:-hw_hevc_qp14 hw_hevc_qp20 hw_hevc_qp26 hw_h264_qp20 sw_av1_p10_crf30 sw_x265_ultrafast_crf16}

args() {   # setting -> ffmpeg output options
  case $1 in
    hw_hevc_qp*) q=${1#hw_hevc_qp}; echo "-vf format=nv12 -c:v hevc_v4l2m2m -qmin $q -qmax $q -b:v 200M -g 60" ;;
    hw_h264_qp*) q=${1#hw_h264_qp}; echo "-vf format=nv12 -c:v h264_v4l2m2m -qmin $q -qmax $q -b:v 200M -g 60" ;;
    sw_av1_p10_crf*) q=${1#sw_av1_p10_crf}; echo "-pix_fmt yuv420p -c:v libsvtav1 -preset 10 -crf $q -svtav1-params lp=4" ;;
    sw_x265_ultrafast_crf*) q=${1#sw_x265_ultrafast_crf}; echo "-pix_fmt gray -c:v libx265 -preset ultrafast -crf $q -x265-params pools=4:log-level=error" ;;
    *) echo "unknown setting $1" >&2; return 1 ;;
  esac
}

for s in $SETTINGS; do
  o=$(args "$s") || continue
  # hardware encoders give no codec header up front (no extradata), which Matroska needs: write the bare bitstream
  case $s in hw_hevc*) ext=hevc ;; hw_h264*) ext=h264 ;; *) ext=mkv ;; esac
  mkdir -p "$OUT/$s"
  : > "$OUT/$s/times.tsv"
  while IFS=$'\t' read -r name w h n; do
    [ -n "$name" ] || continue
    log=$(timeout -s KILL "${TMO:-300}" nice -n 19 ffmpeg -hide_banner -nostdin -benchmark -y -f rawvideo -pix_fmt gray -s "${w}x${h}" -r 30 \
          -i "$DUMP/$name.gray" $o "$OUT/$s/$name.$ext" 2>&1)
    rc=$?
    b=$(printf '%s\n' "$log" | grep -o 'utime=[0-9.]*s stime=[0-9.]*s rtime=[0-9.]*s' | tail -1)
    ut=$(echo "$b" | sed -E 's/utime=([0-9.]*)s.*/\1/'); st=$(echo "$b" | sed -E 's/.*stime=([0-9.]*)s.*/\1/')
    rt=$(echo "$b" | sed -E 's/.*rtime=([0-9.]*)s.*/\1/')
    if [ $rc -ne 0 ] || [ -z "$b" ]; then
      echo "$s $name: FAILED (exit $rc)"; printf '%s\n' "$log" | tail -5
      continue
    fi
    cpu=$(awk -v u="$ut" -v s="$st" 'BEGIN{print u+s}')
    printf '%s\t%s\t%s\n' "$name" "$rt" "$cpu" >> "$OUT/$s/times.tsv"
    sz=$(stat -c %s "$OUT/$s/$name.$ext")
    awk -v s="$s" -v nm="$name" -v n="$n" -v rt="$rt" -v cpu="$cpu" -v sz="$sz" -v raw="$((w * h * n))" \
      'BEGIN{printf "%s %s: %.1fx smaller, %.1f fps, %.0f%% of one core\n", s, nm, raw/sz, n/rt, 100*cpu/rt}'
  done < "$DUMP/list.tsv"
done
echo FRAME-ENCODE-DONE
