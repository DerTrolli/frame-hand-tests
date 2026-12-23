#!/bin/bash
# PC (inside the handtrain box), self-starting, gated. RELABEL PILOT: label a few takes of the compressed archive with owl_label.py into a NEW folder and
# compare with the current boxes. Nothing is deleted or overwritten; only $PILOT is written.
#   CUR=<current boxes folder with summary.json>  [MODEL=..] [MAXAREA=..] [MINCOVER=..] [PER_CLASS=3]  nohup ./pilot_relabel.sh > pilot.log 2>&1 &
# Steps: 1 choose pilot takes (fast / crossed / lap) that are in CUR and in the lab archive   2 fetch ONLY those takes + session manifest.json from the lab
#        3 WAIT until the night chain has ended and no GPU job runs   4 owl_label --stride 1   5 pilot_eval.py (limits in docs/RELABEL-ON-ARCHIVE.md)
# The flags of the run that made CUR (model, --max-area, --min-cover, --thr) are NOT recorded in the repo: pass them in MODEL/MAXAREA/MINCOVER or the comparison mixes two things.
set -u
H=${H:-/var/home/trolli}; R=$H/hand-runs; CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}; PILOT=${PILOT:-$H/hand-pilot-relabel}; ST=$PILOT/pilot.status   # CODE defaults to the clone this script lives in
LABROOT=lab/shrink/compressed/hevc_sw_crf22/recordings; LABRAW=lab/shrink/data/recordings; PER=${PER_CLASS:-3}
: "${CUR:?set CUR to the current boxes folder (summary.json + <session>/<take>.jsonl)}"
mkdir -p $PILOT; say() { echo "$(date -Is) $*" | tee -a "$ST"; }; stop() { say "STOP: $*"; exit 1; }
[ -f "$CUR/summary.json" ] || stop "$CUR/summary.json missing"
ssh -o ConnectTimeout=10 lab "cd $LABROOT && find . -name compressed.json" 2>/dev/null | sed 's|^\./||; s|/compressed.json$||' | sort > $PILOT/archive_takes.txt
[ -s $PILOT/archive_takes.txt ] || stop "cannot list the lab archive"
python3 - "$CUR/summary.json" $PILOT/archive_takes.txt $PER $PILOT/pilot_takes.txt <<'PYEOF' || stop "pilot take selection failed (see message above)"
import json, re, sys
cur = {(r["session"], r["take"]) for r in json.load(open(sys.argv[1])) if r.get("hands")}
arch = [l.strip() for l in open(sys.argv[2]) if l.strip()]
per = int(sys.argv[3]); out = []
for name, rx in (("fast", r"g17|fast"), ("crossed", r"cross"), ("lap", r"lap")):
    got = [a for a in arch if re.search(rx, a) and (a.split("/")[1], "/".join(a.split("/")[2:])) in cur][:per]
    print(name, len(got), got)
    if not got: sys.exit(f"class {name}: no take that is in the current boxes AND in the archive")
    out += got
open(sys.argv[4], "w").write("\n".join(out) + "\n")
PYEOF
say "pilot takes: $(wc -l < $PILOT/pilot_takes.txt)"
rm -rf $PILOT/shots; mkdir -p $PILOT/shots
while read -r rel; do
  ps=$(echo "$rel" | cut -d/ -f1,2); ses=$(echo "$rel" | cut -d/ -f2); tk=$(echo "$rel" | cut -d/ -f3-)
  mkdir -p "$PILOT/shots/$ses/$(dirname "$tk")"
  rsync -a "lab:$LABROOT/$rel/" "$PILOT/shots/$ses/$tk/" || stop "fetch $rel"
  rsync -a "lab:$LABRAW/$ps/manifest.json" "$PILOT/shots/$ses/manifest.json" || stop "manifest of $ses"
  [ -f "$PILOT/shots/$ses/$tk/compressed.json" ] && [ -f "$PILOT/shots/$ses/$tk/frames.csv" ] || stop "$rel incomplete"
done < $PILOT/pilot_takes.txt
say "fetched: $(du -sh $PILOT/shots | cut -f1)"
say "waiting for the night chain to end and the GPU to be free"
# Only lines written AFTER this wait starts count (the status file is appended to: an old STOP or "chain finished" must not trigger it). If the chain
# is not running at all (no new lines, file untouched for 30 min) and no GPU job runs, the wait ends too.
CS=$R/chain_pc.status; base=$(wc -l < "$CS" 2>/dev/null || echo 0); t=0
gpu_idle() { ! pgrep -f "finder.py (train|prepare|shardify|eval)|owl_label.py|label_queue.sh" > /dev/null; }
until gpu_idle && { [ ! -f "$CS" ] || tail -n +$((base + 1)) "$CS" | grep -qE 'chain finished|STOP' || [ -z "$(find "$CS" -mmin -30)" ]; }; do
  sleep 120; t=$((t+120)); [ $t -lt ${MAX_WAIT_S:-50400} ] || stop "waited 14 h for the GPU"; done
say "GPU free, labelling"
export FFMPEG=${FFMPEG:-$H/bin/ffmpeg-host} CODEC_TMP=${CODEC_TMP:-$H/handtrain/tmp}; mkdir -p "$CODEC_TMP"
[ -x "$FFMPEG" ] || stop "FFMPEG wrapper $FFMPEG missing (a script that runs: distrobox-host-exec /usr/bin/ffmpeg \"\$@\")"
ARGS=(--stride 1 --out $PILOT/boxes); [ -n "${MODEL:-}" ] && ARGS+=(--model "$MODEL"); [ -n "${MAXAREA:-}" ] && ARGS+=(--max-area "$MAXAREA"); [ -n "${MINCOVER:-}" ] && ARGS+=(--min-cover "$MINCOVER")
rm -rf $PILOT/boxes; t0=$(date +%s)
nice -n 10 python3 $CODE/train/owl_label.py $PILOT/shots "${ARGS[@]}" > $PILOT/owl.log 2>&1 || stop "owl_label failed (tail: $(tail -3 $PILOT/owl.log | tr '\n' ' '))"
say "labelled in $(( $(date +%s) - t0 )) s wall; first lines of the log: $(head -2 $PILOT/owl.log | tr '\n' ' ')"
python3 $CODE/tools/shrink/pilot_eval.py "$CUR" $PILOT/boxes | tee $PILOT/pilot_eval.txt | tail -12; say "done: $(tail -1 $PILOT/pilot_eval.txt)"
