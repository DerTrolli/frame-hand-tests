#!/usr/bin/env bash
# Installs Gaze select files and its user services. Nothing is switched on:
# the services stay disabled until you try it (trolli-tools try gaze).
set -euo pipefail
TT_TAG="gaze"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
# shellcheck source=components/gaze/check.sh
. "$(dirname "$0")/check.sh"
S=${SYSTEMCTL:-systemctl}
DEST="$HOME/.local/share/trolli-tools/gaze"
UNITS="$HOME/.config/systemd/user"
for f in VERSION lib/gazed.py bin/gazehit tab/trolli-tools systemd/gazed.service systemd/gazehit.service; do
  [ -f "$TT_PAYLOAD/$f" ] || tt_die "The Gaze select files are incomplete ($f is missing). Run the install again."
done
# Running services (from an earlier install) are stopped for the swap and started again after.
running=()
for u in gazed gazehit; do "$S" --user is-active --quiet "$u.service" 2>/dev/null && running+=("$u.service"); done
[ ${#running[@]} -eq 0 ] || "$S" --user stop "${running[@]}" || true
rm -rf "$DEST.new"
cp -a "$TT_PAYLOAD" "$DEST.new"
chmod 755 "$DEST.new"/bin/* "$DEST.new/tab/trolli-tools"
rm -rf "$DEST.old"
if [ -d "$DEST" ]; then mv "$DEST" "$DEST.old"; fi
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
mkdir -p "$UNITS"
cp "$DEST/systemd/gazed.service" "$DEST/systemd/gazehit.service" "$UNITS/"
"$S" --user daemon-reload || tt_warn "Could not reload the user services. Log out and in again if Gaze select does not start."
[ ${#running[@]} -eq 0 ] || "$S" --user start "${running[@]}" || true
# A hand-started gazed from the ~/gazepinch beta would fight this one over the gaze ray.
# (Only on the owner's headset; silent when ~/gazepinch does not exist.)
if [ -f "$HOME/gazepinch/gazed.py" ]; then
  if pkill -f "$HOME/gazepinch/gazed.py" 2>/dev/null; then tt_dim "Stopped the old Gaze select beta (~/gazepinch)."; fi
  tt_dim "The old beta files in ~/gazepinch are left in place (they hold driver backups) and are no longer used."
fi
tt_ok "Gaze select $(cat "$DEST/VERSION") installed in $DEST"
if ! miss="$(gaze_missing)"; then
  tt_warn "Gaze select is installed (files only), but it cannot aim yet. Still missing:"
  printf '%s\n' "$miss" >&2
fi
