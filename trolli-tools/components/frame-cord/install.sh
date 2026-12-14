#!/usr/bin/env bash
# Installs or updates Frame Cord with its own installer (latest release).
set -euo pipefail
url="https://raw.githubusercontent.com/${FRAME_CORD_REPO:-DerTrolli/frame-cord}/main/tools/install.sh"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
curl -fsSL --retry 3 "$url" -o "$tmp/install.sh"
bash -n "$tmp/install.sh"
bash "$tmp/install.sh" </dev/null
