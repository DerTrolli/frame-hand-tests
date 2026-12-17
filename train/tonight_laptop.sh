#!/usr/bin/env bash
# Laptop part of tonight's chain (CPU only; nice 10, 4 threads, ~/lab). Raw against AV1 crf25 (the headset default)
# on today's sessions, no teacher needed:  codec_test.py agree.
#   inputs (put there by the coordinator, in this order):
#     ~/lab/agree/raw/<session>/...       today's sessions, raw (copy of the PC folders; ask before more than ~30 GB)
#     ~/lab/agree/model.pt                best.pt of r3_all (PC, when finished) or r2_all
#   start once:  cd ~/lab/frame-hand-tests/train && setsid nohup bash tonight_laptop.sh > ~/lab/agree/run.log 2>&1 < /dev/null &
# Safe to start again: finished takes are skipped by encode_session.py, finished sessions by their json.
set -u
L=${L:-$HOME/lab/agree}
PY=${PY:-python3}
CODEC=${CODEC:-av1_crf25}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$L/out"
say() { echo "$(date '+%m-%d %H:%M') $*" | tee -a "$L/progress.txt"; }
free_gb() { df -BG --output=avail "$L" | tail -1 | tr -dc 0-9; }
while [ ! -s "$L/model.pt" ]; do sleep 120; done
for sdir in "$L"/raw/*/; do
    s=$(basename "$sdir")
    [ -f "$L/out/$s.json" ] && { say "skip $s"; continue; }
    [ "$(free_gb)" -ge 100 ] || { say "STOP: less than 100 GB free"; exit 3; }
    # compressed files are added beside the raw ones (--keep-raw), so raw root and compressed root are the same folder
    say "encode $s"
    nice -n 10 "$PY" "$HERE/../recorder/encode_session.py" "$L/raw/$s" --codec "$CODEC" --threads 4 --keep-raw \
        > "$L/out/$s.encode.log" 2>&1 || { say "FAILED encode $s (see $s.encode.log)"; continue; }
    say "agree $s"
    nice -n 10 "$PY" "$HERE/codec_test.py" agree "$L/raw" "$L/raw" --sessions "$s" --model "$L/model.pt" \
        --out-json "$L/out/$s.json" --threads 4 > "$L/out/$s.agree.log" 2>&1 \
        && say "done $s: $(tail -1 "$L/out/$s.agree.log" | cut -c1-160)" || say "FAILED agree $s"
done
say "laptop agree finished: results $L/out/*.json"
