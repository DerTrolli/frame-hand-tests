#!/usr/bin/env bash
# Prints "installed <version>" when Frame Cord is installed, else "absent".
t="$(readlink "$HOME/.local/share/frame-cord/app/current" 2>/dev/null)" && [ -n "$t" ] \
  && echo "installed $(basename "$t")" || echo absent
