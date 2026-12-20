#!/bin/bash
# Trolli Tools: energy comparison, software vs hardware encode of the SAME clip (v2, Dec 20). Headset on the desk, awake, NOT worn, on battery.
#   cd ~/codec-test && bash energy.sh        needs dump1/ (as hwtest.sh). HW_CODEC / HW_BR as the passing setting from hwtest B.
# v1 bug fixed: the loop ended after ~9 s and the summary skipped exactly that window. Now each encode is timed by wall clock,
# its frames are counted from ffmpeg's own log, and the energy is the integral of (battery watts - idle baseline) over that window.
# Hardware reads a ready-made padded NV12 file (encoder-only cost); software reads the grey file (it must convert, as the app would).
# CPU: per-process utime+stime from ffmpeg -benchmark (the system-wide column is dominated by SteamVR, ~15 % idle).
set -u
HW_CODEC=${HW_CODEC:-h264}; HW_BR=${HW_BR:-16M}; LOOPS_SW=${LOOPS_SW:-40}; LOOPS_HW=${LOOPS_HW:-150}; DUMP=${DUMP:-dump1}; OUT=${OUT:-energy-out}
mkdir -p $OUT; CSV=$OUT/power.csv; : > $CSV; : > $OUT/windows.tsv
IFS=$'\t' read -r NAME W H N < $DUMP/list.tsv
W128=$(( (W+127)/128*128 )); H32=$(( (H+31)/32*32 )); HERE=$(dirname "$(readlink -f "$0")")
ST=$(cat /sys/class/power_supply/*/status 2>/dev/null | tr '\n' ' '); echo "supply status: $ST"
case "$ST" in *Charging*|*Full*) echo "WARNING: on charger: battery watts hide the load; unplug for the power numbers (CPU and fps stay valid)";; esac
nice -n 19 ffmpeg -hide_banner -nostdin -y -f rawvideo -pix_fmt gray -s ${W}x${H} -r 30 -i $DUMP/$NAME.gray -vf "pad=${W128}:${H32}:0:0,format=nv12" -f rawvideo $OUT/in.nv12 2>/dev/null
bash $HERE/powerlog.sh $CSV all 0 2>/dev/null & LP=$!      # one continuous log, phases found by timestamp
trap 'kill $LP 2>/dev/null' EXIT
sleep_log() { echo "== $1 ($2 s)"; sleep $2; }
enc() { # name, loops, ffmpeg args...
  local name=$1 loops=$2; shift 2
  local t0=$(date +%s.%N)
  timeout -s KILL 300 nice -n 19 ffmpeg -hide_banner -nostdin -benchmark -y -stream_loop $loops "$@" > $OUT/$name.log 2>&1
  local t1=$(date +%s.%N)
  local fr=$(tr '\r' '\n' < $OUT/$name.log | grep -o 'frame= *[0-9]*' | tail -1 | tr -dc 0-9)
  local b=$(grep -o 'utime=[0-9.]*s stime=[0-9.]*s rtime=[0-9.]*s' $OUT/$name.log | tail -1)
  local u=${b#utime=}; u=${u%%s*}; local s=${b#*stime=}; s=${s%%s*}
  printf '%s\t%s\t%s\t%s\t%s\n' $name $t0 $t1 "${fr:-0}" "$(awk -v u=${u:-0} -v s=${s:-0} 'BEGIN{print u+s}')" >> $OUT/windows.tsv
  echo "   $name: ${fr:-0} frames, wall $(awk -v a=$t0 -v b=$t1 'BEGIN{printf "%.1f",b-a}') s"
}
for i in 1; do
  sleep_log idle ${IDLE:-45}; B1=$(date +%s)
  echo "== software AV1";  enc sw $LOOPS_SW -f rawvideo -pix_fmt gray -s ${W}x${H} -r 30 -i $DUMP/$NAME.gray -vf format=yuv420p -c:v libsvtav1 -preset 10 -crf 35 -svtav1-params lp=2 -f null -
  sleep_log rest ${REST:-40}
  echo "== hardware $HW_CODEC (encoder only)"; enc hw $LOOPS_HW -f rawvideo -pix_fmt nv12 -s ${W128}x${H32} -r 30 -i $OUT/in.nv12 -c:v ${HW_CODEC}_v4l2m2m -b:v $HW_BR -f null -
  sleep_log rest ${REST:-40}; sleep_log idle ${IDLE:-45}
done
kill $LP 2>/dev/null; sleep 1
python3 - "$CSV" "$OUT/windows.tsv" <<'PY'
import csv, sys
rows = [(int(r["t"]), float(r["power_w"]), float(r["cpu_pct"]), r["status"]) for r in csv.DictReader(open(sys.argv[1]))]
wins = [l.split("\t") for l in open(sys.argv[2]).read().splitlines()]
inwin = lambda t: any(float(w[1]) - 1 <= t <= float(w[2]) + 1 for w in wins)
idle = [r for r in rows if not inwin(r[0]) and r[0] > rows[0][0] + 5]
# baseline = quiet seconds only: not within 10 s after an encode (settling)
quiet = [r for r in idle if not any(float(w[2]) < r[0] <= float(w[2]) + 10 for w in wins)]
base = sum(r[1] for r in quiet) / len(quiet); bcpu = sum(r[2] for r in quiet) / len(quiet)
print(f"baseline: {base:.2f} W, system CPU {bcpu:.0f} %, {len(quiet)} quiet samples, status {sorted({r[3] for r in quiet})}")
for name, t0, t1, fr, cpu in wins:
    t0, t1, fr, cpu = float(t0), float(t1), int(fr), float(cpu)
    s = [r for r in rows if t0 + 1 <= r[0] <= t1 - 1]
    if not s or not fr: print(f"SUMMARY {name}: no data (window {t1-t0:.1f}s, frames {fr})"); continue
    w = sum(r[1] for r in s) / len(s); wall = t1 - t0
    j = (w - base) * wall                                     # net joules over the window
    print(f"SUMMARY {name} frames={fr} wall={wall:.1f}s fps={fr/wall:.0f} watts={w:.2f} net_W={w-base:+.2f} net_J={j:.1f} "
          f"net_mJ_per_frame={1000*j/fr:.1f} process_cpu_s={cpu:.1f} cpu_ms_per_frame={1000*cpu/fr:.1f} samples={len(s)}")
print("A window under ~15 samples is noisy (battery watts jump +-1.5 W second to second): trust the ratio only if both windows are long.")
PY
echo ENERGY-DONE
