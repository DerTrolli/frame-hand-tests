#!/usr/bin/env bash
# Installs the Trolli Tools tab in place (run from the installed folder). Switches nothing on.
#   install.sh               files only
#   install.sh --autostart   also register the tab with SteamVR so it starts with it (SteamVR must be running)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
chmod +x "$here/trolli-tab" "$here/handrec/start.sh" "$here/handrec/handrec.py" "$here/handrec/handrec-panel"
command -v python3 >/dev/null || { echo "python3 is missing" >&2; exit 1; }
[ -n "$(find "$here/voice" -name "*.wav" -print -quit 2>/dev/null)" ] || echo "note: no voice files; prompts are shown but not spoken"
# launcher entry, next to the other apps in the program list
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$apps"
cat > "$apps/trolli-tools.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Trolli Tools
Comment=Hand tracking, gaze and touch switches, and hand training recordings (opens in the SteamVR dashboard)
Exec="$here/trolli-tab" open
Icon=$here/handrec/assets/icon.png
Terminal=false
Categories=Utility;
DESK
command -v update-desktop-database >/dev/null && update-desktop-database "$apps" 2>/dev/null || true
if [ "${1:-}" = "--autostart" ]; then
  "$here/handrec/handrec-panel" --install "$here/trolli-tab"
fi
echo "Trolli Tools tab installed in $here (not started). Try it: $here/trolli-tab try 10"
