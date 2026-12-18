#!/usr/bin/env bash
# Build touchd for the Steam Frame (linux arm64). Needs aarch64-linux-gnu-g++ and an OpenVR SDK checkout.
#   OPENVR=/path/to/openvr touch/touchd/build.sh          -> touch/touchd/build/touchd (arm64)
#   OPENVR=/path/to/openvr touch/touchd/build.sh native   -> touch/touchd/build/touchd-x86 (compile check)
# At run time it loads SteamVR's own libopenvr_api.so (/opt/steamvr/bin/linuxarm64) on the headset.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
OPENVR="${OPENVR:?set OPENVR to an OpenVR SDK checkout (github.com/ValveSoftware/openvr)}"
mkdir -p "$here/build"
if [ "${1:-}" = native ]; then
  g++ -std=c++20 -O2 -Wall -Wextra -I"$OPENVR/headers" -I"$here/.." "$here/touchd.cpp" \
    -L"$OPENVR/lib/linux64" -L"$OPENVR/bin/linux64" -lopenvr_api \
    -Wl,-rpath,'$ORIGIN' -static-libstdc++ -static-libgcc -o "$here/build/touchd-x86"
  echo "built $here/build/touchd-x86"
  exit 0
fi
CXX="${CXX:-aarch64-linux-gnu-g++}"
"$CXX" -std=c++20 -O2 -Wall -Wextra \
  -I"$OPENVR/headers" -I"$here/.." "$here/touchd.cpp" \
  -L"$OPENVR/lib/linuxarm64" -L"$OPENVR/bin/linuxarm64" -lopenvr_api \
  -Wl,-rpath,/opt/steamvr/bin/linuxarm64 -Wl,-rpath,'$ORIGIN' \
  -static-libstdc++ -static-libgcc \
  -o "$here/build/touchd"
echo "built $here/build/touchd"
