#!/bin/bash
# Rolls the hand-touch beta back (run as the user "steamos", no sudo):
#   - restores the newest driver_fht.so backup in ~/handtouch/backup (a backup that is not itself a touch build is
#     preferred, so a second install doesn't make the first beta the "original"),
#   - stops, disables and removes touchd and its unit,
#   - sets "touch = off" in ~/.config/frame-hand-tracking/driver.txt.
# Usage: uninstall.sh [--driver PATH] [--restart-steamvr] [--dry-run]
#   --driver PATH       the installed driver_fht.so (else searched for like install.sh does; refuses 0 or >1 hits)
#   --restart-steamvr   restart steamvr.service (else: restart SteamVR yourself to load the restored driver)
#   --dry-run           print what would be done, change nothing
# Environment (tests): FHT_SEARCH_DIRS, SYSTEMCTL.
set -euo pipefail

DRIVER=""
RESTART=0
DRY=0
SYSTEMCTL=${SYSTEMCTL:-systemctl}

die() { echo "uninstall.sh: error: $*" >&2; exit 1; }
say() { echo "$*"; }
warn() { echo "uninstall.sh: warning: $*" >&2; }
usage() { sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
    case $1 in
        --driver) [ $# -ge 2 ] || die "--driver needs a value"; DRIVER=$2; shift 2 ;;
        --restart-steamvr) RESTART=1; shift ;;
        --dry-run) DRY=1; shift ;;
        -h | --help) usage; exit 0 ;;
        *) die "unknown argument: $1 (see --help)" ;;
    esac
done
[ -n "${HOME:-}" ] || die "HOME is not set"

sha() { sha256sum "$1" | cut -d' ' -f1; }
act() {
    if [ "$DRY" = 1 ]; then echo "DRY-RUN: $*"; else "$@"; fi
}

BACKUP_DIR=$HOME/handtouch/backup
BIN_DIR=$HOME/.local/bin
UNIT_DIR=$HOME/.config/systemd/user
CONF=$HOME/.config/frame-hand-tracking/driver.txt
STATUS=0

# ---- touch off first: the driver reloads driver.txt live and lets go of the laser at once
set_key() {  # set_key FILE KEY VALUE (edit in place, else append)
    local file=$1 key=$2 value=$3 tmp
    tmp=$file.tmp.$$
    awk -v k="$key" -v v="$value" '
        $0 ~ "^[ \t]*" k "[ \t]*=" { if (!done) { print k " = " v; done = 1 } ; next }
        { print }
        END { if (!done) print k " = " v }' "$file" > "$tmp"
    mv -f "$tmp" "$file"
}
if [ -f "$CONF" ]; then
    act mkdir -p "$BACKUP_DIR"
    act cp -n "$CONF" "$BACKUP_DIR/driver.txt.$(date +%Y%m%d-%H%M%S).before-uninstall"
    if [ "$DRY" = 1 ]; then echo "DRY-RUN: set 'touch = off' in $CONF"; else set_key "$CONF" touch off; fi
    say "driver.txt: touch = off"
else
    say "no $CONF: touch is off by default"
fi

# ---- touchd
if [ "$DRY" = 1 ]; then
    echo "DRY-RUN: $SYSTEMCTL --user disable --now touchd.service"
else
    "$SYSTEMCTL" --user disable --now touchd.service >/dev/null 2>&1 || true  # not installed / not enabled: fine
fi
act rm -f "$BIN_DIR/touchd" "$UNIT_DIR/touchd.service"
if [ "$DRY" = 1 ]; then
    echo "DRY-RUN: $SYSTEMCTL --user daemon-reload"
else
    "$SYSTEMCTL" --user daemon-reload || warn "systemctl --user daemon-reload failed"
fi
say "touchd removed"

# ---- driver
if [ -z "$DRIVER" ]; then
    dirs=()
    if [ -n "${FHT_SEARCH_DIRS+x}" ]; then
        IFS=: read -r -a dirs <<< "$FHT_SEARCH_DIRS"
    else
        dirs=("$HOME/.local/share/Steam" "$HOME/.steam" "/home/steamos")
    fi
    found=()
    for d in "${dirs[@]}"; do
        [ -d "$d" ] || continue
        while IFS= read -r -d '' f; do
            found+=("$(realpath "$f")")
        done < <(find -L "$d" -maxdepth 12 -type f -name driver_fht.so -path '*/fht/bin/linuxarm64/driver_fht.so' -print0 2>/dev/null)
    done
    mapfile -t found < <(printf '%s\n' "${found[@]}" | sort -u | sed '/^$/d')
    if [ "${#found[@]}" -ne 1 ]; then
        warn "found ${#found[@]} driver_fht.so files (need exactly 1): driver NOT restored. Pass --driver PATH."
        printf '  %s\n' "${found[@]}" >&2
        STATUS=2
    else
        DRIVER=${found[0]}
    fi
fi
if [ -n "$DRIVER" ]; then
    [ -f "$DRIVER" ] || die "$DRIVER does not exist"
    DRIVER=$(realpath "$DRIVER")
    pick=""
    fallback=""
    # newest first; a backup that is not a touch build (no shm name inside) wins over a newer touch build
    while IFS= read -r b; do
        [ -n "$b" ] || continue
        [ -n "$fallback" ] || fallback=$b
        if ! grep -aq 'fht-touch-planes' "$b"; then pick=$b; break; fi
    done < <(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'driver_fht.so.*' ! -name '*.tmp' -printf '%T@ %p\n' 2>/dev/null | sort -rn | cut -d' ' -f2-)
    [ -n "$pick" ] || pick=$fallback
    if [ -z "$pick" ]; then
        warn "no driver backup in $BACKUP_DIR: driver NOT restored"
        STATUS=2
    else
        say "restoring $pick"
        act cp "$pick" "$DRIVER.new"
        act chmod 755 "$DRIVER.new"
        act mv -f "$DRIVER.new" "$DRIVER"
        say "driver restored: $DRIVER"
        say "NOTE: SteamVR must be restarted to load it."
    fi
fi

if [ "$RESTART" = 1 ]; then
    if [ "$DRY" = 1 ]; then
        echo "DRY-RUN: $SYSTEMCTL --user restart steamvr.service"
    else
        "$SYSTEMCTL" --user restart steamvr.service || warn "could not restart steamvr.service; restart SteamVR yourself"
    fi
else
    say "SteamVR was not restarted."
fi
if [ "$DRY" = 1 ]; then
    say "dry run: nothing was changed"
elif [ -n "$DRIVER" ] && [ -f "$DRIVER" ]; then
    say "sha256 driver now: $(sha "$DRIVER")  $DRIVER"
fi
exit "$STATUS"
