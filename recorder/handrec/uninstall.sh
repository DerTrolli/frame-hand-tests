#!/usr/bin/env bash
# Stops the tab and removes its SteamVR registration. Keeps recordings (~/hand-shots) and settings.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
systemctl --user stop handrec 2>/dev/null || true
m="${TROLLI_CONFIG:-$HOME/.config/trolli-tools}/trolli-tools.vrmanifest"
if [ -f "$m" ] && grep -q "$here/trolli-tab" "$m"; then
  "$here/handrec/handrec-panel" --uninstall || { rm -f "$m"; echo "SteamVR not running: manifest removed, takes effect at its next start"; }
fi
echo "Trolli Tools tab removed (recordings kept)"
