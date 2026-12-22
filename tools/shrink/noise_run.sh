#!/bin/bash
# PC, ONE run: the twin arm again (same seed and settings as r4_third_twin_s1) plus extra training noise whose strength is MEASURED on the raw/twin
# pairs of the TRAINING takes (twin_stats.py --train-only; the frozen test room is refused there). Nothing tuned on the test room.
# usage: TRAIN_PREFIX='<exact start of the B1 command up to "finder.py train">' [SEED=1] nohup ./noise_run.sh > noise_run.log 2>&1 &
# Stops (nothing started) if a GPU job runs, if the stats show no lost noise (extra_sigma < 0.3: then noise is not the cause), or above 12 (look first).
set -o pipefail
H=${H:-$HOME/hand-runs}; R=${R:-$H}; SEED=${SEED:-1}; NAME=${NAME:-r4_third_twin_noise_s$SEED}
CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}; T=$CODE/train
: "${TRAIN_PREFIX:?set TRAIN_PREFIX to the exact start of the B1 command line}"
EVAL_PREFIX=${EVAL_PREFIX:-python3 $H/wt-r3/train/finder.py eval}; BENCH=${BENCH:-$H/hand-cache-bench-full2}
ST=$R/noise_run.status; say() { echo "$(date -Is) $*" | tee -a "$ST"; }; stop() { say "STOP: $*"; exit 1; }
pgrep -f "finder.py (train|prepare|shardify|eval)|owl_label.py" > /dev/null && stop "a GPU job is running"
[ -e "$R/$NAME" ] && stop "$R/$NAME exists"
TW="$H/hand-twin/hand-shards-r3 $H/hand-twin/hand-shards-r4a $H/hand-twin/hand-shards-r4b"
S=""; for n in r3 r4a r4b; do
  python3 "$T/twin_stats.py" $H/hand-view/hand-shards-$n $H/hand-twin/hand-shards-$n --every 3 --per-take 6 --train-only --out "$R/twin_stats-$n.json" | tee -a "$R/twin_stats.txt" || stop "twin_stats failed on $n"
done
SIGMA=$(python3 - "$R" <<'PY'
import json, sys
# pictures-weighted mean of noise^2 differences over the three shard sets
n = tot = 0.0
for k in ("r3", "r4a", "r4b"):
    r = json.load(open(f"{sys.argv[1]}/twin_stats-{k}.json"))["ALL"]
    w = r["pictures"]; n += w * (r["noise_raw"] ** 2 - r["noise_twin"] ** 2); tot += w
print(round(max(0.0, n / tot) ** 0.5, 2))
PY
)
say "extra_sigma from the training takes: $SIGMA gray levels (details: $R/twin_stats.txt)"
awk -v s="$SIGMA" 'BEGIN{exit !(s<0.3)}' && stop "extra_sigma $SIGMA < 0.3: the codec did not remove noise measurably, so noise is not the cause"
awk -v s="$SIGMA" 'BEGIN{exit !(s>12)}' && stop "extra_sigma $SIGMA > 12: look at twin_stats.txt before training"
$TRAIN_PREFIX $TW --out "$R/$NAME" --epochs 60 --every 1 --seed $SEED --workers 2 --noise-sigma "$SIGMA" > "$R/$NAME.log" 2>&1 & pid=$!; t=0
until grep -q "training pictures" "$R/$NAME.log" 2>/dev/null; do sleep 15; t=$((t+15)); kill -0 $pid 2>/dev/null || stop "$NAME died at start ($R/$NAME.log)"; [ $t -lt 600 ] || { kill $pid; stop "no picture line after 10 min"; }; done
say "$NAME running: $(grep -m1 'training pictures' "$R/$NAME.log")"
wait $pid || stop "$NAME failed ($R/$NAME.log)"; say "$NAME finished"
$EVAL_PREFIX "$R/$NAME" "$BENCH" --out "$R/bench-full2-$NAME.json" > "$R/eval-$NAME.log" 2>&1 && say "$NAME evaluated: bench-full2-$NAME.json" || say "eval of $NAME failed"
