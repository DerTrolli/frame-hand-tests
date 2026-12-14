#!/usr/bin/env bash
# Trolli Tools bootstrap for the Steam Frame. Paste into Konsole (or run over SSH),
# with your read-only GitHub token in place of TOKEN:
#
#   curl -fsSL -H "Authorization: Bearer TOKEN" -H "Accept: application/vnd.github.raw" https://api.github.com/repos/DerTrolli/frame-hand-tests/contents/trolli-tools/get.sh | TT_TOKEN=TOKEN bash
#
# Without TT_TOKEN it asks for the token (input hidden). The token is saved in
# ~/.local/share/trolli-tools/token (mode 600) so updates work later.
# Installs the menu into ~/.local/share/trolli-tools, adds the command
# `trolli-tools` to ~/.local/bin, then opens the menu. No sudo.
# Pass arguments through with: ... | bash -s -- install frame-cord --yes

set -euo pipefail

REPO="${TT_REPO:-DerTrolli/frame-hand-tests}"
REF="${TT_REF:-main}"
SUBDIR="${TT_SUBDIR:-trolli-tools}"
API="${TT_API:-https://api.github.com}"
TT_HOME="${TT_HOME:-$HOME/.local/share/trolli-tools}"
BIN="$HOME/.local/bin"

say() { printf '\033[1m[trolli-tools]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[trolli-tools] %s\033[0m\n' "$*" >&2; exit 1; }

command -v curl >/dev/null || die "curl is missing."
command -v tar  >/dev/null || die "tar is missing."
[ "$(id -u)" -ne 0 ] || [ "${TT_ALLOW_ROOT:-}" = 1 ] || die "Run this as your normal user (steamos), not with sudo."

token="${TT_TOKEN:-}"
if [ -z "$token" ] && [ -r "$TT_HOME/token" ]; then token="$(head -n1 "$TT_HOME/token")"; fi
if [ -z "$token" ]; then
  [ -r /dev/tty ] || die "Set TT_TOKEN to your read-only GitHub token."
  printf 'GitHub token (read-only, for %s; typing is hidden): ' "$REPO"
  IFS= read -rs token </dev/tty || true
  echo
fi
token="$(printf '%s' "$token" | tr -d '[:space:]')"
case "$token" in '') die "No token given." ;; *[!A-Za-z0-9_]*) die "That does not look like a GitHub token." ;; esac

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
auth=(-H "Authorization: Bearer $token")

say "Downloading Trolli Tools..."
code="$(curl -sS --retry 3 -o "$tmp/sha" -w '%{http_code}' "${auth[@]}" -H "Accept: application/vnd.github.sha" \
  "$API/repos/$REPO/commits/$REF")" || die "Could not reach GitHub. Check the network."
case "$code" in
  200) ;;
  401) die "GitHub did not accept the token (expired or mistyped?)." ;;
  403|404) die "The token cannot read $REPO. Give it read access to Contents of that repository." ;;
  *) die "GitHub answered $code." ;;
esac
sha="$(head -c 40 "$tmp/sha")"
curl -fsSL --retry 3 "${auth[@]}" "$API/repos/$REPO/tarball/$sha" -o "$tmp/repo.tar.gz" || die "Download failed."
mkdir -p "$tmp/x"
tar -xzf "$tmp/repo.tar.gz" -C "$tmp/x" --strip-components=1 --no-same-owner
{ [ -f "$tmp/x/$SUBDIR/trolli-tools" ] && bash -n "$tmp/x/$SUBDIR/trolli-tools"; } || die "Download looks incomplete."

mkdir -p "$TT_HOME" "$BIN"
( umask 077; printf '%s\n' "$token" >"$TT_HOME/token" )
chmod 600 "$TT_HOME/token"
rm -rf "$TT_HOME/hub.new"
mv "$tmp/x/$SUBDIR" "$TT_HOME/hub.new"
rm -rf "$TT_HOME/hub.old"
if [ -d "$TT_HOME/hub" ]; then mv "$TT_HOME/hub" "$TT_HOME/hub.old"; fi
mv "$TT_HOME/hub.new" "$TT_HOME/hub"
printf '%s\n' "$sha" >"$TT_HOME/hub-commit"
chmod +x "$TT_HOME/hub/trolli-tools"
ln -sfn "$TT_HOME/hub/trolli-tools" "$BIN/trolli-tools"
say "Installed. Next time just type: trolli-tools"
case ":$PATH:" in *":$BIN:"*) ;; *) say "($BIN is not on PATH in this shell; use $BIN/trolli-tools)" ;; esac

TT_NO_SELF_UPDATE=1 exec "$TT_HOME/hub/trolli-tools" "$@"
