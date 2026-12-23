#!/bin/bash
# End to end on ONE session: finder.py prepare on the raw copy and on the thinned archive with the SAME boxes, then compare the caches.
# usage: e2e_prepare.sh <place/session> <BOXES_DIR with summary.json> [ARCHIVE_ROOT]    run from a separate clone (code_check), not ~/lab/shrink/code
set -eu
S="$1"; BOXES="$2"; ARCH=${3:-$HOME/lab/shrink/compressed/hevc_sw_crf22/recordings}
PY=${PY:-$HOME/lab/finger/w/bin/python}; SES=$(basename "$S"); W=~/lab/shrink/e2e/$SES; CODE=$(cd "$(dirname "$0")/../.." && pwd)
rm -rf "$W"; mkdir -p "$W/shots_raw" "$W/shots_cmp" "$W/boxes"
ln -s ~/lab/shrink/data/recordings/$S "$W/shots_raw/$SES"; ln -s "$ARCH/$S" "$W/shots_cmp/$SES"
ln -s "$(readlink -f "$BOXES/$SES")" "$W/boxes/$SES"
"$PY" -I - "$BOXES/summary.json" "$SES" "$W/boxes/summary.json" <<'PYEOF'
import json, sys
rows = [r for r in json.load(open(sys.argv[1])) if r["session"] == sys.argv[2]]
print("takes with boxes in this session:", len(rows)); assert rows, "no rows for this session in summary.json"
json.dump(rows, open(sys.argv[3], "w"))
PYEOF
for A in raw cmp; do nice -n 10 "$PY" "$CODE/train/finder.py" prepare "$W/shots_$A" "$W/boxes" --out "$W/cache_$A" > "$W/prepare_$A.log" 2>&1; tail -2 "$W/prepare_$A.log"; done
"$PY" -I "$CODE/train/compare_caches.py" "$W/cache_raw" "$W/cache_cmp"
