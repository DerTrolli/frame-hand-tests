#!/usr/bin/env bash
# Starts the Hand Recording app on the Frame as a user unit, so the hand tracker is started again however the app
# ends (even if it is killed). Run over SSH or from a menu:  ~/hand-rec-kit/handrec/start.sh [--minutes N]
#   journalctl --user -u handrec -f     the app's log;   systemctl --user stop handrec   closes it
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
systemctl --user stop handrec 2>/dev/null || true
systemctl --user reset-failed handrec 2>/dev/null || true
exec systemd-run --user --unit handrec --collect -p "ExecStopPost=/usr/bin/systemctl --user start fht-trackerd" \
  /usr/bin/python3 "$here/handrec.py" run --open "$@"
