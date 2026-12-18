#!/usr/bin/env bash
# "installed <version>" while our driver is the one SteamVR loads. If UmeFrame
# was updated over it, this reports absent so the menu offers to install again.
# shellcheck source=components/hand-driver/lib.sh
. "$(dirname "$0")/lib.sh"
drv="$(find_driver)" && [ -s "$TT_STATE/sha256" ] && [ "$(sha "$drv")" = "$(cat "$TT_STATE/sha256")" ] \
  && echo "installed $(cat "$TT_STATE/version" 2>/dev/null || echo unknown)" || echo absent
