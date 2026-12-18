#!/bin/bash
# Tests install.sh / uninstall.sh against a fake HOME in a temp dir (dry run and for real). No bats needed.
# Run: touch/device/test_install.sh      Needs: bash, sha256sum, find, awk. systemctl is replaced by a stub.
# shellcheck disable=SC2015  # 'cond && ok || bad': ok never fails
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
PASS=0
FAIL=0
ok() { PASS=$((PASS + 1)); }
bad() { FAIL=$((FAIL + 1)); echo "  FAIL: $*"; }
check() {  # check DESC CMD...   (passes when the command succeeds)
    local d=$1
    shift
    if "$@" >/dev/null 2>&1; then ok; else bad "$d"; fi
}
nocheck() {  # passes when the command fails
    local d=$1
    shift
    if "$@" >/dev/null 2>&1; then bad "$d"; else ok; fi
}
sha() { sha256sum "$1" | cut -d' ' -f1; }
tree_hash() { (cd "$1" && find . -type f | sort | xargs -r sha256sum | sha256sum); }

# ---- fixtures
export HOME=$T/home
SD=$HOME/.local/share/Steam/steamapps/common/SteamVR/drivers/fht/bin/linuxarm64
mkdir -p "$SD" "$HOME/.config/frame-hand-tracking"
ln -s "$HOME/.local/share/Steam" "$HOME/.steam"   # the same tree seen twice must count once
printf 'stock umeframe driver\n' > "$SD/driver_fht.so"
STOCK=$(sha "$SD/driver_fht.so")
CONF=$HOME/.config/frame-hand-tracking/driver.txt
printf 'gaze_aim = 1\ntouch = off\ntouch_hover_m = 0.06\n' > "$CONF"
export FHT_SEARCH_DIRS="$HOME/.local/share/Steam:$HOME/.steam"
export SYSTEMCTL=$T/systemctl-stub
CALLS=$T/systemctl.calls
printf '#!/bin/bash\necho "$*" >> "%s"\n' "$CALLS" > "$SYSTEMCTL"
chmod +x "$SYSTEMCTL"
: > "$CALLS"

mkpkg() {  # mkpkg DIR TAG
    mkdir -p "$1"
    printf 'touch build %s fht-touch-planes\n' "$2" > "$1/driver_fht.so"
    printf '#!/bin/sh\necho touchd %s\n' "$2" > "$1/touchd"
    printf '[Unit]\nDescription=touchd %s\n' "$2" > "$1/touchd.service"
    (cd "$1" && sha256sum driver_fht.so touchd touchd.service > SHA256SUMS)
}
mkpkg "$T/pkg1" one
mkpkg "$T/pkg2" two
I=$HERE/install.sh
U=$HERE/uninstall.sh

# ---- dry run changes nothing
echo "dry run"
before=$(tree_hash "$HOME")
out=$("$I" --pkg "$T/pkg1" --touch right --enable-touchd --restart-steamvr --dry-run 2>&1) || bad "dry run exit status"
after=$(tree_hash "$HOME")
[ "$before" = "$after" ] && ok || bad "dry run changed files"
grep -q 'DRY-RUN' <<< "$out" && ok || bad "dry run printed no actions"
grep -q 'touch = right' <<< "$out" && ok || bad "dry run did not mention the setting"
[ ! -s "$CALLS" ] && ok || bad "dry run called systemctl"
rc=0
out=$("$U" --dry-run 2>&1) || rc=$?
[ "$rc" = 2 ] && ok || bad "uninstall dry run with no backup should exit 2, got $rc"
[ "$(tree_hash "$HOME")" = "$before" ] && ok || bad "uninstall dry run changed files"

# ---- plain install: files only, no setting, no enable, no restart
echo "install (no options)"
out=$("$I" --pkg "$T/pkg1" 2>&1) || bad "install exit status: $out"
[ "$(sha "$SD/driver_fht.so")" = "$(sha "$T/pkg1/driver_fht.so")" ] && ok || bad "driver not replaced"
[ "$(sha "$HOME/handtouch/backup/driver_fht.so.${STOCK:0:12}")" = "$STOCK" ] && ok || bad "stock backup missing or wrong"
[ -x "$HOME/.local/bin/touchd" ] && ok || bad "touchd not installed"
cmp -s "$T/pkg1/touchd.service" "$HOME/.config/systemd/user/touchd.service" && ok || bad "unit not installed"
[ ! -e "$SD/driver_fht.so.new" ] && ok || bad "left a .new file"
grep -q 'touch = off' "$CONF" && ok || bad "driver.txt changed without --touch"
grep -q 'daemon-reload' "$CALLS" && ok || bad "no daemon-reload"
! grep -q 'enable' "$CALLS" && ok || bad "enabled touchd without --enable-touchd"
! grep -q 'restart' "$CALLS" && ok || bad "restarted SteamVR without --restart-steamvr"
grep -q 'must be restarted' <<< "$out" && ok || bad "no restart warning"
grep -q "$(sha "$T/pkg1/driver_fht.so")" <<< "$out" && ok || bad "sha256 not printed"

# ---- same package again: nothing to do, backup untouched
echo "install again"
bk_before=$(tree_hash "$HOME/handtouch/backup")
"$I" --pkg "$T/pkg1" >/dev/null 2>&1 || bad "second install exit status"
[ "$(tree_hash "$HOME/handtouch/backup")" = "$bk_before" ] && ok || bad "second install changed the backups"

# ---- a different package: the first beta is backed up, the stock backup is never overwritten
echo "install another build"
sleep 0.05
"$I" --pkg "$T/pkg2" >/dev/null 2>&1 || bad "install of pkg2 exit status"
[ "$(sha "$SD/driver_fht.so")" = "$(sha "$T/pkg2/driver_fht.so")" ] && ok || bad "pkg2 not installed"
[ "$(sha "$HOME/handtouch/backup/driver_fht.so.${STOCK:0:12}")" = "$STOCK" ] && ok || bad "stock backup was touched"
[ "$(sha "$HOME/handtouch/backup/driver_fht.so.$(sha "$T/pkg1/driver_fht.so" | cut -c1-12)")" = "$(sha "$T/pkg1/driver_fht.so")" ] && ok || bad "pkg1 not backed up"
[ "$(find "$HOME/handtouch/backup" -name 'driver_fht.so.*' | wc -l)" = 2 ] && ok || bad "wrong number of backups"

# ---- settings and touchd
echo "install --touch --enable-touchd --restart-steamvr"
: > "$CALLS"
"$I" --pkg "$T/pkg2" --touch both --enable-touchd --restart-steamvr >/dev/null 2>&1 || bad "install with options exit status"
grep -qx 'touch = both' "$CONF" && ok || bad "touch key not set in place"
[ "$(grep -c '^touch *=' "$CONF")" = 1 ] && ok || bad "touch key duplicated"
grep -qx 'gaze_aim = 1' "$CONF" && grep -qx 'touch_hover_m = 0.06' "$CONF" && ok || bad "other keys damaged"
[ "$(sed -n 2p "$CONF")" = 'touch = both' ] && ok || bad "key not edited in place"
[ "$(find "$HOME/handtouch/backup" -name 'driver.txt.*' | wc -l)" -ge 1 ] && ok || bad "driver.txt not backed up"
grep -q 'enable --now touchd.service' "$CALLS" && ok || bad "touchd not enabled"
grep -q 'restart steamvr.service' "$CALLS" && ok || bad "SteamVR not restarted"
printf 'gaze_aim = 1\n' > "$CONF"
"$I" --pkg "$T/pkg2" --touch left >/dev/null 2>&1 || bad "install --touch left"
[ "$(tail -n1 "$CONF")" = 'touch = left' ] && [ "$(wc -l < "$CONF")" = 2 ] && ok || bad "touch key not appended"
printf 'gaze_aim = 1' > "$CONF"  # no trailing newline
"$I" --pkg "$T/pkg2" --touch right >/dev/null 2>&1 || bad "install --touch right (no newline)"
[ "$(cat "$CONF")" = "$(printf 'gaze_aim = 1\ntouch = right')" ] && ok || bad "append to a file without trailing newline"
rm -f "$CONF"
"$I" --pkg "$T/pkg2" --touch right >/dev/null 2>&1 || bad "install with no driver.txt"
[ "$(cat "$CONF")" = 'touch = right' ] && ok || bad "driver.txt not created"
nocheck "bad --touch value accepted" "$I" --pkg "$T/pkg2" --touch maybe

# ---- refusals
echo "refusals"
printf 'broken\n' > "$T/pkg2/touchd"
nocheck "damaged package accepted" "$I" --pkg "$T/pkg2"
nocheck "missing package file accepted" "$I" --pkg "$T/nonexistent"
FHT_SEARCH_DIRS=$T/empty
mkdir -p "$T/empty"
export FHT_SEARCH_DIRS
nocheck "0 drivers: should refuse" "$I" --pkg "$T/pkg1"
mkdir -p "$T/other/fht/bin/linuxarm64"
cp "$SD/driver_fht.so" "$T/other/fht/bin/linuxarm64/driver_fht.so"
export FHT_SEARCH_DIRS="$HOME/.local/share/Steam:$T/other"
nocheck ">1 drivers: should refuse" "$I" --pkg "$T/pkg1"
before=$(sha "$SD/driver_fht.so")
"$I" --pkg "$T/pkg1" --driver "$T/other/fht/bin/linuxarm64/driver_fht.so" >/dev/null 2>&1 || bad "--driver install"
[ "$(sha "$SD/driver_fht.so")" = "$before" ] && ok || bad "--driver touched the wrong file"
[ "$(sha "$T/other/fht/bin/linuxarm64/driver_fht.so")" = "$(sha "$T/pkg1/driver_fht.so")" ] && ok || bad "--driver file not replaced"
export FHT_SEARCH_DIRS="$HOME/.local/share/Steam:$HOME/.steam"

# ---- uninstall: stock driver back (not the newer touch builds), touchd gone, touch off
echo "uninstall"
mkpkg "$T/pkg2" two  # (repair the package broken above)
"$I" --pkg "$T/pkg2" --touch right --enable-touchd >/dev/null 2>&1 || bad "reinstall before uninstall"
: > "$CALLS"
out=$("$U" 2>&1) || bad "uninstall exit status: $out"
[ "$(sha "$SD/driver_fht.so")" = "$STOCK" ] && ok || bad "stock driver not restored"
[ ! -e "$HOME/.local/bin/touchd" ] && [ ! -e "$HOME/.config/systemd/user/touchd.service" ] && ok || bad "touchd not removed"
grep -qx 'touch = off' "$CONF" && ok || bad "touch not set to off"
grep -q 'disable --now touchd.service' "$CALLS" && ok || bad "touchd not disabled"
! grep -q 'restart' "$CALLS" && ok || bad "uninstall restarted SteamVR without being asked"
grep -q 'must be restarted' <<< "$out" && ok || bad "uninstall gave no restart warning"
"$U" >/dev/null 2>&1 || bad "second uninstall failed"
[ "$(sha "$SD/driver_fht.so")" = "$STOCK" ] && ok || bad "second uninstall broke the driver"
rm -rf "$HOME/handtouch"
"$U" >/dev/null 2>&1 && bad "uninstall without a backup should exit non-zero" || ok
[ "$(sha "$SD/driver_fht.so")" = "$STOCK" ] && ok || bad "uninstall without a backup changed the driver"

# ---- shellcheck, when available
if command -v shellcheck >/dev/null 2>&1; then
    check "shellcheck" shellcheck "$HERE/install.sh" "$HERE/uninstall.sh" "$HERE/package.sh" "$HERE/test_install.sh"
else
    echo "  (shellcheck not installed: skipped)"
fi

echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
