#!/usr/bin/env bash
# Ends a touch test early. try-touch.sh and try-run.sh put touch = off and the mode back
# on the stop signal; touch = off is set here again in case they could not.
set -uo pipefail
TT_TAG="touch"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
"${SYSTEMCTL:-systemctl}" --user stop tt-try-touch.service >/dev/null 2>&1 || true
[ ! -f "$DRIVER_TXT" ] || set_key touch off
tt_ok "Touch test stopped. Touch is off."
