#!/bin/bash
# HEVC (headset hardware) vs AV1 vs raw: finger shift + tier on the SAME pictures, several takes. PC only, copies only, GPU one job at a time, nice 19.
# Needs: tools/hwenc/hevc_take_test.py + hevc_arms.py next to this file, the PR 53 worktree (WT) for wilor_label.py / finger_codec_compare.py.
# Usage:  TAKES="sess1/take1 sess2/take2 ..." HWROOT=<dir with one sub-folder per take name holding the headset's qp*.hevc> bash RUN-PC-HEVC.sh <step>
#         steps: 1 sw | 2 build | 3 label | 4 compare      MAX=0 (default) = the whole take, EVERY=3, NODE=0
# The Frame step uses the same MAX (0 = whole take). Nothing is deleted or modified outside $W.
set -euo pipefail
NAS=/mnt/nas/Trolli; [ -d "$NAS" ] || NAS=/var/mnt/nas/Trolli
F="$NAS/Handtracking Data/finger-labels"; REC="$NAS/Handtracking Data/recordings"
WT=${WT:-/var/home/trolli/wt-ftest}; H=${H:-$(dirname "$0")}; W=${W:-$HOME/finger/hevc-test2}
NODE=${NODE:-0}; EVERY=${EVERY:-3}; MAX=${MAX:-0}
PY=${PY:-$HOME/handtrain/venv/bin/python}; PYBIN=${PYBIN:-$HOME/finger/w/bin/python}; ONNX="$F/rtmpose-m-hand5.onnx"
ARMS="hevc_qp26 hevc_qp30 hevc_qp34 av1_crf25 av1_crf30 av1_crf35"
takedir() { ls -d "$REC"/*/$1 "$REC"/$1 2>/dev/null | head -1 || true; }
case "$1" in
1) mkdir -p $W; for st in $TAKES; do S=${st%/*}; T=${st#*/}; SD=$(takedir $S); [ -n "$SD" ] || { echo "session $S not found under $REC"; exit 2; }
     nice -n 19 "$PY" -I $H/hevc_arms.py sw "$SD/$T" --node $NODE --every $EVERY --max $MAX --hevc-dir "$HWROOT/$T" --out $W/sw/$T | tee $W/sw-table-$T.txt; done ;;
2) for st in $TAKES; do S=${st%/*}; T=${st#*/}; SD=$(takedir $S); [ -n "$SD" ] || { echo "session $S not found"; exit 2; }; TK="$SD/$T"
     mkdir -p $W/boxes/$S; cp "$F/boxes/canon/$S/$T.jsonl" $W/boxes/$S/; mkdir -p $W/raw/$S; [ -e $W/raw/$S/$T ] || cp -r "$TK" $W/raw/$S/$T
     for q in 26 30 34; do nice -n 19 "$PY" -I $H/hevc_arms.py build "$TK" --node $NODE --every $EVERY --max $MAX --stream "$HWROOT/$T/qp$q.hevc" --kind hw --arm-dir $W/hevc_qp$q/$S/$T; done
     for c in 25 30 35; do nice -n 19 "$PY" -I $H/hevc_arms.py build "$TK" --node $NODE --every $EVERY --max $MAX --stream $W/sw/$T/av1_crf$c.mkv --kind gray --arm-dir $W/av1_crf$c/$S/$T; done
     echo "cam$NODE.raw sizes must be IDENTICAL in every arm (frames x w x h):"; ls -lL $W/*/$S/$T/cam$NODE.raw* | awk '{print $5, $9}'; done ;;
3) command -v ffmpeg >/dev/null || { echo "no ffmpeg on PATH (host shim)"; exit 2; }
   cd ~/finger/WiLoR
   for arm in raw $ARMS; do rm -rf $W/claims-$arm; mkdir -p $W/claims-$arm
     PYTHONPATH=$PWD PYOPENGL_PLATFORM=egl nice -n 19 "$PYBIN" $WT/train/wilor_label.py $W/$arm --boxes $W/boxes --out $W/out-$arm --claims $W/claims-$arm \
       --rtmpose "$ONNX" --per-take 2000 --exclude "$F/exclude.reviewed.json" 2>&1 | tee -a $W/label-$arm.log | tail -3; done ;;
4) for arm in $ARMS; do echo "== $arm vs raw (decoded frames only, all takes pooled)"; "$PY" -I $H/hevc_arms.py compare $W/out-raw $W/out-$arm --every $EVERY --max $MAX --train-dir $WT/train | tee $W/result-$arm.txt; done ;;
5) # archive-codec arm (decided Dec 21: software x265 medium crf22): encode + build next to the other arms, same takes, same boxes
   for st in $TAKES; do S=${st%/*}; T=${st#*/}; SD=$(takedir $S); [ -n "$SD" ] || { echo "session $S not found"; exit 2; }
     nice -n 19 "$PY" -I $H/hevc_arms.py enc "$SD/$T" --node $NODE --every $EVERY --max $MAX --codec x265 --crf 22 --stream $W/sw/$T/x265_crf22.mkv
     nice -n 19 "$PY" -I $H/hevc_arms.py build "$SD/$T" --node $NODE --every $EVERY --max $MAX --stream $W/sw/$T/x265_crf22.mkv --kind gray --arm-dir $W/sw_x265_m_crf22/$S/$T
     ls -lL $W/raw/$S/$T/cam$NODE.raw* $W/sw_x265_m_crf22/$S/$T/cam$NODE.raw* | awk '{print $5, $9}'; done ;;
6) command -v ffmpeg >/dev/null || { echo "no ffmpeg on PATH (host shim)"; exit 2; }
   arm=sw_x265_m_crf22; cd ~/finger/WiLoR; rm -rf $W/claims-$arm; mkdir -p $W/claims-$arm
   PYTHONPATH=$PWD PYOPENGL_PLATFORM=egl nice -n 19 "$PYBIN" $WT/train/wilor_label.py $W/$arm --boxes $W/boxes --out $W/out-$arm --claims $W/claims-$arm \
     --rtmpose "$ONNX" --per-take 2000 --exclude "$F/exclude.reviewed.json" 2>&1 | tee -a $W/label-$arm.log | tail -3 ;;
7) arm=sw_x265_m_crf22; echo "== $arm vs raw (decoded frames only, all takes pooled)"; "$PY" -I $H/hevc_arms.py compare $W/out-raw $W/out-$arm --every $EVERY --max $MAX --train-dir $WT/train | tee $W/result-$arm.txt ;;
esac
