#!/usr/bin/env bash
# Closes the tab, runs the kit's uninstall.sh (it keeps recordings and calibration), removes the files.
set -uo pipefail
DEST="$HOME/.local/share/trolli-tools/handrec"
if [ -x "$DEST/trolli-tab" ]; then "$DEST/trolli-tab" stop >/dev/null 2>&1 || true; fi
if [ -f "$DEST/uninstall.sh" ]; then bash "$DEST/uninstall.sh" || { echo "the kit's uninstall.sh failed" >&2; exit 1; }; fi
rm -rf "$DEST"
echo "Trolli Tools tab removed (recordings kept)."
