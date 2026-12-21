#!/bin/bash
# Software x265 medium crf22 (the archive codec) vs RAW, finger labels, ON THE LAB LAPTOP, both arms labelled there (one machine).
# Rules: only ~/lab, nice 10, <= 24 GB RAM. NAS and the recordings are read-only here. Resumable: every step skips finished work.
# Usage (on the lab):  TAKES="<session>/<take> <session>/<take> <session>/<take>" bash RUN-LAPTOP-X265.sh <step>
#   steps: check | prep | label-raw | label-x265 | compare | progress
# Same pictures as the PC runs: every 3rd picture of the whole take (EVERY=3, MAX=0). Only those frames' boxes are labelled (3x less work).
set -euo pipefail
H=$(cd "$(dirname "$0")" && pwd)
NASL="/mnt/nas/trolli/Handtracking Data"; REC="$NASL/recordings"; [ -d "$HOME/lab/shrink/data/recordings" ] && REC2="$HOME/lab/shrink/data/recordings" || REC2=""
FL="$NASL/finger-labels"; BOXSRC="$FL/boxes/canon"
W=${W:-$HOME/lab/hevc-x265}; EVERY=${EVERY:-3}; MAX=${MAX:-0}; NODE=${NODE:-0}
PY=${PY:-$HOME/lab/finger/w/bin/python}; WT=${WT:-$HOME/lab/finger/fht/train}; WIL=${WIL:-$HOME/lab/finger/WiLoR}
ONNX="$FL/rtmpose-m-hand5.onnx"; EXC="$FL/exclude.reviewed.json"
takedir() { for r in "$REC2" "$REC"; do [ -n "$r" ] || continue; d=$(ls -d "$r"/*/$1 "$r"/$1 2>/dev/null | head -1 || true); [ -n "$d" ] && { echo "$d"; return; }; done; }
die() { echo "STOP: $*"; exit 2; }
case "$1" in
check)
  command -v ffmpeg >/dev/null || die "no ffmpeg"; [[ "$(ffmpeg -hide_banner -encoders 2>/dev/null)" == *libx265* ]] || die "ffmpeg has no libx265"
  [ -x "$PY" ] || die "no python at $PY"; "$PY" -c "import numpy" || die "no numpy in $PY"
  [ -f "$WT/wilor_label.py" ] || die "no $WT/wilor_label.py (the fht clone on the lab is missing or too old; need the PR 53 branch claude/project-thread-ahmkdy or newer)"
  grep -q -- "--order" "$WT/wilor_label.py" || die "$WT/wilor_label.py is too old for --claims/--exclude options; update it from PR 53"
  [ -d "$WIL" ] || die "no WiLoR folder $WIL"; [ -f "$ONNX" ] || die "no rtmpose onnx $ONNX"; [ -f "$EXC" ] || die "no exclude file $EXC"
  for st in $TAKES; do S=${st%/*}; T=${st#*/}
    [ -n "$(takedir $S)" ] || die "session $S not found in $REC${REC2:+ or $REC2}"
    [ -f "$(takedir $S)/$T/frames.csv" ] || die "take $S/$T has no frames.csv"
    [ -f "$BOXSRC/$S/$T.jsonl" ] || die "no canonical boxes $BOXSRC/$S/$T.jsonl (the PC's box files are not on the NAS for this take); run 'prep' on the PC (LABEL-RUN.sh prep) or copy them"
    echo "ok $S/$T  boxes=$(wc -l < "$BOXSRC/$S/$T.jsonl") rows"; done
  free -g | head -2; nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv,noheader 2>/dev/null || true; echo CHECK-OK ;;
prep)
  for st in $TAKES; do S=${st%/*}; T=${st#*/}; SD=$(takedir $S); [ -n "$SD" ] || die "session $S not found"
    mkdir -p $W/boxes/$S $W/raw/$S $W/x265/$S
    "$PY" -I - "$BOXSRC/$S/$T.jsonl" $W/boxes/$S/$T.jsonl $EVERY $MAX <<'PYEOF'
import json, sys
src, dst, every, mx = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
n = k = 0
with open(src) as f, open(dst, "w") as o:
    for line in f:
        r = json.loads(line); n += 1
        if r["frame"] % every == 0 and (mx == 0 or r["frame"] < every * mx):
            o.write(line); k += 1
print(f"boxes {src.split('/')[-1]}: kept {k} of {n} rows (frame % {every} == 0)")
PYEOF
    [ -e $W/raw/$S/$T ] || cp -rs "$SD/$T" $W/raw/$S/$T                                  # symlinks: nothing is copied, nothing can be changed
    nice -n 10 "$PY" -I $H/hevc_arms.py enc "$SD/$T" --node $NODE --every $EVERY --max $MAX --codec x265 --crf 22 --stream $W/x265_stream/$T.mkv
    nice -n 10 "$PY" -I $H/hevc_arms.py build "$SD/$T" --node $NODE --every $EVERY --max $MAX --stream $W/x265_stream/$T.mkv --kind gray --arm-dir $W/x265/$S/$T
    "$PY" -I $H/hevc_arms.py check $W/x265/$S/$T --node $NODE; done; du -shL $W/x265 ;;
label-raw|label-x265)
  arm=${1#label-}; cd "$WIL"; mkdir -p $W/claims-$arm
  echo "labelling $arm: $(date)  (resumable: finished takes are skipped; progress: $W/label-$arm.log)"
  PYTHONPATH=$PWD PYOPENGL_PLATFORM=egl nice -n 10 "$PY" $WT/wilor_label.py $W/$arm --boxes $W/boxes --out $W/out-$arm --claims $W/claims-$arm \
    --rtmpose "$ONNX" --per-take 2000 --exclude "$EXC" >> $W/label-$arm.log 2>&1 &
  echo "started pid $!  (stop it by this PID only: kill <pid>)" ;;
progress) for a in raw x265; do echo "$a: done takes $(ls $W/claims-$a/*.done 2>/dev/null | wc -l)  rows $(cat $W/out-$a/*/*.jsonl 2>/dev/null | wc -l)"; tail -2 $W/label-$a.log 2>/dev/null; done ;;
compare) "$PY" -I $H/hevc_arms.py compare $W/out-raw $W/out-x265 --every $EVERY --max $MAX --train-dir $H | tee $W/result-x265_crf22.txt ;;
esac
