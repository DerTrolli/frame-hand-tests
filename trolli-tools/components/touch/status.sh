#!/usr/bin/env bash
[ -x "$HOME/.local/bin/touchd" ] && [ -f "$HOME/.config/systemd/user/touchd.service" ] \
  && echo "installed $(cat "$TT_STATE/version" 2>/dev/null || echo unknown)" || echo absent
