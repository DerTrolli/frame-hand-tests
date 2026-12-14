#!/usr/bin/env bash
# Runs Touch's own installer. The hand driver is already in place (same file),
# so this installs touchd, enables it and sets touch = right.
set -euo pipefail
[ -f "$TT_PAYLOAD/install.sh" ] || { echo "payload has no install.sh" >&2; exit 1; }
bash "$TT_PAYLOAD/install.sh" --pkg "$TT_PAYLOAD" --enable-touchd --touch "${TT_TOUCH_HAND:-right}"
