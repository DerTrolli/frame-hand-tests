#!/bin/bash
# HEVC (headset hardware) vs AV1 vs raw: finger shift + tier on the SAME pictures. PC only, copies only, one GPU job at a time, nice 19.
# Needs: tools/hwenc/hevc_take_test.py + hevc_arms.py, the PR 53 worktree (WT) for wilor_label.py / finger_codec_compare.py.
# Usage:  S=<session> T=<take> HW=<dir with the headset's *.hevc> bash RUN-PC-HEVC.sh <step>      steps: 1 sw | 2 build | 3 label | 4 compare
# Defaults: NODE=0 EVERY=3 MAX=150. Nothing is deleted or modified outside $W.
set -euo pipefail
NAS=/mnt/nas/Trolli; [ -d "$NAS" ] || NAS=/var/mnt/nas/Trolli
F="$NAS/Handtracking Data/finger-labels"; REC="$NAS/Handtracking Data/recordings"
WT=${WT:-/var/home/trolli/wt-ftest}; H=${H:-$(dirname "$0")}; W=${W:-$HOME/finger/hevc-test}
NODE=${NODE:-0}; EVERY=${EVERY:-3}; MAX=${MAX:-150}
PY=${PY:-$HOME/handtrain/venv/bin/python}; PYBIN=${PYBIN:-$HOME/finger/w/bin/python}; ONNX="$F/rtmpose-m-hand5.onnx"
SD=$(ls -d "$REC"/*/$S "$REC"/$S 2>/dev/null | head -1 || true); [ -n "$SD" ] || { echo "session $S not found under $REC"; exit 2; }; TK="$SD/$T"
ARMS="hevc_qp26 hevc_qp30 hevc_qp34 av1_crf25 av1_crf30 av1_crf35"
case "$1" in
1) mkdir -p $W; nice -n 19 "$PY" -I $H/hevc_arms.py sw "$TK" --node $NODE --every $EVERY --max $MAX --hevc-dir "$HW" --out $W/sw | tee $W/sw-table.txt ;;
2) mkdir -p $W/boxes/$S; cp "$F/boxes/canon/$S/$T.jsonl" $W/boxes/$S/
   mkdir -p $W/raw/$S; [ -e $W/raw/$S/$T ] || cp -r "$TK" $W/raw/$S/$T                       # reference = the original take, same boxes
   for q in 26 30 34; do nice -n 19 "$PY" -I $H/hevc_arms.py build "$TK" --node $NODE --every $EVERY --max $MAX --stream "$HW/qp$q.hevc" --kind hw --arm-dir $W/hevc_qp$q/$S/$T; done
   for c in 25 30 35; do nice -n 19 "$PY" -I $H/hevc_arms.py build "$TK" --node $NODE --every $EVERY --max $MAX --stream $W/sw/av1_crf$c.mkv --kind gray --arm-dir $W/av1_crf$c/$S/$T; done
   du -shL $W/*/$S | tee $W/arm-sizes.txt ;;
3) command -v ffmpeg >/dev/null || { echo "no ffmpeg on PATH (host shim)"; exit 2; }
   cd ~/finger/WiLoR
   for arm in raw $ARMS; do rm -rf $W/claims-$arm; mkdir -p $W/claims-$arm
     PYTHONPATH=$PWD PYOPENGL_PLATFORM=egl nice -n 19 "$PYBIN" $WT/train/wilor_label.py $W/$arm --boxes $W/boxes --out $W/out-$arm --claims $W/claims-$arm \
       --rtmpose "$ONNX" --per-take 2000 --exclude "$F/exclude.reviewed.json" 2>&1 | tee -a $W/label-$arm.log | tail -3; done ;;
4) for arm in $ARMS; do echo "== $arm vs raw (decoded frames only)"; "$PY" -I $H/hevc_arms.py compare $W/out-raw $W/out-$arm --every $EVERY --max $MAX --train-dir $WT/train | tee $W/result-$arm.txt; done ;;
esac
