# shellcheck shell=bash
# Shared helpers for the hand-driver scripts (sourced, not run).
# FHT_SEARCH_DIRS (colon separated) replaces the default search dirs (tests).
find_driver() {  # prints the one UmeFrame driver_fht.so, or fails
  local dirs=() d f found=() known="$HOME/.local/share/frame-hand-tracking/driver/fht/bin/linuxarm64/driver_fht.so"
  # UmeFrame's own install folder: a direct check, no search.
  if [ -z "${FHT_SEARCH_DIRS+x}" ] && [ -f "$known" ]; then realpath "$known"; return 0; fi
  # Otherwise look only where drivers live (never the whole Steam library; no symlink following).
  if [ -n "${FHT_SEARCH_DIRS+x}" ]; then IFS=: read -r -a dirs <<<"$FHT_SEARCH_DIRS"
  else dirs=("$HOME/.local/share/frame-hand-tracking" "$HOME/.local/share/Steam/steamapps/common/SteamVR/drivers"); fi
  for d in "${dirs[@]}"; do
    [ -d "$d" ] || continue
    while IFS= read -r -d '' f; do found+=("$(realpath "$f")"); done \
      < <(timeout 20 find "$d" -maxdepth 8 -type f -name driver_fht.so -path '*/fht/bin/linuxarm64/driver_fht.so' -print0 2>/dev/null)
  done
  mapfile -t found < <(printf '%s\n' "${found[@]+"${found[@]}"}" | sort -u | sed '/^$/d')
  [ "${#found[@]}" -eq 1 ] || return 1
  printf '%s\n' "${found[0]}"
}
sha() { sha256sum "$1" | cut -d' ' -f1; }
DRIVER_TXT="$HOME/.config/frame-hand-tracking/driver.txt"
set_key() {  # set_key KEY VALUE: edit "KEY = VALUE" in driver.txt (the driver reloads it live)
  local f="$DRIVER_TXT"
  mkdir -p "$(dirname "$f")"
  if [ -f "$f" ]; then
    awk -v k="$1" -v v="$2" '$0 ~ "^[ \t]*" k "[ \t]*=" { if (!d) { print k " = " v; d = 1 }; next } { print } END { if (!d) print k " = " v }' \
      "$f" >"$f.tmp.$$" && mv -f "$f.tmp.$$" "$f"
  else
    printf '%s = %s\n' "$1" "$2" >"$f"
  fi
}
# known_driver SHA: prints "original" (an UmeFrame build in known-drivers.txt), "ours" (one of our builds) or nothing.
known_driver() {
  local h label f
  f="$(dirname "${BASH_SOURCE[0]}")/known-drivers.txt"
  [ -f "$f" ] || return 0
  while read -r h label; do
    case "$h" in ''|'#'*) continue ;; esac
    [ "${#h}" -ge 8 ] || continue
    case "$1" in "$h"*) ;; *) continue ;; esac
    case "$label" in *"(original)"*) echo original ;; *) echo ours ;; esac
    return 0
  done <"$f"
}
