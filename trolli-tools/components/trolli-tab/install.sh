#!/usr/bin/env bash
# Copies the tab + recorder kit to ~/.local/share/trolli-tools/handrec (one swap), then
# runs the kit's own install.sh without --autostart: files only, nothing added to SteamVR,
# nothing started. A running tab (unit "handrec") is closed for the swap.
set -euo pipefail
DEST="$HOME/.local/share/trolli-tools/handrec"
for f in VERSION trolli-tab; do [ -f "$TT_PAYLOAD/$f" ] || { echo "payload is missing $f" >&2; exit 1; }; done
if [ -x "$DEST/trolli-tab" ]; then "$DEST/trolli-tab" stop >/dev/null 2>&1 || true; fi
rm -rf "$DEST.new" "$DEST.old"
cp -a "$TT_PAYLOAD" "$DEST.new"
chmod 755 "$DEST.new/trolli-tab"
if [ -d "$DEST" ]; then mv "$DEST" "$DEST.old"; fi
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
if [ -f "$DEST/install.sh" ]; then bash "$DEST/install.sh"; fi
echo "Trolli Tools tab $(head -n1 "$DEST/VERSION") installed in $DEST"
