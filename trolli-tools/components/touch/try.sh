#!/usr/bin/env bash
# trolli-tools try touch [SECONDS] [live|observe]
# A time-boxed touch test (default 30 s live, 5..120 s). In its own user unit, so it
# survives an SSH drop: switches the touch bit of the input mode on, runs touch's
# try-touch.sh (touch = both, touchd for SECONDS, touch = off again in every case),
# then puts the previous mode back. `trolli-tools stop touch` ends it early.
set -euo pipefail
secs="${1:-30}"; how="${2:-live}"
case "$secs" in ''|*[!0-9]*) echo "SECONDS must be a number (5..120)" >&2; exit 1 ;; esac
[ "$secs" -ge 5 ] && [ "$secs" -le 120 ] || { echo "SECONDS must be 5..120" >&2; exit 1; }
case "$how" in live|observe) ;; *) echo "use live or observe" >&2; exit 1 ;; esac
TRY="$HOME/.local/share/trolli-tools/touch/try-touch.sh"
TAB="$HOME/.local/share/trolli-tools/gaze/tab/trolli-tools"          # older: Gaze select's tab
NEWTAB="$HOME/.local/share/trolli-tools/handrec/trolli-tab"           # newer: the Trolli Tools tab
[ -x "$TRY" ] || { echo "try-touch.sh is missing: reinstall touch (trolli-tools install touch)" >&2; exit 1; }
[ -x "$NEWTAB" ] || [ -x "$TAB" ] || { echo "The touch test needs the mode switch that comes with the Trolli Tools tab or Gaze select: install one of them (trolli-tools install gaze)." >&2; exit 1; }
"${SYSTEMCTL:-systemctl}" --user stop tt-try-touch.service >/dev/null 2>&1 || true
"${SYSTEMD_RUN:-systemd-run}" --user --quiet --collect --unit=tt-try-touch -p RuntimeMaxSec="$((secs + 60))" \
  /bin/bash "$(cd "$(dirname "$0")" && pwd)/try-run.sh" "$secs" "$how"
echo "Touch test ($how) running for $secs s. It switches itself off; stop early with: trolli-tools stop touch"
echo "Progress: journalctl --user -u tt-try-touch -f"
