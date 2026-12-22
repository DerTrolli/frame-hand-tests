#!/usr/bin/env bash
# render_cues.sh OUTDIR: the four spoken cues of npu_ab.sh as WAVs, from the local Kokoro TTS (voice bm_fable).
# Runs on the PC (same LAN as the TTS). Then copy OUTDIR/*.wav to the Frame's ~/npu-ab/cues/.
set -euo pipefail
out="${1:?usage: render_cues.sh OUTDIR}"
tts="${KOKORO_URL:-http://192.168.178.125:8880/tts}"
mkdir -p "$out"
declare -A lines=(
  [start]="The test starts now. Keep your arms down until you hear: hands up."
  [up]="Hands up. Both hands in front of your chest, palms facing you. Slowly open and close them."
  [rest]="Rest your arms."
  [done]="That's all. Thank you."
)
for k in start up rest done; do
  python3 -c 'import json,sys; print(json.dumps({"text": sys.argv[1], "voice": "bm_fable", "speed": 1.0}))' "${lines[$k]}" |
    curl -fsS -X POST -H 'Content-Type: application/json' --data-binary @- -o "$out/$k.wav" "$tts"
  head -c 4 "$out/$k.wav" | grep -q RIFF || { echo "render_cues: $k.wav is not a WAV" >&2; exit 1; }
  echo "$out/$k.wav: ${lines[$k]}"
done
