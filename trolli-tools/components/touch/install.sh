#!/usr/bin/env bash
# Runs Touch's own installer in files-only mode: the hand driver is already in
# place (same file), touchd and its unit are copied, nothing is enabled and
# driver.txt is not changed (touch stays off).
set -euo pipefail
TT_TAG="touch"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
[ -f "$TT_PAYLOAD/install.sh" ] || tt_die "The Touch files are incomplete. Run the install again."
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
drv="$(find_driver)" || tt_die "UmeFrame hand tracking was not found. Install UmeFrame first."
bash "$TT_PAYLOAD/install.sh" --pkg "$TT_PAYLOAD" --driver "$drv"
# The time-boxed test script, for: trolli-tools try touch
if [ -f "$TT_PAYLOAD/try-touch.sh" ]; then
  mkdir -p "$HOME/.local/share/trolli-tools/touch"
  cp "$TT_PAYLOAD/try-touch.sh" "$HOME/.local/share/trolli-tools/touch/try-touch.sh"
  chmod 755 "$HOME/.local/share/trolli-tools/touch/try-touch.sh"
fi
