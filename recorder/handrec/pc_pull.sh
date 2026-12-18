#!/usr/bin/env bash
# On the PC: take the headset's compressed sessions (Trolli, B7: compress on the headset, then straight to the PC).
#   pc_pull.sh            once (a systemd user timer runs it every 2 minutes, see pc-pull.timer)
# Asks the headset over SSH (`handrec.py outbox`) which sessions are compressed, checked and released (visit over),
# and pulls them only when it says may_send (headset set down, nothing recording). Copies the compressed camera
# files plus every small file (manifest, frames.csv, compressed.json, previews), never the raw cam*.raw[.z]
# (they stay on the headset until Trolli decides otherwise). Then checks every sha256 from compressed.json and
# only then marks the session sent on the headset. Never deletes anything, here or there.
# Settings (environment): FRAME (ssh host, default frame), DEST (default ~/hand-shots-compressed),
# NAS (optional: a second copy, e.g. "/mnt/nas/Trolli/Handtracking Data/recordings/compressed"), BWLIMIT (KB/s).
set -euo pipefail
FRAME=${FRAME:-frame}
DEST=${DEST:-$HOME/hand-shots-compressed}
HANDREC=${HANDREC:-'~/.local/share/trolli-tools/handrec/handrec/handrec.py'}
BWLIMIT=${BWLIMIT:-8000}
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=5 "$FRAME")
mkdir -p "$DEST"
exec 9>"$DEST/.pull.lock"
flock -n 9 || exit 0                    # one puller at a time

list=$("${SSH[@]}" "python3 $HANDREC outbox" 2>/dev/null) || { echo "headset not reachable"; exit 0; }
may=$(printf '%s' "$list" | python3 -c 'import json,sys; print(int(json.load(sys.stdin)["may_send"]))')
if [ "$may" != 1 ]; then
  echo "headset busy or maybe worn: later"
  exit 0
fi
printf '%s' "$list" | python3 -c 'import json,sys
for r in json.load(sys.stdin)["ready"]: print(r["name"] + "\t" + r["path"])' |
while IFS=$'\t' read -r name path; do
  case "$name" in */*|.*|"") echo "bad name: $name"; continue ;; esac
  echo "pulling $name"
  rsync -a --partial --bwlimit="$BWLIMIT" --exclude='cam*.raw' --exclude='cam*.raw.z' --exclude='*.part' \
        -e "ssh -o BatchMode=yes -o ConnectTimeout=5" "$FRAME:$path/" "$DEST/$name/" </dev/null ||
    { echo "copy of $name stopped: next time"; continue; }
  if python3 - "$DEST/$name" <<'PY'
import hashlib, json, os, sys
s, bad, n = sys.argv[1], [], 0
for r, _, fs in os.walk(s):
    if "compressed.json" in fs:
        for node, c in json.load(open(os.path.join(r, "compressed.json")))["cameras"].items():
            p = os.path.join(r, c["file"])
            h = hashlib.sha256()
            try:
                with open(p, "rb") as f:
                    for b in iter(lambda: f.read(1 << 20), b""):
                        h.update(b)
            except OSError:
                bad.append(p); continue
            n += 1
            if h.hexdigest() != c["sha256"]:
                bad.append(p)
if bad or not n:
    print("check FAILED: " + (", ".join(bad) or "no compressed files"))
    sys.exit(1)
print(f"checked {n} camera files")
PY
  then
    if [ -n "${NAS:-}" ] && [ -d "$(dirname "$NAS")" ]; then
      mkdir -p "$NAS" && rsync -a "$DEST/$name/" "$NAS/$name/" && echo "copied to the NAS"
    fi
    "${SSH[@]}" "python3 $HANDREC outbox --sent '$name'" </dev/null
  fi
done
