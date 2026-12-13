#!/usr/bin/env bash
# setup_bench.sh: everything the replay bench needs, in .cache/ (git-ignored), on an x86_64 Linux PC.
#   UmeFrame (MIT) at a pinned commit, ONNX Runtime and ncnn at UmeFrame's versions, MediaPipe models, then the bench.
# UmeTrack's models are NOT built here: the recorder copies the headset's own model files into each session
# (device/models), and score.py uses those, so the bench runs exactly what the headset runs.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
C="$ROOT/.cache"
UME_COMMIT=622600e0eaac58442793bc451a52db519e30b9c7   # UmeFrame main, 2026-12-11
ORT_VERSION=1.23.1                                    # same as UmeFrame's release.yml
mkdir -p "$C"
if [ ! -d "$C/umeframe/.git" ]; then
  git clone https://github.com/Minty245/UmeFrame "$C/umeframe"
fi
git -C "$C/umeframe" fetch -q --depth 1 origin "$UME_COMMIT" 2>/dev/null || true
git -C "$C/umeframe" checkout -q "$UME_COMMIT"
if [ ! -f "$C/ort/lib/libonnxruntime.so" ]; then
  t=onnxruntime-linux-x64-$ORT_VERSION
  curl -fsSL -o "$C/ort.tgz" "https://github.com/microsoft/onnxruntime/releases/download/v$ORT_VERSION/$t.tgz"
  tar -xzf "$C/ort.tgz" -C "$C" && rm -rf "$C/ort" && mv "$C/$t" "$C/ort" && rm "$C/ort.tgz"
fi
bash "$C/umeframe/installer/build_ncnn.sh" "$C/ncnn"
mkdir -p "$C/models" && cp -r "$C/umeframe/third_party/mediapipe" "$C/models/"
cmake -S "$ROOT/bench" -B "$ROOT/bench/build" -DFHT_ONNXRUNTIME_DIR="$C/ort" -DFHT_NCNN_DIR="$C/ncnn"
cmake --build "$ROOT/bench/build" -j"$(nproc)"
echo "Bench built: $ROOT/bench/build/fht_replay"
