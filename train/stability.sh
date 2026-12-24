#!/bin/bash
# Stability test: the same recipe trained with several seeds per setting, scored on the check takes and on the frozen test set.
# Settings (all the same data, --every EV frames, EP epochs; only the named option differs):
#   A base (shift 0.08)   B ema (running weight average, 0.999)   C ema + shift 0.2 (hands pushed toward the picture edge)   D bigger shift 0.2 alone (not a lens warp)
# Breadth-first: seed 1 of A B C D, then seed 2 of each, then seed 3. A smoke run (1 epoch, tiny) comes first and stops the chain if it fails.
# One heavy job at a time, nice 19, idle IO, 20 GB cgroup, 2 workers; waits for free RAM; skips finished runs; moves an incomplete run aside (never deletes).
# Config comes from env or from $CFG (a file of VAR=value lines): SH (shard folders, space separated), BENCHC (all-bench cache), TAKECHECK, R (run folder), OUT, DEADLINE (epoch s).
#   setsid nohup bash stability.sh > $OUT/stability.out 2>&1 < /dev/null &        Check first:  bash stability.sh --check
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
[ -n "${CFG:-}" ] && . "$CFG"
: "${SH:?SH = shard folders}"; : "${BENCHC:?}"; : "${TAKECHECK:?}"; : "${R:?}"; : "${OUT:?}"
EV=${EV:-6}; EP=${EP:-40}; SEEDS=${SEEDS:-"1 2 3"}; SETTINGS=${SETTINGS:-"A B C D"}; MINFREE=${MINFREE:-16}; MEMMAX=${MEMMAX:-20G}; JOB_LIMIT=${JOB_LIMIT:-10800}
DEADLINE=${DEADLINE:-}; EST=${EST:-3600}; mkdir -p "$R" "$OUT/log"
say() { echo "$(date '+%m-%d %H:%M:%S') $*" | tee -a "$OUT/progress.txt"; }
low() { timeout -k 120 "$JOB_LIMIT" nice -n 19 ionice -c3 systemd-run --user --scope -q -p MemoryMax=$MEMMAX -p MemorySwapMax=0 "$@"; }
opts() { case $1 in A) echo "";; B) echo "--ema 0.999";; C) echo "--ema 0.999 --shift 0.2";; D) echo "--shift 0.2";; esac; }
freegb() { free -g | awk '/^Mem:/ {print $7}'; }
waitmem() { while [ "$(freegb)" -lt "$MINFREE" ]; do say "waiting: $(freegb) GB free, need $MINFREE"; sleep 120; done; }
if [ "${1:-}" = "--check" ]; then F=0
  for d in $SH; do [ -e "$d/index.json" ] && echo "OK   $d" || { echo "FAIL missing $d/index.json"; F=$((F+1)); }; done
  for d in "$BENCHC" "$TAKECHECK"; do [ -e "$d" ] && echo "OK   $d" || { echo "FAIL missing $d"; F=$((F+1)); }; done
  grep -q -- '--ema' "$HERE/finder.py" && echo "OK   finder.py has --ema" || { echo "FAIL old finder.py"; F=$((F+1)); }
  echo "free RAM $(freegb) GB, disk $(df -BG --output=avail "$R" | tail -1)"; pgrep -af "finder.py (train|prepare|shardify)|owl_label" | grep -v pgrep && echo "NOTE: a heavy job runs"
  echo "== $F problem(s)"; exit $((F>0)); fi
scoreone() { local dir=$1 name=$2   # check takes + test set, for best.pt and last.pt
  for ck in best last; do [ -e "$dir/$ck.pt" ] || continue
    low python3 "$HERE/finder.py" eval "$dir" $SH --val-only --ckpt $ck.pt --out "$OUT/eval-$name-$ck.json" >> "$OUT/log/eval.log" 2>&1 || say "eval $name $ck failed"
    low python3 "$HERE/finder.py" eval "$dir" "$BENCHC" --takecheck "$TAKECHECK" --keep-partial --ckpt $ck.pt --out "$OUT/bench-$name-$ck.json" >> "$OUT/log/eval.log" 2>&1 || say "bench $name $ck failed"; done; }
runone() { local s=$1 seed=$2 name=stab_$1_s$2; local dir="$R/$name"
  if [ -e "$dir" ]; then if [ -e "$dir/metrics.json" ] && [ -e "$dir/last.pt" ]; then [ -e "$OUT/bench-$name-last.json" ] || scoreone "$dir" "$name"; say "skip $name (done)"; return 0; fi
    mv "$dir" "$dir.empty-$(date +%m%d%H%M)"; say "WARN $name incomplete: moved aside"; fi
  [ -n "$DEADLINE" ] && [ $(( $(date +%s) + EST )) -gt "$DEADLINE" ] && { say "stop: $name would end after DEADLINE"; return 2; }
  waitmem; say "start $name ($(opts $s))"
  low python3 "$HERE/finder.py" train $SH --seed "$seed" --workers 2 --every $EV --epochs $EP --out "$dir" $(opts $s) > "$OUT/log/$name.log" 2>&1 \
    && say "done $name: $(grep '^done:' "$OUT/log/$name.log" | tail -1 | cut -c1-160)" || { say "FAILED $name (log $OUT/log/$name.log)"; return 1; }
  scoreone "$dir" "$name"; }
say "stability.sh starts (pid $$), every $EV frame, $EP epochs, settings $SETTINGS, seeds $SEEDS"
# smoke: 1 epoch on 1 in 80 frames with the new options, then both scores; stops everything if anything is wrong
sm="$R/stab_smoke"; [ -e "$sm" ] && mv "$sm" "$sm.old-$(date +%m%d%H%M)"; waitmem
low python3 "$HERE/finder.py" train $SH --seed 1 --workers 2 --every 80 --epochs 1 --eval-every 1 --ema 0.999 --shift 0.2 --out "$sm" > "$OUT/log/smoke.log" 2>&1 \
  && [ -e "$sm/last.pt" ] && [ -e "$sm/best.pt" ] || { say "SMOKE FAILED, chain stopped: tail $OUT/log/smoke.log"; exit 1; }
scoreone "$sm" stab_smoke; [ -e "$OUT/bench-stab_smoke-last.json" ] && [ -e "$OUT/eval-stab_smoke-last.json" ] || { say "SMOKE SCORE FAILED, chain stopped"; exit 1; }
say "smoke ok: $(grep -c epoch "$OUT/log/smoke.log") epoch lines"
for seed in $SEEDS; do for s in $SETTINGS; do runone $s $seed; rc=$?; [ $rc = 2 ] && break 2; done; done
python3 "$HERE/stability_table.py" "$OUT" > "$OUT/STABILITY.md" 2>> "$OUT/progress.txt"; say "stability.sh finished: $OUT/STABILITY.md"
