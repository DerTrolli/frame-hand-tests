#!/usr/bin/env bash
# Removes Frame Cord with its own installer (keeps your login in ~/.config/frame-cord).
set -euo pipefail
own="$HOME/.local/share/frame-cord/install.sh"
if [ -f "$own" ]; then exec bash "$own" --remove </dev/null; fi
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
curl -fsSL --retry 3 "https://raw.githubusercontent.com/${FRAME_CORD_REPO:-DerTrolli/frame-cord}/main/tools/install.sh" -o "$tmp/install.sh"
bash "$tmp/install.sh" --remove </dev/null
