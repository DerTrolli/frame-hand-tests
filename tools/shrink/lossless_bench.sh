#!/bin/bash
# LAPTOP (CPU only, nice 10, work in ~/lab): lossless copy of the TEST-ROOM (bench) sessions into a NEW folder. The NAS originals are only read, never changed.
#   step "size":  one take, three lossless settings, byte sizes side by side (decide the codec from this, not from the earlier FFV1 test)
#   step "all":   CODEC=<winner> all 7 sessions, then verify (bit-exact, also through autolabel.Clip)      nothing is deleted
# usage: ./lossless_bench.sh size   |   CODEC=ffv1 ./lossless_bench.sh all
set -u
NAS=${NAS:-/mnt/nas/trolli/Handtracking Data/recordings}; W=${W:-$HOME/lab/shrink/lossless-bench}; CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}
PY=${PY:-$HOME/lab/finger/w/bin/python}; export CODEC_TMP=${CODEC_TMP:-$HOME/lab/shrink/tmp}; mkdir -p "$W" "$CODEC_TMP"; ST=$W/lossless.status
say() { echo "$(date -Is) $*" | tee -a "$ST"; }
mapfile -t SES < <(find "$NAS" -mindepth 2 -maxdepth 2 -type d | grep -E '_bench[a-z0-9]*(_|/|$)' | sort)
say "bench sessions found: ${#SES[@]} (expected 7)"; [ ${#SES[@]} -eq 7 ] || { say "STOP: not 7"; exit 1; }
du -sb "${SES[@]}" | awk '{s+=$1} END {print "raw bytes on the NAS:", s}' | tee -a "$ST"
case "${1:-}" in
  size)
    S=${SES[0]}; T=$(find "$S" -name frames.csv | head -1 | xargs dirname); rel=${T#$S/}
    mkdir -p "$W/size/src/$rel"; for f in "$T"/*; do ln -sf "$f" "$W/size/src/$rel/"; done
    for c in ffv1 ffv1_ctx x265_lossless; do
      t0=$SECONDS; nice -n 10 "$PY" "$CODE/tools/shrink/lossless_copy.py" copy "$W/size/src" "$W/size/$c" --codec $c --threads 2 2>&1 | tail -2 | tee -a "$ST"; say "$c took $((SECONDS - t0)) s"
      echo "$c: $(du -sbL "$W/size/$c" | cut -f1) bytes of $(du -sbL "$W/size/src" | cut -f1) raw" | tee -a "$ST"
    done ;;
  all)
    : "${CODEC:?set CODEC to the winner of the size step}"
    for S in "${SES[@]}"; do
      P=$(basename "$(dirname "$S")"); N=$(basename "$S"); say "copy $P/$N"
      nice -n 10 "$PY" "$CODE/tools/shrink/lossless_copy.py" copy "$S" "$W/$CODEC/$P/$N" --codec "$CODEC" --threads 2 >> "$W/copy.log" 2>&1 || say "copy $P/$N: failures, see copy.log"
    done
    for S in "${SES[@]}"; do P=$(basename "$(dirname "$S")"); N=$(basename "$S")
      nice -n 10 "$PY" "$CODE/tools/shrink/lossless_copy.py" verify "$S" "$W/$CODEC/$P/$N" >> "$W/verify.log" 2>&1 && say "verify $P/$N: OK" || say "verify $P/$N: FAILED"
    done
    say "sizes: $(du -sb "$W/$CODEC" | cut -f1) bytes of the copy; $(grep -c 'every frame identical' "$W/verify.log") takes verified, $(grep -c FAIL "$W/verify.log") failed" ;;
  *) echo "usage: size | all"; exit 2 ;;
esac
