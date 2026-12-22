#!/bin/bash
# PC (inside the handtrain box): score the storage variants of 3 test-room takes with the EXISTING models A2 and B2. Reads only; writes $OUT (new). No training, no GPU needed (eval of a small cache).
#   VARIANTS=<lab variants folder copied here: <variant>/<session>/<take>, takes.txt, raw_bytes.json>  RAWSHOTS=<folder with the ORIGINAL sessions of those 3 takes: <session>/<take>, manifest.json>
#   BOXES=<bench boxes folder, with summary.json>  A2=<run folder>  B2=<run folder>  [OUT=~/hand-variants]  ./variants_pc.sh
# Each variant is prepared with the SAME boxes as the raw pictures (finder.py prepare), each model scores each cache with its own check-chosen threshold (finder.py eval), then variant_table.py applies the rule.
set -uo pipefail
H=${H:-/var/home/trolli}; CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}; OUT=${OUT:-$H/hand-variants}; SIZE=${SIZE:-384}
: "${VARIANTS:?}"; : "${RAWSHOTS:?}"; : "${BOXES:?}"; : "${A2:?}"; : "${B2:?}"
ST=$OUT/variants.status; mkdir -p "$OUT/evals" "$OUT/boxes"; say() { echo "$(date -Is) $*" | tee -a "$ST"; }; stop() { say "STOP: $*"; exit 1; }
export FFMPEG=${FFMPEG:-$H/bin/ffmpeg-host} CODEC_TMP=${CODEC_TMP:-$H/handtrain/tmp}; mkdir -p "$CODEC_TMP"
# boxes: only the sessions of the 3 takes, summary.json cut to those takes
python3 - "$BOXES" "$VARIANTS/takes.txt" "$OUT/boxes" <<'PYEOF' || stop "boxes selection"
import json, os, shutil, sys
boxes, takes, out = sys.argv[1:4]
want = {(l.split("/")[1], "/".join(l.strip().split("/")[2:])) for l in open(takes) if l.strip()}
rows = [r for r in json.load(open(boxes + "/summary.json")) if (r["session"], r["take"]) in want]
assert len(rows) == len(want), f"boxes cover {len(rows)} of {len(want)} takes"
for ses in {s for s, _ in want}:
    os.makedirs(f"{out}/{ses}", exist_ok=True)
    for _, t in [w for w in want if w[0] == ses]:
        shutil.copy(f"{boxes}/{ses}/{t.replace('/', '_')}.jsonl", f"{out}/{ses}/")
json.dump(rows, open(out + "/summary.json", "w")); print(len(rows), "takes")
PYEOF
run_variant() {   # run_variant NAME ROOT   (ROOT = folder of session folders)
  local n=$1 root=$2
  [ -e "$OUT/cache_$n" ] || python3 "$CODE/train/finder.py" prepare "$root" "$OUT/boxes" --out "$OUT/cache_$n" --size $SIZE > "$OUT/prepare_$n.log" 2>&1 || stop "prepare $n failed ($OUT/prepare_$n.log)"
  for m in A2 B2; do eval "run=\$$m"
    python3 "$CODE/train/finder.py" eval "$run" "$OUT/cache_$n" --out "$OUT/evals/${m}__$n.json" > "$OUT/eval_${m}_$n.log" 2>&1 || stop "eval $m on $n failed"
  done; say "$n: scored by A2 and B2"
}
run_variant raw "$RAWSHOTS"
for v in $(ls -d "$VARIANTS"/*/ | xargs -n1 basename); do run_variant "$v" "$VARIANTS/$v"; done
python3 "$CODE/tools/shrink/variant_table.py" "$VARIANTS" --eval "$OUT/evals" | tee "$OUT/variant_table.txt" | tail -14
say "done: $OUT/variant_table.txt"
