#!/usr/bin/env bash
# Time-boxed trial: runs gazed, gazehit and the Trolli Tools tab for N minutes
# (default 10), with gaze_aim = both. Afterwards everything stops on its own and
# gaze_aim goes back to off. Nothing is enabled at login.
set -euo pipefail
TT_TAG="gaze"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/../hand-driver/lib.sh"
# shellcheck source=components/gaze/check.sh
. "$(dirname "$0")/check.sh"
min="${1:-10}"
case "$min" in ''|*[!0-9]*) tt_die "Minutes must be a number." ;; esac
[ "$min" -ge 1 ] && [ "$min" -le 60 ] || { tt_die "Pick 1 to 60 minutes."; }
DEST="$HOME/.local/share/trolli-tools/gaze"
[ -x "$DEST/tab/trolli-tools" ] || { tt_die "Gaze select is not installed. Run: trolli-tools install gaze"; }
if ! miss="$(gaze_missing)"; then
  tt_warn "Gaze select cannot start a trial yet: it has nothing to aim with. Still missing:"
  printf '%s\n' "$miss" >&2
  tt_die "Fix that, then run: trolli-tools try gaze"
fi
R=${SYSTEMD_RUN:-systemd-run}
sec=$((min * 60))
for u in tt-try-gazed tt-try-gazehit tt-try-tab tt-try-reset; do "${SYSTEMCTL:-systemctl}" --user stop "$u.service" "$u.timer" >/dev/null 2>&1 || true; done
set_key gaze_aim both
"$R" --user --quiet --collect --unit=tt-try-gazed -p RuntimeMaxSec="$sec" /usr/bin/python3 "$DEST/lib/gazed.py"
"$R" --user --quiet --collect --unit=tt-try-gazehit -p RuntimeMaxSec="$sec" "$DEST/bin/gazehit" --minutes "$min"
"$R" --user --quiet --collect --unit=tt-try-tab -p RuntimeMaxSec="$((sec + 30))" "$DEST/tab/trolli-tools" --minutes "$min"
"$R" --user --quiet --collect --unit=tt-try-reset --on-active="${sec}s" /bin/bash "$(cd "$(dirname "$0")" && pwd)/stop.sh"
tt_ok "Gaze select is on for $min minutes. Open the SteamVR dashboard: the Trolli Tools tab switches modes."
tt_dim "It all stops by itself after that. Stop it early with: trolli-tools stop gaze"
