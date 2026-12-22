# shellcheck shell=bash
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/../hand-driver/lib.sh"
# The running one wins (its /proc exe link); else the last installed path, UmeFrame's bin/, next to driver_fht.so.
find_handview() {
  local pid exe drv
  for pid in $(pgrep -x fht_handview 2>/dev/null); do
    exe="$(readlink "/proc/$pid/exe" 2>/dev/null)" || continue
    exe="${exe% (deleted)}"
    # Only a file really named fht_handview in the user's own tree; never a system file.
    case "$exe" in "$HOME"/*/fht_handview) ;; *) continue ;; esac
    [ -f "$exe" ] && [ -w "$exe" ] && { printf '%s\n' "$exe"; return 0; }
  done
  # Not running: where we installed it last, UmeFrame's bin folder, or next to the driver.
  for exe in "$(cat "${TT_STATE:-/nonexistent}/path" 2>/dev/null)" "$HOME/.local/share/frame-hand-tracking/bin/fht_handview"; do
    [ -n "$exe" ] && [ -f "$exe" ] && { printf '%s\n' "$exe"; return 0; }
  done
  drv="$(find_driver)" || return 1
  [ -f "$(dirname "$drv")/fht_handview" ] || return 1
  printf '%s\n' "$(dirname "$drv")/fht_handview"
}
# The running hand view picks the new file up when it restarts; UmeFrame starts it again.
restart_handview() { pkill -x fht_handview 2>/dev/null && tt_dim "Restarted the hand view." || true; }
