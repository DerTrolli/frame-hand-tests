#!/usr/bin/env bash
# Ends a touch test early. try-touch.sh and try-run.sh put touch = off and the mode back
# on the stop signal; touch = off is set here again in case they could not.
set -uo pipefail
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
"${SYSTEMCTL:-systemctl}" --user stop tt-try-touch.service >/dev/null 2>&1 || true
[ ! -f "$DRIVER_TXT" ] || set_key touch off
echo "Touch test stopped (touch = off)."
