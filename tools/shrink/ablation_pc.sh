#!/bin/bash
# PC (inside the handtrain box), ONE unit, gated. RELABEL ABLATION on the pilot's takes: separates flags/determinism, frame spacing and compression.
# Writes only $OUT (new). Deletes nothing. Raw takes come from the laptop (lab:~/lab/shrink/data/recordings), read-only.
#   CUR=<current boxes folder>  PILOT=<pilot folder: pilot_takes.txt, shots/, boxes/>  FLAGS='<the pilot owl_label flags, EXACTLY>'  nohup ./ablation_pc.sh > ablation.log 2>&1 &
# FLAGS must be the flags the pilot ran with (model, --max-area, --min-cover, --thr, --fp16 or not) because P (the pilot's boxes) is reused as arm P. They are written to the status file.
# Arms: R3 = raw pictures at the archive's kept frames; R2 = raw pictures at C's own frames; P = pilot boxes (archive pictures); C = current boxes.
#   flags = R2 vs C, spacing = R3 vs R2, compression = P vs R3, pilot = P vs C. Rules (set before the numbers): docs/RELABEL-ON-ARCHIVE.md section 9.
set -uo pipefail
H=${H:-/var/home/trolli}; CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}; OUT=${OUT:-$H/hand-ablation}; ST=$OUT/ablation.status
LABRAW=lab/shrink/data/recordings; SPF=${SPF:-0.254}      # seconds per frame as MEASURED in the pilot (pilot_eval.txt)
: "${CUR:?}"; : "${PILOT:?}"; : "${FLAGS:?set FLAGS to the exact owl_label flags of the pilot}"
mkdir -p "$OUT"; say() { echo "$(date -Is) $*" | tee -a "$ST"; }; stop() { say "STOP: $*"; exit 1; }
[ -f "$CUR/summary.json" ] && [ -f "$PILOT/pilot_takes.txt" ] && [ -d "$PILOT/boxes" ] && [ -d "$PILOT/shots" ] || stop "CUR or PILOT folder incomplete"
for d in raw boxes-R2 boxes-R3; do [ -e "$OUT/$d" ] && stop "$OUT/$d exists (move it aside: nothing is overwritten)"; done
say "flags (must equal the pilot's): $FLAGS"; say "codebase $(git -C "$CODE" log -1 --format=%h 2>/dev/null)"
python3 "$CODE/tools/shrink/frames_file.py" --archive "$PILOT/shots" "$OUT/frames_R3.json" --takes "$PILOT/pilot_takes.txt" | tee -a "$ST" || stop "frames file R3"
python3 "$CODE/tools/shrink/frames_file.py" --boxes "$CUR" "$OUT/frames_R2.json" --takes "$PILOT/pilot_takes.txt" | tee -a "$ST" || stop "frames file R2 (a pilot take is missing in CUR)"
python3 - "$OUT" "$SPF" <<'PY' | tee -a "$ST"
import json, sys
for k in ("R3", "R2"):
    n = sum(len(v) for ts in json.load(open(f"{sys.argv[1]}/frames_{k}.json")).values() for nodes in ts.values() for v in nodes.values())
    print(f"arm {k}: {n} frames; at the pilot's measured {sys.argv[2]} s/frame that is {n * float(sys.argv[2]) / 60:.0f} min (a calculation from that rate, not a new measurement)")
PY
mkdir -p "$OUT/raw"
while read -r rel; do
  ps=$(echo "$rel" | cut -d/ -f1,2); ses=$(echo "$rel" | cut -d/ -f2); tk=$(echo "$rel" | cut -d/ -f3-)
  mkdir -p "$OUT/raw/$ses/$(dirname "$tk")"
  rsync -a "lab:$LABRAW/$ps/$tk/" "$OUT/raw/$ses/$tk/" || stop "fetch raw $rel"
  rsync -a "lab:$LABRAW/$ps/manifest.json" "$OUT/raw/$ses/manifest.json" || stop "manifest $ses"
  [ -f "$OUT/raw/$ses/$tk/frames.csv" ] || stop "$rel: no frames.csv in the raw fetch"
done < "$PILOT/pilot_takes.txt"
say "raw fetched: $(du -sh "$OUT/raw" | cut -f1)"
t=0; until ! pgrep -f "finder.py (train|prepare|shardify|eval)|owl_label.py|label_queue.sh|relabel_chain.sh|noise_run.sh|night_pc.sh" > /dev/null; do
  sleep 120; t=$((t+120)); [ $t -lt ${MAX_WAIT_S:-50400} ] || stop "waited 14 h for the GPU"; done
say "GPU free, labelling"
export FFMPEG=${FFMPEG:-$H/bin/ffmpeg-host} CODEC_TMP=${CODEC_TMP:-$H/handtrain/tmp}; mkdir -p "$CODEC_TMP"
for k in R3 R2; do
  t0=$(date +%s)
  # shellcheck disable=SC2086
  nice -n 10 python3 "$CODE/train/owl_label.py" "$OUT/raw" --stride 1 --out "$OUT/boxes-$k" --frames-file "$OUT/frames_$k.json" $FLAGS > "$OUT/owl-$k.log" 2>&1 || stop "owl_label $k failed (tail: $(tail -3 "$OUT/owl-$k.log" | tr '\n' ' '))"
  say "$k labelled in $(( $(date +%s) - t0 )) s wall"
done
python3 "$CODE/tools/shrink/ablation_eval.py" C="$CUR" R2="$OUT/boxes-R2" R3="$OUT/boxes-R3" P="$PILOT/boxes" | tee "$OUT/ablation_eval.txt" | tail -4 | tee -a "$ST"
{ echo "== time filter replay, P vs C"; python3 "$CODE/tools/shrink/filter_replay.py" "$PILOT/boxes" "$CUR" --min-cover "${MINCOVER:-0.15}"
  echo; echo "== time filter replay, P vs R2"; python3 "$CODE/tools/shrink/filter_replay.py" "$PILOT/boxes" "$OUT/boxes-R2" --min-cover "${MINCOVER:-0.15}"; } > "$OUT/filter_replay.txt" 2>&1
say "done: $OUT/ablation_eval.txt, $OUT/filter_replay.txt"
