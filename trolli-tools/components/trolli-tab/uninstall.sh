#!/usr/bin/env bash
# Closes the tab, runs the kit's uninstall.sh (it keeps recordings and calibration), removes the files.
set -uo pipefail
TT_TAG="trolli-tools"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
DEST="$HOME/.local/share/trolli-tools/handrec"
if [ -x "$DEST/trolli-tab" ]; then "$DEST/trolli-tab" stop >/dev/null 2>&1 || true; fi
if [ -f "$DEST/uninstall.sh" ]; then bash "$DEST/uninstall.sh" || tt_die "The tab's own uninstall script failed."; fi
rm -rf "$DEST"
tt_ok "Trolli Tools tab removed. Your recordings are kept."
