#!/usr/bin/env bash
# Swaps in the patched fht_handview, keeping UmeFrame's own as a backup.
set -euo pipefail
TT_TAG="hand-view"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/hand-view/lib.sh
. "$(dirname "$0")/lib.sh"
new="$TT_PAYLOAD/fht_handview"
[ -f "$new" ] || tt_die "The 3D hands fix files are incomplete. Run the install again."
hv="$(find_handview)" || tt_die "UmeFrame's fht_handview not found (not running, and not next to driver_fht.so). Start UmeFrame once, then run the install again."
mkdir -p "$TT_STATE/backup"
cur="$(sha "$hv")"; ours="$(cat "$TT_STATE/sha256" 2>/dev/null || true)"
if [ "$cur" != "$(sha "$new")" ] && [ "$cur" != "$ours" ]; then
  cp "$hv" "$TT_STATE/backup/fht_handview.tmp" && mv -f "$TT_STATE/backup/fht_handview.tmp" "$TT_STATE/backup/fht_handview"
  echo "$cur" >"$TT_STATE/backup/original.sha256"
  tt_dim "Backed up UmeFrame's fht_handview."
fi
cp "$new" "$hv.new" && chmod 755 "$hv.new" && mv -f "$hv.new" "$hv"
sha "$new" >"$TT_STATE/sha256"
echo "$hv" >"$TT_STATE/path"
tt_ok "3D hands fix installed: $hv"
restart_handview
