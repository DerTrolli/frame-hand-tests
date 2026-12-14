#!/usr/bin/env bash
# Build trolli-tools for the Steam Frame (linux arm64), plus its native test for this machine.
#   OPENVR=/path/to/openvr gaze/trolli-tools/build.sh   -> gaze/trolli-tools/build/{trolli-tools,ui/,test_core}
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
OPENVR="${OPENVR:?set OPENVR to an OpenVR SDK checkout (github.com/ValveSoftware/openvr)}"
CXX="${CXX:-aarch64-linux-gnu-g++}"
mkdir -p "$here/build/ui"
"$CXX" -std=c++20 -O2 -Wall -Wextra \
  -I"$OPENVR/headers" "$here/trolli-tools.cpp" \
  -L"$OPENVR/lib/linuxarm64" -L"$OPENVR/bin/linuxarm64" -lopenvr_api \
  -Wl,-rpath,/opt/steamvr/bin/linuxarm64 -Wl,-rpath,'$ORIGIN' \
  -static-libstdc++ -static-libgcc \
  -o "$here/build/trolli-tools"
cp "$here"/ui/*.png "$here/build/ui/"
"${HOSTCXX:-g++}" -std=c++20 -O1 -Wall -Wextra "$here/test_core.cpp" -o "$here/build/test_core"
"$here/build/test_core"
echo "built $here/build/trolli-tools"
