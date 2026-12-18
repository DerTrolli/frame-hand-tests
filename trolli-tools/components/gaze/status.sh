#!/usr/bin/env bash
# "installed <version>"; "found <note>" for the hand-installed beta in ~/gazepinch; else "absent".
v="$HOME/.local/share/trolli-tools/gaze/VERSION"
if [ -s "$v" ]; then echo "installed $(head -n1 "$v")"
elif [ -f "$HOME/gazepinch/gazed.py" ]; then echo "found hand-installed beta in ~/gazepinch"
else echo absent; fi
