#!/usr/bin/env bash
# try-touch.sh: a short, time-boxed hand-touch test on the Frame. Touch is ALWAYS switched off again at the end,
# also on Ctrl+C, an error or a kill of this script (trap). Run as steamos with the touch beta's driver installed.
#
#   try-touch.sh observe [SECONDS]   touch logic runs and is recorded, but drives nothing (no laser, click, scroll)
#   try-touch.sh live [SECONDS]      touch drives the laser, click and scroll for SECONDS (default 30, max 120)
#
# Records to ~/handtouch/try-<mode>-<time>.csv (touchd --record) and copies the driver's touch log lines next to it.
set -euo pipefail
MODE=${1:?usage: try-touch.sh observe|live [SECONDS]}
SECS=${2:-30}
[[ $MODE == observe || $MODE == live ]] || { echo "mode must be observe or live" >&2; exit 1; }
if ! [[ $SECS =~ ^[0-9]+$ ]] || (( SECS < 5 || SECS > 120 )); then echo "SECONDS must be 5..120" >&2; exit 1; fi
CONF=${FHT_DRIVER_TXT:-$HOME/.config/frame-hand-tracking/driver.txt}
TOUCHD=${TOUCHD:-$HOME/.local/bin/touchd}
OUT=$HOME/handtouch
mkdir -p "$OUT"
[[ -f $CONF ]] || { echo "no $CONF" >&2; exit 1; }
[[ -x $TOUCHD ]] || { echo "no touchd at $TOUCHD" >&2; exit 1; }
if systemctl --user is-active --quiet touchd.service 2>/dev/null; then
    echo "touchd.service is running; stop it first (systemctl --user stop touchd)" >&2
    exit 1
fi

set_key() {  # set_key KEY VALUE: edit in place or append
    if grep -q "^$1 *=" "$CONF"; then sed -i "s/^$1 *=.*/$1 = $2/" "$CONF"; else echo "$1 = $2" >> "$CONF"; fi
}
cp "$CONF" "$OUT/driver.txt.before-try"
restore() {
    set_key touch off
    set_key touch_observe 0
    echo "touch is off again ($(grep -E '^touch( |_observe)' "$CONF" | tr '\n' ' '))"
}
trap restore EXIT
trap 'exit 130' INT TERM  # EXIT then restores

stamp=$(date +%Y%m%d-%H%M%S)
rec="$OUT/try-$MODE-$stamp.csv"
set_key touch_observe "$([[ $MODE == observe ]] && echo 1 || echo 0)"
set_key touch right
echo "touch $MODE for $SECS s (right hand). Recording to $rec"
sleep 1  # the driver reloads driver.txt live
"$TOUCHD" --duration "$SECS" --record "$rec" || echo "touchd exited with $?"
restore
trap - EXIT
log=$HOME/.local/share/Steam/logs/vrserver.txt
if [[ -f $log ]]; then grep -a -E 'FHT-HAND.*touch' "$log" | tail -200 > "$OUT/try-$MODE-$stamp.driver.txt" || true; fi
echo "done: $rec"
