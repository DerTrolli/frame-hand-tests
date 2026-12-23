#!/bin/bash
# Stops the student night: the systemd unit first, then the trainer by the PID the run wrote (never pkill by pattern).
R=${R:-$HOME/hand-runs}
systemctl --user stop student-night 2>&1 | tail -1
if [ -f "$R/student.pid" ]; then pid=$(cat "$R/student.pid"); kill -0 "$pid" 2>/dev/null && { kill "$pid"; echo "stopped trainer pid $pid"; } || echo "trainer pid $pid not running"; fi
echo "$(date -Is) stopped by student_stop.sh" >> "$R/student.status"
