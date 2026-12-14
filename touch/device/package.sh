#!/bin/bash
# Collects the hand-touch beta package: the stripped combined driver, touchd, its unit, install.sh, uninstall.sh,
# SHA256SUMS and BETA.md.
# Usage: package.sh <driver build dir> <out dir> [--touchd PATH]
#   <driver build dir>  the build dir of touch/umeframe/build.sh (a driver_fht.so is searched for inside it)
#   <out dir>           created if missing; existing package files in it are replaced
#   --touchd PATH       the arm64 touchd (default: touch/touchd/build/touchd next to this script's repo)
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TOUCH=$(dirname "$HERE")
BUILD=""
OUT=""
TOUCHD=$TOUCH/touchd/build/touchd

die() { echo "package.sh: error: $*" >&2; exit 1; }
while [ $# -gt 0 ]; do
    case $1 in
        --touchd) [ $# -ge 2 ] || die "--touchd needs a value"; TOUCHD=$2; shift 2 ;;
        -h | --help) sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; exit 0 ;;
        -*) die "unknown argument: $1" ;;
        *) if [ -z "$BUILD" ]; then BUILD=$1; elif [ -z "$OUT" ]; then OUT=$1; else die "too many arguments"; fi; shift ;;
    esac
done
if [ -z "$BUILD" ] || [ -z "$OUT" ]; then die "usage: package.sh <driver build dir> <out dir> [--touchd PATH]"; fi
[ -d "$BUILD" ] || die "$BUILD is not a directory"
[ -f "$TOUCHD" ] || die "touchd not found at $TOUCHD (build it: touch/touchd/build.sh, or pass --touchd)"
SO=$(find "$BUILD" -name driver_fht.so -type f | head -1)
[ -n "$SO" ] || die "no driver_fht.so under $BUILD"

mkdir -p "$OUT"
rm -f "$OUT/driver_fht.so" "$OUT/touchd" "$OUT/touchd.service" "$OUT/install.sh" "$OUT/uninstall.sh" "$OUT/try-touch.sh" \
      "$OUT/SHA256SUMS" "$OUT/BETA.md"

# The stripped driver (aarch64 strip if it is there; plain strip only for a native build).
STRIP_CMD=$(command -v aarch64-linux-gnu-strip || command -v strip) || die "no strip found"
"$STRIP_CMD" --strip-unneeded -o "$OUT/driver_fht.so" "$SO"
cp "$TOUCHD" "$OUT/touchd"
chmod 755 "$OUT/touchd"
cp "$TOUCH/touchd/touchd.service" "$OUT/touchd.service"
cp "$HERE/install.sh" "$HERE/uninstall.sh" "$HERE/try-touch.sh" "$OUT/"
chmod 755 "$OUT/install.sh" "$OUT/uninstall.sh" "$OUT/try-touch.sh"

cat > "$OUT/BETA.md" <<'MD'
# Hand touch beta

Tap, drag-scroll and press-and-hold on SteamVR panels with your index fingertip. This package replaces
UmeFrame's `driver_fht.so` with one that also has the touch code (and the gaze-aim patch), and adds `touchd`,
a small overlay helper that finds the panel under each fingertip and draws a dot on it.
Touch is OFF until you switch it on. Run everything on the Frame as the user `steamos`, no sudo.

## Install

    ./install.sh --dry-run                       # shows what would happen
    ./install.sh --enable-touchd --touch right   # install, start touchd, touch on for the right hand
    # then restart SteamVR (or add --restart-steamvr)

Without options it only installs the files (driver backed up first) and changes no setting.
If the installer finds no driver or more than one, pass `--driver PATH` (the installed `driver_fht.so`).

## Switch on / off

Edit `~/.config/frame-hand-tracking/driver.txt` (the driver reloads it live, no restart):

    touch = right      # or left, both, off

Off lets go of the laser, click and scroll at once, mid-press included.
Tuning keys (defaults): `touch_hover_m` 0.15, `touch_press_m` 0.065 (press zone), `touch_release_m` 0.085,
`touch_slop_m` 0.03, `touch_hold_s` 0.6, `touch_scroll_mode` drag|stick (drag), `touch_scroll_gain` 6 (stick only),
`touch_scroll_natural` 1, `touch_tip_back_m` 0.008, `touch_tip_pad_m` 0.007, `touch_hide_laser` 1 (touch mode hides
the hand laser; 0 shows it), `touch_observe` 0 (1 = record only, drive nothing).
Taps: push toward the panel and pull back. Drag on a list to scroll it. Pinch near a panel to grab it (move / resize
by its bar); open the fingers to let go.
Stop the helper: `systemctl --user disable --now touchd.service`.

## Roll back

    ./uninstall.sh                # touch = off, touchd removed, previous driver restored
    # then restart SteamVR (or add --restart-steamvr)

The previous driver is also kept in `~/handtouch/backup/driver_fht.so.<sha256-12>`; copy it back by hand if needed.
`driver.txt` backups are in the same folder. `SHA256SUMS` lists the package files (`sha256sum -c SHA256SUMS`).
MD

(cd "$OUT" && sha256sum driver_fht.so touchd touchd.service install.sh uninstall.sh BETA.md > SHA256SUMS)
echo "package in $OUT:"
ls -l "$OUT"
cat "$OUT/SHA256SUMS"
