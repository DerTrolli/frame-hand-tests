#!/bin/bash
# LAPTOP (CPU only, nice 10, work in ~/lab): lossless copy of the TEST-ROOM (bench) sessions into a NEW folder. The NAS originals are only read, never changed.
#   step "size":  one take, three lossless settings, byte sizes side by side (decide the codec from this, not from the earlier FFV1 test)
#   step "all":   CODEC=<winner> all 7 sessions, then verify (bit-exact, also through autolabel.Clip)      nothing is deleted
# usage: ./lossless_bench.sh size   |   BOXES=<bench boxes> ./lossless_bench.sh variants   |   CODEC=ffv1 ./lossless_bench.sh all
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
  variants)
    # 3 bench takes (first take of up to 3 different sessions that have bench boxes), storage variants side by side, into $W/variants (new). Needs BOXES = the bench boxes
    # folder (<session>/<take>.jsonl) on THIS machine. Pass rule: variant_table.py docstring. Originals untouched.
    : "${BOXES:?set BOXES to the bench boxes folder copied to this machine}"
    V=$W/variants; mkdir -p "$V"
    "$PY" - "$BOXES" "$V/takes.txt" "$NAS" <<'PYEOF' || { say "STOP: take selection"; exit 1; }
import glob, json, os, sys
boxes, out, nas = sys.argv[1:4]
sel, seen = [], set()
for S in sorted(glob.glob(os.path.join(nas, "*", "*"))):
    ses = os.path.basename(S)
    if "_bench" not in ses or ses in seen:
        continue
    for j in sorted(glob.glob(os.path.join(boxes, ses, "*.jsonl"))):
        stem = os.path.basename(j)[:-6]
        for d, _, fs in os.walk(S):
            rel = os.path.relpath(d, S)
            if "frames.csv" in fs and rel.replace("/", "_") == stem and os.path.getsize(j) > 0:
                sel.append(f"{os.path.basename(os.path.dirname(S))}/{ses}/{rel}"); seen.add(ses); break
        if ses in seen:
            break
    if len(seen) == 3:
        break
open(out, "w").write("\n".join(sel) + "\n"); print("takes:", sel)
PYEOF
    [ -s "$V/takes.txt" ] || { say "STOP: no bench take with boxes"; exit 1; }
    python3 - "$V" "$NAS" <<'PYEOF'
import json, os, sys
V, nas = sys.argv[1:3]; raw = {}
for line in open(V + "/takes.txt"):
    pl, ses, *t = line.strip().split("/"); take = "/".join(t)
    d = os.path.join(nas, pl, ses, take); raw[f"{ses}/{take}"] = sum(os.path.getsize(os.path.join(d, f)) for f in os.listdir(d) if f.startswith("cam") or f == "frames.csv")
json.dump(raw, open(V + "/raw_bytes.json", "w")); print("raw bytes as stored:", sum(raw.values()))
PYEOF
    while read -r rel; do
      pl=$(echo "$rel" | cut -d/ -f1); ses=$(echo "$rel" | cut -d/ -f2); tk=$(echo "$rel" | cut -d/ -f3-)
      S="$NAS/$pl/$ses"
      for spec in "a_ffv1:L:ffv1" "a_ffv1_ctx:L:ffv1_ctx" "a_x265_lossless:L:x265_lossless" "b_ffv1:S:ffv1" "b_x265_lossless:S:hevc_sw_lossless" "d_every2_ffv1:S2:ffv1" "d_every2_x265_lossless:S2:hevc_sw_lossless" \
                  "c_x265_crf8:N:x265_crf8" "c_x265_crf12:N:x265_crf12" "c_x265_crf16:N:x265_crf16"; do
        name=${spec%%:*}; rest=${spec#*:}; kind=${rest%%:*}; codec=${rest#*:}; O="$V/$name/$ses"; mkdir -p "$O"
        [ -f "$S/manifest.json" ] && cp -n "$S/manifest.json" "$O/manifest.json"
        t0=$SECONDS
        case $kind in
          L) nice -n 10 "$PY" "$CODE/tools/shrink/lossless_copy.py" copy "$S" "$O" --codec "$codec" --only "$tk" --threads 2 >> "$V/$name.log" 2>&1 ;;
          N) nice -n 10 "$PY" "$CODE/tools/shrink/lossless_copy.py" copy "$S" "$O" --codec "$codec" --allow-loss --only "$tk" --threads 2 >> "$V/$name.log" 2>&1 ;;
          S2) nice -n 10 "$PY" "$CODE/train/shrink_session.py" "$S" "$O" --codec "$codec" --stride 2 --labels "$BOXES" --only "$tk" --threads 2 >> "$V/$name.log" 2>&1 ;;
          S) nice -n 10 "$PY" "$CODE/train/shrink_session.py" "$S" "$O" --codec "$codec" --stride 3 --labels "$BOXES" --only "$tk" --threads 2 >> "$V/$name.log" 2>&1 ;;
        esac && say "$name $ses/$tk: ok in $((SECONDS - t0)) s" || say "$name $ses/$tk: FAILED (see $V/$name.log)"
      done
    done < "$V/takes.txt"
    # only the chosen take of each session is kept in the variant (lossless_copy copies the other takes' folders only with --only absent; --only skips them)
    "$PY" "$CODE/tools/shrink/variant_table.py" "$V" --eval "${EVALS:-$V/evals}" 2>&1 | tee "$V/table_sizes.txt" | tail -3 || true ;;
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
  *) echo "usage: size | variants | all"; exit 2 ;;
esac
