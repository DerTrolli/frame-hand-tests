#!/bin/bash
# PC chain (inside the handtrain box), starts by itself. Waits for A2 to end and for the laptop's twin/DONE, fetches the twin shards, gates on
# the compare, trains B1 (compressed twin, seed 1) and then B2 (twin, seed 2) or, if the twin left takes out, A1v (raw view, seed 1), evaluates each.
# usage: TRAIN_PREFIX='<exact wrapper + "python3 finder.py train" of the A2 run>' nohup ./night_pc.sh > night_pc.log 2>&1 &
set -u
H=/var/home/trolli; R=$H/hand-runs; ST=$R/chain_pc.status; T=${T:-$H/code_check/train/twin_shards.py}
: "${TRAIN_PREFIX:?set TRAIN_PREFIX to the exact start of the A2 command line}"
EVAL_PREFIX=${EVAL_PREFIX:-python3 $H/wt-r3/train/finder.py eval}; BENCH=${BENCH:-$H/hand-cache-bench-full2}
say() { echo "$(date -Is) $*" | tee -a "$ST"; }
stop() { say "STOP: $*"; exit 1; }
heavy() { pgrep -f "finder.py (train|prepare|shardify|eval)|owl_label.py|label_queue.sh" > /dev/null; }
say "waiting for A2 / any heavy job to end"; while heavy; do sleep 120; done
say "waiting for lab twin/DONE"; until ssh -o ConnectTimeout=10 lab test -f lab/shrink/twin/DONE 2>/dev/null; do sleep 120; done
LEFT=$(ssh lab cat lab/shrink/twin/DONE | sed 's/.*=//'); say "twin DONE, left-out takes $LEFT"
need=$(ssh lab 'du -sbc lab/shrink/twin/* | tail -1 | cut -f1'); free=$(df -B1 --output=avail $H | tail -1)
[ $((free - need)) -gt 8000000000 ] || stop "disk: twin $need B, free $free B"
mkdir -p $H/hand-twin $H/hand-view
for N in r3 r4a r4b; do
  nice -n 19 ionice -c3 rsync -a lab:lab/shrink/twin/hand-shards-$N $H/hand-twin/ || stop "rsync twin $N"
  rsync -a lab:lab/shrink/view/hand-shards-$N $H/hand-view/ || stop "rsync view $N"
  python3 $T relink $H/hand-view/hand-shards-$N --shards $H/hand-shards-$N || stop "relink $N"
  python3 $T compare $H/hand-view/hand-shards-$N --every 3 --out $H/hand-twin/hand-shards-$N | tee -a $R/compare_twin.txt | tail -1
  [ ${PIPESTATUS[0]} -eq 0 ] || stop "compare $N: labels or picture counts differ"
done
say "compare passed for r3, r4a, r4b"
run() {   # run NAME SEED EVERY DIR...   trains, requires the picture line within 10 min, waits, evaluates
  local name=$1 seed=$2 every=$3; shift 3
  [ -e $R/$name ] && stop "$R/$name exists"
  $TRAIN_PREFIX "$@" --out $R/$name --epochs 60 --every $every --seed $seed --workers 2 > $R/$name.log 2>&1 &
  local pid=$!; local t=0
  until grep -q "training pictures" $R/$name.log 2>/dev/null; do sleep 15; t=$((t+15)); kill -0 $pid 2>/dev/null || stop "$name died at start (see $R/$name.log)"; [ $t -lt 600 ] || { kill $pid; stop "$name: no picture line after 10 min"; }; done
  say "$name running: $(grep -m1 'training pictures' $R/$name.log)"
  wait $pid || stop "$name failed (see $R/$name.log)"
  say "$name finished"; $EVAL_PREFIX $R/$name $BENCH --out $R/bench-full2-$name.json > $R/eval-$name.log 2>&1 && say "$name evaluated: bench-full2-$name.json" || say "eval of $name failed"
}
TW="$H/hand-twin/hand-shards-r3 $H/hand-twin/hand-shards-r4a $H/hand-twin/hand-shards-r4b"
VW="$H/hand-view/hand-shards-r3 $H/hand-view/hand-shards-r4a $H/hand-view/hand-shards-r4b"
run r4_third_twin_s1 1 1 $TW
if [ "$LEFT" = 0 ]; then run r4_third_twin_s2 2 1 $TW; else run r4_third_view_s1 1 3 $VW; fi
say "chain finished"
