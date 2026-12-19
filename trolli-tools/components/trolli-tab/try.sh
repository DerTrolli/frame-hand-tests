#!/usr/bin/env bash
# trolli-tools try trolli-tab [MINUTES]: opens the tab for MINUTES (default 10, 1..60), then it closes itself.
set -euo pipefail
TT_TAG="trolli-tools"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
min="${1:-10}"
case "$min" in ''|*[!0-9]*) tt_die "Minutes must be a number." ;; esac
[ "$min" -ge 1 ] && [ "$min" -le 60 ] || { tt_die "Pick 1 to 60 minutes."; }
exec "$HOME/.local/share/trolli-tools/handrec/trolli-tab" try "$min"
