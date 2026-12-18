#!/usr/bin/env bash
# Build gazedot for the Steam Frame (linux arm64). Needs aarch64-linux-gnu-g++ and an OpenVR SDK checkout.
#   OPENVR=/path/to/openvr gaze/gazedot/build.sh        -> gaze/gazedot/build/gazedot
# At run time it loads SteamVR's own libopenvr_api.so (/opt/steamvr/bin/linuxarm64) on the headset.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
OPENVR="${OPENVR:?set OPENVR to an OpenVR SDK checkout (github.com/ValveSoftware/openvr)}"
CXX="${CXX:-aarch64-linux-gnu-g++}"
mkdir -p "$here/build"
"$CXX" -std=c++20 -O2 -Wall -Wextra \
  -I"$OPENVR/headers" "$here/gazedot.cpp" \
  -L"$OPENVR/lib/linuxarm64" -L"$OPENVR/bin/linuxarm64" -lopenvr_api \
  -Wl,-rpath,/opt/steamvr/bin/linuxarm64 -Wl,-rpath,'$ORIGIN' \
  -static-libstdc++ -static-libgcc \
  -o "$here/build/gazedot"
echo "built $here/build/gazedot"
