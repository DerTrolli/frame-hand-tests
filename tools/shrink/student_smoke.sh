#!/bin/bash
# PC smoke test on REAL data, before the student night: 1 epoch on every 30th picture, once WITHOUT and once WITH the three teachers (same seed), to see the loss is finite,
# the GPU memory and the measured seconds per step with and without teachers. Writes to $R/student_smoke_*; the folders can be deleted afterwards. Needs no free GPU time beyond a few minutes.
# usage: TRAIN_PREFIX='<same as student_run.sh>' bash student_smoke.sh
set -o pipefail
H=${H:-$HOME}; R=${R:-$H/hand-runs}; CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}
: "${TRAIN_PREFIX:?set TRAIN_PREFIX}"
TEACHERS=${TEACHERS:-"$R/r4_third_twin_ema_s1 $R/r4_third_twin_ema_s2 $R/r4_third_twin_ema_s3"}
TW="$H/hand-twin/hand-shards-r3 $H/hand-twin/hand-shards-r4a $H/hand-twin/hand-shards-r4b"
. "$CODE/tools/shrink/gpu_busy.sh"; gpu_busy && { echo "a GPU job is running"; exit 1; }
for mode in plain teachers; do
  O=$R/student_smoke_$mode; rm -rf "$O"
  EXTRA=""; [ $mode = teachers ] && EXTRA="--teachers $TEACHERS --soft-weight 0.5"
  $TRAIN_PREFIX $TW --out "$O" --epochs 1 --every 30 --seed 1 --workers 2 --ema 0.9995 $EXTRA > "$O.log" 2>&1
  echo "== $mode: exit $?"
  grep -m1 "training pictures" "$O.log"; grep -m1 "EMA of the weights" "$O.log" | sed 's/.*horizon/horizon/'
  python3 - "$O" <<'PY'
import json, math, sys
h = json.load(open(sys.argv[1] + "/history.json"))[-1]
fin = all(math.isfinite(v) for v in h.values() if isinstance(v, (int, float)))
print("epoch row:", json.dumps(h)); print("all numbers finite:", fin)
print(f"measured: {h['train_seconds'] / h['steps']:.4f} s per training step over {h['steps']} steps ({h['train_seconds']} s of training in the epoch, check evaluation not included)")
if "soft_heat" in h:
    print(f"soft_heat / label heat = {h['soft_heat'] / h['heat']:.2f}   (expected from the loss design: about 0.5 to 1.5 in epoch 1; outside 0.2 to 3 = do not start)")
PY
done
