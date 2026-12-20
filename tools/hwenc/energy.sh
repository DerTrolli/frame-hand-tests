#!/bin/bash
# Trolli Tools: energy comparison, software vs hardware encode of the SAME clip. Headset on the desk, awake, NOT worn, ideally on battery.
#   cd ~/codec-test && bash energy.sh [PAD_SETTING]       needs dump1/ (as hwtest.sh); run hwtest.sh B first and pick the passing HW setting
# Phases (each logged by powerlog.sh): idle 45 s, sw (svtav1 preset 10 crf 35 lp2, the current guest setting) ~60 s, rest 40 s,
# hw (HW_CODEC at HW_BR, padded x128/x32) ~60 s, rest 40 s, idle 45 s. The clip is looped for a fixed time so every phase is
# steady state. Output: energy-out/power.csv and the summary lines "SUMMARY phase W cpu% fps J/frame net_mW_over_idle".
set -u
HW_CODEC=${HW_CODEC:-h264}; HW_BR=${HW_BR:-16M}; PH=${PH:-60}; DUMP=${DUMP:-dump1}; OUT=${OUT:-energy-out}
mkdir -p $OUT; CSV=$OUT/power.csv; : > $CSV
IFS=$'\t' read -r NAME W H N < $DUMP/list.tsv
W128=$(( (W+127)/128*128 )); H32=$(( (H+31)/32*32 )); HERE=$(dirname "$(readlink -f "$0")")
ST=$(cat /sys/class/power_supply/*/status 2>/dev/null | tr '\n' ' '); echo "supply status: $ST"
case "$ST" in *Charging*|*Full*) echo "WARNING: on charger: battery watts hide the load; unplug the USB-C cable for the power numbers (CPU% and fps are still valid)";; esac
SRC="-stream_loop -1 -f rawvideo -pix_fmt gray -s ${W}x${H} -r 30 -i $DUMP/$NAME.gray -t $PH"
phase() { # name, seconds of logging, then optional ffmpeg args
  local name=$1 secs=$2; shift 2
  bash $HERE/powerlog.sh $CSV $name $secs 2>/dev/null & local lp=$!
  if [ $# -gt 0 ]; then
    timeout -s KILL $((PH+30)) nice -n 19 ffmpeg -hide_banner -nostdin -benchmark -y "$@" 2>&1 | grep -E 'frame=|bench: utime' | tail -2 > $OUT/$name.log
  fi
  wait $lp
}
echo "== idle (baseline)";  phase idle1 45
echo "== software AV1";     phase sw $((PH+5)) $SRC -vf "format=yuv420p" -c:v libsvtav1 -preset 10 -crf 35 -svtav1-params lp=2 -f null -
echo "== rest";             phase rest1 40
echo "== hardware $HW_CODEC"; phase hw $((PH+5)) $SRC -vf "pad=${W128}:${H32}:0:0,format=nv12" -c:v ${HW_CODEC}_v4l2m2m -b:v $HW_BR -f null -
echo "== rest";             phase rest2 40
echo "== idle (baseline)";  phase idle2 45
python3 - "$CSV" "$OUT" <<'PY'
import csv, re, sys
rows = list(csv.DictReader(open(sys.argv[1]))); out = sys.argv[2]
def stat(ph, skip=8):
    r = [x for x in rows if x["phase"] == ph][skip:]            # skip ramp-up
    if not r: return None
    f = lambda k: sum(float(x[k]) for x in r) / len(r)
    return f("power_w"), f("cpu_pct"), f("temp_c"), len(r), {x["status"] for x in r}
def fps(ph):
    try:
        t = open(f"{out}/{ph}.log").read(); m = re.findall(r"frame=\s*(\d+)\s+fps=\s*([\d.]+)", t)
        return float(m[-1][1]) if m else 0.0
    except OSError: return 0.0
idle = [s for s in (stat("idle1"), stat("idle2")) if s]
base = sum(s[0] for s in idle) / len(idle) if idle else 0
print(f"baseline idle: {base:.2f} W")
for ph in ("idle1", "sw", "hw", "idle2"):
    s = stat(ph)
    if not s: continue
    w, c, t, n, st = s; fp = fps(ph) if ph in ("sw", "hw") else 0
    jf = f"{w/fp:.3f}" if fp else "-"; net = f"{(w-base)*1000:.0f}" if base else "-"
    print(f"SUMMARY {ph} {w:.2f}W cpu={c:.0f}% temp={t:.0f}C fps={fp:.0f} J/frame={jf} net_over_idle={net}mW samples={n} status={'/'.join(sorted(st))}")
print("Note: fps for hw/sw is the encoder speed while looping; J/frame = absolute watts / fps. Compare NET watts per fps for the fair figure.")
PY
echo ENERGY-DONE
