#!/bin/bash
# PC smoke test on REAL data, before the student night: 1 epoch on every 30th picture, once WITHOUT and once WITH the three teachers (same seed), to see the loss is finite,
# the GPU memory and the measured seconds per step with and without teachers. Writes to $R/student_smoke_*; the folders can be deleted afterwards. Needs no free GPU time beyond a few minutes.
# usage: TRAIN_PREFIX='<same as student_run.sh>' bash student_smoke.sh
set -o pipefail
H=${H:-$HOME/hand-runs}; R=${R:-$H}
: "${TRAIN_PREFIX:?set TRAIN_PREFIX}"
TEACHERS=${TEACHERS:-"$R/r4_third_twin_ema_s1 $R/r4_third_twin_ema_s2 $R/r4_third_twin_ema_s3"}
TW="$H/hand-twin/hand-shards-r3 $H/hand-twin/hand-shards-r4a $H/hand-twin/hand-shards-r4b"
pgrep -f "finder.py (train|prepare|shardify|eval)|owl_label.py" > /dev/null && { echo "a GPU job is running"; exit 1; }
for mode in plain teachers; do
  O=$R/student_smoke_$mode; rm -rf "$O"
  EXTRA=""; [ $mode = teachers ] && EXTRA="--teachers $TEACHERS --soft-weight 0.5"
  $TRAIN_PREFIX $TW --out "$O" --epochs 1 --every 30 --seed 1 --workers 2 --ema 0.9995 $EXTRA > "$O.log" 2>&1
  echo "== $mode: exit $?"
  grep -m1 "training pictures" "$O.log"; grep -m1 "EMA of the weights" "$O.log" | sed 's/.*horizon/horizon/'
  python3 - "$O" "$O.log" <<'PY'
import json, math, re, sys
h = json.load(open(sys.argv[1] + "/history.json"))[-1]
steps = None
for line in open(sys.argv[2]):
    m = re.search(r"of (\d+) steps", line)
    if m: steps = int(m.group(1)); break
fin = all(math.isfinite(v) for v in h.values() if isinstance(v, (int, float)))
print("epoch row:", json.dumps(h)); print("all numbers finite:", fin)
if steps: print(f"measured: {h['minutes'] * 60 / steps:.3f} s per step over {steps} steps (includes the check evaluation of the epoch)")
PY
done
