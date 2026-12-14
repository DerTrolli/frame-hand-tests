#!/bin/bash
# Cross-builds ONE driver_fht.so (aarch64, for the Frame) with the gaze and touch patches on UmeFrame v1.1.4.
# Usage: build.sh <UmeFrame v1.1.4 checkout> <OpenVR SDK checkout (tag v2.15.6 has openvr_driver.h)> [build dir]
# The checkout is modified (patched, build dir added): use a scratch copy. Output: <build dir>/driver_fht.so
set -euo pipefail
UME=$(realpath "${1:?usage: build.sh <ume checkout> <openvr sdk> [build dir]}")
OPENVR=$(realpath "${2:?usage: build.sh <ume checkout> <openvr sdk> [build dir]}")
BUILD=${3:-$UME/build-arm}
HERE=$(cd "$(dirname "$0")" && pwd)
FHT=$(dirname "$(dirname "$HERE")")   # repo root (gaze/ and touch/ live here)
DRV=$UME/drivers/steamvr

# openvr_driver.h v2.15.6 (the gaze README's version): from the tag if the SDK is a git checkout, else its headers/.
INC=$(mktemp -d)
trap 'rm -rf "$INC"' EXIT
if git -C "$OPENVR" rev-parse -q --verify v2.15.6 >/dev/null 2>&1; then
    git -C "$OPENVR" show v2.15.6:headers/openvr_driver.h > "$INC/openvr_driver.h"
else
    cp "$OPENVR/headers/openvr_driver.h" "$INC/"
fi

cd "$UME"
git checkout -q -- drivers/steamvr/driver_fht.cpp   # start from pristine v1.1.4
cp "$FHT/gaze/umeframe/gaze_ray.h" "$FHT/gaze/umeframe/trolli_mode.h" "$FHT/gaze/umeframe/gaze_hit.h" "$FHT/touch/touch_logic.h" "$FHT/touch/touch_shm.h" "$DRV/"
patch -p1 --no-backup-if-mismatch < "$FHT/gaze/umeframe/gaze_aim-v1.1.4.patch"
patch -p1 --no-backup-if-mismatch < "$HERE/touch-v1.1.4.patch"

cmake -S . -B "$BUILD" -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=aarch64 \
    -DCMAKE_CXX_COMPILER=aarch64-linux-gnu-g++ -DCMAKE_C_COMPILER=aarch64-linux-gnu-gcc \
    -DOPENVR_INCLUDE_DIR="$INC" -DFHT_BUILD_SETTINGS=OFF -DFHT_BUILD_TESTS=OFF \
    "-DCMAKE_SHARED_LINKER_FLAGS=-static-libstdc++ -static-libgcc -Wl,--exclude-libs,ALL"
cmake --build "$BUILD" --target driver_fht -j"$(nproc)"
SO=$(find "$BUILD" -name 'driver_fht.so' | head -1)
echo "built: $SO"
ls -l "$SO"
file "$SO"
