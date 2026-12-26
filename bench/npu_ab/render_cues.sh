#!/usr/bin/env bash
# render_cues.sh OUTDIR: the five spoken cues of npu_ab.sh as WAVs, from the local Kokoro TTS (voice bm_fable).
# Runs on the PC (same LAN as the TTS); pass its address as KOKORO_URL (kept out of the repository). Then copy OUTDIR/*.wav to the Frame's ~/npu-ab/cues/.
set -euo pipefail
out="${1:?usage: render_cues.sh OUTDIR}"
tts="${KOKORO_URL:?set KOKORO_URL to the Kokoro TTS address, http://HOST:8880/tts (not stored in the repository)}"
mkdir -p "$out"
declare -A lines=(
  [rest]="Rest."
  [up]="Hold up."
  [open]="Open."
  [close]="Close."
  [done]="That's all."
)
for k in rest up open close done; do
  python3 -c 'import json,sys; print(json.dumps({"text": sys.argv[1], "voice": "bm_fable", "speed": 1.0}))' "${lines[$k]}" |
    curl -fsS -X POST -H 'Content-Type: application/json' --data-binary @- -o "$out/$k.wav" "$tts"
  head -c 4 "$out/$k.wav" | grep -q RIFF || { echo "render_cues: $k.wav is not a WAV" >&2; exit 1; }
  echo "$out/$k.wav: ${lines[$k]}"
done
