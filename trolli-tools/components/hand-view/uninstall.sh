#!/usr/bin/env bash
# Puts UmeFrame's own fht_handview back.
set -euo pipefail
# shellcheck source=components/hand-view/lib.sh
. "$(dirname "$0")/lib.sh"
b="$TT_STATE/backup/fht_handview"
[ -f "$b" ] || { echo "no backup of UmeFrame's fht_handview; nothing restored" >&2; exit 0; }
[ "$(sha "$b")" = "$(cat "$TT_STATE/backup/original.sha256")" ] || { echo "backup is damaged; not restored" >&2; exit 1; }
hv="$(find_handview)" || { echo "fht_handview not found" >&2; exit 1; }
cp "$b" "$hv.new" && chmod 755 "$hv.new" && mv -f "$hv.new" "$hv"
echo "restored UmeFrame's fht_handview"
restart_handview
