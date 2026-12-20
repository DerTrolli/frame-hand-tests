#!/bin/bash
# Labels every finished session of today as soon as it is done, one labeller at a time (PC rules: nice 19, idle IO,
# one heavy job, wait for free memory). Start once; it polls until the file $Q/STOP exists. Needs the handtrain venv active.
#   SHOTS=~/hand-shots OUT=~/hand-boxes-r4 Q=~/handtrain/labelq SINCE=20261217 bash label_queue.sh
# A session is "finished" when its newest file is older than QUIET minutes (default 10) and it has a manifest.json.
# Speed settings: LABEL_ARGS (default "--stride 2", checked offline: same hands as stride 1; add --fp16 only after
# compare_labels.py shows it agrees) and PARTS (1 or 2 labellers side by side on one session; 2 is the PC rule's maximum).
# Q/PAUSE stops new jobs from starting; it also waits while finder.py train or prepare runs (keep overnight/PAUSE on while it works). Labelled sessions are
# listed in Q/done.txt; a failed one goes to Q/failed.txt and is tried again once (twice in all). Nothing is ever deleted.
SHOTS=${SHOTS:-$HOME/hand-shots}; OUT=${OUT:-$HOME/hand-boxes-r4}; Q=${Q:-$HOME/handtrain/labelq}
LABEL_ARGS=${LABEL_ARGS:---stride 2}; PARTS=${PARTS:-1}
SINCE=${SINCE:-20261217}; QUIET=${QUIET:-10}; NEED_GB=${NEED_GB:-14}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$Q" "$OUT"; touch "$Q/done.txt" "$Q/failed.txt"
log() { echo "$(date '+%m-%d %H:%M') $*" | tee -a "$Q/log.txt"; }
free_gb() { free -g | awk '/^Mem:/ {print $7}'; }
while [ ! -e "$Q/STOP" ]; do
  next=""
  for d in "$SHOTS"/${SINCE}* "$SHOTS"/${SINCE2:-NONE}*; do
    [ -f "$d/manifest.json" ] || continue
    s=$(basename "$d")
    case "$s" in *_bench*) continue;; esac       # frozen test sessions are labelled apart (bench_label_eval.sh), never into the training boxes
    grep -qx "$s" "$Q/done.txt" && continue
    [ "$(grep -cx "$s" "$Q/failed.txt" 2>/dev/null)" -ge 2 ] && continue
    [ -n "$(find "$d" -mmin -"$QUIET" -type f -print -quit)" ] && continue
    next=$s; break
  done
  heavy() { pgrep -f "finder.py (train|prepare)" > /dev/null; }
  if [ -z "$next" ] || [ -e "$Q/PAUSE" ] || heavy || [ "$(free_gb)" -lt "$NEED_GB" ]; then sleep 120; continue; fi
  log "start $next"
  ok=1; pids=()
  for k in $(seq 1 "$PARTS"); do
    nice -n 19 ionice -c3 python "$HERE/owl_label.py" "$SHOTS" --out "$OUT" --sessions "$next" \
       --model google/owlv2-large-patch14-ensemble --min-cover 0.15 --max-area 0.45 $LABEL_ARGS \
       $([ "$PARTS" -gt 1 ] && echo "--part $k/$PARTS") >> "$Q/$next.log" 2>&1 &
    pids+=($!)
  done
  for p in "${pids[@]}"; do wait "$p" || ok=0; done
  if [ "$ok" = 1 ]; then
    echo "$next" >> "$Q/done.txt"; log "done $next"
  else
    echo "$next" >> "$Q/failed.txt"; log "FAILED $next (see $Q/$next.log); tries so far: $(grep -cx "$next" "$Q/failed.txt")"
  fi
done
log "stopped"
