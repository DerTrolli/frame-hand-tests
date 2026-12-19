#!/bin/bash
# shellcheck disable=SC2329  # inlined shared style block: not every helper is used here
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
TT_TAG="touch"
# shellcheck disable=SC2034
# >>> trolli-tools style v1
TT_STYLE_VERSION=1
: "${TT_TAG:=trolli-tools}"

tt_style_init() {
  TT_B='' TT_D='' TT_A='' TT_G='' TT_N=''
  if [ -t 1 ] && [ -z "${NO_COLOR:-}" ] && [ "${TT_NO_COLOR:-0}" != 1 ] && [ "${TERM:-dumb}" != dumb ]; then
    TT_B=$'\033[1m'; TT_D=$'\033[2m'; TT_N=$'\033[0m'
    case "${COLORTERM:-}" in
      truecolor|24bit) TT_A=$'\033[38;2;255;153;51m'; TT_G=$'\033[38;2;62;168;104m' ;;
      *)               TT_A=$'\033[38;5;215m';        TT_G=$'\033[38;5;71m' ;;   # nearest 256-colour entries
    esac
  fi
}
tt_style_init

tt_say()  { printf '%s\n' "$*"; }
tt_head() { printf '%s%s%s%s\n' "$TT_B" "$TT_A" "$*" "$TT_N"; }
tt_info() { printf '%s[%s]%s %s\n' "$TT_B" "$TT_TAG" "$TT_N" "$*"; }
tt_dim()  { printf '%s%s%s\n' "$TT_D" "$*" "$TT_N"; }
tt_ok()   { printf '%s[%s]%s %sDone:%s %s\n' "$TT_B" "$TT_TAG" "$TT_N" "$TT_G" "$TT_N" "$*"; }
tt_warn() { printf '%s[%s]%s %sNote:%s %s\n' "$TT_B" "$TT_TAG" "$TT_N" "$TT_A" "$TT_N" "$*" >&2; }
tt_die()  { printf '%s[%s]%s %s%sProblem:%s %s\n' "$TT_B" "$TT_TAG" "$TT_N" "$TT_B" "$TT_A" "$TT_N" "$*" >&2; exit 1; }
tt_ask()  { printf '%s%s%s' "$TT_A" "$*" "$TT_N"; }
# <<<

PKG=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DRIVER=""
TOUCH=""
ENABLE_TOUCHD=0
RESTART=0
DRY=0
SYSTEMCTL=${SYSTEMCTL:-systemctl}

usage() { sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'; }

while [ $# -gt 0 ]; do
    case $1 in
        --pkg) [ $# -ge 2 ] || tt_die "--pkg needs a value"; PKG=$2; shift 2 ;;
        --driver) [ $# -ge 2 ] || tt_die "--driver needs a value"; DRIVER=$2; shift 2 ;;
        --touch) [ $# -ge 2 ] || tt_die "--touch needs a value"; TOUCH=$2; shift 2 ;;
        --enable-touchd) ENABLE_TOUCHD=1; shift ;;
        --restart-steamvr) RESTART=1; shift ;;
        --dry-run) DRY=1; shift ;;
        -h | --help) usage; exit 0 ;;
        *) tt_die "unknown argument: $1 (see --help)" ;;
    esac
done
case $TOUCH in "" | right | left | both | off) ;; *) tt_die "--touch must be right, left, both or off" ;; esac
[ -n "${HOME:-}" ] || tt_die "HOME is not set"

sha() { sha256sum "$1" | cut -d' ' -f1; }
sha12() { sha "$1" | cut -c1-12; }
# Runs a command, or only prints it with --dry-run.
act() {
    if [ "$DRY" = 1 ]; then tt_dim "DRY-RUN: $*"; else "$@"; fi
}

BACKUP_DIR=$HOME/handtouch/backup
BIN_DIR=$HOME/.local/bin
UNIT_DIR=$HOME/.config/systemd/user
CONF=$HOME/.config/frame-hand-tracking/driver.txt

# ---- the package
for f in driver_fht.so touchd touchd.service; do
    [ -f "$PKG/$f" ] || tt_die "$PKG/$f is missing (is --pkg the package directory?)"
done
if [ -f "$PKG/SHA256SUMS" ]; then
    (cd "$PKG" && sha256sum --quiet -c SHA256SUMS) || tt_die "SHA256SUMS check failed: the package is damaged"
    tt_dim "Package checksums are fine."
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
        tt_die "no UmeFrame driver found (looked for */fht/bin/linuxarm64/driver_fht.so under: ${dirs[*]}). Pass --driver PATH."
    elif [ "${#found[@]}" -gt 1 ]; then
        printf 'found more than one UmeFrame driver:\n' >&2
        printf '  %s\n' "${found[@]}" >&2
        tt_die "pass the one to replace with --driver PATH"
    fi
    DRIVER=${found[0]}
fi
[ -f "$DRIVER" ] || tt_die "$DRIVER does not exist"
DRIVER=$(realpath "$DRIVER")
tt_info "Driver to replace: $DRIVER"

NEW_SHA=$(sha "$PKG/driver_fht.so")
OLD_SHA=$(sha "$DRIVER")
tt_dim "sha256 current driver:  $OLD_SHA"
tt_dim "sha256 package driver:  $NEW_SHA"

# ---- driver: back up, then replace atomically
if [ "$OLD_SHA" = "$NEW_SHA" ]; then
    tt_dim "The installed driver is already this one: nothing to replace."
else
    BACKUP=$BACKUP_DIR/driver_fht.so.${OLD_SHA:0:12}
    if [ -e "$BACKUP" ]; then
        tt_dim "Backup already exists, kept: $BACKUP"
    else
        act mkdir -p "$BACKUP_DIR"
        act cp "$DRIVER" "$BACKUP.tmp"
        act mv -n "$BACKUP.tmp" "$BACKUP"  # -n: never overwrite
        tt_dim "Backed up the current driver to $BACKUP"
    fi
    act cp "$PKG/driver_fht.so" "$DRIVER.new"
    act chmod 755 "$DRIVER.new"
    act mv -f "$DRIVER.new" "$DRIVER"  # rename: SteamVR keeps the old file mapped until it restarts
    tt_ok "Hand tracking driver installed."
    tt_warn "SteamVR must be restarted to load the new driver."
fi

# ---- touchd and its unit
act mkdir -p "$BIN_DIR" "$UNIT_DIR"
act cp "$PKG/touchd" "$BIN_DIR/touchd.new"
act chmod 755 "$BIN_DIR/touchd.new"
act mv -f "$BIN_DIR/touchd.new" "$BIN_DIR/touchd"
act cp "$PKG/touchd.service" "$UNIT_DIR/touchd.service.new"
act mv -f "$UNIT_DIR/touchd.service.new" "$UNIT_DIR/touchd.service"
tt_ok "Touch installed: $BIN_DIR/touchd and $UNIT_DIR/touchd.service"
if [ "$DRY" = 1 ]; then
    tt_dim "DRY-RUN: $SYSTEMCTL --user daemon-reload"
elif ! "$SYSTEMCTL" --user daemon-reload; then
    tt_warn "systemctl --user daemon-reload failed (is the user session bus up?)"
fi
if [ "$ENABLE_TOUCHD" = 1 ]; then
    if [ "$DRY" = 1 ]; then
        tt_dim "DRY-RUN: $SYSTEMCTL --user enable --now touchd.service"
    else
        "$SYSTEMCTL" --user enable --now touchd.service || tt_warn "Could not switch Touch on (systemctl --user enable --now touchd.service failed)."
    fi
else
    tt_info "Touch is installed but not switched on (use --enable-touchd, or: systemctl --user enable --now touchd.service)."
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
        tt_dim "Backed up driver.txt to $CBACK"
    else
        act mkdir -p "$(dirname "$CONF")"
    fi
    if [ "$DRY" = 1 ]; then tt_dim "DRY-RUN: set 'touch = $TOUCH' in $CONF"; else set_key "$CONF" touch "$TOUCH"; fi
    tt_ok "driver.txt: touch = $TOUCH (the driver reloads it live)."
else
    tt_dim "driver.txt not changed (touch stays as it is; default off). Use --touch right|left|both."
fi

# ---- SteamVR
if [ "$RESTART" = 1 ]; then
    if [ "$DRY" = 1 ]; then
        tt_dim "DRY-RUN: $SYSTEMCTL --user restart steamvr.service"
    else
        "$SYSTEMCTL" --user restart steamvr.service || tt_warn "Could not restart steamvr.service. Restart SteamVR yourself."
    fi
else
    tt_warn "SteamVR was not restarted. Restart it to load the new driver."
fi

# ---- what is on the device now
if [ "$DRY" = 1 ]; then
    tt_ok "Dry run: nothing was changed."
else
    tt_dim "sha256 of what is installed:"
    for f in "$DRIVER" "$BIN_DIR/touchd" "$UNIT_DIR/touchd.service"; do
        tt_dim "  $(sha "$f")  $f"
    done
    [ -f "$CONF" ] && tt_dim "  $(sha "$CONF")  $CONF"
fi
exit 0
