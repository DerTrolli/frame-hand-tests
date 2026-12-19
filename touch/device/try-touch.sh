#!/usr/bin/env bash
# try-touch.sh: a short, time-boxed hand-touch test on the Frame. Touch is ALWAYS switched off again at the end,
# also on Ctrl+C, an error or a kill of this script (trap). Run as steamos with the touch beta's driver installed.
#
#   try-touch.sh observe [SECONDS]   touch logic runs and is recorded, but drives nothing (no laser, click, scroll)
#   try-touch.sh live [SECONDS]      touch drives the laser, click and scroll for SECONDS (default 30, max 120)
#
# Records to ~/handtouch/try-<mode>-<time>.csv (touchd --record) and copies the driver's touch log lines next to it.
set -euo pipefail
TT_TAG="touch"
# shellcheck disable=SC2034
# >>> trolli-tools style v1
TT_STYLE_VERSION=1
: "${TT_TAG:=trolli-tools}"

tt_style_init() {
  TT_B='' TT_D='' TT_A='' TT_G='' TT_N=''
  if [ -t 1 ] && [ -z "${NO_COLOR:-}" ] && [ "${TT_NO_COLOR:-0}" != 1 ] && [ "${TERM:-dumb}" != dumb ]; then
    TT_B=$'\033[1m'; TT_D=$'\033[2m'; TT_N=$'\033[0m'
    case "${COLORTERM:-}" in
      truecolor|24bit) TT_A=$'\033[38;2;255;153;51m'; TT_G=$'\033[38;2;62;168;104m' ;;
      *)               TT_A=$'\033[38;5;215m';        TT_G=$'\033[38;5;71m' ;;   # nearest 256-colour entries
    esac
  fi
}
tt_style_init

tt_say()  { printf '%s\n' "$*"; }
tt_head() { printf '%s%s%s%s\n' "$TT_B" "$TT_A" "$*" "$TT_N"; }
tt_info() { printf '%s[%s]%s %s\n' "$TT_B" "$TT_TAG" "$TT_N" "$*"; }
tt_dim()  { printf '%s%s%s\n' "$TT_D" "$*" "$TT_N"; }
tt_ok()   { printf '%s[%s]%s %sDone:%s %s\n' "$TT_B" "$TT_TAG" "$TT_N" "$TT_G" "$TT_N" "$*"; }
tt_warn() { printf '%s[%s]%s %sNote:%s %s\n' "$TT_B" "$TT_TAG" "$TT_N" "$TT_A" "$TT_N" "$*" >&2; }
tt_die()  { printf '%s[%s]%s %s%sProblem:%s %s\n' "$TT_B" "$TT_TAG" "$TT_N" "$TT_B" "$TT_A" "$TT_N" "$*" >&2; exit 1; }
tt_ask()  { printf '%s%s%s' "$TT_A" "$*" "$TT_N"; }
# <<<
MODE=${1:?usage: try-touch.sh observe|live [SECONDS]}
SECS=${2:-30}
[[ $MODE == observe || $MODE == live ]] || tt_die "Mode must be observe or live."
if ! [[ $SECS =~ ^[0-9]+$ ]] || (( SECS < 5 || SECS > 120 )); then tt_die "SECONDS must be 5..120."; fi
CONF=${FHT_DRIVER_TXT:-$HOME/.config/frame-hand-tracking/driver.txt}
TOUCHD=${TOUCHD:-$HOME/.local/bin/touchd}
OUT=$HOME/handtouch
mkdir -p "$OUT"
[[ -f $CONF ]] || tt_die "No $CONF. Install Touch first."
[[ -x $TOUCHD ]] || tt_die "Touch is not installed (nothing at $TOUCHD). Install it first."
if systemctl --user is-active --quiet touchd.service 2>/dev/null; then
    tt_die "Touch is already running. Stop it first: systemctl --user stop touchd"
fi

set_key() {  # set_key KEY VALUE: edit in place or append
    if grep -q "^$1 *=" "$CONF"; then sed -i "s/^$1 *=.*/$1 = $2/" "$CONF"; else echo "$1 = $2" >> "$CONF"; fi
}
cp "$CONF" "$OUT/driver.txt.before-try"
restore() {
    set_key touch off
    set_key touch_observe 0
    tt_ok "Touch is off again ($(grep -E '^touch( |_observe)' "$CONF" | tr '\n' ' '))"
}
trap restore EXIT
trap 'exit 130' INT TERM  # EXIT then restores

stamp=$(date +%Y%m%d-%H%M%S)
rec="$OUT/try-$MODE-$stamp.csv"
set_key touch_observe "$([[ $MODE == observe ]] && echo 1 || echo 0)"
set_key touch both
tt_info "Touch $MODE for $SECS s (both hands). Recording to $rec"
sleep 1  # the driver reloads driver.txt live
"$TOUCHD" --duration "$SECS" --record "$rec" || tt_warn "Touch ended with exit code $?."
restore
trap - EXIT
log=$HOME/.local/share/Steam/logs/vrserver.txt
if [[ -f $log ]]; then grep -a -E 'FHT-HAND.*touch' "$log" | tail -200 > "$OUT/try-$MODE-$stamp.driver.txt" || true; fi
tt_ok "Test recorded: $rec"
