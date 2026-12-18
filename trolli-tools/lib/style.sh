# shellcheck shell=bash disable=SC2034
# Trolli Tools terminal style: one way for every installer and tool to print. Source it, never run it.
# Follows docs/STYLE.md section 14 "Terminal": ACCENT (255,153,51) for headings, questions and problems,
# GREEN (62,168,104) for done, dim for detail. No red (red means recording). Every state also has a word,
# so the output reads the same with colours off.
#
#   TT_TAG=frame-cord; . style.sh
#   tt_head "Frame Cord 1.7.2"      # a heading line, ACCENT bold
#   tt_info "Downloading..."        # [frame-cord] Downloading...
#   tt_ok   "Installed"             # [frame-cord] Done: Installed        (GREEN)
#   tt_warn "No network"            # [frame-cord] Note: No network       (ACCENT, stderr)
#   tt_die  "Not a Steam Frame"     # [frame-cord] Problem: ...           (ACCENT bold, stderr, exit 1)
#   tt_dim  "kept ~/.config/..."    # detail line, dim
#   tt_ask  "Install? [y/N] "       # prints the question in ACCENT, no newline (read the answer yourself)
#
# Colours are off when stdout is not a terminal, when NO_COLOR is set (https://no-color.org), or TT_NO_COLOR=1.
# This file is copied into other Trolli Tools repos; the original lives in frame-hand-tests
# trolli-tools/lib/style.sh. Change it there, then copy. TT_STYLE_VERSION says which copy you have.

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
