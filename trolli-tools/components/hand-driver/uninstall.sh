#!/usr/bin/env bash
# Puts UmeFrame's original driver back.
set -euo pipefail
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/lib.sh"
b="$TT_STATE/backup/driver_fht.so"
[ -f "$b" ] || { echo "no backup of UmeFrame's driver; nothing restored (reinstall UmeFrame to be sure)." >&2; exit 0; }
drv="$(find_driver || cat "$TT_STATE/backup/path")"
[ "$(sha "$b")" = "$(cat "$TT_STATE/backup/original.sha256")" ] || { echo "backup is damaged; not restored" >&2; exit 1; }
cp "$b" "$drv.new" && chmod 755 "$drv.new" && mv -f "$drv.new" "$drv"
echo "restored UmeFrame's driver: $drv (restart SteamVR to load it)"
