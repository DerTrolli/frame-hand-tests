#!/usr/bin/env bash
# trolli-tools try trolli-tab [MINUTES]: opens the tab for MINUTES (default 10, 1..60), then it closes itself.
set -euo pipefail
min="${1:-10}"
case "$min" in ''|*[!0-9]*) echo "minutes must be a number" >&2; exit 1 ;; esac
[ "$min" -ge 1 ] && [ "$min" -le 60 ] || { echo "pick 1 to 60 minutes" >&2; exit 1; }
exec "$HOME/.local/share/trolli-tools/handrec/trolli-tab" try "$min"
