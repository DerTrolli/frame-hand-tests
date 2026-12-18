#!/usr/bin/env bash
# Trolli Tools bootstrap for the Steam Frame. Paste into Konsole (or run over SSH):
#
#   curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/main/trolli-tools/get.sh | bash
#
# Installs the menu into ~/.local/share/trolli-tools, adds the command `trolli-tools` to
# ~/.local/bin, then opens the menu. No sudo. Read it first if you like; it is short.
# Pass arguments through with: ... | bash -s -- install frame-cord --yes
# Optional: TT_TOKEN (a GitHub token, only useful against rate limits), TT_REPO, TT_REF, TT_HOME.
#
# Everything below runs from main() on the last line, so a download that was cut off runs nothing.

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

main() {
  set -euo pipefail
  local REPO="${TT_REPO:-DerTrolli/frame-hand-tests}" REF="${TT_REF:-main}" SUBDIR="${TT_SUBDIR:-trolli-tools}"
  local API="${TT_API:-https://api.github.com}"
  local TT_HOME="${TT_HOME:-$HOME/.local/share/trolli-tools}"
  local BIN="$HOME/.local/bin" token="${TT_TOKEN:-}" code sha auth=()
  TT_TAG=trolli-tools

  command -v curl >/dev/null || tt_die "curl is missing."
  command -v tar  >/dev/null || tt_die "tar is missing."
  [ "$(id -u)" -ne 0 ] || [ "${TT_ALLOW_ROOT:-}" = 1 ] || tt_die "Run this as your normal user (steamos), not with sudo."
  case "$token" in *[!A-Za-z0-9_]*) tt_die "TT_TOKEN does not look like a GitHub token." ;; esac

  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  [ -z "$token" ] || auth=(-H "Authorization: Bearer $token")

  tt_info "Downloading Trolli Tools..."
  # Ask GitHub for the newest commit; the status code tells what went wrong.
  code="$(curl -sS --retry 3 -o "$tmp/sha" -w '%{http_code}' "${auth[@]+"${auth[@]}"}" -H "Accept: application/vnd.github.sha" \
    -H "Cache-Control: no-cache" "$API/repos/$REPO/commits/$REF?t=$(date +%s)" || true)"   # with no connection curl itself prints 000
  case "$code" in
    200) ;;
    000) tt_die "Could not reach GitHub. Check the network and run the command again." ;;
    401) tt_die "GitHub did not accept TT_TOKEN. Unset it to download without one." ;;
    403) tt_die "GitHub refused the request (403), probably a rate limit. Wait a few minutes and run the command again." ;;
    404) tt_die "GitHub could not find $REPO at $REF (404). Check the link, or try again later." ;;
    *) tt_die "GitHub answered $code. Try again in a few minutes." ;;
  esac
  sha="$(head -c 40 "$tmp/sha")"
  curl -fsSL --retry 3 "${auth[@]+"${auth[@]}"}" "$API/repos/$REPO/tarball/$sha" -o "$tmp/repo.tar.gz" || tt_die "Download failed. Run the command again."
  mkdir -p "$tmp/x"
  tar -xzf "$tmp/repo.tar.gz" -C "$tmp/x" --strip-components=1 --no-same-owner
  { [ -f "$tmp/x/$SUBDIR/trolli-tools" ] && bash -n "$tmp/x/$SUBDIR/trolli-tools"; } || tt_die "Download looks incomplete. Run the command again."

  mkdir -p "$TT_HOME" "$BIN"
  rm -rf "$TT_HOME/hub.new"
  mv "$tmp/x/$SUBDIR" "$TT_HOME/hub.new"
  rm -rf "$TT_HOME/hub.old"
  if [ -d "$TT_HOME/hub" ]; then mv "$TT_HOME/hub" "$TT_HOME/hub.old"; fi
  mv "$TT_HOME/hub.new" "$TT_HOME/hub"
  printf '%s\n' "$sha" >"$TT_HOME/hub-commit"
  chmod +x "$TT_HOME/hub/trolli-tools"
  ln -sfn "$TT_HOME/hub/trolli-tools" "$BIN/trolli-tools"
  tt_ok "Installed. Next time just type: trolli-tools"
  case ":$PATH:" in *":$BIN:"*) ;; *) tt_info "($BIN is not on PATH in this shell; use $BIN/trolli-tools)" ;; esac

  rm -rf "$tmp"; trap - EXIT
  TT_NO_SELF_UPDATE=1 exec "$TT_HOME/hub/trolli-tools" "$@"
}

main "$@"
