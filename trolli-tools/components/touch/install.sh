#!/usr/bin/env bash
# Runs Touch's own installer in files-only mode: the hand driver is already in
# place (same file), touchd and its unit are copied, nothing is enabled and
# driver.txt is not changed (touch stays off).
set -euo pipefail
[ -f "$TT_PAYLOAD/install.sh" ] || { echo "payload has no install.sh" >&2; exit 1; }
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
drv="$(find_driver)" || { echo "UmeFrame's driver_fht.so not found" >&2; exit 1; }
bash "$TT_PAYLOAD/install.sh" --pkg "$TT_PAYLOAD" --driver "$drv"
# The time-boxed test script, for: trolli-tools try touch
if [ -f "$TT_PAYLOAD/try-touch.sh" ]; then
  mkdir -p "$HOME/.local/share/trolli-tools/touch"
  cp "$TT_PAYLOAD/try-touch.sh" "$HOME/.local/share/trolli-tools/touch/try-touch.sh"
  chmod 755 "$HOME/.local/share/trolli-tools/touch/try-touch.sh"
fi
