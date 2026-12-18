#!/usr/bin/env bash
# Runs inside the tt-try-touch unit (see try.sh): mode bit on, try-touch.sh, previous mode back.
set -uo pipefail
secs="$1"; how="$2"
TRY="$HOME/.local/share/trolli-tools/touch/try-touch.sh"
TAB="$HOME/.local/share/trolli-tools/gaze/tab/trolli-tools"
MODEF="${TROLLI_CONFIG:-$HOME/.config/trolli-tools}/mode"
prev="$(head -n1 "$MODEF" 2>/dev/null || true)"
case "$prev" in hand|gaze|touch|gaze+touch) ;; *) prev=hand ;; esac
case "$prev" in gaze|gaze+touch) new=gaze+touch ;; *) new="touch" ;; esac
restore() { "$TAB" --set "$prev" || true; echo "mode back to $prev"; }
trap restore EXIT
trap 'exit 143' TERM INT HUP
"$TAB" --set "$new"
echo "mode $new for the touch test (was $prev)"
bash "$TRY" "$how" "$secs"
