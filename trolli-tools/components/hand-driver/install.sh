#!/usr/bin/env bash
# Puts the combined driver_fht.so in place of UmeFrame's, keeping UmeFrame's
# original as a backup. If the gaze or touch betas already replaced it, their
# oldest backup of the original (~/gazepinch, ~/handtouch/backup) is used instead.
set -euo pipefail
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/lib.sh"
new="$TT_PAYLOAD/driver_fht.so"
[ -f "$new" ] || { echo "payload has no driver_fht.so" >&2; exit 1; }
drv="$(find_driver)" || { echo "UmeFrame hand tracking not found (need exactly one */fht/bin/linuxarm64/driver_fht.so). Install UmeFrame first." >&2; exit 1; }
B="$TT_STATE/backup"
mkdir -p "$B"
cur="$(sha "$drv")"
ours="$(cat "$TT_STATE/sha256" 2>/dev/null || true)"

# Pick what counts as UmeFrame's original, unless the driver is already ours.
if [ "$cur" != "$(sha "$new")" ] && [ "$cur" != "$ours" ]; then
  # UmeFrame's original from the gaze/touch betas: an "orig" backup first (gaze beta:
  # driver_fht.so.orig-v1.1.4), else the oldest backup they made.
  orig="$drv"
  oldest() { find "$HOME/gazepinch" "$HOME/handtouch/backup" -maxdepth 1 -type f "$@" ! -name '*.tmp' \
             -printf '%T@ %p\n' 2>/dev/null | sort -n | head -n1 | cut -d' ' -f2- || true; }
  old="$(oldest -name '*driver_fht*orig*')"
  [ -n "$old" ] || old="$(oldest -name 'driver_fht.so.*')"
  [ -n "$old" ] && orig="$old"
  cp "$orig" "$B/driver_fht.so.tmp" && mv -f "$B/driver_fht.so.tmp" "$B/driver_fht.so"
  sha "$B/driver_fht.so" >"$B/original.sha256"
  echo "$drv" >"$B/path"
  echo "backed up UmeFrame's driver ($orig) to $B"
fi
cp "$new" "$drv.new" && chmod 755 "$drv.new" && mv -f "$drv.new" "$drv"
sha "$new" >"$TT_STATE/sha256"
echo "installed driver: $drv"
