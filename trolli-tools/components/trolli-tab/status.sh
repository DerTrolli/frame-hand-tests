#!/usr/bin/env bash
v="$HOME/.local/share/trolli-tools/handrec/VERSION"
[ -s "$v" ] && echo "installed $(head -n1 "$v")" || echo absent
