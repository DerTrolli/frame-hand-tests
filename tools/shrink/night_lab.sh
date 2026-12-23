#!/bin/bash
# LAPTOP chain, starts by itself: waits for the conversion to end, gates on its result, builds the twin shards, then writes twin/DONE.
# usage: cd ~/lab/shrink && nohup ./night_lab.sh > night_lab.log 2>&1 &     status lines: chain_lab.status
set -u
cd ~/lab/shrink; mkdir -p tmp; export CODEC_TMP=~/lab/shrink/tmp   # decode temp files on disk, not /tmp
PY=${PY:-$HOME/lab/finger/w/bin/python}; T=code_check/train/twin_shards.py; A=${A:-compressed/hevc_sw_crf22/recordings}
NAS="/mnt/nas/trolli/Handtracking Data"; ST=chain_lab.status
say() { echo "$(date -Is) $*" | tee -a "$ST"; }
stop() { say "STOP: $*"; exit 1; }
if [ "${SKIP_CONV_WAIT:-0}" != 1 ]; then
  say "waiting for shrink_all.sh to finish"
  until grep -q '^failed lines:' shrink_all.log 2>/dev/null; do sleep 120; done
  [ "$(grep '^failed lines:' shrink_all.log | tail -1)" = "failed lines: 0" ] || stop "conversion reports failures (see shrink_all.log)"
  pgrep -f shrink_session.py > /dev/null && stop "shrink_session.py still running"
  say "conversion finished, no failures"
fi
$PY -I code_check/train/shrink_label_loss.py $A "$NAS/labels" --raw data/recordings --fail-on-loss > label_loss_labels.txt 2>&1 || stop "label rows lose their picture in labels/ (label_loss_labels.txt)"
$PY -I code_check/train/shrink_label_loss.py $A "$NAS/finger-labels" --raw data/recordings > label_loss_finger.txt 2>&1   # report only, Trolli decides
say "label loss: labels/ 0 rows; finger-labels: $(grep -h 'LOSE' label_loss_finger.txt | head -1)"
git -C code_check pull -q || stop "git pull failed"
mkdir -p shots_flat; for d in data/recordings/*/*/; do ln -sfn "$PWD/$d" shots_flat/$(basename "$d"); done
left=0
for N in r3 r4a r4b; do
  say "building twin $N"
  nice -n 10 $PY $T build shards/hand-shards-$N --every 3 --shots shots_flat --archive $A --out twin/hand-shards-$N --rawview view/hand-shards-$N > twin_$N.log 2>&1
  rc=$?; [ $rc -le 1 ] || stop "twin build $N failed rc=$rc (twin_$N.log)"
  l=$(grep -c ': LEFT OUT' twin_$N.log); left=$((left + l)); say "twin $N rc=$rc: $(tail -1 twin_$N.log | head -c 200); left-out takes $l"
done
echo "left_out_takes=$left" > twin/DONE; say "DONE left_out_takes=$left"
