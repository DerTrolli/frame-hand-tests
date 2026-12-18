#!/usr/bin/env bash
# Ends a trial early and turns gaze aim off.
set -uo pipefail
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
for u in tt-try-tab tt-try-gazehit tt-try-gazed; do "${SYSTEMCTL:-systemctl}" --user stop "$u.service" >/dev/null 2>&1 || true; done
"${SYSTEMCTL:-systemctl}" --user stop tt-try-reset.timer >/dev/null 2>&1 || true
[ -f "$DRIVER_TXT" ] && set_key gaze_aim off
echo "Gaze select stopped (gaze_aim = off)."
