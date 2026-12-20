#!/bin/bash
# Overnight chain for a fresh full model on ALL data incl. Dec 19 + Dec 20 (one heavy job at a time, nice 19, idle IO,
# 20 GB cgroup, 2 workers). Detached start (inside the handtrain box), after the data is on the PC:
#   cd ~/handtrain/wt-r3/train && bash fullnight.sh --check
#   setsid nohup systemd-inhibit --what=idle:sleep --who=fullnight --why=train --mode=block bash fullnight.sh > ~/handtrain/fullnight.out 2>&1 < /dev/null &
# Steps: 1 label every unlabelled 20261219*/20261220* session (never *_bench*)   2 exclusions (Dec 19 TV edge takes)
#   3 prepare+shardify the new sessions into ~/hand-shards-r4b   4 train r4_full_s1 on shards r3 + r4a + r4b (20 epochs, all frames,
#   check takes held out by name hash)   5 eval r4_full_s1, r3_full_shards2_s2 and r3_all on the same check takes (+ test-room free play)
#   6 second seed r4_full_s2 only if it fits before DEADLINE   7 MORNING.md.   Status: tail ~/handtrain/overnight/progress.txt ; cat ~/handtrain/MORNING.md
# Needs the handtrain venv active. No network use; a router drop at 03:20 changes nothing.
CHECK=0; [ "${1:-}" = "--check" ] && CHECK=1
H=$HOME/handtrain; O=${O:-$H/overnight}; WT=${WT:-$H/wt-r3}; SHOTS=${SHOTS:-/var/home/trolli/hand-shots}
LQ=${LQ:-$H/labelq19}; SINCE=${SINCE:-20261219}; BOXES=${BOXES:-/var/home/trolli/hand-boxes-r4}; BB=${BB:-/var/home/trolli/hand-boxes-r4b}
CACHE=${CACHE:-/var/home/trolli/hand-cache-r4b}; SHB=${SHB:-/var/home/trolli/hand-shards-r4b}
SH3=${SH3:-/var/home/trolli/hand-shards-r3}; SH4A=${SH4A:-/var/home/trolli/hand-shards-r4a}; R=${R:-/var/home/trolli/hand-runs}
EX=${EX:-$H/exclude.reviewed.json}; EXN=$H/exclude.r4b.json; OUT=$H/r4; BENCHC=${BENCHC:-/var/home/trolli/hand-cache-bench}
JOB_LIMIT=${JOB_LIMIT:-14400}; DEADLINE=${DEADLINE:-}          # DEADLINE: epoch seconds; seed 2 starts only if now+JOB_LIMIT < DEADLINE
LOG=$H/fullnight.log; MEMMAX=${MEMMAX:-20G}; POLL=${POLL:-120}; SETTLE=${SETTLE:-130}
export PATH="$H/bin:$PATH"; mkdir -p "$O/state" "$O/log" "$LQ" "$OUT"
say() { echo "$(date '+%m-%d %H:%M:%S') $*" | tee -a "$LOG" >> "$O/progress.txt"; }
low() { timeout -k 120 "$JOB_LIMIT" nice -n 19 ionice -c3 systemd-run --user --scope -q -p MemoryMax=$MEMMAX -p MemorySwapMax=0 "$@"; }
heavy() { pgrep -f "finder.py (train|prepare|shardify)|owl_label.py|tonight.sh|label_queue.sh|bedtime.sh" | grep -vx $$ >/dev/null; }
new_sessions() { for d in "$SHOTS"/${SINCE}* "$SHOTS"/20261220*; do [ -f "$d/manifest.json" ] || continue; case "$(basename "$d")" in *_bench*) continue;; esac; basename "$d"; done | sort -u; }
if [ "$CHECK" = 1 ]; then
  F=0; ok() { echo "OK   $*"; }; bad() { echo "FAIL $*"; F=$((F+1)); }
  for f in label_queue.sh owl_label.py finder.py morning_report.py; do [ -f "$WT/train/$f" ] && ok $f || bad "missing $f"; done
  grep -q "_bench\*" "$WT/train/label_queue.sh" && ok "label_queue skips bench" || bad "label_queue.sh without the bench skip (update code first)"
  grep -q "def shardify" "$WT/train/finder.py" && ok shardify || bad "no shardify"
  grep -q "free_" "$WT/train/finder.py" && ok "free-play prepare fix" || bad "old finder.py"
  for d in "$SH3" "$SH4A" "$R/r3_full_shards2_s2" "$R/r3_all"; do [ -e "$d" ] && ok "$d" || bad "missing $d"; done
  echo "sessions to cover: $(new_sessions | wc -l); unlabelled: $(for s in $(new_sessions); do grep -qx $s $LQ/done.txt 2>/dev/null || echo $s; done | wc -l)"
  df -BG --output=avail /var/home/trolli | tail -1 | awk '{ if ($1+0 < 100) print "FAIL disk free " $1; else print "OK   disk free " $1 }'
  heavy && bad "a heavy job runs" || ok "no heavy job"
  echo "== $F problem(s)"; exit $((F>0)); fi
say "fullnight.sh starts (pid $$)"
# 1 labelling (the queue skips done sessions: labelq19/done.txt)
touch "$LQ/done.txt" "$LQ/failed.txt"
cd "$WT/train" && SHOTS=$SHOTS OUT=$BOXES Q=$LQ SINCE=20261219 SINCE2=20261220 PARTS=2 LABEL_ARGS="--stride 2 --fp16" QUIET=5 setsid nohup bash label_queue.sh >> "$LQ/queue.out" 2>&1 < /dev/null &
QPID=$!; start=$(date +%s)
while :; do pending=0
  for s in $(new_sessions); do grep -qx "$s" "$LQ/done.txt" && continue; c=$(grep -cx "$s" "$LQ/failed.txt"); [ "${c:-0}" -ge 2 ] && continue; pending=$((pending+1)); done
  [ "$pending" = 0 ] && break
  [ $(( $(date +%s) - start )) -gt 10800 ] && { say "labelling: $pending sessions left after 3 h, moving on"; break; }
  sleep "$POLL"; done
touch "$LQ/STOP"; sleep "$SETTLE"; kill "$QPID" 2>/dev/null; rm -f "$LQ/STOP"
say "labelling done: $(wc -w < "$LQ/done.txt") listed, failed $(sort -u "$LQ/failed.txt" | wc -l)"
# 2 boxes folder with only the new sessions + exclusions (the reviewed bystander spans only)
rm -rf "$BB"; mkdir -p "$BB"; n=0
for s in $(new_sessions); do [ -d "$BOXES/$s" ] && { ln -s "$BOXES/$s" "$BB/$s"; n=$((n+1)); }; done
python3 - "$EX" "$EXN" <<'PY'
import json,os,sys
ex=json.load(open(sys.argv[1])) if os.path.exists(sys.argv[1]) else {}
whole=[0,100000]
def add(prefix,takes):
    import glob
    for sdir in glob.glob(os.path.expanduser("/var/home/trolli/hand-boxes-r4/")+prefix+"*"):
        ex.setdefault(os.path.basename(sdir),{}).update({t:[whole] for t in takes})
# Trolli (Dec 20): ALL data incl. the Dec 19 TV-edge takes (TVs exist in real use); no whole-take exclusions.
json.dump(ex,open(sys.argv[2],"w"),indent=1)
PY
say "boxes for $n sessions in $BB, exclusions in $EXN"
NOTE="Dec 19 TV-edge takes (143536 sweep_beyond_1/2, 142701 cross_right_first_1) are INCLUDED as they are, by decision. Reviewers found no teacher box on a person/hand shown on the TV; one doubtful frame: 142701 cross_right_first_1 slam_left_0406 (orange box on a dark TV figure plus a real hand), not removed."
# 3 prepare + shardify
heavy && { say "a heavy job runs; waiting"; while heavy; do sleep 120; done; }
rm -rf "$CACHE"; low python3 "$WT/train/finder.py" prepare "$SHOTS" "$BB" --out "$CACHE" --exclude "$EXN" >> "$O/log/r4b_prepare.log" 2>&1 || say "prepare failed"
low python3 "$WT/train/finder.py" shardify "$CACHE" --out "$SHB" >> "$O/log/r4b_shardify.log" 2>&1 || say "shardify failed"
# 4 train
train() { local name=$1 seed=$2 out="$R/$1"; [ -e "$out" ] && { say "skip $name (exists)"; return 0; }
  say "start $name"; low python3 "$WT/train/finder.py" train "$SH3" "$SH4A" "$SHB" --seed "$seed" --epochs 20 --workers 2 --out "$out" > "$O/log/$name.log" 2>&1 \
   && say "done $name: $(grep '^done:' "$O/log/$name.log" | tail -1 | cut -c1-200)" || say "FAILED/stopped $name (best.pt, if any, is in $out)"; }
train r4_full_s1 1
# 5 evals on the same check takes (new takes are held out of r4 and unseen by the r3 models)
for run in r4_full_s1 r3_full_shards2_s2 r3_all; do [ -e "$R/$run/best.pt" ] || continue
  low python3 "$WT/train/finder.py" eval "$R/$run" "$SH3" "$SH4A" "$SHB" --val-only --out "$OUT/eval-$run.json" >> "$O/log/r4_eval.log" 2>&1 || say "eval $run failed"
  [ -d "$BENCHC" ] && low python3 "$WT/train/finder.py" eval "$R/$run" "$BENCHC" --out "$OUT/bench-$run.json" >> "$O/log/r4_eval.log" 2>&1; done
say "evals done in $OUT"
python3 "$WT/train/morning_report.py" --out "$H/MORNING.md" >> "$LOG" 2>&1; echo -e "\n## Notes from fullnight.sh\n$NOTE" >> "$H/MORNING.md"
# 6 second seed only if it fits
if [ -n "$DEADLINE" ] && [ $(( $(date +%s) + JOB_LIMIT )) -lt "$DEADLINE" ]; then train r4_full_s2 2; python3 "$WT/train/morning_report.py" --out "$H/MORNING.md" >> "$LOG" 2>&1
else say "no second seed (no DEADLINE or not enough time)"; fi
say "fullnight.sh finished"
echo -e "\n## Notes from fullnight.sh\n$NOTE" >> "$H/MORNING.md"
