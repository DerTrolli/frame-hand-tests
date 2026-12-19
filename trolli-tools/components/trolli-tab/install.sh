#!/usr/bin/env bash
# Copies the tab + recorder kit to ~/.local/share/trolli-tools/handrec (one swap), then
# runs the kit's own install.sh without --autostart: files only, nothing added to SteamVR,
# nothing started. A running tab (unit "handrec") is closed for the swap.
# Idempotent: the same kit twice gives the same folder. Afterwards the installed folder must
# hold exactly the kit's files (SHA256SUMS checked, same file count); otherwise it fails loudly.
set -euo pipefail
TT_TAG="trolli-tools"
# shellcheck source=lib/style.sh
. "$(dirname "$0")/../../lib/style.sh"
cd / # never inside the folder that is replaced (a shell sitting in it keeps working)
DEST="$HOME/.local/share/trolli-tools/handrec"
for f in VERSION trolli-tab; do [ -f "$TT_PAYLOAD/$f" ] || tt_die "The Trolli Tools tab files are incomplete ($f is missing). Run the install again."; done

count() { find "$1" -type f ! -name SHA256SUMS | wc -l; }
# kit files, before anything runs (the kit's install.sh may add files outside, never inside)
want="$(count "$TT_PAYLOAD")"

if [ -x "$DEST/trolli-tab" ]; then "$DEST/trolli-tab" stop >/dev/null 2>&1 || true; fi
# wait (max 10 s) for a closing tab, so nothing writes into the old folder during the swap
for _ in $(seq 20); do
  systemctl --user is-active --quiet handrec 2>/dev/null || break
  sleep 0.5
done

rm -rf "$DEST.new" "$DEST.old"
mkdir -p "$(dirname "$DEST")"
cp -a "$TT_PAYLOAD" "$DEST.new"
chmod 755 "$DEST.new/trolli-tab"
# -T: rename the folder itself, never move it INTO an existing folder of the same name
if [ -e "$DEST" ]; then mv -T "$DEST" "$DEST.old"; fi
mv -T "$DEST.new" "$DEST"
rm -rf "$DEST.old"

if [ -f "$DEST/install.sh" ]; then (cd "$DEST" && bash "$DEST/install.sh"); fi

# verify: same files, same contents as the kit
fail() { tt_die "Install check failed: $*. The tab folder ($DEST) does not match the kit. Run the same install again; if it fails again, send this output."; }
got="$(count "$DEST")"
[ "$got" = "$want" ] || fail "$got files installed, the kit has $want"
if [ -f "$TT_PAYLOAD/SHA256SUMS" ]; then
  cmp -s "$TT_PAYLOAD/SHA256SUMS" "$DEST/SHA256SUMS" || fail "SHA256SUMS differs from the kit's"
  (cd "$DEST" && sha256sum --quiet -c SHA256SUMS) || fail "file checksums"
  listed="$(grep -c . "$DEST/SHA256SUMS")"
  [ "$listed" = "$want" ] || fail "SHA256SUMS lists $listed files, the kit has $want"
fi
[ "$(head -n1 "$DEST/VERSION")" = "$(head -n1 "$TT_PAYLOAD/VERSION")" ] || fail "VERSION differs"
tt_ok "Trolli Tools tab $(head -n1 "$DEST/VERSION") installed in $DEST ($got files, checksums OK)"
