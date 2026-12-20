#!/usr/bin/env bash
# Puts UmeFrame's own fht_handview back.
set -euo pipefail
TT_TAG="hand-view"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/hand-view/lib.sh
. "$(dirname "$0")/lib.sh"
b="$TT_STATE/backup/fht_handview"
[ -f "$b" ] || { tt_warn "There is no backup of UmeFrame's fht_handview, so nothing was restored."; exit 0; }
[ "$(sha "$b")" = "$(cat "$TT_STATE/backup/original.sha256")" ] || tt_die "The backup of UmeFrame's fht_handview is damaged, so it was not restored."
hv="$(find_handview)" || tt_die "UmeFrame's fht_handview not found. Start UmeFrame once, then run the removal again."
cp "$b" "$hv.new" && chmod 755 "$hv.new" && mv -f "$hv.new" "$hv"
tt_ok "UmeFrame's own hand view is back."
restart_handview
