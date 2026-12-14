#!/usr/bin/env bash
# Build gazehit for the Steam Frame (linux arm64).  OPENVR=/path/to/openvr gaze/gazehit/build.sh
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
OPENVR="${OPENVR:?set OPENVR to an OpenVR SDK checkout (github.com/ValveSoftware/openvr)}"
CXX="${CXX:-aarch64-linux-gnu-g++}"
mkdir -p "$here/build"
"$CXX" -std=c++20 -O2 -Wall -Wextra \
  -I"$OPENVR/headers" "$here/gazehit.cpp" \
  -L"$OPENVR/lib/linuxarm64" -L"$OPENVR/bin/linuxarm64" -lopenvr_api \
  -Wl,-rpath,/opt/steamvr/bin/linuxarm64 \
  -static-libstdc++ -static-libgcc \
  -o "$here/build/gazehit"
echo "built $here/build/gazehit"
