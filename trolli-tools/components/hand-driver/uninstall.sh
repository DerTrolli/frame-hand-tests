#!/usr/bin/env bash
# Puts UmeFrame's original driver back.
set -euo pipefail
TT_TAG="hand-driver"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/lib.sh"
b="$TT_STATE/backup/driver_fht.so"
[ -f "$b" ] || { tt_warn "There is no backup of UmeFrame's driver, so nothing was restored. Reinstall UmeFrame to be sure."; exit 0; }
drv="$(find_driver || cat "$TT_STATE/backup/path")"
want="$(cat "$TT_STATE/backup/original.sha256" 2>/dev/null || cat "$TT_STATE/backup/unverified.sha256" 2>/dev/null || true)"
[ -n "$want" ] && [ "$(sha "$b")" = "$want" ] || tt_die "The backup of UmeFrame's driver is damaged, so it was not restored. Reinstall UmeFrame."
cp "$b" "$drv.new" && chmod 755 "$drv.new" && mv -f "$drv.new" "$drv"
tt_ok "UmeFrame's driver is back: $drv. Restart SteamVR to load it."
