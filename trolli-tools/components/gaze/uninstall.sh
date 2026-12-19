#!/usr/bin/env bash
# Stops and removes Gaze select and its services; gaze_aim goes back to off.
# Your calibration and lessons in ~/.config/trolli-tools (and the old ~/.config/gazepinch) stay.
set -uo pipefail
TT_TAG="gaze"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
S=${SYSTEMCTL:-systemctl}
bash "$(dirname "$0")/stop.sh" >/dev/null
"$S" --user disable --now gazed.service gazehit.service >/dev/null 2>&1 || true
rm -f "$HOME/.config/systemd/user/gazed.service" "$HOME/.config/systemd/user/gazehit.service"
"$S" --user daemon-reload >/dev/null 2>&1 || true
rm -rf "$HOME/.local/share/trolli-tools/gaze"
tt_ok "Gaze select removed. Your eye calibration is kept in ~/.config/trolli-tools."
