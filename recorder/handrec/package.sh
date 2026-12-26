#!/usr/bin/env bash
# Builds the Trolli Tools tab + hand recorder kit for the Steam Frame: one top folder hand-rec-kit-<version>/ with
# VERSION, trolli-tab, install.sh, uninstall.sh, the recorder, the app, the arm64 panel helper, glyph pictures and
# stand-in pose pictures. Needs OPENVR (SDK checkout), aarch64-linux-gnu-g++ and Pillow.
# Pose pictures from real recordings and the voice are added on the PC with the kit's finish-on-pc.sh (recordings and
# the TTS server are only there; the pictures never go into the repository). It writes SHA256SUMS and the tarball.
#   OPENVR=/path/to/openvr recorder/handrec/package.sh OUT_DIR
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
rec="$(dirname "$here")"
out="${1:?usage: package.sh OUT_DIR}"
ver="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$here/handrec.py")"
name="hand-rec-kit-$ver"
kit="$out/$name"
rm -rf "$kit" && mkdir -p "$kit/handrec/assets" "$kit/handrec/fonts"
"$here/panel/build.sh" >/dev/null
cp "$here/panel/build/handrec-panel" "$OPENVR/bin/linuxarm64/libopenvr_api.so" "$kit/handrec/"
cp "$rec"/record_shots.py "$rec"/record_poses.py "$rec"/scoring.py "$rec"/fht_wire.py "$rec"/make_voice.py "$rec"/voicecmd.py "$rec"/encode_session.py \
   "$rec"/headwatch.py "$rec"/findcheck.py "$rec"/lang.py "$rec"/lang_*.json "$kit/"
cp "$here"/trolli-tab "$here"/install.sh "$here"/uninstall.sh "$kit/"
cp "$here"/start.sh "$here"/handrec.py "$here"/ghost.py "$here"/handcheck.py "$here"/canvas.py "$here"/theme.py "$here"/texts.py "$here"/trollimode.py "$here"/compress.py "$here"/eyes.py "$here"/eyes3.py "$here"/eyes_pupils.py "$here"/eyesound.py "$here"/eyecard.py "$here"/eye_run_length.py "$here"/gamemodes.py "$here"/review.py "$here"/timeline.py "$here"/coverage.py "$here"/anatomy.py "$here"/moves.py \
   "$here"/make_assets.py "$here"/README.md "$here"/focus.json "$kit/handrec/"
cp "$here"/fonts/* "$kit/handrec/fonts/"
python3 "$here/make_assets.py" fonts "$kit/handrec/assets" >/dev/null
python3 "$here/make_assets.py" poses "$kit/handrec/assets" >/dev/null
echo "$ver" > "$kit/VERSION"
git -C "$here" rev-parse --short HEAD > "$kit/handrec/BUILD" 2>/dev/null || echo unknown > "$kit/handrec/BUILD"
cat > "$kit/finish-on-pc.sh" <<'FIN'
#!/usr/bin/env bash
# Run on the PC before the kit goes to the Frame (or into the installer):
#   ./finish-on-pc.sh SHOTS_ROOT KOKORO_URL [BOXES_ROOT]
#   e.g. ./finish-on-pc.sh /var/home/trolli/hand-shots http://HOST:8880 /var/home/trolli/hand-boxes-large
#   KOKORO_URL "-" renders the voice offline with espeak-ng (no server)
#   SHOTS_ROOT "-" keeps the stand-in pictures: the public build for the installer (no real hands or rooms in it)
# 1. a pose picture per shot from the owner's kept takes (tight crops with the teacher's hand boxes), needs Pillow
# 2. every spoken sentence from the TTS server, so the headset needs no network
# 3. SHA256SUMS and ../hand-rec-kit-<version>.tar.gz with its sha256
set -euo pipefail
k="$(cd "$(dirname "$0")" && pwd)"
boxes=()
[ -n "${3:-}" ] && boxes=(--boxes-root "$3")
if [ "${1:?shots root, or - for stand-ins}" != "-" ]; then
  python3 "$k/handrec/make_assets.py" poses "$k/handrec/assets" --shots-root "$1" "${boxes[@]}"
fi
#    KOKORO_URL "-": no server, the offline espeak-ng voice (plainer; what the public CI kit uses)
kok=(--kokoro "${2:?Kokoro URL, or - for the offline espeak-ng voice}")
[ "$2" = "-" ] && kok=()
python3 "$k/make_voice.py" "${kok[@]}" --out "$k/voice" | tail -1
# 2b. German (lang_de.json), Piper Thorsten high (Trolli's pick, Dec 17), offline on this PC or the laptop:
#     PIPER_PY=<python with piper-tts 1.9.2> PIPER_DE=<path>/de_DE-thorsten-high.onnx ./finish-on-pc.sh ...
#     Without them the German setting falls back to the English voice (the cards are still German).
if [ -n "${PIPER_DE:-}" ]; then
  "${PIPER_PY:-python3}" "$k/make_voice.py" --lang de --piper "$PIPER_DE" --out "$k/voice/de" | tail -5 \
    || echo "German voice NOT rendered (see above); the kit falls back to the English voice"
fi
# 4. optional, VOSK_PY=3.x (the Frame's python3 version, 3.14 since Dec 2026): offline voice commands ("yes", "next", ...). Vosk + cffi
#    wheels for arm64 into pylib/, the small English model (about 40 MB) into vosk-model/, the German one into
#    vosk-model-de/.
if [ -n "${VOSK_PY:-}" ]; then
  tmp="$(mktemp -d)"
  python3 -m pip download vosk cffi --platform manylinux2014_aarch64 --platform manylinux_2_17_aarch64 \
    --python-version "$VOSK_PY" --only-binary=:all: --no-deps -d "$tmp/w" -q
  # pure-python helpers (srt has no wheel on PyPI: build them here, they run anywhere)
  python3 -m pip wheel pycparser srt tqdm requests websockets charset-normalizer idna urllib3 certifi \
    --no-deps --no-binary charset-normalizer -w "$tmp/w" -q
  mkdir -p "$k/pylib" && for w in "$tmp"/w/*.whl; do python3 -m zipfile -e "$w" "$k/pylib"; done
  curl -fsSL -o "$tmp/m.zip" https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
  python3 -m zipfile -e "$tmp/m.zip" "$tmp/m" && rm -rf "$k/vosk-model" && mv "$tmp"/m/vosk-model-small-en-us-0.15 "$k/vosk-model"
  # German commands (ja, weiter, nochmal, stopp, Pause): the small German model (about 45 MB, Apache 2.0)
  curl -fsSL -o "$tmp/de.zip" https://alphacephei.com/vosk/models/vosk-model-small-de-0.15.zip
  python3 -m zipfile -e "$tmp/de.zip" "$tmp/de" && rm -rf "$k/vosk-model-de" && mv "$tmp"/de/vosk-model-small-de-0.15 "$k/vosk-model-de"
  rm -rf "$tmp"
  echo "voice commands: $(ls "$k/pylib" | grep -c .) python entries, model $(du -sh "$k/vosk-model" | cut -f1)"
fi
"$k/seal.sh"
FIN
cat > "$kit/seal.sh" <<'SEAL'
#!/usr/bin/env bash
# Writes SHA256SUMS over every file and packs ../<folder>.tar.gz; prints the tarball's sha256.
set -euo pipefail
k="$(cd "$(dirname "$0")" && pwd)"
t="$(mktemp)"
(cd "$k" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > "$t")
mv "$t" "$k/SHA256SUMS" && chmod 644 "$k/SHA256SUMS"
tar -C "$(dirname "$k")" -czf "$k.tar.gz" "$(basename "$k")"
sha256sum "$k.tar.gz"
SEAL
chmod +x "$kit/finish-on-pc.sh" "$kit/seal.sh" "$kit/trolli-tab" "$kit/install.sh" "$kit/uninstall.sh" \
  "$kit/handrec/start.sh" "$kit/handrec/handrec.py" "$kit/handrec/handrec-panel"
"$kit/seal.sh"
