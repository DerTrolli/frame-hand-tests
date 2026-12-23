#!/bin/bash
# PC (handtrain box), SHORT: does --fp16 and/or --batch label the same boxes faster? 3 takes, 3 runs, GPU only. Writes $OUT (new). Reads the raw takes and frames file of the ablation.
#   RAW=<ablation raw folder>  FRAMES=<ablation frames_R3.json>  FLAGS='<owl flags WITHOUT --fp16>'  [LIMIT=3] [BATCH=8]  ./speed_check.sh
# Rule (fixed before): a variant is accepted only if on EVERY take union_agree vs the base >= 0.99 (ablation_eval.py's definition) and it is faster by the measured seconds per frame.
# fp16 may already be in use for Dec 19/20; that is no reason to accept it for the other days.
set -uo pipefail
H=${H:-/var/home/trolli}; CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}; OUT=${OUT:-$H/hand-speed}; LIMIT=${LIMIT:-3}; BATCH=${BATCH:-8}
: "${RAW:?}"; : "${FRAMES:?}"; : "${FLAGS:?}"; mkdir -p "$OUT"; ST=$OUT/speed.status; say() { echo "$(date -Is) $*" | tee -a "$ST"; }
pgrep -f "finder.py (train|prepare|shardify|eval)|owl_label.py" > /dev/null && { say "STOP: a GPU job is running"; exit 1; }
export FFMPEG=${FFMPEG:-$H/bin/ffmpeg-host} CODEC_TMP=${CODEC_TMP:-$H/handtrain/tmp}; mkdir -p "$CODEC_TMP"
for v in base fp16 fp16_batch; do
  [ -e "$OUT/$v" ] && { say "STOP: $OUT/$v exists"; exit 1; }
  extra=""; [ $v != base ] && extra="--fp16"; [ $v = fp16_batch ] && extra="--fp16 --batch $BATCH"
  # shellcheck disable=SC2086
  python3 "$CODE/train/owl_label.py" "$RAW" --stride 1 --out "$OUT/$v" --frames-file "$FRAMES" --limit "$LIMIT" --part 1/1 $FLAGS $extra > "$OUT/$v.log" 2>&1 || { say "STOP: $v failed ($OUT/$v.log)"; exit 1; }
  python3 - "$OUT/$v" "$v" <<'PY' | tee -a "$ST"
import json, sys
r = json.load(open(sys.argv[1] + "/summary.json")); fr = sum(st["frames"] for x in r for st in x["cameras"].values()); sec = sum(x["seconds"] for x in r)
print(f"{sys.argv[2]}: {len(r)} takes, {fr} frames, {sec:.0f} s -> {sec / max(1, fr):.3f} s per frame (measured)")
PY
done
python3 - "$CODE" "$OUT" <<'PY' | tee -a "$ST"
import sys
sys.path.insert(0, sys.argv[1] + "/tools/shrink")
import ablation_eval as ae
A, wa = ae.load_arm(sys.argv[2] + "/base")
for v in ("fp16", "fp16_batch"):
    B, wb = ae.load_arm(sys.argv[2] + "/" + v)
    rows, skipped = ae.pair_rows(A, B, wa, wb, 20)
    ok = rows and all(r["agree"] >= 0.99 for r in rows)
    print(f"{v} vs base: " + ", ".join(f"{r['key'][1]} {r['agree']:.3f}" for r in rows) + f" -> {'ACCEPT (if faster)' if ok else 'REJECT'}" + (f"; not counted: {len(skipped)}" if skipped else ""))
PY
