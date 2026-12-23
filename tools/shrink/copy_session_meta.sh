#!/bin/bash
# Copy the session-level files (manifest.json etc., NOT take folders, NOT camera files) from the raw copy into the archive, so owl_label.py /
# autolabel jobs_of can read the archive (it needs <session>/manifest.json: camera roles, takes, hands). Read-only on the raw copy.
# usage: copy_session_meta.sh RAW_ROOT ARCHIVE_ROOT      (<place>/<session>/ in both)
set -eu
RAW="$1"; ARC="$2"
for d in "$ARC"/*/*/; do rel=${d#$ARC/}; rsync -a --exclude='*/' --exclude='cam*' "$RAW/$rel" "$ARC/$rel"; done
echo "session files copied for $(ls -d "$ARC"/*/*/ | wc -l) sessions; missing manifest.json: $(for d in "$ARC"/*/*/; do [ -f "$d/manifest.json" ] || echo "$d"; done | wc -l)"
