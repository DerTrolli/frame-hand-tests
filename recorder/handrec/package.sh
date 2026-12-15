#!/usr/bin/env bash
# Builds the Hand Recording kit for the Steam Frame: hand-rec-kit-<version>.tar.gz with the recorder, the app, the
# arm64 panel helper, glyph pictures and stand-in pose pictures. Needs OPENVR (SDK checkout), aarch64-linux-gnu-g++
# and Pillow. Pose pictures from real recordings and the voice are added on the PC with the kit's finish-on-pc.sh,
# because the recordings and the TTS server are only there (and the pictures never go into the repository).
#   OPENVR=/path/to/openvr recorder/handrec/package.sh OUT_DIR
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
rec="$(dirname "$here")"
out="${1:?usage: package.sh OUT_DIR}"
ver="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$here/handrec.py")"
kit="$out/hand-rec-kit"
rm -rf "$kit" && mkdir -p "$kit/handrec/assets"
"$here/panel/build.sh" >/dev/null
cp "$here/panel/build/handrec-panel" "$kit/handrec/"
cp "$OPENVR/bin/linuxarm64/libopenvr_api.so" "$kit/handrec/"
cp "$rec"/record_shots.py "$rec"/record_poses.py "$rec"/scoring.py "$rec"/fht_wire.py "$rec"/make_voice.py "$kit/"
cp "$here"/start.sh "$here"/handrec.py "$here"/canvas.py "$here"/theme.py "$here"/texts.py "$here"/make_assets.py "$kit/handrec/"
python3 "$here/make_assets.py" fonts "$kit/handrec/assets" >/dev/null
python3 "$here/make_assets.py" poses "$kit/handrec/assets" >/dev/null
cat > "$kit/finish-on-pc.sh" <<'FIN'
#!/usr/bin/env bash
# Run on the PC before copying the kit to the Frame:
#   ./finish-on-pc.sh SHOTS_ROOT KOKORO_URL      e.g. ./finish-on-pc.sh /var/home/trolli/hand-shots http://HOST:8880
# 1. pose pictures cut from the owner's own kept takes (needs Pillow), 2. every spoken sentence from the TTS server.
set -euo pipefail
k="$(cd "$(dirname "$0")" && pwd)"
python3 "$k/handrec/make_assets.py" poses "$k/handrec/assets" --shots-root "${1:?shots root}"
python3 "$k/make_voice.py" --kokoro "${2:?Kokoro URL}" --out "$k/voice"
echo "kit ready: $k"
FIN
chmod +x "$kit/finish-on-pc.sh" "$kit/handrec/start.sh" "$kit/handrec/handrec.py" "$kit/handrec/handrec-panel"
echo "$ver" > "$kit/VERSION"
(cd "$kit" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
tar -C "$out" -czf "$out/hand-rec-kit-$ver.tar.gz" hand-rec-kit
sha256sum "$out/hand-rec-kit-$ver.tar.gz"
