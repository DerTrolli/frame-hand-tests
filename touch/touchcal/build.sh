#!/usr/bin/env bash
# Build touchcal for the Steam Frame (linux arm64). Needs aarch64-linux-gnu-g++ and an OpenVR SDK checkout.
#   OPENVR=/path/to/openvr touch/touchcal/build.sh          -> touch/touchcal/build/touchcal (arm64)
#   OPENVR=/path/to/openvr touch/touchcal/build.sh native   -> touch/touchcal/build/touchcal-x86 (compile check)
# At run time it loads SteamVR's own libopenvr_api.so (/opt/steamvr/bin/linuxarm64) on the headset.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
OPENVR="${OPENVR:?set OPENVR to an OpenVR SDK checkout (github.com/ValveSoftware/openvr)}"
mkdir -p "$here/build"
if [ "${1:-}" = native ]; then
  g++ -std=c++20 -O2 -Wall -Wextra -I"$OPENVR/headers" -I"$here/.." "$here/touchcal.cpp" \
    -L"$OPENVR/lib/linux64" -L"$OPENVR/bin/linux64" -lopenvr_api \
    -Wl,-rpath,'$ORIGIN' -static-libstdc++ -static-libgcc -o "$here/build/touchcal-x86"
  echo "built $here/build/touchcal-x86"
  exit 0
fi
CXX="${CXX:-aarch64-linux-gnu-g++}"
"$CXX" -std=c++20 -O2 -Wall -Wextra \
  -I"$OPENVR/headers" -I"$here/.." "$here/touchcal.cpp" \
  -L"$OPENVR/lib/linuxarm64" -L"$OPENVR/bin/linuxarm64" -lopenvr_api \
  -Wl,-rpath,/opt/steamvr/bin/linuxarm64 -Wl,-rpath,'$ORIGIN' \
  -static-libstdc++ -static-libgcc \
  -o "$here/build/touchcal"
echo "built $here/build/touchcal"
