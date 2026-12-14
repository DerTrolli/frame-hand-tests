#!/usr/bin/env bash
# Puts the combined driver_fht.so in place of UmeFrame's, keeping UmeFrame's
# original as a backup. If the gaze or touch betas already replaced it, their
# backup of the original (~/gazepinch, ~/handtouch/backup) is kept instead.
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
  orig="$drv"
  for f in "$HOME"/gazepinch/driver_fht.so*.orig "$HOME"/handtouch/backup/driver_fht.so.*; do
    [ -f "$f" ] || continue
    case "$f" in *.tmp) continue ;; esac
    orig="$f"; break
  done
  cp "$orig" "$B/driver_fht.so.tmp" && mv -f "$B/driver_fht.so.tmp" "$B/driver_fht.so"
  sha "$B/driver_fht.so" >"$B/original.sha256"
  echo "$drv" >"$B/path"
  echo "backed up UmeFrame's driver ($orig) to $B"
fi
cp "$new" "$drv.new" && chmod 755 "$drv.new" && mv -f "$drv.new" "$drv"
sha "$new" >"$TT_STATE/sha256"
echo "installed driver: $drv"
