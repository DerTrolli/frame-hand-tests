#!/bin/bash
# PC, step 2 of the "combine the seeds" test (docs/STABILITY-TEST.md): ONE student trained with label loss + 0.5 x soft loss against the three finished runs
# r4_third_twin_ema_s1..s3 (frozen teachers, best.pt, same augmented training pictures; the test room is never used), 2 seeds one after the other, each scored on the test room
# at its own checkpoint threshold (the verdict) plus 0.4 and 0.5 beside it, then student_verdict.py applies the rule fixed before the run.
# Paths (as the earlier chains): H=$HOME (shards, test-room cache), R=$H/hand-runs. Everything else is as r4_third_twin_ema: twin shards, --epochs 60 --every 1 --workers 2 --ema 0.9995. TRAIN_PREFIX must be the EXACT start of the r4_third_twin_ema_s2 command line
# up to "finder.py train" (wrapper, python, flags that came before the shard folders); the script prints the full command first.
# Start (one unit):  systemd-run --user --unit=student-night --collect env TRAIN_PREFIX='...' CODE=$HOME/code_student bash $CODE/tools/shrink/student_run.sh
# Stop:              bash $CODE/tools/shrink/student_stop.sh          (stops the unit, then the trainer by PID from $R/student.pid)
set -o pipefail
H=${H:-$HOME}; R=${R:-$H/hand-runs}; CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}
: "${TRAIN_PREFIX:?set TRAIN_PREFIX to the exact start of the r4_third_twin_ema_s2 command line, up to finder.py train}"
EVAL_PREFIX=${EVAL_PREFIX:-python3 $CODE/train/finder.py eval}; BENCH=${BENCH:-$H/hand-cache-bench-full2}
POLL=${POLL:-15}; SEEDS=${SEEDS:-"1 2"}; TEACHERS=${TEACHERS:-"$R/r4_third_twin_ema_s1 $R/r4_third_twin_ema_s2 $R/r4_third_twin_ema_s3"}
TW="$H/hand-twin/hand-shards-r3 $H/hand-twin/hand-shards-r4a $H/hand-twin/hand-shards-r4b"
ST=$R/student.status; say() { echo "$(date -Is) $*" | tee -a "$ST"; }; stop() { say "STOP: $*"; exit 1; }
. "$CODE/tools/shrink/gpu_busy.sh"; gpu_busy && stop "a GPU job is running"
case " $TRAIN_PREFIX " in *" timeout "*) [ -n "${TIMEOUT_OK:-}" ] || stop "TRAIN_PREFIX has a timeout wrapper (a run with 3 teachers is slower and would be cut off): remove it, or set TIMEOUT_OK=1 after checking it is longer than the measured run" ;; esac
for t in $TEACHERS; do [ -f "$t/best.pt" ] || stop "teacher $t/best.pt missing"; done
for s in $SEEDS; do [ -e "$R/r4_third_twin_ema_student_s$s" ] && stop "$R/r4_third_twin_ema_student_s$s exists"; done
for s in $SEEDS; do
  N=r4_third_twin_ema_student_s$s
  CMD="$TRAIN_PREFIX $TW --out $R/$N --epochs 60 --every 1 --seed $s --workers 2 --ema 0.9995 --teachers $TEACHERS --soft-weight 0.5"
  say "starting $N: $CMD"
  $CMD > "$R/$N.log" 2>&1 & pid=$!; echo $pid > "$R/student.pid"; t=0
  while ! grep -q "training pictures" "$R/$N.log" 2>/dev/null; do
    kill -0 $pid 2>/dev/null || { grep -q "training pictures" "$R/$N.log" 2>/dev/null && break; stop "$N died at start ($R/$N.log)"; }
    [ $t -lt 900 ] || { kill $pid; stop "$N: no picture line after 15 min"; }
    sleep $POLL; t=$((t+POLL))
  done
  say "$N running: $(grep -m1 'training pictures' "$R/$N.log")"
  wait $pid || stop "$N failed ($R/$N.log)"
  say "$N finished"
  $EVAL_PREFIX "$R/$N" "$BENCH" --out "$R/bench-full2-$N.json" > "$R/eval-$N.log" 2>&1 && say "$N evaluated at its own threshold" || say "eval of $N failed"
  $EVAL_PREFIX "$R/$N" "$BENCH" --out "$R/bench-full2-$N-thr.json" --thr 0.4 0.5 > "$R/eval-$N-thr.log" 2>&1 && say "$N scored at 0.4 and 0.5 (diagnosis)" || say "thr scoring of $N failed"
done
python3 "$CODE/tools/shrink/student_verdict.py" $(for s in $SEEDS; do echo "$R/bench-full2-r4_third_twin_ema_student_s$s.json"; done) | tee -a "$ST" "$R/student_verdict.txt"
say "student night finished"
