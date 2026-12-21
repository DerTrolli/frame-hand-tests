#!/bin/bash
# Finger labels on raw vs FFV1 vs AV1 crf25, plus finder "every 3rd picture" retrain. PC only, one GPU job at a time, nice 19.
# Plan + decision rule: frame-hand-tests docs/FINGER-COMPRESSION-TEST.md (PR 53, branch claude/project-thread-ahmkdy). NOTHING is deleted or
# modified outside ~/finger/codec-test (copies only). Usage:  bash RUN-PC.sh <step>      steps: 0 pull | 1 pick | 2 copy+encode | 3 label | 4 compare
set -euo pipefail
NAS=/mnt/nas/Trolli; [ -d "$NAS" ] || NAS=/var/mnt/nas/Trolli
F="$NAS/Handtracking Data/finger-labels"; REC="$NAS/Handtracking Data/recordings"
WT=/var/home/trolli/wt-ftest        # clone of branch claude/project-thread-ahmkdy (has finger_codec_compare.py, wilor_label.py)
PYBIN=${PYBIN:-$HOME/finger/w/bin/python}   # WiLoR interpreter; ~/finger/w/bin/python is a symlink into the handtrain distrobox: it only resolves INSIDE the box (run step 3 via `distrobox enter handtrain -- ...`). Override: PYBIN=/path/to/python bash RUN-PC.sh 3
PY=${PY:-python3}   # needs numpy: use PY=$HOME/handtrain/venv/bin/python on the PC
W=~/finger/codec-test; ONNX="$F/rtmpose-m-hand5.onnx"
case "$1" in
0) git -C /var/home/trolli/wt-finger fetch -q origin claude/project-thread-ahmkdy
   [ -d $WT ] || git -C /var/home/trolli/wt-finger worktree add $WT origin/claude/project-thread-ahmkdy
   git -C $WT log --oneline | head -2; ls $WT/train/finger_codec_compare.py ;;
1) # Which sessions still have RAW frames (cam*.raw or cam*.raw.z)? Only those can be the reference. Want: g5 turned (lap), g3 crossed, g17 fast, one dark, one sitting.
   for s in "$REC"/*/*g5*turned* "$REC"/*/*g3* "$REC"/*/*g17* "$REC"/*/*dark* "$REC"/*/*sitting*; do [ -d "$s" ] || continue
     echo "$(basename "$s")  raw-takes=$(find "$s" -name 'cam*.raw*' | wc -l)  compressed-takes=$(find "$s" -name compressed.json | wc -l)  size=$(du -sh "$s" | cut -f1)"; done ;;
2) # SESSIONS="name1 name2 .." (from step 1, raw-takes>0), N=6 takes per session (the first N takes that have a canon box file)
   mkdir -p $W/boxes
   for S in $SESSIONS; do
     mkdir -p $W/boxes/$S; SD=$(ls -d "$REC"/*/$S "$REC"/$S 2>/dev/null | head -1)   # NAS layout recordings/<day>/<session>
     ls "$F/boxes/canon/$S"/*.jsonl | grep -v rejected_ | head -${N:-6} | while IFS= read -r b; do
       t=$(basename "$b" .jsonl); cp "$b" $W/boxes/$S/
       for arm in raw ffv1 av1_crf25; do mkdir -p $W/$arm/$S; cp -r "$SD/$t" $W/$arm/$S/$t; done   # take dir = frames.csv + cam files
     done
     # encode_session removes the raw files of ITS COPY after a verified encode, which is what makes Clip read the compressed file
     for c in ffv1 av1_crf25; do nice -n 19 python3 $WT/recorder/encode_session.py $W/$c/$S --codec $c --threads 4 2>&1 | tee -a $W/encode-$c.log | tail -3; done
   done ;;
3) # ffmpeg is NOT in the handtrain box: put a shim on PATH (exec distrobox-host-exec /usr/bin/ffmpeg "$@") or the compressed arms skip every take
   command -v ffmpeg >/dev/null || { echo "no ffmpeg on PATH: add the host shim first"; exit 2; }
   [ -x "$PYBIN" ] || { echo "no interpreter at $PYBIN (set PYBIN=)"; exit 2; }
   # GPU job: label each arm with the SAME boxes; own claims/out dirs. ~minutes.
   cd ~/finger/WiLoR
   for arm in raw ffv1 av1_crf25; do
     rm -rf $W/claims-$arm; mkdir -p $W/claims-$arm
     PYTHONPATH=$PWD PYOPENGL_PLATFORM=egl nice -n 19 "$PYBIN" $WT/train/wilor_label.py $W/$arm --boxes $W/boxes \
       --out $W/out-$arm --claims $W/claims-$arm --rtmpose "$ONNX" --per-take 400 --exclude "$F/exclude.reviewed.json" 2>&1 | tee -a $W/label-$arm.log | tail -3
   done ;;
5) # lossless check: FFV1 decode must equal raw byte for byte (one take per session, run where ffmpeg is on PATH)
   cd $WT/train; for S in $SESSIONS; do t=$(ls $W/ffv1/$S | head -1); SD=$(ls -d "$REC"/*/$S | head -1)
     echo "$S/$t"; "$PY" -I check_lossless.py "$SD/$t" $W/ffv1/$S/$t; done ;;
4) cd $WT/train
   for arm in ffv1 av1_crf25; do echo "== $arm vs raw"; "$PY" finger_codec_compare.py $W/out-raw $W/out-$arm --by-session --json $W/result-$arm.json | tee $W/result-$arm.txt; done
   # per session: rerun the compare with a one-session folder if a session class looks different (python3 -c in finger_codec_compare.load takes any out dir)
   echo "sizes:"; for arm in raw ffv1 av1_crf25; do echo "$arm $(du -sh $W/$arm | cut -f1)"; done
   mkdir -p /var/home/trolli/finger/codec-test/send; cp $W/result-*.json $W/result-*.txt $W/encode-*.log /var/home/trolli/finger/codec-test/send/ ;;
esac
