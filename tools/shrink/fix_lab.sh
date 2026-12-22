#!/bin/bash
# LAPTOP, self-starting: the archive lacks frames the training shards use (their box files were made at other strides and exist only on the PC).
# 1 write label files from the shards  2 find the takes that lack frames  3 TEST on one take  4 reconvert those takes into a NEW folder
# 5 merge by hardlinks into a final tree  6 gates (loss counter, independent check)  7 build the twins (night_lab.sh) -> twin/DONE
# usage: cd ~/lab/shrink && nohup env JOBS=4 ./fix_lab.sh > fix_lab.log 2>&1 &       status: chain_fix.status
set -u
cd ~/lab/shrink; mkdir -p tmp; export CODEC_TMP=~/lab/shrink/tmp   # decode temp files on disk, not /tmp
PY=${PY:-$HOME/lab/finger/w/bin/python}; C=code_check/train; I=code_check/tools/shrink/independent_check.py
CODEC=hevc_sw_crf22; JOBS=${JOBS:-4}; TEST_PAT=${TEST_PAT:-200618.*both_sweep_backs}
V1=compressed/$CODEC/recordings; V2=compressed/${CODEC}_v2/recordings; FIN=compressed/${CODEC}_final/recordings
NAS="/mnt/nas/trolli/Handtracking Data"; ST=chain_fix.status
say() { echo "$(date -Is) $*" | tee -a "$ST"; }
stop() { say "STOP: $*"; exit 1; }
git -C code_check pull -q || stop "git pull"
pgrep -f shrink_session.py > /dev/null && stop "a conversion is still running"
rm -rf labels_shards; $PY -I $C/shard_labels.py shards/hand-shards-r3 shards/hand-shards-r4a shards/hand-shards-r4b --every 3 --out labels_shards | tee -a "$ST"
$PY -I $C/shrink_label_loss.py $V1 labels_shards --raw data/recordings --takes-file redo_takes.txt > loss_before.txt 2>&1; head -8 loss_before.txt | tee -a "$ST"
[ -s redo_takes.txt ] || stop "no takes lack frames (unexpected after the twin build said otherwise): see loss_before.txt"
say "takes to redo: $(wc -l < redo_takes.txt) of $(find "$V1" -name compressed.json | wc -l)"
redo() {   # redo <place/session/take rel path>
  local rel="$1" ps take; ps=$(echo "$rel" | cut -d/ -f1,2); take=$(echo "$rel" | cut -d/ -f3-)
  while [ "$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)" -lt 6 ]; do sleep 30; done      # memory floor: 6 GB available
  nice -n 10 $PY -I $C/shrink_session.py data/recordings/$ps compressed/${CODEC}_v2/recordings/$ps --codec $CODEC \
    --labels "$NAS/labels" labels_shards --only "$take" --threads 2 > "logs/fix_$(echo "$rel" | tr / _).log" 2>&1
  echo "$rel rc=$? $(grep -cE ': (ok|skip)$' "logs/fix_$(echo "$rel" | tr / _).log") done (ok or already finished), $(grep -c '^FAILED' "logs/fix_$(echo "$rel" | tr / _).log") failed"
}
mkdir -p logs
# 3: test on one failing take first
T1=$(grep -m1 -E "$TEST_PAT" redo_takes.txt) || stop "test take $TEST_PAT is not among the takes to redo"
say "TEST take $T1"; redo "$T1" | tee -a "$ST"
PS=$(echo "$T1" | cut -d/ -f1,2); TK=$(echo "$T1" | cut -d/ -f3-)
$PY -I $I data/recordings/$PS $V2/$PS --only "$TK" --full-sha --labels labels_shards "$NAS/labels" > test_check.txt 2>&1 || { tail -5 test_check.txt; stop "independent check failed on the test take"; }
$PY -I $C/shrink_label_loss.py $V2 labels_shards --raw data/recordings --fail-on-loss > test_loss.txt 2>&1 || { cat test_loss.txt; stop "test take still loses label frames"; }
say "TEST passed: $(tail -1 test_check.txt | head -c 150); $(head -1 test_loss.txt | head -c 200)"
# 4: the rest
export -f redo; export PY C NAS CODEC
say "reconverting with JOBS=$JOBS"
xargs -a redo_takes.txt -d '\n' -P "$JOBS" -I{} bash -c 'redo "$@"' _ {} > redo.log 2>&1
grep -h '^FAILED' logs/fix_*.log > /dev/null && stop "a reconversion failed (grep FAILED logs/fix_*.log)"
say "reconversion done: $(grep -c ' rc=0 ' redo.log) takes rc=0, $(grep -vc ' rc=0 ' redo.log) other"
# 5: merge by hardlinks (no extra space): V1 + V2 replacing the redone takes
rm -rf "$FIN"; mkdir -p "$(dirname $FIN)"; cp -al $V1 $FIN || stop "cp -al V1"
while read -r rel; do rm -rf "$FIN/$rel"; mkdir -p "$(dirname "$FIN/$rel")"; cp -al "$V2/$rel" "$FIN/$rel" || stop "merge $rel"; done < redo_takes.txt
say "final tree $FIN: $(find "$FIN" -name compressed.json | wc -l) takes (V1 had $(find "$V1" -name compressed.json | wc -l))"
# 5b: the hardlinked session manifest.jsonl files are V1's: rebuild them from each take's compressed.json (new files, V1 stays untouched)
$PY -I code_check/tools/shrink/rebuild_manifest.py $FIN || stop "rebuild_manifest"
# 6: gates on the final tree
$PY -I $C/shrink_label_loss.py $FIN labels_shards "$NAS/labels" --raw data/recordings --fail-on-loss > loss_final.txt 2>&1 || { head -12 loss_final.txt; stop "final tree still loses label frames"; }
$PY -I $C/shrink_label_loss.py $FIN "$NAS/finger-labels" --raw data/recordings > loss_final_finger.txt 2>&1
say "final label loss 0 (shards + labels/); finger-labels: $(grep -m1 LOSE loss_final_finger.txt | head -c 200)"
N=0; while read -r rel && [ $N -lt 3 ]; do ps=$(echo "$rel" | cut -d/ -f1,2); tk=$(echo "$rel" | cut -d/ -f3-)
  $PY -I $I data/recordings/$ps $FIN/$ps --only "$tk" --labels labels_shards "$NAS/labels" > check_fix_$N.txt 2>&1 || stop "independent check failed: check_fix_$N.txt"; N=$((N+1)); done < <(shuf -n 3 --random-source=<(yes) redo_takes.txt)
say "independent check passed on 3 redone takes"
# 7: twins from the final tree
A=$FIN SKIP_CONV_WAIT=1 ./night_lab.sh
