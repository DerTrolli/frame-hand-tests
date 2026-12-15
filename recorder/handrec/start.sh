#!/usr/bin/env bash
# Starts the Trolli Tools tab as the user unit "handrec", so the hand tracker is started again however the app ends
# (even if it is killed). Arguments go to `handrec.py run` (--minutes N, --open).
#   journalctl --user -u handrec -f     the app's log;   systemctl --user stop handrec   closes it
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
systemctl --user stop handrec 2>/dev/null || true
systemctl --user reset-failed handrec 2>/dev/null || true
exec systemd-run --user --unit handrec --collect -p "ExecStopPost=/usr/bin/systemctl --user start fht-trackerd" \
  -p "ExecStopPost=/usr/bin/python3 $here/handrec.py keepawake --restore" \
  /usr/bin/python3 "$here/handrec.py" run "$@"
