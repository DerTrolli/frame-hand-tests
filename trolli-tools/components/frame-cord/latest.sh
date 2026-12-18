#!/usr/bin/env bash
# Prints the newest Frame Cord release version (tag app-v<version>), or nothing offline.
set -o pipefail
h=(); [ -n "${TT_TOKEN:-}" ] && h=(-H "Authorization: Bearer $TT_TOKEN")
curl -fsS --connect-timeout 5 "${h[@]}" "https://api.github.com/repos/${FRAME_CORD_REPO:-DerTrolli/frame-cord}/releases/latest" 2>/dev/null \
  | sed -n 's/.*"tag_name": *"app-v\([^"]*\)".*/\1/p' | head -n1
