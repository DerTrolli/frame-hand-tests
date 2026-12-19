#!/usr/bin/env bash
# Runs inside the tt-try-touch unit (see try.sh): mode bit on, try-touch.sh, previous mode back.
set -uo pipefail
TT_TAG="touch"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
secs="$1"; how="$2"
TRY="$HOME/.local/share/trolli-tools/touch/try-touch.sh"
TAB="$HOME/.local/share/trolli-tools/gaze/tab/trolli-tools"
NEWTAB="$HOME/.local/share/trolli-tools/handrec/trolli-tab"
# The Trolli Tools tab has `mode MODE`; Gaze select's older tab has `--set MODE`.
set_mode() { if [ -x "$NEWTAB" ]; then "$NEWTAB" mode "$1"; else "$TAB" --set "$1"; fi; }
MODEF="${TT_CONFIG:-${TROLLI_CONFIG:-$HOME/.config/trolli-tools}}/mode"
prev="$(head -n1 "$MODEF" 2>/dev/null || true)"
case "$prev" in hand|gaze|touch|gaze+touch) ;; *) prev=hand ;; esac
case "$prev" in gaze|gaze+touch) new=gaze+touch ;; *) new="touch" ;; esac
restore() { set_mode "$prev" || true; tt_dim "Mode back to $prev."; }
trap restore EXIT
trap 'exit 143' TERM INT HUP
set_mode "$new"
tt_info "Mode $new for the touch test (was $prev)."
bash "$TRY" "$how" "$secs"
