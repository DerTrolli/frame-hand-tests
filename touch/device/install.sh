#!/bin/bash
# Installs the hand-touch beta on the Frame (run as the user "steamos", no sudo):
#   - the combined driver_fht.so (UmeFrame + gaze + touch) over UmeFrame's, after backing the current one up,
#   - touchd (the overlay helper) and its systemd user unit,
#   - optionally: starts touchd, switches touch on in driver.txt, restarts SteamVR.
# The package directory holds driver_fht.so, touchd, touchd.service (and SHA256SUMS, checked when present).
#
# Usage: install.sh [--pkg DIR] [--driver PATH] [--touch right|left|both|off] [--enable-touchd]
#                   [--restart-steamvr] [--dry-run]
#   --pkg DIR           the package directory (default: where this script is)
#   --driver PATH       UmeFrame's installed driver_fht.so (else searched for; refuses 0 or >1 hits)
#   --touch MODE        set "touch = MODE" in ~/.config/frame-hand-tracking/driver.txt (not touched without it)
#   --enable-touchd     systemctl --user enable --now touchd.service (else only installed)
#   --restart-steamvr   restart steamvr.service (else: you restart SteamVR yourself to load the new driver)
#   --dry-run           print what would be done, change nothing
# Environment (tests): FHT_SEARCH_DIRS (colon separated, replaces the default search dirs), SYSTEMCTL.
set -euo pipefail

PKG=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DRIVER=""
TOUCH=""
ENABLE_TOUCHD=0
RESTART=0
DRY=0
SYSTEMCTL=${SYSTEMCTL:-systemctl}

die() { echo "install.sh: error: $*" >&2; exit 1; }
say() { echo "$*"; }
warn() { echo "install.sh: warning: $*" >&2; }
usage() { sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
    case $1 in
        --pkg) [ $# -ge 2 ] || die "--pkg needs a value"; PKG=$2; shift 2 ;;
        --driver) [ $# -ge 2 ] || die "--driver needs a value"; DRIVER=$2; shift 2 ;;
        --touch) [ $# -ge 2 ] || die "--touch needs a value"; TOUCH=$2; shift 2 ;;
        --enable-touchd) ENABLE_TOUCHD=1; shift ;;
        --restart-steamvr) RESTART=1; shift ;;
        --dry-run) DRY=1; shift ;;
        -h | --help) usage; exit 0 ;;
        *) die "unknown argument: $1 (see --help)" ;;
    esac
done
case $TOUCH in "" | right | left | both | off) ;; *) die "--touch must be right, left, both or off" ;; esac
[ -n "${HOME:-}" ] || die "HOME is not set"

sha() { sha256sum "$1" | cut -d' ' -f1; }
sha12() { sha "$1" | cut -c1-12; }
# Runs a command, or only prints it with --dry-run.
act() {
    if [ "$DRY" = 1 ]; then echo "DRY-RUN: $*"; else "$@"; fi
}

BACKUP_DIR=$HOME/handtouch/backup
BIN_DIR=$HOME/.local/bin
UNIT_DIR=$HOME/.config/systemd/user
CONF=$HOME/.config/frame-hand-tracking/driver.txt

# ---- the package
for f in driver_fht.so touchd touchd.service; do
    [ -f "$PKG/$f" ] || die "$PKG/$f is missing (is --pkg the package directory?)"
done
if [ -f "$PKG/SHA256SUMS" ]; then
    (cd "$PKG" && sha256sum --quiet -c SHA256SUMS) || die "SHA256SUMS check failed: the package is damaged"
    say "package checksums ok"
fi

# ---- where UmeFrame's driver is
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
            found+=("$(realpath "$f")")  # .steam is a symlink to the same tree: count each file once
        done < <(find -L "$d" -maxdepth 12 -type f -name driver_fht.so -path '*/fht/bin/linuxarm64/driver_fht.so' -print0 2>/dev/null)
    done
    mapfile -t found < <(printf '%s\n' "${found[@]}" | sort -u | sed '/^$/d')
    if [ "${#found[@]}" -eq 0 ]; then
        die "no UmeFrame driver_fht.so found (looked for */fht/bin/linuxarm64/driver_fht.so under: ${dirs[*]}). Pass --driver PATH."
    elif [ "${#found[@]}" -gt 1 ]; then
        printf 'found more than one driver_fht.so:\n' >&2
        printf '  %s\n' "${found[@]}" >&2
        die "pass the one to replace with --driver PATH"
    fi
    DRIVER=${found[0]}
fi
[ -f "$DRIVER" ] || die "$DRIVER does not exist"
DRIVER=$(realpath "$DRIVER")
say "driver to replace: $DRIVER"

NEW_SHA=$(sha "$PKG/driver_fht.so")
OLD_SHA=$(sha "$DRIVER")
say "sha256 current driver:  $OLD_SHA"
say "sha256 package driver:  $NEW_SHA"

# ---- driver: back up, then replace atomically
if [ "$OLD_SHA" = "$NEW_SHA" ]; then
    say "the installed driver is already this one: nothing to replace"
else
    BACKUP=$BACKUP_DIR/driver_fht.so.${OLD_SHA:0:12}
    if [ -e "$BACKUP" ]; then
        say "backup already exists, kept: $BACKUP"
    else
        act mkdir -p "$BACKUP_DIR"
        act cp "$DRIVER" "$BACKUP.tmp"
        act mv -n "$BACKUP.tmp" "$BACKUP"  # -n: never overwrite
        say "backed up the current driver to $BACKUP"
    fi
    act cp "$PKG/driver_fht.so" "$DRIVER.new"
    act chmod 755 "$DRIVER.new"
    act mv -f "$DRIVER.new" "$DRIVER"  # rename: SteamVR keeps the old file mapped until it restarts
    say "installed driver_fht.so"
    say "NOTE: SteamVR must be restarted to load the new driver."
fi

# ---- touchd and its unit
act mkdir -p "$BIN_DIR" "$UNIT_DIR"
act cp "$PKG/touchd" "$BIN_DIR/touchd.new"
act chmod 755 "$BIN_DIR/touchd.new"
act mv -f "$BIN_DIR/touchd.new" "$BIN_DIR/touchd"
act cp "$PKG/touchd.service" "$UNIT_DIR/touchd.service.new"
act mv -f "$UNIT_DIR/touchd.service.new" "$UNIT_DIR/touchd.service"
say "installed $BIN_DIR/touchd and $UNIT_DIR/touchd.service"
if [ "$DRY" = 1 ]; then
    echo "DRY-RUN: $SYSTEMCTL --user daemon-reload"
elif ! "$SYSTEMCTL" --user daemon-reload; then
    warn "systemctl --user daemon-reload failed (is the user session bus up?)"
fi
if [ "$ENABLE_TOUCHD" = 1 ]; then
    if [ "$DRY" = 1 ]; then
        echo "DRY-RUN: $SYSTEMCTL --user enable --now touchd.service"
    else
        "$SYSTEMCTL" --user enable --now touchd.service || warn "could not enable touchd.service"
    fi
else
    say "touchd is installed but not enabled (use --enable-touchd, or: systemctl --user enable --now touchd.service)"
fi

# ---- driver.txt: touch = MODE (edit the key in place, else append)
set_key() {  # set_key FILE KEY VALUE
    local file=$1 key=$2 value=$3 tmp
    tmp=$file.tmp.$$
    if [ -f "$file" ]; then
        awk -v k="$key" -v v="$value" '
            $0 ~ "^[ \t]*" k "[ \t]*=" { if (!done) { print k " = " v; done = 1 } ; next }
            { print }
            END { if (!done) print k " = " v }' "$file" > "$tmp"
    else
        printf '%s = %s\n' "$key" "$value" > "$tmp"
    fi
    mv -f "$tmp" "$file"
}
if [ -n "$TOUCH" ]; then
    if [ -f "$CONF" ]; then
        CBACK=$BACKUP_DIR/driver.txt.$(date +%Y%m%d-%H%M%S).$(sha12 "$CONF")
        act mkdir -p "$BACKUP_DIR"
        act cp -n "$CONF" "$CBACK"
        say "backed up driver.txt to $CBACK"
    else
        act mkdir -p "$(dirname "$CONF")"
    fi
    if [ "$DRY" = 1 ]; then echo "DRY-RUN: set 'touch = $TOUCH' in $CONF"; else set_key "$CONF" touch "$TOUCH"; fi
    say "driver.txt: touch = $TOUCH (the driver reloads it live)"
else
    say "driver.txt not changed (touch stays as it is; default off). Use --touch right|left|both."
fi

# ---- SteamVR
if [ "$RESTART" = 1 ]; then
    if [ "$DRY" = 1 ]; then
        echo "DRY-RUN: $SYSTEMCTL --user restart steamvr.service"
    else
        "$SYSTEMCTL" --user restart steamvr.service || warn "could not restart steamvr.service; restart SteamVR yourself"
    fi
else
    say "SteamVR was not restarted. Restart it to load the new driver."
fi

# ---- what is on the device now
if [ "$DRY" = 1 ]; then
    say "dry run: nothing was changed"
else
    say "sha256 of what is installed:"
    for f in "$DRIVER" "$BIN_DIR/touchd" "$UNIT_DIR/touchd.service"; do
        say "  $(sha "$f")  $f"
    done
    [ -f "$CONF" ] && say "  $(sha "$CONF")  $CONF"
fi
exit 0
