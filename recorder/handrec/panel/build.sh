#!/usr/bin/env bash
# Builds handrec-panel for the Steam Frame (linux arm64) and runs the native test of its pure helpers.
#   OPENVR=/path/to/openvr recorder/handrec/panel/build.sh   -> recorder/handrec/panel/build/handrec-panel
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
OPENVR="${OPENVR:?set OPENVR to an OpenVR SDK checkout (github.com/ValveSoftware/openvr)}"
CXX="${CXX:-aarch64-linux-gnu-g++}"
mkdir -p "$here/build"
"${HOSTCXX:-g++}" -std=c++20 -O1 -Wall -Wextra "$here/test_panel_core.cpp" -o "$here/build/test_panel_core"
"$here/build/test_panel_core"
"$CXX" -std=c++20 -O2 -Wall -Wextra -Werror \
  -I"$OPENVR/headers" "$here/handrec-panel.cpp" \
  -L"$OPENVR/lib/linuxarm64" -L"$OPENVR/bin/linuxarm64" -lopenvr_api \
  -Wl,-rpath,/opt/steamvr/bin/linuxarm64 -Wl,-rpath,'$ORIGIN' \
  -static-libstdc++ -static-libgcc \
  -o "$here/build/handrec-panel"
echo "built $here/build/handrec-panel"
