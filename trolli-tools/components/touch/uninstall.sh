#!/usr/bin/env bash
# Removes touchd and turns touch off. The driver stays (Hand driver owns it),
# which is why this does not call Touch's own uninstall.sh.
set -uo pipefail
TT_TAG="touch"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
S=${SYSTEMCTL:-systemctl}
"$S" --user disable --now touchd.service >/dev/null 2>&1 || true
rm -f "$HOME/.local/bin/touchd" "$HOME/.config/systemd/user/touchd.service"
"$S" --user daemon-reload >/dev/null 2>&1 || true
bash "$(dirname "$0")/stop.sh" >/dev/null 2>&1 || true
rm -rf "$HOME/.local/share/trolli-tools/touch"
set_key touch off
tt_ok "Touch removed. Touch is off."
