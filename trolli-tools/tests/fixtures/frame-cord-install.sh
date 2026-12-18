#!/usr/bin/env bash
# Fake Frame Cord installer: installs the version in $FAKE_NET/fc-version.
B="$HOME/.local/share/frame-cord"
if [ "${1:-}" = --remove ]; then rm -rf "$B/app"; echo "fake frame-cord removed"; exit 0; fi
v="$(cat "$FAKE_NET/fc-version")"
mkdir -p "$B/app/$v"; ln -sfn "$B/app/$v" "$B/app/current"; cp "$0" "$B/install.sh"
echo "fake frame-cord $v installed"
