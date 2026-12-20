#!/usr/bin/env bash
# shellcheck disable=SC2016,SC2034  # checks are eval'd strings on purpose
# Offline tests for Trolli Tools: fake HOME, fake network (curl), fake systemctl.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); printf 'ok   %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf 'FAIL %s\n' "$1"; [ -n "${2:-}" ] && printf '%s\n' "$2" | sed 's/^/     /'; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${OUT:-}"; fi; }

unreplace() { sed -i '/^replaced=/d' "$TT_ROOT"/components/*/component.conf; }
setup() {
  T="$(mktemp -d)"
  export HOME="$T/home" FAKE_NET="$T/net" TT_HOME="$T/home/.local/share/trolli-tools"
  export TT_ALLOW_ROOT=1 TT_NO_SELF_UPDATE=1 TT_STDIN=1 SYSTEMCTL="$FAKE_NET/systemctl" NO_COLOR=1
  mkdir -p "$HOME" "$FAKE_NET/bin"
  cp "$HERE/fixtures/fake-curl" "$FAKE_NET/bin/curl"
  cp "$HERE/fixtures/fake-systemctl" "$FAKE_NET/systemctl"
  printf '#!/bin/sh\necho "systemd-run $*" >>"$FAKE_NET/systemd-run.log"\n' >"$FAKE_NET/systemd-run"; chmod +x "$FAKE_NET/systemd-run"
  export SYSTEMD_RUN="$FAKE_NET/systemd-run"
  printf '#!/bin/sh\necho "pkill $*" >>"$FAKE_NET/pkill.log"\nexit 0\n' >"$FAKE_NET/bin/pkill"; chmod +x "$FAKE_NET/bin/pkill"
  cp "$HERE/fixtures/frame-cord-install.sh" "$FAKE_NET/"
  echo 1.0.0 >"$FAKE_NET/fc-version"
  echo '{"tag_name": "app-v1.0.0"}' >"$FAKE_NET/frame-cord-latest.json"
  export PATH="$FAKE_NET/bin:$ORIG_PATH"
  # A copy of the repo with the hand components switched on and local payloads.
  export TT_ROOT="$T/root"; cp -a "$REPO" "$TT_ROOT"
  # The add-ons are marked replaced (integrated build, Dec 18); most tests still cover how they work.
  unreplace
  DRV_DIR="$HOME/.local/share/Steam/steamapps/common/SteamVR/drivers/fht/bin/linuxarm64"
  mkdir -p "$DRV_DIR"; echo "umeframe original" >"$DRV_DIR/driver_fht.so"
  export FHT_SEARCH_DIRS="$HOME/.local/share/Steam"
  # Known drivers for the version guard: the fake UmeFrame builds are originals, the fake betas are ours.
  KD="$TT_ROOT/components/hand-driver/known-drivers.txt"
  for d in "umeframe original" "umeframe 1.2"; do printf '%s  fake %s (original)\n' "$(printf '%s\n' "$d" | sha256sum | cut -d' ' -f1)" "$d" >>"$KD"; done
  for d in "gaze beta build" "touch beta1" "touch beta2"; do printf '%s  fake %s (our build)\n' "$(printf '%s\n' "$d" | sha256sum | cut -d' ' -f1)" "$d" >>"$KD"; done
  # Gaze select's eye tracking data and calibration are present unless a test removes them.
  export TT_EYE_FILE="$T/eye-server.mmap" TT_CONFIG="$HOME/.config/trolli-tools"
  mkdir -p "$TT_CONFIG"; : >"$TT_EYE_FILE"; echo '{}' >"$TT_CONFIG/gaze-calibration.json"
  mkdir -p "$T/p/hd" "$T/p/touch"
  echo "combined driver v1" >"$T/p/hd/driver_fht.so"
  cp "$T/p/hd/driver_fht.so" "$T/p/touch/"
  echo '#!/bin/sh' >"$T/p/touch/touchd"; chmod +x "$T/p/touch/touchd"
  printf '[Service]\nExecStart=%%h/.local/bin/touchd\n' >"$T/p/touch/touchd.service"
  cp "$HERE/fixtures/touch-install.sh" "$T/p/touch/install.sh"
  printf '#!/bin/sh\necho "try-touch $* mode=$(cat "$HOME/.config/trolli-tools/mode")" >>"$FAKE_NET/try.log"; exit ${FAKE_TRY_RC:-0}\n' >"$T/p/touch/try-touch.sh"
  (cd "$T/p/touch" && sha256sum driver_fht.so touchd touchd.service >SHA256SUMS)
  mkpayload hand-driver hd 1; mkpayload touch touch b1
}
mkpayload() {  # mkpayload ID DIR VERSION
  tar -czf "$T/p/$1.tar.gz" -C "$T/p/$2" .
  local c="$TT_ROOT/components/$1/component.conf" s
  s="$(sha256sum "$T/p/$1.tar.gz" | cut -d' ' -f1)"
  sed -i -e "s|^available=.*|available=yes|" -e "s|^version=.*|version=$3|" \
         -e "s|^payload=.*|payload=file://$T/p/$1.tar.gz|" -e "s|^sha256=.*|sha256=$s|" "$c"
}
tt() { OUT="$(bash "$TT_ROOT/trolli-tools" "$@" 2>&1)"; RC=$?; }
teardown() { rm -rf "$T"; }
ORIG_PATH="$PATH"

# 1. list
setup
tt list
check "list shows every tool" '[ "$RC" = 0 ] && [ "$(echo "$OUT" | wc -l)" = 7 ]'
check "list order and status" 'echo "$OUT" | head -1 | grep -q "^frame-cord .*not installed (1.0.0 available)" && echo "$OUT" | grep -q "^gaze .*not installed (0.6.0 available)" && echo "$OUT" | grep -q "^hand-tracking .*coming soon"'
tt install hand-tracking
check "coming-soon tool refuses install" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "not ready yet"'
tt install nope
check "unknown id fails" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "unknown tool"'
tt install '../x'
check "path-like id rejected" '[ "$RC" != 0 ]'
teardown

# 2. frame cord install, up to date, update
setup
tt install frame-cord
check "frame cord installs via its own installer" '[ "$RC" = 0 ] && [ "$(readlink "$HOME/.local/share/frame-cord/app/current")" = "$HOME/.local/share/frame-cord/app/1.0.0" ]'
tt list
check "frame cord shows installed" 'echo "$OUT" | grep -q "^frame-cord .*installed 1.0.0$"'
tt update
check "update skips when current" 'echo "$OUT" | grep -q "up to date (1.0.0)" && [ "$(grep -c frame-cord/main/tools/install.sh "$FAKE_NET/requests.log")" = 1 ]'
echo 1.1.0 >"$FAKE_NET/fc-version"; echo '{"tag_name": "app-v1.1.0"}' >"$FAKE_NET/frame-cord-latest.json"
tt list
check "update shown in list" 'echo "$OUT" | grep -q "installed 1.0.0, update 1.1.0 available"'
tt update
check "update installs new version" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "fake frame-cord 1.1.0 installed"'
tt uninstall frame-cord
check "frame cord removes via its own installer" '[ "$RC" = 0 ] && [ ! -e "$HOME/.local/share/frame-cord/app" ] && echo "$OUT" | grep -q "fake frame-cord removed"'
rm -f "$FAKE_NET/frame-cord-latest.json"
tt list
check "offline: list still works" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "^frame-cord .*not installed$"'
teardown

# 3. touch pulls in the hand driver; dependency rules; uninstall order
setup
tt install touch
check "touch installs hand driver first" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ]'
check "original driver backed up" '[ "$(cat "$TT_HOME/state/hand-driver/backup/driver_fht.so")" = "umeframe original" ]'
check "touchd installed but not enabled" '[ -x "$HOME/.local/bin/touchd" ] && ! grep -q "enable" "$FAKE_NET/systemctl.log"'
check "touch setting left alone (stays off)" '! grep -qs "^touch" "$HOME/.config/frame-hand-tracking/driver.txt"'
tt list
check "both show installed" 'echo "$OUT" | grep -q "^touch .*installed b1$" && echo "$OUT" | grep -q "^hand-driver .*installed 1$"'
tt uninstall hand-driver
check "driver removal refused while touch needs it" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "Touch (beta) needs Hand driver" && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ]'
tt uninstall touch
check "touch removed, driver kept" '[ "$RC" = 0 ] && [ ! -e "$HOME/.local/bin/touchd" ] && grep -q "^touch = off" "$HOME/.config/frame-hand-tracking/driver.txt" && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ]'
tt uninstall hand-driver
check "driver removal restores original" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "umeframe original" ] && [ ! -d "$TT_HOME/state/hand-driver" ]'
teardown

# 4. safety
setup
sed -i "s|^sha256=.*|sha256=$(printf '0%.0s' {1..64})|" "$TT_ROOT/components/hand-driver/component.conf"
tt install hand-driver
check "bad checksum: refused, driver untouched" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "checksum mismatch" && [ "$(cat "$DRV_DIR/driver_fht.so")" = "umeframe original" ]'
teardown
setup
rm -rf "$HOME/.local/share/Steam"
tt install hand-driver
check "no UmeFrame: clear error" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "UmeFrame is not installed yet" && echo "$OUT" | grep -q "github.com/Minty245/UmeFrame" && echo "$OUT" | grep -q "run trolli-tools again"'
teardown
setup
mkdir -p "$HOME/gazepinch"; echo "umeframe original" >"$HOME/gazepinch/driver_fht.so.orig"
echo "gaze beta build" >"$DRV_DIR/driver_fht.so"
tt install hand-driver
check "beta install: earlier original backup is reused" '[ "$(cat "$TT_HOME/state/hand-driver/backup/driver_fht.so")" = "umeframe original" ]'
tt install hand-driver
check "reinstall keeps the original backup" '[ "$(cat "$TT_HOME/state/hand-driver/backup/driver_fht.so")" = "umeframe original" ]'
echo "combined driver v2" >"$T/p/hd/driver_fht.so"; mkpayload hand-driver hd 2
tt update hand-driver
check "driver upgrade in place keeps UmeFrame's original as backup" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v2" ] && [ "$(cat "$TT_HOME/state/hand-driver/backup/driver_fht.so")" = "umeframe original" ]'
echo "umeframe 1.2" >"$DRV_DIR/driver_fht.so"
tt list
check "UmeFrame update over our driver shows not installed" 'echo "$OUT" | grep -q "^hand-driver .*not installed"'
rm -rf "$HOME/gazepinch"
tt install hand-driver
check "after UmeFrame update, the new UmeFrame is the backup" '[ "$(cat "$TT_HOME/state/hand-driver/backup/driver_fht.so")" = "umeframe 1.2" ]'
teardown

# 5. menu (keys come on stdin in tests; /dev/tty on the Frame)
setup
OUT="$(printf '1\ni\ny\n\nb\nq\n' | bash "$TT_ROOT/trolli-tools" 2>&1)"; RC=$?
check "menu installs frame cord" '[ "$RC" = 0 ] && [ -L "$HOME/.local/share/frame-cord/app/current" ] && echo "$OUT" | grep -q "Pick a tool by number"'
OUT="$(printf '1\nr\nn\n\nb\nq\n' | bash "$TT_ROOT/trolli-tools" 2>&1)"
check "menu: answering n keeps it" '[ -L "$HOME/.local/share/frame-cord/app/current" ]'
OUT="$(printf '9\nx\n' | bash "$TT_ROOT/trolli-tools" 2>&1)"; RC=$?
check "menu: bad input and end of input exit cleanly" '[ "$RC" = 0 ]'
teardown

# 6. bootstrap with a token + self-update (hub is the trolli-tools/ folder of the private repo)
mkhub() {  # mkhub SHA: fake repo tarball at commit SHA
  rm -rf "$T/repo"; mkdir -p "$T/repo/DerTrolli-frame-hand-tests-x"
  cp -a "$T/root" "$T/repo/DerTrolli-frame-hand-tests-x/trolli-tools"
  tar -czf "$FAKE_NET/hub.tar.gz" -C "$T/repo" DerTrolli-frame-hand-tests-x
  printf '%s' "$1" >"$FAKE_NET/hub.sha"
}
setup
echo goodtoken123 >"$FAKE_NET/token"
mkhub "$(printf 'a%.0s' {1..40})"
unset TT_ROOT
OUT="$(TT_TOKEN=wrongtoken bash "$T/root/get.sh" list 2>&1)"; RC=$?
check "get.sh: wrong token gives a clear error" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "did not accept TT_TOKEN" && [ ! -e "$TT_HOME/token" ]'
OUT="$(TT_TOKEN='bad token;' bash "$T/root/get.sh" list 2>&1)"; RC=$?
check "get.sh: junk token refused before any request" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "does not look like"'
OUT="$(setsid bash "$T/root/get.sh" list </dev/null 2>&1)"; RC=$?
check "get.sh: not found never talks about a private repo or asks for a token" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "could not find" && ! echo "$OUT" | grep -qiE "private|token"'
OUT="$(TT_TOKEN=goodtoken123 bash "$T/root/get.sh" list 2>&1)"; RC=$?
check "get.sh installs hub, links command, runs it" '[ "$RC" = 0 ] && [ -L "$HOME/.local/bin/trolli-tools" ] && echo "$OUT" | grep -q "^frame-cord "'
check "no token file is written" '[ ! -e "$TT_HOME/token" ]'
export TT_TOKEN=goodtoken123
unset TT_NO_SELF_UPDATE
OUT="$(bash "$HOME/.local/bin/trolli-tools" --version 2>&1)"
check "installed command works" '[ "$OUT" = "$(cat "$REPO/VERSION")" ]'
tt_inst() { OUT="$(bash "$HOME/.local/bin/trolli-tools" "$@" 2>&1)"; RC=$?; }
: >"$FAKE_NET/requests.log"
tt_inst list
check "same commit upstream: no download" '! echo "$OUT" | grep -q "Trolli Tools updated" && ! grep -q tarball "$FAKE_NET/requests.log"'
echo 9.9.9 >"$T/root/VERSION"; mkhub "$(printf 'b%.0s' {1..40})"
tt_inst list
check "self-update (saved token) picks up new hub" 'echo "$OUT" | grep -q "Trolli Tools updated to 9.9.9" && [ "$(cat "$TT_HOME/hub/VERSION")" = 9.9.9 ]'
sed -i "s/^version=.*/version=0.9.9/" "$T/root/components/gaze/component.conf"; mkhub "$(printf '9%.0s' {1..40})"
tt_inst list
check "the same run already uses the updated hub (re-exec before acting)" 'echo "$OUT" | grep -q "^gaze .*0.9.9 available"'
echo 'broken(' >"$T/root/trolli-tools"; mkhub "$(printf 'c%.0s' {1..40})"
tt_inst list
check "broken upstream hub is not installed" '[ "$RC" = 0 ] && [ "$(cat "$TT_HOME/hub/VERSION")" = 9.9.9 ] && bash -n "$TT_HOME/hub/trolli-tools"'
echo other >"$FAKE_NET/token"; unset TT_TOKEN; echo 8.8.8 >"$T/root/VERSION"; cp "$REPO/trolli-tools" "$T/root/"; mkhub "$(printf 'd%.0s' {1..40})"
tt_inst list
check "revoked token: keeps working offline-style" '[ "$RC" = 0 ] && [ "$(cat "$TT_HOME/hub/VERSION")" = 9.9.9 ]'
teardown

# 6b. public repo: no token needed, none saved
setup
mkhub "$(printf 'e%.0s' {1..40})"
unset TT_ROOT
OUT="$(bash "$T/root/get.sh" list 2>&1)"; RC=$?
check "get.sh works without a token on a public repo" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "^frame-cord " && [ ! -e "$TT_HOME/token" ]'
unset TT_NO_SELF_UPDATE
echo 7.7.7 >"$T/root/VERSION"; mkhub "$(printf 'f%.0s' {1..40})"
OUT="$(bash "$HOME/.local/bin/trolli-tools" list 2>&1)"
check "self-update works without a token" 'echo "$OUT" | grep -q "updated to 7.7.7"'
# A self-update on the same call must carry on with that call, --from and --yes included.
mkdir -p "$T/kit/hand-rec-kit-0.4.1"; KK="$T/kit/hand-rec-kit-0.4.1"
echo 0.4.1 >"$KK/VERSION"; printf '#!/bin/sh\nexit 0\n' >"$KK/trolli-tab"
(cd "$KK" && sha256sum VERSION trolli-tab >SHA256SUMS); tar -czf "$T/kit041.tar.gz" -C "$T/kit" hand-rec-kit-0.4.1
echo 7.7.8 >"$T/root/VERSION"; mkhub "$(printf '1%.0s' {1..40})"
OUT="$(cd "$T/kit" && bash "$HOME/.local/bin/trolli-tools" install trolli-tab --from ../kit041.tar.gz --yes 2>&1)"; RC=$?
check "self-update then continues the same --from install" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "updated to 7.7.8" && echo "$OUT" | grep -q "Trolli Tools tab installed (0.4.1)"'
teardown

# 6c. the bundled real payloads unpack and pass their own checksums
setup
for c in hand-driver touch gaze hand-view; do cp "$REPO/components/$c/component.conf" "$TT_ROOT/components/$c/component.conf"; done
unreplace
echo "umeframe handview" >"$DRV_DIR/fht_handview"
sed -i "s/^available=.*/available=yes/" "$TT_ROOT/components/touch/component.conf"
tt install gaze touch hand-view
check "real payloads: gaze + hand driver + touch + hand view install" '[ "$RC" = 0 ] && cmp -s "$DRV_DIR/driver_fht.so" <(tar -xzOf "$REPO"/payloads/hand-driver-*.tar.gz --wildcards "*/driver_fht.so") && [ -x "$HOME/.local/bin/touchd" ]'
check "real payloads: nothing switched on" '! grep -q enable "$FAKE_NET/systemctl.log" && ! grep -qsE "^(touch|gaze_aim)" "$HOME/.config/frame-hand-tracking/driver.txt"'
tt uninstall hand-view touch gaze hand-driver
check "real payloads: full removal restores UmeFrame" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "umeframe original" ]'
teardown

# 6d. the real Frame layout: UmeFrame's own folder, the gaze/touch betas
setup
unset FHT_SEARCH_DIRS
rm -rf "$HOME/.local/share/Steam"
DRV_DIR="$HOME/.local/share/frame-hand-tracking/driver/fht/bin/linuxarm64"
mkdir -p "$DRV_DIR" "$HOME/gazepinch" "$HOME/handtouch/backup"
echo "umeframe original" >"$HOME/gazepinch/driver_fht.so.orig-v1.1.4"; touch -d '2026-12-13 20:00' "$HOME/gazepinch/driver_fht.so.orig-v1.1.4"
echo "touch beta1" >"$HOME/handtouch/backup/driver_fht.so.abc123"; touch -d '2026-12-14 01:00' "$HOME/handtouch/backup/driver_fht.so.abc123"
echo "gaze beta" >"$HOME/gazepinch/driver_fht.so.gazeaim"; touch -d '2026-12-13 19:00' "$HOME/gazepinch/driver_fht.so.gazeaim"
echo "touch beta2" >"$DRV_DIR/driver_fht.so"
echo "# old" >"$HOME/gazepinch/gazed.py"
tt list
check "hand-installed gaze beta is detected" 'echo "$OUT" | grep -q "^gaze .*hand-installed beta in ~/gazepinch, install 0.6.0 to take it over"'
tt install gaze touch
check "driver found in UmeFrame's own folder" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ]'
check "the orig backup wins even over an older beta backup" '[ "$(cat "$TT_HOME/state/hand-driver/backup/driver_fht.so")" = "umeframe original" ]'
check "touch install gets the driver path" '[ -x "$HOME/.local/bin/touchd" ]'
tt list
check "gaze now shows installed" 'echo "$OUT" | grep -q "^gaze .*installed 0.6.0$"'
tt uninstall touch gaze hand-driver
check "removal puts UmeFrame's original back" '[ "$(cat "$DRV_DIR/driver_fht.so")" = "umeframe original" ]'
teardown

# 6e. input mode forwards to the tab binary from Gaze select
setup
tt mode
check "mode: default shows hand" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "mode: hand (never switched)"'
tt --set touch
check "mode: without Gaze select explains what is needed" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "comes with the Trolli Tools tab"'
mkdir -p "$HOME/.local/share/trolli-tools/gaze/tab"
printf '#!/bin/sh\necho "tab $*" >>"$FAKE_NET/tab.log"; mkdir -p "$HOME/.config/trolli-tools"; echo "$2" >"$HOME/.config/trolli-tools/mode"\n' >"$HOME/.local/share/trolli-tools/gaze/tab/trolli-tools"
chmod +x "$HOME/.local/share/trolli-tools/gaze/tab/trolli-tools"
tt --set gaze+touch
check "mode: --set forwards to the tab" '[ "$RC" = 0 ] && grep -q "^tab --set gaze+touch$" "$FAKE_NET/tab.log"'
tt mode
check "mode: shows the saved mode" 'echo "$OUT" | grep -q "mode: gaze+touch"'
tt mode laser
check "mode: unknown name refused" '[ "$RC" != 0 ] && [ "$(grep -c . "$FAKE_NET/tab.log")" = 1 ]'
teardown

# 6f. touch test: time-boxed, mode bit on, previous mode back
setup
tt install touch
tt try touch 30
check "try touch without any tab explains in one sentence" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "needs the mode switch that comes with the Trolli Tools tab or Gaze select" && [ "$(echo "$OUT" | wc -l)" = 1 ]'
TABF="$HOME/.local/share/trolli-tools/gaze/tab/trolli-tools"
mkdir -p "$(dirname "$TABF")"
printf '#!/bin/sh\necho "tab $*" >>"$FAKE_NET/tab.log"; mkdir -p "$HOME/.config/trolli-tools"; echo "$2" >"$HOME/.config/trolli-tools/mode"\n' >"$TABF"; chmod +x "$TABF"
echo "1" >"$TT_HOME/state/touch/version"
tt try touch 30
check "try touch starts its own time-boxed unit" '[ "$RC" = 0 ] && grep -q -- "--unit=tt-try-touch -p RuntimeMaxSec=90 .*try-run.sh 30 live" "$FAKE_NET/systemd-run.log"'
tt try touch 500
check "try touch: length capped at 120 s" '[ "$RC" != 0 ]'
tt try touch 30 laser
check "try touch: only live or observe" '[ "$RC" != 0 ]'
mkdir -p "$HOME/.config/trolli-tools"; echo gaze >"$HOME/.config/trolli-tools/mode"
bash "$TT_ROOT/components/touch/try-run.sh" 30 observe >/dev/null 2>&1
check "test run: gaze+touch during the test, gaze after" 'grep -q "^try-touch observe 30 mode=gaze+touch$" "$FAKE_NET/try.log" && [ "$(cat "$HOME/.config/trolli-tools/mode")" = gaze ]'
echo hand >"$HOME/.config/trolli-tools/mode"
FAKE_TRY_RC=3 bash "$TT_ROOT/components/touch/try-run.sh" 10 live >/dev/null 2>&1
check "test run: a failing test still puts the mode back" 'grep -q "^try-touch live 10 mode=touch$" "$FAKE_NET/try.log" && [ "$(cat "$HOME/.config/trolli-tools/mode")" = hand ]'
mkdir -p "$HOME/.config/frame-hand-tracking"; echo "touch = both" >>"$HOME/.config/frame-hand-tracking/driver.txt"
tt stop touch
check "stop touch: unit stopped, touch = off" '[ "$RC" = 0 ] && grep -q "stop tt-try-touch.service" "$FAKE_NET/systemctl.log" && grep -q "^touch = off$" "$HOME/.config/frame-hand-tracking/driver.txt" && ! grep -q "touch = both" "$HOME/.config/frame-hand-tracking/driver.txt"'
tt uninstall touch
check "uninstall touch removes the test script" '[ "$RC" = 0 ] && [ ! -e "$HOME/.local/share/trolli-tools/touch" ]'
teardown

# 6g. combined update: shared driver first, nothing reported wrongly, no double install
setup
tt install touch
echo "combined driver v2" >"$T/p/hd/driver_fht.so"; cp "$T/p/hd/driver_fht.so" "$T/p/touch/"
(cd "$T/p/touch" && sha256sum driver_fht.so touchd touchd.service >SHA256SUMS)
mkpayload hand-driver hd 2; mkpayload touch touch b2
tt update --yes
check "update: hand driver first, no false 'not installed'" '[ "$RC" = 0 ] && ! echo "$OUT" | grep -q "not installed" && [ "$(echo "$OUT" | grep -n "installing Hand driver" | cut -d: -f1)" -lt "$(echo "$OUT" | grep -n "installing Touch" | cut -d: -f1)" ]'
tt list
check "update: both at the new version" 'echo "$OUT" | grep -q "^hand-driver .*installed 2$" && echo "$OUT" | grep -q "^touch .*installed b2$"'
tt install touch
check "install of an up-to-date tool does nothing" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "up to date (b2)" && ! echo "$OUT" | grep -q "installing"'
echo "combined driver v3" >"$T/p/hd/driver_fht.so"; mkpayload hand-driver hd 3
tt install touch
check "install brings an outdated shared driver up first" 'echo "$OUT" | grep -q "needs the newest Hand driver first" && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v3" ]'
teardown

# 6h. Trolli Tools tab (hand recorder kit, built on the PC): --from FILE, files only, own install/uninstall, try, mode
setup
mkdir -p "$T/p/tab/hand-rec-kit-0.3"; K="$T/p/tab/hand-rec-kit-0.3"
echo "0.3" >"$K/VERSION"
printf '#!/bin/sh\necho "trolli-tab $*" >>"$FAKE_NET/tab.log"\n[ "$1" = mode ] && mkdir -p "$HOME/.config/trolli-tools" && echo "$2" >"$HOME/.config/trolli-tools/mode"\nexit 0\n' >"$K/trolli-tab"; chmod +x "$K/trolli-tab"
printf '#!/bin/sh\necho "kit-install $*" >>"$FAKE_NET/tab.log"\n' >"$K/install.sh"
printf '#!/bin/sh\necho "kit-uninstall $*" >>"$FAKE_NET/tab.log"\n' >"$K/uninstall.sh"
tar -czf "$T/nosums.tar.gz" -C "$T/p/tab" hand-rec-kit-0.3
(cd "$K" && sha256sum VERSION trolli-tab install.sh uninstall.sh >SHA256SUMS)
tar -czf "$T/kit.tar.gz" -C "$T/p/tab" hand-rec-kit-0.3
echo tampered >>"$K/install.sh"; tar -czf "$T/bad.tar.gz" -C "$T/p/tab" hand-rec-kit-0.3
tt list
check "tab: listed with its version" 'echo "$OUT" | grep -q "^trolli-tab .*not installed (0.4.0 available)"'
tt install trolli-tab
check "tab: without --from says where it comes from" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "install trolli-tab --from FILE.tar.gz"'
tt install trolli-tab --from "$T/nosums.tar.gz"
check "tab: --from without SHA256SUMS refused" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "has no SHA256SUMS inside"'
tt install trolli-tab --from "$T/bad.tar.gz"
check "tab: --from with a damaged file refused" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "file checksums failed"'
tt install trolli-tab gaze --from "$T/kit.tar.gz"
check "tab: --from takes exactly one tool" '[ "$RC" != 0 ]'
tt install trolli-tab --from "$T/kit.tar.gz"
H="$HOME/.local/share/trolli-tools/handrec"
check "tab: installs files, runs the kit install.sh without --autostart" '[ "$RC" = 0 ] && [ -x "$H/trolli-tab" ] && grep -q "^kit-install $" "$FAKE_NET/tab.log"'
check "tab: nothing started at install" '! grep -q "trolli-tab try" "$FAKE_NET/tab.log"'
tt list
check "tab: installed 0.3, up to date" 'echo "$OUT" | grep -q "^trolli-tab .*installed 0.3$"'
tt update --yes
check "tab: update leaves an up-to-date kit alone" '[ "$RC" = 0 ] && ! grep -q "kit-install.*kit-install" <(tr "\n" " " <"$FAKE_NET/tab.log")'
tt try trolli-tab 5
check "tab: try runs the tab for N minutes" '[ "$RC" = 0 ] && grep -q "^trolli-tab try 5$" "$FAKE_NET/tab.log"'
tt try trolli-tab 99
check "tab: try capped at 60 minutes" '[ "$RC" != 0 ]'
tt mode gaze+touch
check "mode goes to the new tab" '[ "$RC" = 0 ] && grep -q "^trolli-tab mode gaze+touch$" "$FAKE_NET/tab.log"'
# A newer kit than component.conf knows (0.9.1), with the earlier tampering undone.
echo "0.9.1" >"$K/VERSION"
printf '#!/bin/sh\necho "kit-install $*" >>"$FAKE_NET/tab.log"\n' >"$K/install.sh"
(cd "$K" && sha256sum VERSION trolli-tab install.sh uninstall.sh >SHA256SUMS)
tar -czf "$T/kit091.tar.gz" -C "$T/p/tab" hand-rec-kit-0.3
tt install trolli-tab --from "$T/kit091.tar.gz"
check "tab: reports the kit's own version, not component.conf's" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "Trolli Tools tab installed (0.9.1)"'
tt list
check "tab: a kit built elsewhere offers no bogus update" 'echo "$OUT" | grep -q "^trolli-tab .*installed 0.9.1$"'
# Reinstalling the same kit over a folder with leftovers (old voice file, old sums, a stray
# handrec.new) while the shell sits inside that folder: the result is exactly the kit.
mkdir -p "$H/voice" "$H.new/x"; echo old >"$H/voice/old.wav"; echo stale >"$H/SHA256SUMS"
OUT="$(cd "$H" && bash "$TT_ROOT/trolli-tools" install trolli-tab --from "$T/kit091.tar.gz" 2>&1)"; RC=$?
check "tab: reinstall from inside the folder leaves exactly the kit" '[ "$RC" = 0 ] && [ ! -e "$H/voice/old.wav" ] && [ ! -e "$H.new" ] && cmp -s "$K/SHA256SUMS" "$H/SHA256SUMS" && [ "$(find "$H" -type f | wc -l)" = 5 ]'
check "tab: install reports the checked file count" 'echo "$OUT" | grep -q "installed in .* (4 files, checksums OK)"'
mkdir -p "$T/gone"; cp "$T/kit091.tar.gz" "$T/gone/kit.tar.gz"
OUT="$(cd "$T/gone" && rm -rf "$T/gone" && bash "$TT_ROOT/trolli-tools" install trolli-tab --from kit.tar.gz 2>&1)"; RC=$?
check "tab: relative --from in a deleted folder explains itself" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "folder no longer exists"'
mkdir -p "$T/gone2"
OUT="$(cd "$T/gone2" && rm -rf "$T/gone2" && bash "$TT_ROOT/trolli-tools" install trolli-tab --from "$T/kit091.tar.gz" 2>&1)"; RC=$?
check "tab: full --from path works from a deleted folder" '[ "$RC" = 0 ] && cmp -s "$K/SHA256SUMS" "$H/SHA256SUMS"'
# A kit whose install.sh changes its own files is caught.
printf '#!/bin/sh
echo extra >"$(dirname "$0")/extra.txt"
' >"$K/install.sh"
(cd "$K" && sha256sum VERSION trolli-tab install.sh uninstall.sh >SHA256SUMS)
tar -czf "$T/kitbad.tar.gz" -C "$T/p/tab" hand-rec-kit-0.3
tt install trolli-tab --from "$T/kitbad.tar.gz"
check "tab: install that does not match the kit fails loudly" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "Problem: Install check failed: 5 files installed, the kit has 4"'
tt uninstall trolli-tab
check "tab: uninstall closes it, runs the kit uninstall, removes files" '[ "$RC" = 0 ] && grep -q "^trolli-tab stop$" "$FAKE_NET/tab.log" && grep -q "^kit-uninstall" "$FAKE_NET/tab.log" && [ ! -e "$H" ]'
teardown

# 6i. 3D hands fix: swap fht_handview next to the driver, restart it, restore on removal
setup
echo "umeframe handview" >"$DRV_DIR/fht_handview"
mkdir -p "$T/p/hv"; echo "handview 0005" >"$T/p/hv/fht_handview"; echo 0005 >"$T/p/hv/VERSION"
(cd "$T/p/hv" && sha256sum fht_handview VERSION >SHA256SUMS)
mkpayload hand-view hv 0005
tt install hand-view
check "hand view: swapped, original backed up, restarted" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/fht_handview")" = "handview 0005" ] && [ "$(cat "$TT_HOME/state/hand-view/backup/fht_handview")" = "umeframe handview" ] && grep -q "pkill -x fht_handview" "$FAKE_NET/pkill.log" && [ -x "$DRV_DIR/fht_handview" ]'
tt list
check "hand view: shows installed" 'echo "$OUT" | grep -q "^hand-view .*installed 0005$"'
# The Frame keeps it in ~/.local/share/frame-hand-tracking/bin, not next to the driver.
UB="$HOME/.local/share/frame-hand-tracking/bin"; mkdir -p "$UB"; echo "umeframe handview" >"$UB/fht_handview"
tt uninstall hand-view; rm -f "$DRV_DIR/fht_handview"
tt install hand-view
check "hand view: found in UmeFrame's bin folder when not running" '[ "$RC" = 0 ] && [ "$(cat "$UB/fht_handview")" = "handview 0005" ]'
tt list
check "hand view: status finds it there too" 'echo "$OUT" | grep -q "^hand-view .*installed 0005$"'
tt uninstall hand-view
check "hand view: restored there" '[ "$(cat "$UB/fht_handview")" = "umeframe handview" ]'
rm -rf "$UB"; echo "umeframe handview" >"$DRV_DIR/fht_handview"; tt install hand-view
tt uninstall hand-view
check "hand view: removal restores UmeFrame's own" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/fht_handview")" = "umeframe handview" ]'
# A copy of bash stands in for the running hand view (coreutils can be one multi-call binary).
HV2="$HOME/.local/share/elsewhere/fht_handview"; mkdir -p "$(dirname "$HV2")"; cp "$(command -v bash)" "$HV2"
"$HV2" -c 'sleep 30; :' & HVPID=$!
# pgrep stand-in that reports it (process names differ between systems); /proc/PID/exe is real.
printf '#!/bin/sh\n[ "$2" = fht_handview ] && echo %s\n' "$HVPID" >"$FAKE_NET/bin/pgrep"; chmod +x "$FAKE_NET/bin/pgrep"
sleep 0.3
tt install hand-view
check "hand view: the running binary's path is used" '[ "$RC" = 0 ] && [ "$(head -c 13 "$HV2")" = "handview 0005" ] && [ "$(cat "$DRV_DIR/fht_handview")" = "umeframe handview" ]'
kill "$HVPID" 2>/dev/null; wait "$HVPID" 2>/dev/null
rm -rf "$TT_HOME/state/hand-view" "$(dirname "$HV2")"
# A running fht_handview outside the user's tree is never touched (a copy in $T, so a regression can't hit a real file).
mkdir -p "$T/outside"; cp "$(command -v bash)" "$T/outside/fht_handview"
"$T/outside/fht_handview" -c 'sleep 30; :' & HVPID=$!
printf '#!/bin/sh\n[ "$2" = fht_handview ] && echo %s\n' "$HVPID" >"$FAKE_NET/bin/pgrep"
SYS="$(readlink "/proc/$HVPID/exe")"; SYSSUM="$(sha256sum "$SYS" | cut -d" " -f1)"
tt install hand-view
check "hand view: a binary outside the home folder is never replaced" '[ "$(sha256sum "$SYS" | cut -d" " -f1)" = "$SYSSUM" ] && [ "$(cat "$DRV_DIR/fht_handview")" = "handview 0005" ]'
kill "$HVPID" 2>/dev/null; wait "$HVPID" 2>/dev/null; rm -f "$FAKE_NET/bin/pgrep"
tt uninstall hand-view; rm -rf "$TT_HOME/state/hand-view"
rm "$DRV_DIR/fht_handview"
tt install hand-view
check "hand view: missing binary gives a clear error" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "fht_handview not found (not running"'
teardown

# 7. gaze select: install (off), timed trial, stop, remove
setup
tt install gaze
G="$HOME/.local/share/trolli-tools/gaze"
check "gaze installs with the hand driver, from the bundled payload" '[ "$RC" = 0 ] && [ -x "$G/tab/trolli-tools" ] && [ -f "$G/lib/gazed.py" ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ]'
check "gaze units installed but not enabled" '[ -f "$HOME/.config/systemd/user/gazed.service" ] && ! grep -q "enable" "$FAKE_NET/systemctl.log"'
check "gaze leaves gaze_aim alone on install" '! grep -qs gaze_aim "$HOME/.config/frame-hand-tracking/driver.txt"'
tt list
check "gaze shows installed 0.6.0" 'echo "$OUT" | grep -q "^gaze .*installed 0.6.0$"'
tt try gaze 5
check "trial: gaze_aim on, three timed units, reset timer" '[ "$RC" = 0 ] && grep -q "^gaze_aim = both" "$HOME/.config/frame-hand-tracking/driver.txt" && [ "$(grep -c "RuntimeMaxSec=" "$FAKE_NET/systemd-run.log")" = 3 ] && grep -q -- "--on-active=300s .*stop.sh" "$FAKE_NET/systemd-run.log" && grep -q -- "trolli-tools --minutes 5" "$FAKE_NET/systemd-run.log"'
tt try gaze 500
check "trial length is capped" '[ "$RC" != 0 ]'
bash "$(grep -o -- "/bin/bash .*stop.sh" "$FAKE_NET/systemd-run.log" | head -1 | cut -d" " -f2)" >/dev/null
check "trial timer turns gaze aim off" 'grep -q "^gaze_aim = off" "$HOME/.config/frame-hand-tracking/driver.txt"'
tt try touch
check "try on a tool without trial mode fails" '[ "$RC" != 0 ]'
tt uninstall gaze
check "gaze removed with its units" '[ "$RC" = 0 ] && [ ! -e "$G" ] && [ ! -f "$HOME/.config/systemd/user/gazed.service" ]'
mkdir -p "$TT_ROOT/payloads.bak"; mv "$TT_ROOT/payloads/gaze-0.6.0.tar.gz" "$TT_ROOT/payloads.bak/"
echo junk >"$TT_ROOT/payloads/gaze-0.6.0.tar.gz"
tt install gaze
check "damaged bundled payload refused" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "checksum mismatch" && [ ! -e "$G" ]'
teardown

# 8. v0.2.0: shared style, one-file get.sh, component metadata
setup
blk() { sed -n '/^# >>> trolli-tools style v1$/,/^# <<<$/p' "$1" | sed '1d;$d'; }
check "get.sh: inlined style block equals lib/style.sh" 'diff <(blk "$REPO/get.sh") <(sed -n "/^TT_STYLE_VERSION=/,\$p" "$REPO/lib/style.sh") >/dev/null && [ -n "$(blk "$REPO/get.sh")" ]'
check "get.sh: everything runs from main, last line calls it" '[ "$(grep -v "^[[:space:]]*$" "$REPO/get.sh" | tail -n1)" = "main \"\$@\"" ]'
mkdir -p "$T/trunc"; n="$(grep -n '^  curl -fsSL --retry 3' "$REPO/get.sh" | head -1 | cut -d: -f1)"; head -n "$((n - 1))" "$REPO/get.sh" >"$T/trunc/get.sh"
unset TT_ROOT
OUT="$(bash "$T/trunc/get.sh" list 2>&1)"; RC=$?
check "get.sh: a truncated download runs nothing" '[ "$RC" != 0 ] && [ ! -e "$TT_HOME" ] && [ ! -e "$HOME/.local/bin/trolli-tools" ] && [ ! -s "$FAKE_NET/requests.log" ]'
export TT_ROOT="$T/root"
check "no red anywhere in the scripts" '! grep -qE "\[(1;)?31m|033\[31" "$REPO/trolli-tools" "$REPO/get.sh" "$REPO/lib/style.sh"'
check "no private-repo wording in user-facing files" '! grep -qi "private" "$REPO/README.md" "$REPO/get.sh" "$REPO/trolli-tools" "$REPO"/components/*/*'
tt install nope
check "problems say Problem:" 'echo "$OUT" | grep -q "^\[trolli-tools\] Problem: unknown tool"'
tt install frame-cord
check "done says Done:" 'echo "$OUT" | grep -q "^\[trolli-tools\] Done: Frame Cord installed (1.0.0)\."'
tt list
check "list: (beta) after the name from status=, none on stable" 'echo "$OUT" | grep -q "^gaze  *Gaze select (beta)  " && echo "$OUT" | grep -q "^touch  *Touch (beta)  " && echo "$OUT" | grep -q "^hand-view  *3D hands fix (beta)  " && echo "$OUT" | grep -q "^frame-cord  *Frame Cord  *installed" && ! echo "$OUT" | grep -q "^hand-tracking.*(beta)"'
check "component.conf: status values and no (beta) inside names" '[ "$(for c in frame-cord hand-driver hand-view gaze touch trolli-tab hand-tracking; do sed -n "s/^status=//p" "$REPO/components/$c/component.conf"; done | tr "\n" " ")" = "stable beta beta beta beta beta soon " ] && ! grep -q "^name=.*(beta)" "$REPO"/components/*/component.conf'
check "component.conf: friendly descriptions (no jargon)" '! grep -qiE "patch 0005|touchd|mode bit" "$REPO"/components/*/component.conf'
check "component.conf: UmeFrame-dependent tools are marked" '[ "$(grep -l "^needs_umeframe=yes" "$REPO"/components/*/component.conf | xargs -n1 dirname | xargs -n1 basename | sort | tr "\n" " ")" = "gaze hand-driver hand-view touch " ]'
OUT="$(printf '3\nb\nq\n' | bash "$TT_ROOT/trolli-tools" 2>&1)"
check "menu: tool page shows (beta) and a Needs: line" 'echo "$OUT" | grep -q "^Gaze select (beta)" && echo "$OUT" | grep -q "^  Needs: UmeFrame, Babble eye tracking" && echo "$OUT" | grep -q "^  3  Gaze select (beta)"'
check "VERSION is 0.2.0" '[ "$(cat "$REPO/VERSION")" = 0.2.0 ]'
teardown

# 9. UmeFrame preflight: stop before changing anything, tell where to get it
setup
rm -rf "$HOME/.local/share/Steam"
for c in hand-driver hand-view gaze touch; do
  tt install $c
  check "preflight $c: stops with the UmeFrame explanation" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "Problem: .* needs UmeFrame" && echo "$OUT" | grep -q "open-source hand tracking for the Steam Frame, made by Minty and Lumince" && echo "$OUT" | grep -q "https://github.com/Minty245/UmeFrame" && echo "$OUT" | grep -q "Then run trolli-tools again"'
  check "preflight $c: nothing was changed" '[ ! -e "$TT_HOME/state" ] && [ ! -e "$HOME/.local/share/trolli-tools/gaze" ] && [ ! -e "$HOME/.local/bin/touchd" ] && [ ! -e "$HOME/.config/systemd" ] && ! grep -q "tarball\|payload" "$FAKE_NET/requests.log" 2>/dev/null'
done
tt install frame-cord
check "preflight: tools that do not need UmeFrame are not blocked" '[ "$RC" = 0 ]'
teardown

# 10. driver version guard
setup
echo "some other umeframe" >"$DRV_DIR/driver_fht.so"
tt install hand-driver
check "unknown driver: refused, nothing changed, how to report" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "your UmeFrame is a version this build was not made for\|Your UmeFrame is a version this build was not made for" && echo "$OUT" | grep -q "report" && [ "$(cat "$DRV_DIR/driver_fht.so")" = "some other umeframe" ] && [ ! -e "$TT_HOME/state/hand-driver/backup/driver_fht.so" ]'
OUT="$(TT_FORCE_DRIVER=1 bash "$TT_ROOT/trolli-tools" install hand-driver 2>&1)"; RC=$?
check "TT_FORCE_DRIVER=1 installs, but the backup is not recorded as original" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ] && [ ! -e "$TT_HOME/state/hand-driver/backup/original.sha256" ] && [ -s "$TT_HOME/state/hand-driver/backup/unverified.sha256" ]'
tt uninstall hand-driver
check "forced install can still be undone" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "some other umeframe" ]'
echo "gaze beta build" >"$DRV_DIR/driver_fht.so"
tt install hand-driver
check "earlier build of ours and no original found: installs, records no original" '[ "$RC" = 0 ] && [ ! -e "$TT_HOME/state/hand-driver/backup/original.sha256" ] && echo "$OUT" | grep -q "Could not find your original"'
teardown
setup
h="$(sha256sum "$HERE/../components/hand-driver/known-drivers.txt" | cut -d" " -f1)"
check "known-drivers.txt: UmeFrame 1.1.4 prefix, and our own builds, from the payloads" 'grep -q "^f54b49e5 .*(original)" "$REPO/components/hand-driver/known-drivers.txt" && [ "$(. "$REPO/components/hand-driver/lib.sh"; known_driver f54b49e5aaaaaaaa)" = original ] && for t in hand-driver touch; do d="$T/x-$t"; mkdir -p "$d"; tar -xzf "$REPO"/payloads/$t-*.tar.gz -C "$d" --strip-components=1; [ "$(. "$REPO/components/hand-driver/lib.sh"; known_driver "$(sha256sum "$d/driver_fht.so" | cut -d" " -f1)")" = ours ] || exit 1; done && [ -z "$(. "$REPO/components/hand-driver/lib.sh"; known_driver 0123456789abcdef)" ]'
teardown

# 11. gaze preflight: eye tracking data and calibration
setup
rm -f "$TT_EYE_FILE" "$TT_CONFIG/gaze-calibration.json"
tt install gaze
check "gaze install without eye data: succeeds (files only) and says what is missing" '[ "$RC" = 0 ] && [ -x "$HOME/.local/share/trolli-tools/gaze/tab/trolli-tools" ] && echo "$OUT" | grep -q "Eye tracking data ($TT_EYE_FILE) is missing" && echo "$OUT" | grep -q "Eye calibration ($TT_CONFIG/gaze-calibration.json) is missing" && echo "$OUT" | grep -q "gazecal.py"'
tt try gaze 5
check "try gaze refuses with the same explanation, starts nothing" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "Eye tracking data" && echo "$OUT" | grep -q "Eye calibration" && [ ! -s "$FAKE_NET/systemd-run.log" ] && ! grep -qs gaze_aim "$HOME/.config/frame-hand-tracking/driver.txt"'
: >"$TT_EYE_FILE"
tt try gaze 5
check "try gaze: only the calibration missing is named" '[ "$RC" != 0 ] && ! echo "$OUT" | grep -q "Eye tracking data" && echo "$OUT" | grep -q "Eye calibration"'
echo '{}' >"$TT_CONFIG/gaze-calibration.json"
tt try gaze 5
check "try gaze: starts when both are there" '[ "$RC" = 0 ] && grep -q RuntimeMaxSec "$FAKE_NET/systemd-run.log"'
rm -rf "$HOME/.local/share/trolli-tools/gaze"
tt install gaze
check "gaze install with everything present prints no missing list" '! echo "$OUT" | grep -q "is missing"'
check "fresh headset: no owner-only migration notes or pkill" '! echo "$OUT" | grep -q gazepinch && [ ! -s "$FAKE_NET/pkill.log" ]'
mkdir -p "$HOME/gazepinch"; echo "# old" >"$HOME/gazepinch/gazed.py"
rm -rf "$HOME/.local/share/trolli-tools/gaze"
tt install gaze
check "migration notes appear when ~/gazepinch exists" 'echo "$OUT" | grep -q "old beta files in ~/gazepinch"'
teardown

# 11b. settings: new variable, old variable, old file (docs/SETTINGS.md)
setup
rm -f "$TT_CONFIG/gaze-calibration.json"
S="$(mktemp -d)"
cf() { env -u TT_CONFIG -u TROLLI_CONFIG -u GAZEPINCH_CONFIG "$@" bash -c '. "$1/components/gaze/check.sh"; gaze_calib_file' _ "$REPO"; }
check "calibration: nothing there gives the new default path to save to" '[ "$(cf)" = "$HOME/.config/trolli-tools/gaze-calibration.json" ]'
mkdir -p "$HOME/.config/gazepinch"; echo '{}' >"$HOME/.config/gazepinch/calibration.json"
check "calibration: the old file in ~/.config/gazepinch is still read" '[ "$(cf)" = "$HOME/.config/gazepinch/calibration.json" ]'
mkdir -p "$S/old" "$S/new"; echo '{}' >"$S/old/calibration.json"
check "calibration: the old variable GAZEPINCH_CONFIG with the old file name is read" '[ "$(cf GAZEPINCH_CONFIG="$S/old")" = "$S/old/calibration.json" ]'
check "calibration: the old variable beats the old default folder" '[ "$(cf GAZEPINCH_CONFIG="$S/new")" = "$S/new/gaze-calibration.json" ]'
echo '{}' >"$S/new/gaze-calibration.json"; echo '{}' >"$S/new/calibration.json"
check "calibration: the new file name wins over the old one in the same folder" '[ "$(cf TT_CONFIG="$S/new")" = "$S/new/gaze-calibration.json" ]'
check "calibration: TT_CONFIG wins over TROLLI_CONFIG and GAZEPINCH_CONFIG" '[ "$(cf TT_CONFIG="$S/new" TROLLI_CONFIG="$S/old" GAZEPINCH_CONFIG="$S/old")" = "$S/new/gaze-calibration.json" ]'
check "calibration: the old files are never removed" '[ -e "$HOME/.config/gazepinch/calibration.json" ] && [ -e "$S/old/calibration.json" ]'
ef() { env -u TT_EYE_FILE -u GAZEPINCH_EYE_FILE "$@" bash -c '. "$1/components/gaze/check.sh"; gaze_eye_file' _ "$REPO"; }
check "eye file: TT_EYE_FILE, then GAZEPINCH_EYE_FILE, then the default" '[ "$(ef TT_EYE_FILE=/a GAZEPINCH_EYE_FILE=/b)" = /a ] && [ "$(ef GAZEPINCH_EYE_FILE=/b)" = /b ] && [ "$(ef)" = /dev/shm/eye-server.mmap ]'
echo gaze >"$S/new/mode"; mkdir -p "$S/trolli"; echo touch >"$S/trolli/mode"
export TT_NO_COLOR=1
check "mode: TT_CONFIG, then the old TROLLI_CONFIG" '[ "$(env -u TT_CONFIG TROLLI_CONFIG="$S/trolli" bash "$REPO/trolli-tools" mode 2>&1)" = "mode: touch" ] && [ "$(env TT_CONFIG="$S/new" TROLLI_CONFIG="$S/trolli" bash "$REPO/trolli-tools" mode 2>&1)" = "mode: gaze" ]'
rm -rf "$S"
teardown

# 12. touch: either tab will do
setup
tt install touch
NT="$HOME/.local/share/trolli-tools/handrec/trolli-tab"; mkdir -p "$(dirname "$NT")"
printf '#!/bin/sh\necho "newtab $*" >>"$FAKE_NET/tab.log"; mkdir -p "$HOME/.config/trolli-tools"; echo "$2" >"$HOME/.config/trolli-tools/mode"\n' >"$NT"; chmod +x "$NT"
tt try touch 30
check "try touch works with only the Trolli Tools tab" '[ "$RC" = 0 ] && grep -q "try-run.sh 30 live" "$FAKE_NET/systemd-run.log"'
bash "$TT_ROOT/components/touch/try-run.sh" 10 live >/dev/null 2>&1
check "touch test switches the mode through the new tab and restores it" 'grep -q "^newtab mode touch$" "$FAKE_NET/tab.log" && grep -q "^newtab mode hand$" "$FAKE_NET/tab.log"'
check "touch after_install is a friendly sentence" '[ "$(sed -n "s/^after_install=//p" "$REPO/components/touch/component.conf")" = "Installed, switched off. Try it for 30 seconds: trolli-tools try touch" ]'
teardown

# 13. removing the last tool that needs the hand driver
setup
tt install touch
tt uninstall touch --yes
check "uninstall --yes: the unneeded hand driver goes too, original back" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "umeframe original" ] && [ ! -d "$TT_HOME/state/hand-driver" ]'
tt install touch gaze
tt uninstall touch --yes
check "uninstall --yes: the driver stays while another tool needs it" '[ "$RC" = 0 ] && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ]'
tt uninstall gaze
check "uninstall without --yes: a hint, nothing removed" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "trolli-tools uninstall hand-driver" && [ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ]'
tt install touch
OUT="$(printf '4\nr\ny\ny\n\nb\nq\n' | bash "$TT_ROOT/trolli-tools" 2>&1)"
check "menu: offers to remove the driver after the last tool, y does it" 'echo "$OUT" | grep -q "Remove it and put your original UmeFrame driver back" && [ "$(cat "$DRV_DIR/driver_fht.so")" = "umeframe original" ]'
tt install touch
OUT="$(printf '4\nr\ny\nn\n\nb\nq\n' | bash "$TT_ROOT/trolli-tools" 2>&1)"
check "menu: n keeps the driver" '[ "$(cat "$DRV_DIR/driver_fht.so")" = "combined driver v1" ]'
teardown

# 14. offline line, short versions
setup
tt list
check "online: no offline line" '! echo "$OUT" | grep -q "offline:"'
rm -f "$FAKE_NET/frame-cord-latest.json"
tt list
check "offline: one dim line instead of silent blanks" '[ "$(echo "$OUT" | grep -c "^offline: showing installed versions only$")" = 1 ]'
OUT="$(printf 'q\n' | bash "$TT_ROOT/trolli-tools" 2>&1)"
check "offline: the menu says it too" 'echo "$OUT" | grep -q "^offline: showing installed versions only$"'
mkpayload hand-driver hd 1.1.4-gazeabc-touchdef
tt install hand-driver
tt list
check "short version in list and menu" 'echo "$OUT" | grep -q "^hand-driver .*installed 1.1.4$"'
tt list --long
check "list --long shows the full build" 'echo "$OUT" | grep -q "^hand-driver .*installed 1.1.4-gazeabc-touchdef$"'
teardown

# 15. README
check "README: sections in the promised order" '[ "$(grep "^## " "$REPO/README.md" | head -6 | tr "\n" "|")" = "## Install|## Components|## What it changes on your headset and how to undo it|## Troubleshooting and logs|## Safety: curl | bash|## Credits|" ]'

# 16. Replaced by the integrated hand tracking build (Dec 18): listed, stoppable, never reinstalled
setup
tt install hand-driver; tt install gaze touch hand-view   # old add-ons in place, as on the Frame
for c in hand-driver hand-view gaze touch; do cp "$REPO/components/$c/component.conf" "$TT_ROOT/components/$c/component.conf"; done
echo "integrated driver" >"$DRV_DIR/driver_fht.so"
tt list
check "replaced: the four add-ons say so in the list" '[ "$(echo "$OUT" | grep -c "replaced by the integrated hand tracking build")" = 4 ]'
for c in hand-driver hand-view gaze touch; do
  tt install "$c"; check "replaced: install $c refused" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "no longer installs"'
  tt uninstall "$c"; check "replaced: uninstall $c refused" '[ "$RC" != 0 ]'
done
tt try gaze 5
check "replaced: try gaze refused" '[ "$RC" != 0 ] && echo "$OUT" | grep -q "no longer installs, updates, removes or tries"'
tt update --yes
check "replaced: update all skips them and leaves the driver alone" '[ "$RC" = 0 ] && echo "$OUT" | grep -q "Gaze select: replaced .*skipped" && ! echo "$OUT" | grep -q "installing" && [ "$(cat "$DRV_DIR/driver_fht.so")" = "integrated driver" ]'
tt update hand-driver
check "replaced: update hand-driver by name leaves the driver alone" '[ "$(cat "$DRV_DIR/driver_fht.so")" = "integrated driver" ]'
DT="$HOME/.config/frame-hand-tracking/driver.txt"; mkdir -p "$(dirname "$DT")"; printf 'hand_model = glove\ngaze_aim = both\ntouch = right\n' >"$DT"
tt stop gaze; R1=$RC; tt stop touch
check "replaced: stop gaze and stop touch still work (B2 of the integrated install)" '[ "$R1" = 0 ] && [ "$RC" = 0 ] && grep -q "^gaze_aim = off$" "$DT" && grep -q "^touch = off$" "$DT" && grep -q "^hand_model = glove$" "$DT"'
rm -f "$DT"; tt stop gaze; R1=$RC; tt stop touch
check "replaced: stop with no driver.txt is fine and creates none" '[ "$R1" = 0 ] && [ "$RC" = 0 ] && [ ! -e "$DT" ]'
teardown

echo "$PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
