#!/usr/bin/env bash
# Swaps in the patched fht_handview, keeping UmeFrame's own as a backup.
set -euo pipefail
# shellcheck source=components/hand-view/lib.sh
. "$(dirname "$0")/lib.sh"
new="$TT_PAYLOAD/fht_handview"
[ -f "$new" ] || { echo "payload has no fht_handview" >&2; exit 1; }
hv="$(find_handview)" || { echo "UmeFrame's fht_handview not found (not running, and not next to driver_fht.so)" >&2; exit 1; }
mkdir -p "$TT_STATE/backup"
cur="$(sha "$hv")"; ours="$(cat "$TT_STATE/sha256" 2>/dev/null || true)"
if [ "$cur" != "$(sha "$new")" ] && [ "$cur" != "$ours" ]; then
  cp "$hv" "$TT_STATE/backup/fht_handview.tmp" && mv -f "$TT_STATE/backup/fht_handview.tmp" "$TT_STATE/backup/fht_handview"
  echo "$cur" >"$TT_STATE/backup/original.sha256"
  echo "backed up UmeFrame's fht_handview"
fi
cp "$new" "$hv.new" && chmod 755 "$hv.new" && mv -f "$hv.new" "$hv"
sha "$new" >"$TT_STATE/sha256"
echo "$hv" >"$TT_STATE/path"
echo "installed $hv"
restart_handview
