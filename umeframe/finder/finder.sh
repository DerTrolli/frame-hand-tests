#!/usr/bin/env bash
# finder.sh: the Trolli hand finder on the Frame (UmeFrame patch 0007). Runs ON THE FRAME (user steamos).
#
#   finder.sh install DIR [--allow off|shadow|assist]   tracker + bench + model from DIR (see below); default allow off
#   finder.sh bench [RUNS]                              time the model (nobody wearing the headset)
#   finder.sh step NAME [SECONDS] [shadow|assist]       open a window for one test step (default 20 s, shadow), wait
#                                                       for it to close by itself, then print what the finder saw
#   finder.sh close                                     close any open window now
#   finder.sh report [FILE]                             per-step table from the search log (today's by default)
#   finder.sh allow off|shadow|assist                   change what the tracker may do (restarts the tracker)
#   finder.sh status
#   finder.sh rollback                                  the tracker from before the install, trolli_* settings out
#
# DIR holds the CI artifact "fht-trackerd-patched" (fht-trackerd, fht_finder_bench, SHA256SUMS) and the model as
# finder.onnx, with the training run's metrics.json as finder.json (threshold). Every step checks itself and stops
# with FAIL on anything unexpected; install puts the old tracker back by itself if the new one doesn't come up.
# The finder only ever runs inside a window (at most 60 s per step here), so a test can't be left on.
set -euo pipefail
ROOT="$HOME/.local/share/frame-hand-tracking"
BIN="$ROOT/bin"
MODELS="$ROOT/models/trolli"
CONF="$HOME/.config/frame-hand-tracking/handtracking.conf"
WINDOW="/run/user/$(id -u)/fht-trolli-finder"
LOGDIR="$ROOT/trolli-finder"
HERE="$(cd "$(dirname "$0")" && pwd)"
MAX_STEP_S=60

say() { printf '[finder] %s\n' "$*"; }
fail() { printf '[finder] FAIL: %s\n' "$*" >&2; exit 1; }
journal_since() { journalctl --user -u fht-trackerd --since "$1" --no-pager -o cat 2>/dev/null || true; }

set_conf_keys() {  # set_conf_keys "key = value" ...: drop every trolli_finder* line, then append the given ones
    [ -f "$CONF" ] || fail "no $CONF"
    local tmp
    tmp=$(mktemp "$CONF.XXXX")
    grep -v -E '^[[:space:]]*trolli_finder([_a-z]*)?[[:space:]]*=' "$CONF" > "$tmp" || true
    for kv in "$@"; do printf '%s\n' "$kv" >> "$tmp"; done
    chmod --reference="$CONF" "$tmp" 2>/dev/null || true
    mv -f "$tmp" "$CONF"
}

restart_and_check() {  # restart the tracker, wait for frames; print the finder's start line. Returns 1 if not healthy.
    local since
    since=$(date '+%Y-%m-%d %H:%M:%S')
    systemctl --user restart fht-trackerd
    for _ in $(seq 1 20); do
        sleep 1
        systemctl --user is-active --quiet fht-trackerd || continue
        if journal_since "$since" | grep -q -E 'frames/s in|trolli finder:.*(loaded|stays off)|backend'; then break; fi
    done
    systemctl --user is-active --quiet fht-trackerd || { say "tracker not running after restart"; return 1; }
    sleep 2
    local log
    log=$(journal_since "$since")
    printf '%s\n' "$log" | grep -E 'trolli finder' | head -3 || true
    if printf '%s\n' "$log" | grep -q -E 'trolli finder:.*(didn.t load|isn.t a finder)'; then say "the model didn't load"; return 1; fi
    systemctl --user is-active --quiet fht-trackerd
}

cmd_install() {
    local dir="${1:-}" allow=off
    [ -d "$dir" ] || fail "usage: finder.sh install DIR [--allow off|shadow|assist]"
    shift
    if [ "${1:-}" = "--allow" ]; then allow="${2:-}"; fi
    case "$allow" in off|shadow|assist) ;; *) fail "--allow wants off, shadow or assist";; esac
    for f in fht-trackerd fht_finder_bench SHA256SUMS finder.onnx; do [ -f "$dir/$f" ] || fail "$dir/$f is missing"; done
    (cd "$dir" && sha256sum -c --quiet SHA256SUMS) || fail "checksums don't match SHA256SUMS"
    file "$dir/fht-trackerd" | grep -q aarch64 || fail "fht-trackerd is not an aarch64 program"
    [ -f "$ROOT/onnxruntime/lib/libonnxruntime.so.1" ] || fail "no ONNX Runtime in $ROOT/onnxruntime/lib"
    [ -f "$BIN/fht-trackerd" ] || fail "no tracker installed at $BIN/fht-trackerd"
    # The model must load and run here before anything is swapped.
    install -d "$BIN" "$MODELS"
    install -m 755 "$dir/fht_finder_bench" "$BIN/fht_finder_bench"
    "$BIN/fht_finder_bench" --model "$dir/finder.onnx" --runs 3 --threads 1 > /tmp/finder-precheck.txt 2>&1 ||
        { cat /tmp/finder-precheck.txt; fail "the model doesn't run with the new build (nothing changed)"; }
    grep -E 'model |thread' /tmp/finder-precheck.txt | head -2
    # Backups: the running tracker (once per install round) and the settings file.
    [ -f "$BIN/fht-trackerd.before-finder" ] || cp -p "$BIN/fht-trackerd" "$BIN/fht-trackerd.before-finder"
    cp -p "$CONF" "$CONF.before-finder"
    install -m 644 "$dir/finder.onnx" "$MODELS/.finder.onnx.new" && mv -f "$MODELS/.finder.onnx.new" "$MODELS/finder.onnx"
    if [ -f "$dir/finder.json" ]; then install -m 644 "$dir/finder.json" "$MODELS/finder.json"; else rm -f "$MODELS/finder.json"; fi
    rm -f "$WINDOW"
    set_conf_keys "trolli_finder = $allow"
    install -m 755 "$dir/fht-trackerd" "$BIN/.fht-trackerd.new" && mv -f "$BIN/.fht-trackerd.new" "$BIN/fht-trackerd"
    if restart_and_check; then
        say "installed: tracker $(sha256sum "$BIN/fht-trackerd" | cut -c1-16), model $(sha256sum "$MODELS/finder.onnx" | cut -c1-16), trolli_finder = $allow"
        say "undo: $0 rollback"
    else
        say "the new tracker isn't healthy: rolling back"
        cmd_rollback
        exit 1
    fi
}

cmd_rollback() {
    rm -f "$WINDOW"
    [ -f "$BIN/fht-trackerd.before-finder" ] || fail "no $BIN/fht-trackerd.before-finder: nothing to roll back"
    mv -f "$BIN/fht-trackerd.before-finder" "$BIN/fht-trackerd"
    set_conf_keys
    if restart_and_check; then say "rolled back: tracker $(sha256sum "$BIN/fht-trackerd" | cut -c1-16), trolli_finder settings removed"
    else fail "the tracker from before doesn't run either: check 'journalctl --user -u fht-trackerd'"; fi
}

cmd_allow() {
    local allow="${1:-}"
    case "$allow" in off|shadow|assist) ;; *) fail "usage: finder.sh allow off|shadow|assist";; esac
    rm -f "$WINDOW"
    set_conf_keys "trolli_finder = $allow"
    restart_and_check || fail "the tracker isn't healthy after the restart (undo: $0 rollback)"
    say "trolli_finder = $allow"
}

cmd_bench() {
    local runs="${1:-100}"
    [ -x "$BIN/fht_finder_bench" ] || fail "not installed"
    nice -n 10 "$BIN/fht_finder_bench" --model "$MODELS/finder.onnx" --runs "$runs" --threads 1,2 --cpus 0,4,7 --nice 0
}

cmd_step() {
    local name="${1:-}" secs="${2:-20}" mode="${3:-shadow}"
    [[ "$name" =~ ^[A-Za-z0-9_-]{1,32}$ ]] || fail "usage: finder.sh step NAME [SECONDS] [shadow|assist] (NAME: letters, digits, - _)"
    [[ "$secs" =~ ^[0-9]+$ ]] && [ "$secs" -ge 3 ] && [ "$secs" -le "$MAX_STEP_S" ] || fail "SECONDS: 3 to $MAX_STEP_S"
    case "$mode" in shadow|assist) ;; *) fail "mode: shadow or assist";; esac
    grep -q -E '^[[:space:]]*trolli_finder[[:space:]]*=[[:space:]]*(shadow|assist)' "$CONF" ||
        fail "trolli_finder is off in $CONF (finder.sh allow shadow)"
    local since until
    since=$(date '+%Y-%m-%d %H:%M:%S')
    until=$(( $(date +%s) + secs ))
    printf '%s %s %s\n' "$mode" "$until" "$name" > "$WINDOW.tmp" && mv -f "$WINDOW.tmp" "$WINDOW"
    say "step $name: $mode for $secs s (closes by itself at $(date -d "@$until" '+%H:%M:%S'))"
    trap 'rm -f "$WINDOW"; say "stopped early: window closed"; exit 130' INT TERM
    sleep "$secs"
    rm -f "$WINDOW"
    trap - INT TERM
    sleep 3  # the last 2-s summary
    local lines
    lines=$(journal_since "$since" | grep -E 'trolli finder' || true)
    printf '%s\n' "$lines"
    printf '%s\n' "$lines" | grep -q 'runs' || say "no searches ran in this window (both hands followed the whole time, or the tracker is paused)"
    say "step $name done, window closed"
}

cmd_status() {
    say "tracker: $(systemctl --user is-active fht-trackerd 2>/dev/null || true), $(sha256sum "$BIN/fht-trackerd" 2>/dev/null | cut -c1-16)"
    [ -f "$BIN/fht-trackerd.before-finder" ] && say "rollback ready: fht-trackerd.before-finder $(sha256sum "$BIN/fht-trackerd.before-finder" | cut -c1-16)"
    say "settings: $(grep -E '^[[:space:]]*trolli_finder' "$CONF" 2>/dev/null | tr '\n' ' ' || true)"
    [ -f "$MODELS/finder.onnx" ] && say "model: $(sha256sum "$MODELS/finder.onnx" | cut -c1-16)"
    if [ -f "$WINDOW" ]; then say "window file: $(cat "$WINDOW") (now $(date +%s))"; else say "no window open"; fi
}

cmd_report() {
    local f="${1:-$LOGDIR/searches-$(date +%Y%m%d).jsonl}"
    [ -f "$f" ] || fail "no search log $f"
    python3 "$HERE/shadow_report.py" "$f"
}

case "${1:-}" in
    install) shift; cmd_install "$@" ;;
    rollback) cmd_rollback ;;
    allow) shift; cmd_allow "$@" ;;
    bench) shift; cmd_bench "$@" ;;
    step) shift; cmd_step "$@" ;;
    close) rm -f "$WINDOW"; say "window closed" ;;
    report) shift; cmd_report "$@" ;;
    status) cmd_status ;;
    *) sed -n '2,20p' "$0"; exit 2 ;;
esac
