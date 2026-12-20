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
EX=${EX:-$H/exclude.reviewed.json}; EXN=$H/exclude.r4b.json; OUT=$H/r4; BENCHC=${BENCHC:-/var/home/trolli/hand-cache-bench}; BBN=${BBN:-/var/home/trolli/hand-boxes-bench}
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
  free_gb=$(df -BG --output=avail /var/home/trolli | tail -1 | tr -dc 0-9); MIN_GB=${MIN_GB:-40}   # the chain writes about 20 GB at most: labels <1, test cache <1, r4b cache ~8 + shards ~8, run folders ~1 each
  [ "${free_gb:-0}" -ge "$MIN_GB" ] && ok "disk free ${free_gb}G (needs ~20G, limit $MIN_GB)" || bad "disk free ${free_gb}G, less than $MIN_GB"
  heavy && bad "a heavy job runs" || ok "no heavy job"
  echo "== $F problem(s)"; exit $((F>0)); fi
say "fullnight.sh starts (pid $$)"
# 1 labelling (the queue skips done sessions: labelq19/done.txt); SKIP_LABEL=1 starts at step 2
if [ "${SKIP_LABEL:-0}" != 1 ]; then
touch "$LQ/done.txt" "$LQ/failed.txt"; rm -f "$LQ/STOP" "$LQ/PAUSE"       # a stale STOP from an earlier night would end the queue at once
cd "$WT/train" && SHOTS=$SHOTS OUT=$BOXES Q=$LQ SINCE=20261219 SINCE2=20261220 PARTS=2 LABEL_ARGS="--stride 2 --fp16" QUIET=5 setsid nohup bash label_queue.sh >> "$LQ/queue.out" 2>&1 < /dev/null &
QPID=$!; start=$(date +%s)
while :; do pending=0
  for s in $(new_sessions); do grep -qx "$s" "$LQ/done.txt" && continue; c=$(grep -cx "$s" "$LQ/failed.txt"); [ "${c:-0}" -ge 2 ] && continue; pending=$((pending+1)); done
  [ "$pending" = 0 ] && break
  [ $(( $(date +%s) - start )) -gt 10800 ] && { say "labelling: $pending sessions left after 3 h, moving on"; break; }
  sleep "$POLL"; done
touch "$LQ/STOP"; sleep "$SETTLE"; kill "$QPID" 2>/dev/null; rm -f "$LQ/STOP"
say "labelling done: $(wc -w < "$LQ/done.txt") listed, failed $(sort -u "$LQ/failed.txt" | wc -l)"
fi
# 1b test-set sessions (*_bench*, never trained): label into their own folder and rebuild the test cache that evals use.
# Skipped when BENCH_LABEL=0. One labeller at a time (nice 19). Free-play takes use the open-side rule in finder.py prepare.
if [ "${BENCH_LABEL:-1}" = 1 ]; then
  BBN=${BBN:-/var/home/trolli/hand-boxes-bench}; mkdir -p "$BBN"
  # ONE owl_label call for all new bench sessions: separate runs overwrite each other's summary.json (cache then held one session)
  todo=""
  for d in "$SHOTS"/2026122*; do s=$(basename "$d"); case "$s" in *_bench*) ;; *) continue;; esac
    [ -f "$d/manifest.json" ] || continue; [ -d "$BBN/$s" ] && continue
    [ -n "$(find "$d" -mmin -5 -type f -print -quit)" ] && { say "bench $s still being copied, skipped"; continue; }
    todo="$todo $s"; done
  # NOTE: a later call with only new sessions would overwrite summary.json again: then relabel into a fresh BBN with all sessions
  if [ -n "$todo" ]; then say "bench labelling:$todo"
    low python3 "$WT/train/owl_label.py" "$SHOTS" --out "$BBN" --sessions $todo --model google/owlv2-large-patch14-ensemble \
      --min-cover 0.15 --max-area 0.45 --stride 2 --fp16 >> "$O/log/bench_label.log" 2>&1 || say "bench labelling failed"; fi
  if [ -d "$BBN" ] && [ -n "$(ls -A "$BBN")" ]; then
    # per-take script check: one picture per test take (script text + tiles of both cameras) for the reader; verdicts come later
    python3 "$WT/train/take_check.py" sheets "$SHOTS" --sessions _bench --out "$H/takecheck" >> "$O/log/takecheck.log" 2>&1 && say "take pictures for the script check: $H/takecheck (judge, then take_check.py apply VERDICTS --out $BBN/takecheck.json)"
    rm -rf "$BENCHC.new"; low python3 "$WT/train/finder.py" prepare "$SHOTS" "$BBN" --out "$BENCHC.new" >> "$O/log/bench_prepare.log" 2>&1 \
      && { rm -rf "$BENCHC.old"; [ -d "$BENCHC" ] && mv "$BENCHC" "$BENCHC.old"; mv "$BENCHC.new" "$BENCHC"; say "test cache rebuilt: $BENCHC"; } || say "test cache prepare failed (old one kept)"
  fi
fi
# 2 boxes folder with only the new sessions + exclusions (the reviewed bystander spans only)
rm -rf "$BB"; mkdir -p "$BB"
python3 "$WT/train/merge_boxes.py" "$BB" "$BOXES" --only 20261219 20261220 >> "$LOG" 2>&1 || say "merge_boxes failed: no new takes?"   # also writes summary.json; leaves *_bench* out
n=$(ls "$BB" | grep -vc summary.json)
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
rm -rf "$CACHE"; low python3 "$WT/train/finder.py" prepare "$SHOTS" "$BB" --out "$CACHE" --exclude "$EXN" >> "$O/log/r4b_prepare.log" 2>&1 || { say "prepare failed: see $O/log/r4b_prepare.log, chain stops"; exit 1; }
low python3 "$WT/train/finder.py" shardify "$CACHE" --out "$SHB" >> "$O/log/r4b_shardify.log" 2>&1 || { say "shardify failed: chain stops"; exit 1; }
python3 "$WT/train/tv_filter.py" "$SHOTS" "$BB" --sessions 20261220 --every 4 --out "$OUT/tvfilter-dec20.json" >> "$O/log/tvfilter.log" 2>&1 && say "tv_filter (info only): $(tail -1 "$O/log/tvfilter.log")"
[ "${PREP_ONLY:-0}" = 1 ] && { say "PREP_ONLY: boxes, cache and shards ready in $SHB, stopping"; exit 0; }
# 4-6 runs. Ranking after every run, so MORNING.md has results even if the night is cut short. HOLD: the finger-teacher GPU
# trial may `touch $O/HOLD` to get the PC after the CURRENT job; it removes HOLD when done and the chain goes on.
hold() { [ -f "$O/HOLD" ] && { say "HOLD file: waiting for the GPU trial to finish"; while [ -f "$O/HOLD" ]; do sleep 60; done; }; }
train() { local name=$1 seed=$2 est=$3 out="$R/$1"; shift 3; if [ -e "$out" ]; then
    if [ -e "$out/best.pt" ] && [ -e "$out/metrics.json" ]; then say "skip $name (done)"; return 0; fi
    local aside="$out.empty-$(date +%m%d%H%M)"; say "WARN $name exists without best.pt/metrics.json: moved to $aside"; mv "$out" "$aside"; fi
  hold; [ -n "$DEADLINE" ] && [ $(( $(date +%s) + est )) -gt "$DEADLINE" ] && { say "skip $name: would end after DEADLINE"; return 1; }
  say "start $name"; low python3 "$WT/train/finder.py" train "$SH3" "$SH4A" "$SHB" --seed "$seed" --workers 2 --out "$out" "$@" > "$O/log/$name.log" 2>&1 \
   && say "done $name: $(grep '^done:' "$O/log/$name.log" | tail -1 | cut -c1-200)" || say "FAILED/stopped $name (best.pt, if any, is in $out)"; }
evals() { for run in "$@"; do [ -e "$R/$run/best.pt" ] || continue; hold
  low python3 "$WT/train/finder.py" eval "$R/$run" "$SH3" "$SH4A" "$SHB" --val-only --out "$OUT/eval-$run.json" >> "$O/log/r4_eval.log" 2>&1 || say "eval $run failed"
  [ -d "$BENCHC" ] && low python3 "$WT/train/finder.py" eval "$R/$run" "$BENCHC" $([ -f "$BBN/takecheck.json" ] && echo "--takecheck $BBN/takecheck.json") --out "$OUT/bench-$run.json" >> "$O/log/r4_eval.log" 2>&1; done; }
rank() { python3 - "$OUT" "$H/MORNING.md" "$NOTE" <<'PY'
import json,glob,os,sys
out,md,note=sys.argv[1:4]; rows=[]
for f in sorted(glob.glob(out+"/eval-*.json")):
    a=json.load(open(f))["all"]; rows.append((os.path.basename(f)[5:-5],a))
rows.sort(key=lambda r:(-round(r[1]["f1"],3),r[1]["empty_alarm"]))
L=["","## Full-data runs ranked (same check takes; new Dec 19/20 check takes are unseen by the r3 models)","","| Run | f1 | recall | precision | side | empty alarms |","|---|---|---|---|---|---|"]
for n,a in rows: L.append(f"| {n} | {a['f1']*100:.1f} | {a['recall']*100:.1f} | {a['precision']*100:.1f} | {a['side_acc']*100:.1f} | {a['empty_alarm']}/{a['empty_frames']} |")
if rows:
    top=[r for r in rows if rows[0][1]["f1"]-r[1]["f1"]<0.005]
    b=min(top,key=lambda r:(r[1]["empty_alarm"],-r[1]["f1"]))
    L+=["",f"**Pick: {b[0]}**"+(f" (within 0.5 f1 points of the best, so seed noise: {', '.join(n for n,_ in top)}; fewest empty-frame alarms decides)" if len(top)>1 else " (best f1)")+".",
        "Rule: f1 on the shared check takes; runs inside 0.5 points count as tied and the fewest empty-frame alarms wins. Seed spread is about 1-2 points, so a smaller gap is not a real difference."]
L+=["","## Notes from fullnight.sh",note]
t=open(md).read() if os.path.exists(md) else ""
t=t.split("\n## Full-data runs ranked")[0]
open(md,"w").write(t+"\n".join(L)+"\n")
PY
}
# s1: all frames 20 epochs (the headset-model recipe); then two cheaper seeds, every 3rd frame 60 epochs (same number of steps, ~1.5 h each)
if [ "${WINDOW:-0}" = 1 ]; then      # a 4 h window (Dec 20 cinema): two cheap runs that fit, the long one only if DEADLINE allows
train r4_third_s1 1 6500 --epochs 60 --every 3;      evals r4_third_s1 r3_full_shards2_s2 r3_all; python3 "$WT/train/morning_report.py" --out "$H/MORNING.md" >> "$LOG" 2>&1; rank
train r4_third_s2 2 6500 --epochs 60 --every 3;      evals r4_third_s2; rank
train r4_full_s1 1 11000 --epochs 20;                evals r4_full_s1; rank
else
train r4_full_s1 1 11000 --epochs 20;                evals r4_full_s1 r3_full_shards2_s2 r3_all; python3 "$WT/train/morning_report.py" --out "$H/MORNING.md" >> "$LOG" 2>&1; rank
train r4_third_s2 2 6500 --epochs 60 --every 3;      evals r4_third_s2; rank
train r4_third_s3 3 6500 --epochs 60 --every 3;      evals r4_third_s3; rank
train r4_full_s2 2 11000 --epochs 20;                evals r4_full_s2; rank
fi
say "fullnight.sh finished"
