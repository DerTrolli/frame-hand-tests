#!/usr/bin/env bash
# Puts the combined driver_fht.so in place of UmeFrame's, keeping UmeFrame's
# original as a backup. Refuses (changing nothing) when the installed driver is not in
# known-drivers.txt, unless TT_FORCE_DRIVER=1. If the gaze or touch betas already replaced it,
# their backup of the original (~/gazepinch, ~/handtouch/backup) is used instead.
set -euo pipefail
TT_TAG="hand-driver"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/lib.sh"
new="$TT_PAYLOAD/driver_fht.so"
[ -f "$new" ] || tt_die "The Hand driver files are incomplete. Run the install again."
drv="$(find_driver)" || tt_die "UmeFrame hand tracking was not found (need exactly one */fht/bin/linuxarm64/driver_fht.so). Install UmeFrame first."
B="$TT_STATE/backup"
mkdir -p "$B"
cur="$(sha "$drv")"
ours="$(cat "$TT_STATE/sha256" 2>/dev/null || true)"

# Back up UmeFrame's original, unless the driver is already ours. Only a driver that matches a
# known original hash (known-drivers.txt) is recorded as "original"; an unknown one is refused.
if [ "$cur" != "$(sha "$new")" ] && [ "$cur" != "$ours" ]; then
  kind="$(known_driver "$cur")"
  src=""; label=original
  case "$kind" in
    original) src="$drv" ;;
    ours)
      # An earlier build of ours (the gaze/touch betas): UmeFrame's original is in their backups,
      # an "orig" backup first (gaze beta: driver_fht.so.orig-v1.1.4), else the oldest one that is a known original.
      oldest() { find "$HOME/gazepinch" "$HOME/handtouch/backup" -maxdepth 1 -type f "$@" ! -name '*.tmp' \
                 -printf '%T@ %p\n' 2>/dev/null | sort -n | cut -d' ' -f2- || true; }
      while IFS= read -r c; do
        [ -n "$c" ] && [ "$(known_driver "$(sha "$c")")" = original ] && { src="$c"; break; }
      done < <(oldest -name '*driver_fht*orig*'; oldest -name 'driver_fht.so.*')
      [ -n "$src" ] || tt_warn "Could not find your original UmeFrame driver. Removing the Hand driver later will not restore it; reinstall UmeFrame then." ;;
    *)
      if [ "${TT_FORCE_DRIVER:-}" != 1 ]; then
        tt_dim "Driver fingerprint: ${cur:0:12}"
        tt_warn "Please report this UmeFrame version: open an issue at https://github.com/DerTrolli/frame-hand-tests/issues with the fingerprint above and your UmeFrame version."
        tt_warn "To install anyway, at your own risk (the driver is saved, but not checked): TT_FORCE_DRIVER=1 trolli-tools install hand-driver"
        tt_die "Your UmeFrame is a version this build was not made for. Nothing was changed."
      fi
      src="$drv"; label=unverified
      tt_warn "TT_FORCE_DRIVER=1: replacing an UmeFrame driver this build does not know." ;;
  esac
  if [ -n "$src" ]; then
    rm -f "$B/original.sha256" "$B/unverified.sha256" "$B/driver_fht.so"
    cp "$src" "$B/driver_fht.so.tmp" && mv -f "$B/driver_fht.so.tmp" "$B/driver_fht.so"
    sha "$B/driver_fht.so" >"$B/$label.sha256"
    echo "$drv" >"$B/path"
    tt_dim "Backed up UmeFrame's driver ($src) to $B"
  fi
fi
cp "$new" "$drv.new" && chmod 755 "$drv.new" && mv -f "$drv.new" "$drv"
sha "$new" >"$TT_STATE/sha256"
tt_ok "Hand driver installed: $drv"
