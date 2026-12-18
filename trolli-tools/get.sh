#!/usr/bin/env bash
# Trolli Tools bootstrap for the Steam Frame. Paste into Konsole (or run over SSH):
#
#   curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/main/trolli-tools/get.sh | bash
#
# While the repository is private, use a read-only GitHub token instead:
#   curl -fsSL -H "Authorization: Bearer TOKEN" -H "Accept: application/vnd.github.raw" https://api.github.com/repos/DerTrolli/frame-hand-tests/contents/trolli-tools/get.sh | TT_TOKEN=TOKEN bash
# If the repository turns out to be private and no token is set, it asks for one
# (input hidden). A token is saved in ~/.local/share/trolli-tools/token (mode 600).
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

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# Asks GitHub for the newest commit; prints the HTTP status. Uses $token if set.
probe() {
  local a=()
  [ -n "$token" ] && a=(-H "Authorization: Bearer $token")
  curl -sS --retry 3 -o "$tmp/sha" -w '%{http_code}' "${a[@]+"${a[@]}"}" -H "Accept: application/vnd.github.sha" \
    -H "Cache-Control: no-cache" "$API/repos/$REPO/commits/$REF?t=$(date +%s)" || true   # on no connection curl itself prints 000
}
check_token() {
  token="$(printf '%s' "$token" | tr -d '[:space:]')"
  case "$token" in '') die "No token given." ;; *[!A-Za-z0-9_]*) die "That does not look like a GitHub token." ;; esac
}

token="${TT_TOKEN:-}"
if [ -z "$token" ] && [ -r "$TT_HOME/token" ]; then token="$(head -n1 "$TT_HOME/token")"; fi
[ -z "$token" ] || check_token

say "Downloading Trolli Tools..."
code="$(probe)"
if [ "$code" = 404 ] && [ -z "$token" ]; then
  # Not found without a token: the repository is private.
  { : </dev/tty; } 2>/dev/null || die "$REPO is private: set TT_TOKEN to a read-only GitHub token."
  printf 'GitHub token (read-only, for %s; typing is hidden): ' "$REPO"
  IFS= read -rs token </dev/tty || true
  echo
  check_token
  code="$(probe)"
fi
case "$code" in
  200) ;;
  000) die "Could not reach GitHub. Check the network." ;;
  401) die "GitHub did not accept the token (expired or mistyped?)." ;;
  403|404) die "Cannot read $REPO${token:+ with this token (give it read access to Contents)}." ;;
  *) die "GitHub answered $code." ;;
esac
auth=()
[ -z "$token" ] || auth=(-H "Authorization: Bearer $token")
sha="$(head -c 40 "$tmp/sha")"
curl -fsSL --retry 3 "${auth[@]+"${auth[@]}"}" "$API/repos/$REPO/tarball/$sha" -o "$tmp/repo.tar.gz" || die "Download failed."
mkdir -p "$tmp/x"
tar -xzf "$tmp/repo.tar.gz" -C "$tmp/x" --strip-components=1 --no-same-owner
{ [ -f "$tmp/x/$SUBDIR/trolli-tools" ] && bash -n "$tmp/x/$SUBDIR/trolli-tools"; } || die "Download looks incomplete."

mkdir -p "$TT_HOME" "$BIN"
if [ -n "$token" ]; then
  ( umask 077; printf '%s\n' "$token" >"$TT_HOME/token" )
  chmod 600 "$TT_HOME/token"
fi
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

rm -rf "$tmp"; trap - EXIT    # exec skips the EXIT trap
TT_NO_SELF_UPDATE=1 exec "$TT_HOME/hub/trolli-tools" "$@"
