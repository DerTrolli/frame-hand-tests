#!/bin/bash
# ONE bedtime command for the PC (run inside the handtrain box, detached; see docs/BEDTIME.md):
#   setsid nohup systemd-inhibit --what=idle:sleep --who=bedtime --why=train --mode=block bash ~/handtrain/wt-r3/train/bedtime.sh > ~/handtrain/bedtime.out 2>&1 < /dev/null &
#   bash bedtime.sh --check      # dry check, starts nothing heavy
# Steps (each has a timeout and is skipped on failure; nothing else waits for a failed step):
#   1 update code from git (network; failure is fine, the local copy is used)   2 stop the laptop queue (ssh, failure is fine)
#   3 label the Dec 18 sessions (label_queue.sh, 2 labellers)   4 tonight.sh with SHARD_AB=1   5 morning report
# A router drop at ~03:20 changes nothing here: the only network calls are the first two steps and the report's laptop peek.
# Status: tail ~/handtrain/overnight/progress.txt ; cat ~/handtrain/MORNING.md ; tail ~/handtrain/bedtime.log
CHECK=0; [ "${1:-}" = "--check" ] && CHECK=1
H=$HOME/handtrain
O=${O:-$H/overnight}; WT=${WT:-$H/wt-r3}; REPO=${REPO:-$HOME/Documents/GitHub/frame-hand-tests}
REF=${REF:-origin/claude/rim-and-bedtime}; SHOTS=${SHOTS:-/var/home/trolli/hand-shots}
LQ=${LQ:-$H/labelq18}; LOG=$H/bedtime.log; MORNING=$H/MORNING.md; SINCE=${SINCE:-20261218}
export PATH="$H/bin:$PATH" CODEC_TMP=${CODEC_TMP:-$H/tmp}
mkdir -p "$O/state" "$O/log" "$LQ" "$CODEC_TMP"
say() { echo "$(date '+%m-%d %H:%M:%S') $*" | tee -a "$LOG" >> "$O/progress.txt"; }
laptop() { timeout 40 ssh -o BatchMode=yes -o ConnectTimeout=10 lab "$@"; }
ok() { echo "OK   $*"; }; bad() { echo "FAIL $*"; FAILS=$((FAILS+1)); }
FAILS=0; POLL=${POLL:-120}; SETTLE=${SETTLE:-130}

if [ "$CHECK" = 1 ]; then
  echo "== bedtime check (starts nothing)"
  [ -d "$WT/train" ] && ok "worktree $WT" || bad "no worktree $WT"
  for f in tonight.sh label_queue.sh owl_label.py finder.py morning_report.py codec_files.py codec_test.py merge_boxes.py; do [ -f "$WT/train/$f" ] && ok "$f" || bad "missing $WT/train/$f"; done
  grep -q shardify "$WT/train/finder.py" 2>/dev/null && ok "finder has shardify" || bad "finder.py without shardify (step 1 would update it from $REF)"
  grep -q "SHARD_AB" "$WT/train/tonight.sh" 2>/dev/null && ok "tonight.sh has SHARD_AB" || bad "tonight.sh without SHARD_AB"
  bash -n "$WT/train/tonight.sh" && ok "bash -n tonight.sh" || bad "tonight.sh syntax"
  ffmpeg -hide_banner -encoders 2>/dev/null | grep -q libsvtav1 && ok "ffmpeg with libsvtav1" || bad "no ffmpeg with libsvtav1 (AV1 arm would be skipped)"
  [ -f "$O/REVIEW_DONE" ] && ok REVIEW_DONE || bad "no $O/REVIEW_DONE (chain gate)"
  [ -f "$H/exclude.reviewed.json" ] && ok exclude.reviewed.json || bad "no exclude.reviewed.json (chain gate)"
  [ -f "$O/state/prepare.done" ] && ok "prepare.done (reused)" || echo "note: prepare will run first (~20 min)"
  n=0; for d in "$SHOTS"/${SINCE}*; do [ -f "$d/manifest.json" ] && n=$((n+1)); done; ok "$n sessions ${SINCE}* to label"
  df -BG --output=avail /var/home/trolli | tail -1 | awk '{ if ($1+0 < 100) print "FAIL disk free " $1; else print "OK   disk free " $1 }'
  laptop true && ok "laptop reachable" || echo "note: laptop not reachable now (step 2 is skipped, report says so)"
  python3 "$WT/train/morning_report.py" --out "$H/MORNING.check.md" --no-laptop >/dev/null && ok "morning report writes" || bad "morning report"
  pgrep -af "finder.py (train|prepare)|owl_label.py|tonight.sh|label_queue.sh" | grep -v pgrep && bad "a heavy job already runs" || ok "no heavy job running"
  echo "== $FAILS problem(s)"; exit $((FAILS>0))
fi

say "bedtime.sh starts (pid $$)"
# 1 code
( cd "$REPO" && timeout 120 git fetch -q origin main claude/rim-and-bedtime ) >> "$LOG" 2>&1 || say "git fetch failed (network?): using the local copy"
for r in "$REF" origin/main; do
  if ( cd "$WT" && git cat-file -e "$r:train/finder.py" 2>/dev/null ); then ( cd "$WT" && git checkout -q "$r" -- train ) >> "$LOG" 2>&1 && { say "code from $r"; break; }; fi
done
grep -q shardify "$WT/train/finder.py" || say "WARNING: finder.py has no shardify; shard A/B will fail (skipped by the chain)"
# 2 laptop queue
laptop "touch ~/lab/STOP; pkill -f '[l]ab/queue.sh'; pkill -f '[f]inder.py train .*q20_s'; true" >> "$LOG" 2>&1 && say "laptop queue stopped" || say "laptop unreachable: queue not stopped (it ends by itself after its 3 runs)"
# 3 labelling
touch "$LQ/done.txt" "$LQ/failed.txt"
cd "$WT/train" && SHOTS=$SHOTS OUT=/var/home/trolli/hand-boxes-r4 Q=$LQ SINCE=$SINCE PARTS=2 LABEL_ARGS="--stride 2 --fp16" QUIET=5 \
  setsid nohup bash label_queue.sh >> "$LQ/queue.out" 2>&1 < /dev/null &
QPID=$!
start=$(date +%s)
while :; do
  pending=0
  for d in "$SHOTS"/${SINCE}*; do
    [ -f "$d/manifest.json" ] || continue; s=$(basename "$d")
    grep -qx "$s" "$LQ/done.txt" 2>/dev/null && continue
    c=$(grep -cx "$s" "$LQ/failed.txt" 2>/dev/null); [ "${c:-0}" -ge 2 ] && continue
    pending=$((pending+1))
  done
  [ "$pending" = 0 ] && break
  [ $(( $(date +%s) - start )) -gt 10800 ] && { say "labelling still has $pending sessions after 3 h: moving on"; break; }
  sleep "$POLL"
done
touch "$LQ/STOP"; sleep "$SETTLE"; kill "$QPID" 2>/dev/null
say "labelling finished: done $(wc -w < "$LQ/done.txt") failed $(sort -u "$LQ/failed.txt" | wc -l)"
# periodic report, so partial findings exist even if the chain dies
( while :; do python3 "$WT/train/morning_report.py" --out "$MORNING" >> "$LOG" 2>&1; sleep 1800; done ) &
REP=$!
trap 'kill $REP 2>/dev/null' EXIT
# 4 the chain
rm -f "$O/PAUSE"
cd "$WT/train" && SHARD_AB=1 C4N=${C4N:-/var/home/trolli/hand-cache-r3n-raw2} C4Z=${C4Z:-/var/home/trolli/hand-cache-r3n-av1b} ENC=${ENC:-/var/home/trolli/hand-codec-r3b} \
  bash tonight.sh >> "$H/r3_chain.log" 2>&1
say "chain ended with code $?"
# 5 final report
kill $REP 2>/dev/null
python3 "$WT/train/morning_report.py" --out "$MORNING" >> "$LOG" 2>&1 && say "MORNING.md written" || say "morning report failed"
