#!/usr/bin/env bash
# Daytime dry run of tonight.sh on ONE small session: scratch folders, CPU only, 1 epoch, 2 workers, nice 19, no
# waiting for other jobs, no old caches. It exercises every step (tests, boxes merge, prepare, codec encode/cache,
# raw arm, compressed arm, compare) and costs about one core. It never writes outside $D.
#   bash tonight_dry.sh [SESSION_NAME]       default: the first 20261217 session that has boxes in hand-boxes-r4
#   rm -r $D afterwards if you like (only files this script made; nothing else is touched)
set -u
SHOTS=${SHOTS:-/var/home/trolli/hand-shots}
BOXES=${BOXES:-/var/home/trolli/hand-boxes-r4}
D=${D:-$HOME/handtrain/dry}
P=${P:-$HOME/handtrain/venv/bin/python}
SES=${1:-}
[ -n "$SES" ] || SES=$(cd "$BOXES" && ls -d 20261217_* 2>/dev/null | head -1)
[ -n "$SES" ] && [ -d "$SHOTS/$SES" ] && [ -d "$BOXES/$SES" ] || { echo "no session with boxes found ($SES)"; exit 2; }
mkdir -p "$D/shots" "$D/boxes" "$D/o"
[ -d "$D/shots/$SES" ] || cp -rs "$SHOTS/$SES" "$D/shots/$SES"      # real folders, symlinked files: nothing big is copied
[ -d "$D/boxes/$SES" ] || cp -r "$BOXES/$SES" "$D/boxes/$SES"
echo '{}' > "$D/exclude.json"
cd "$(dirname "$0")" || exit 2
echo "dry run on $SES, scratch $D"
DRY=1 P="$P" S="$D/shots" R="$D/runs" O="$D/o" BQ="$D/boxes" B3="$D/boxes" B3B="$D/none" \
BN="$D/b-n" BA="$D/b-a" EXCL="$D/exclude.json" C4A="$D/c-a" C4N="$D/c-n" C4Z="$D/c-z" ENC="$D/enc" \
TODAY="${SES%%_*}" HOLDOUTS="dry:" SEEDS=1 BASE="" XTRA="--epochs 1 --batch 8 --device cpu" WORKERS=2 \
ENC_ARGS="--max-frames 150" nice -n 19 ionice -c3 bash ./tonight.sh
echo "--- progress"; cat "$D/o/progress.txt"; echo "--- compare"; cat "$D/o/R3-COMPARE.md" 2>/dev/null
