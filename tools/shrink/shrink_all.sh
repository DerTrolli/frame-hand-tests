#!/bin/bash
# Bulk conversion on the laptop: every session of copy_list.txt from the verified copy into a NEW folder.
# Resumable (finished takes are skipped), nice 10, JOBS sessions at a time. Never writes to data/ (the raw copy).
# usage: JOBS=2 CODEC=hevc_sw_crf22 ./shrink_all.sh      log: ~/lab/shrink/shrink_all.log, per-session logs in logs/
set -u
cd ~/lab/shrink
CODEC=${CODEC:-hevc_sw_crf22}; JOBS=${JOBS:-2}; THREADS=${THREADS:-2}
PY=${PY:-$HOME/lab/finger/w/bin/python}
SRC=~/lab/shrink/data/recordings; OUT=~/lab/shrink/compressed/$CODEC/recordings
NASD="/mnt/nas/trolli/Handtracking Data"; LABELS="$NASD/labels"
# KEEP_FINGER_FRAMES=1 also keeps every frame named in finger-labels/ (about one row per frame in places: that would keep nearly
# all frames). Default OFF: only labels/ names extra frames. Trolli decides after shrink_label_loss.py shows the numbers.
FLABELS=""; [ "${KEEP_FINGER_FRAMES:-0}" = 1 ] && FLABELS="$NASD/finger-labels"
[ -d "$LABELS" ] || { echo "ABORT: labels folder missing"; exit 2; }
mkdir -p "$OUT" logs
[ -s copy_list.txt ] || { echo "no copy_list.txt"; exit 2; }
grep -qE '_bench[a-z0-9]*(_|/|$)' copy_list.txt && { echo "ABORT: a bench session is in copy_list.txt"; exit 2; }
one() {
  S="$1"; L="logs/$(echo "$S" | tr '/' '_').log"
  nice -n 10 "$PY" -I code/train/shrink_session.py "$SRC/$S" "$OUT/$S" --codec "$CODEC" --labels "$LABELS" ${FLABELS:+"$FLABELS"} --threads "$THREADS" > "$L" 2>&1
  echo "$S rc=$? ok=$(grep -c ': ok$' "$L") skipped=$(grep -c ': skip$' "$L") failed=$(grep -c '^FAILED' "$L")"
}
export -f one; export SRC OUT LABELS FLABELS CODEC THREADS PY
echo "START $(date -Is) codec=$CODEC jobs=$JOBS sessions=$(wc -l < copy_list.txt)"
xargs -a copy_list.txt -d '\n' -P "$JOBS" -I{} bash -c 'one "$@"' _ {}
echo "END $(date -Is)"
M=$(find "$OUT" -name manifest.jsonl | wc -l)
cat $(find "$OUT" -name manifest.jsonl) | "$PY" -I -c '
import sys,json
r=[json.loads(l) for l in sys.stdin]
print("camera-tracks:",len(r),"source bytes:",sum(x["source_bytes"] for x in r),"out bytes:",sum(x["out_bytes"] for x in r),
 "frames:",sum(x["frames"] for x in r),"kept:",sum(x["kept"] for x in r),"labelled_not_picked:",sum(x["labelled_not_picked"] for x in r),
 "psnr_min:",min(x["psnr_min"] for x in r))'
echo "failed lines: $(grep -h '^FAILED' logs/*.log | wc -l)"
