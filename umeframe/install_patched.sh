#!/usr/bin/env bash
# install_patched.sh <fht-trackerd> | --revert
# Swaps UmeFrame's tracker on the Frame for our patched build (keeps the original as fht-trackerd.orig) and restarts
# it. --revert puts the original back. Nothing else of UmeFrame is touched.
set -euo pipefail
BIN="$HOME/.local/share/frame-hand-tracking/bin"
if [ "${1:-}" = "--revert" ]; then
  [ -f "$BIN/fht-trackerd.orig" ] || { echo "No original saved; nothing to revert."; exit 1; }
  mv -f "$BIN/fht-trackerd.orig" "$BIN/fht-trackerd"
  systemctl --user restart fht-trackerd && echo "Original tracker back and restarted."
  exit 0
fi
NEW=${1:?usage: install_patched.sh <patched fht-trackerd> | --revert}
file "$NEW" 2>/dev/null | grep -q aarch64 || { echo "$NEW is not an aarch64 program"; exit 1; }
[ -f "$BIN/fht-trackerd.orig" ] || cp -p "$BIN/fht-trackerd" "$BIN/fht-trackerd.orig"
install -m 755 "$NEW" "$BIN/.fht-trackerd.new" && mv -f "$BIN/.fht-trackerd.new" "$BIN/fht-trackerd"
systemctl --user restart fht-trackerd
sleep 3
if systemctl --user is-active --quiet fht-trackerd; then
  echo "Patched tracker running. Undo: $0 --revert"
else
  echo "The patched tracker didn't start; reverting."; "$0" --revert; exit 1
fi
