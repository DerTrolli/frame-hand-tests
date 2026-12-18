#!/usr/bin/env bash
# Raw against AV1 (the headset default crf25) on a SAMPLE of takes: codec_test.py agree, no teacher needed.
# Quiet by design (Trolli: the laptop fans are loud): 2 threads, nice 10, a few takes per session, every Nth frame.
#   inputs:   $RAWROOT/<session>/...  (default ~/lab/agree/raw; on the PC: the hand-shots folder itself, read only)
#             $L/model.pt             best.pt of r3_all (or r2_all as stand-in)
#   env:      L=work folder (default ~/lab/agree)        RAWROOT=where the sessions are
#             SESSIONS="133811 174400 ..."  name texts of the sessions to do (default: every folder in RAWROOT)
#             TAKES="quick_palms_1 quick_backs_1 both_cross_right_first_1 both_lap_pinch"  take ids to keep per session
#                (a take folder is used when its name equals one of them; sample = at most MAXT per session, default 3)
#             EVERY=5  every Nth frame (agree --every)       THREADS=2        CODEC=av1_crf25
#   start:    cd train && setsid nohup bash tonight_laptop.sh > $L/run.log 2>&1 < /dev/null &
# Safe to start again: finished sessions (out/<s>.json) are skipped. Never writes into RAWROOT: takes are linked into
# $L/stage/<session>/ and the compressed files land there. Stops itself when under 100 GB are free.
set -u
L=${L:-$HOME/lab/agree}
RAWROOT=${RAWROOT:-$L/raw}
PY=${PY:-python3}
CODEC=${CODEC:-av1_crf25}
EVERY=${EVERY:-5}
THREADS=${THREADS:-2}
MAXT=${MAXT:-3}
TAKES=${TAKES:-"quick_palms_1 quick_backs_1 both_cross_right_first_1 both_cross_left_first_1 both_lap_pinch_1 both_lap_pinch none_look_1"}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$L/out" "$L/stage"
say() { echo "$(date '+%m-%d %H:%M') $*" | tee -a "$L/progress.txt"; }
free_gb() { df -BG --output=avail "$L" | tail -1 | tr -dc 0-9; }
while [ ! -s "$L/model.pt" ]; do sleep 120; done
if [ -n "${SESSIONS:-}" ]; then LIST=$SESSIONS; else LIST=$(ls "$RAWROOT"); fi
for want in $LIST; do
    for sdir in "$RAWROOT"/*"$want"*/; do
        [ -d "$sdir" ] || continue
        s=$(basename "$sdir")
        [ -f "$L/out/$s.json" ] && { say "skip $s"; continue; }
        [ "$(free_gb)" -ge "${MINFREE_GB:-100}" ] || { say "STOP: less than ${MINFREE_GB:-100} GB free"; exit 3; }
        mkdir -p "$L/stage/$s"
        for f in manifest.json xrservice.json; do [ -f "$sdir/$f" ] && ln -sf "$sdir/$f" "$L/stage/$s/$f"; done
        n=0
        for t in $TAKES; do
            [ "$n" -ge "$MAXT" ] && break
            [ -f "$sdir/$t/frames.csv" ] || continue
            [ -d "$L/stage/$s/$t" ] || cp -rs "$sdir/$t" "$L/stage/$s/$t"   # real folder, linked files: outputs stay in the stage
            n=$((n + 1))
        done
        [ "$n" -gt 0 ] || { say "no sample take in $s"; echo '{}' > "$L/out/$s.json"; continue; }
        say "encode $s ($n takes)"
        nice -n 10 "$PY" "$HERE/../recorder/encode_session.py" "$L/stage/$s" --codec "$CODEC" --threads "$THREADS" --keep-raw \
            > "$L/out/$s.encode.log" 2>&1 || { say "FAILED encode $s (see $s.encode.log)"; continue; }
        say "agree $s"
        nice -n 10 "$PY" "$HERE/codec_test.py" agree "$L/stage" "$L/stage" --sessions "$s" --model "$L/model.pt" --every "$EVERY" \
            --out-json "$L/out/$s.json" --threads "$THREADS" > "$L/out/$s.agree.log" 2>&1 \
            && say "done $s: $(tail -1 "$L/out/$s.agree.log" | cut -c1-160)" || say "FAILED agree $s"
    done
done
say "agree sample finished: results $L/out/*.json"
