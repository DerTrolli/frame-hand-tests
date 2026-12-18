#!/usr/bin/env bash
# "installed <version>" while our fht_handview is in place (an UmeFrame update puts its own back).
# shellcheck source=components/hand-view/lib.sh
. "$(dirname "$0")/lib.sh"
hv="$(find_handview)" && [ -s "$TT_STATE/sha256" ] && [ "$(sha "$hv")" = "$(cat "$TT_STATE/sha256")" ] \
  && echo "installed $(cat "$TT_STATE/version" 2>/dev/null || echo unknown)" || echo absent
