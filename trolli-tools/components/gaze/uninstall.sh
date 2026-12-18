#!/usr/bin/env bash
# Stops and removes Gaze select and its services; gaze_aim goes back to off.
# Your calibration and lessons in ~/.config/gazepinch stay.
set -uo pipefail
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
S=${SYSTEMCTL:-systemctl}
bash "$(dirname "$0")/stop.sh" >/dev/null
"$S" --user disable --now gazed.service gazehit.service >/dev/null 2>&1 || true
rm -f "$HOME/.config/systemd/user/gazed.service" "$HOME/.config/systemd/user/gazehit.service"
"$S" --user daemon-reload >/dev/null 2>&1 || true
rm -rf "$HOME/.local/share/trolli-tools/gaze"
echo "Gaze select removed (gaze_aim = off; calibration kept in ~/.config/gazepinch)."
