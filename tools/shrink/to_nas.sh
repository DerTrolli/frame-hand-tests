#!/bin/bash
# Copy the converted folder to a NEW folder on the NAS (never into recordings/), then checksum-verify. Raw is never touched.
# usage: CODEC=hevc_sw_crf22 ./to_nas.sh
set -u
cd ~/lab/shrink
CODEC=${CODEC:-hevc_sw_crf22}
NAS="/mnt/nas/trolli/Handtracking Data"
SRC=~/lab/shrink/compressed/$CODEC/recordings
DST="$NAS/recordings-$CODEC-thinned"
[ -d "$SRC" ] || { echo "no $SRC"; exit 2; }
[ "$DST" != "$NAS/recordings" ] || exit 2
if [ -e "$DST" ] && [ -n "$(ls -A "$DST" 2>/dev/null)" ]; then echo "note: $DST exists (resuming a copy of the same set)"; fi
need=$(du -sb "$SRC" | cut -f1); avail=$(df -B1 --output=avail "$NAS" | tail -1)
echo "need=$need avail=$avail"; [ $((avail - need)) -gt 200000000000 ] || { echo "ABORT: NAS would have under 200 GB free"; exit 2; }
mkdir -p "$DST"
echo "COPY START $(date -Is)"; nice -n 10 rsync -ar --partial "$SRC/" "$DST/"; rc=$?; echo "COPY END rc=$rc $(date -Is)"; [ $rc -eq 0 ] || exit $rc
echo "VERIFY START $(date -Is)"; nice -n 10 rsync -anrc --itemize-changes "$SRC/" "$DST/" > verify_nas_diff.txt; echo "VERIFY END rc=$? differences=$(grep -c '^[<>ch.][fdLDS]' verify_nas_diff.txt) $(date -Is)"
