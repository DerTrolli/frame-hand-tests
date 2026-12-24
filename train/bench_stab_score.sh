#!/bin/bash
# Scores the stability-run models on the FULL frozen test set (all bench sessions), best.pt and last.pt, inference only.
# One job at a time, nice 19, idle IO. Refuses to score if the test cache lacks bench sessions.
#   CFG=<same cfg as stability.sh> BENCH_EXPECT=7 bash bench_stab_score.sh        (cfg gives R, TAKECHECK, OUT; BENCHC is rebuilt here)
# Extra env: BOXES = folder with ALL bench label folders (summary.json for all sessions), SHOTS = recordings folder, NEWC = cache to build/use.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); [ -n "${CFG:-}" ] && . "$CFG"
: "${R:?}"; : "${TAKECHECK:?}"; : "${OUT:?}"; : "${BOXES:?folder with the bench labels of ALL sessions}"; : "${SHOTS:?recordings folder}"; : "${NEWC:?cache folder to use}"
EXPECT=${BENCH_EXPECT:-7}; O2=${O2:-$OUT/bench-full}; mkdir -p "$O2"
say() { echo "$(date '+%m-%d %H:%M:%S') $*" | tee -a "$O2/progress.txt"; }
low() { nice -n 19 ionice -c3 "$@"; }
pgrep -af "finder.py (train|prepare|shardify)|owl_label" | grep -v pgrep && { echo "a heavy job runs, stop"; exit 1; }
nsess() { python3 -c "import json,sys;i=json.load(open(sys.argv[1]+'/index.json'));print(len({t['session'] for t in i['takes']}),len(i['takes']))" "$1" 2>/dev/null; }
echo "label folders with bench sessions: $(ls "$BOXES" | grep -c _bench)  (expect $EXPECT)"
if [ ! -e "$NEWC/index.json" ] || [ "$(nsess "$NEWC" | cut -d' ' -f1)" -lt "$EXPECT" ]; then
  say "building $NEWC from $BOXES"; rm -rf "$NEWC.tmp"   # only our own temp folder
  low python3 "$HERE/finder.py" prepare "$SHOTS" "$BOXES" --out "$NEWC.tmp" >> "$O2/prepare.log" 2>&1 && { [ -e "$NEWC" ] && mv "$NEWC" "$NEWC.old-$(date +%m%d%H%M)"; mv "$NEWC.tmp" "$NEWC"; } || { say "prepare failed: $O2/prepare.log"; exit 1; }; fi
read S T <<< "$(nsess "$NEWC")"; say "test cache $NEWC: $S sessions, $T takes"
[ "${S:-0}" -ge "$EXPECT" ] || { say "STOP: cache has $S of $EXPECT sessions"; exit 1; }
for run in $(ls "$R" | grep -E '^stab_[A-D]_s[0-9]$'); do for ck in best last; do
  [ -e "$R/$run/$ck.pt" ] || continue
  low python3 "$HERE/finder.py" eval "$R/$run" "$NEWC" --takecheck "$TAKECHECK" --keep-partial --ckpt $ck.pt --out "$O2/bench-$run-$ck.json" >> "$O2/eval.log" 2>&1 && say "scored $run $ck" || say "eval $run $ck FAILED"; done; done
# pictures with the boxes of a bad and a good seed, to look at why seeds 1 and 3 of A/B give hundreds of false boxes
for run in stab_A_s1 stab_A_s2; do low python3 "$HERE/finder.py" eval "$R/$run" "$NEWC" --takecheck "$TAKECHECK" --keep-partial --ckpt last.pt --out "$O2/sheets-$run.json" --sheets "$O2/sheets-$run" >> "$O2/eval.log" 2>&1; done
say "done: $(ls "$O2"/bench-*.json | wc -l) score files in $O2"
