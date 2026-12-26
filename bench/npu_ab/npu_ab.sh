#!/usr/bin/env bash
# npu_ab.sh: A/B/C test of the tracker's image backbone on the Steam Frame (CPU vs NPU). Runs ON THE FRAME (steamos).
#
#   A = UmeFrame 1.2, ncnn_int8 (CPU, the default)    B = 1.2 + upstream PR 14 only, cdsp_hmx (NPU)
#   C = B + our NPU changes (empty-slot mask, fallback, status line), cdsp_hmx
# All three carry the same measurement-only log line (backend p50/p95, hands in packets). Only the tracker binary and
# the umetrack_backbone line change; the installed driver, viewer and everything else stay as they are.
#
#   npu_ab.sh prep [--new-backup]  check the files in ~/npu-ab, back up the running tracker and its config (once;
#                                  --new-backup: after an install, replace the backup with the running tracker)
#   npu_ab.sh bench                NPU vs CPU benchmark (fht_hmx_bench, nobody wearing the headset, tracker on A)
#   npu_ab.sh check [ARMS]         unworn smoke check: each arm starts, loads its backbone, runs 25 s without errors
#   npu_ab.sh fallback load|run    unworn: arm D with the NPU failing on purpose; the tracker must go on in ncnn_fp16
#   npu_ab.sh cue NAME             play one spoken cue (rest, up, open, close, done) to check the sound
#   npu_ab.sh run [ORDER] [--hands-s S] [--rest-s S] [--pace-s S] [--cable]
#                                  the worn test: ORDER of arms (default ABCCBA); per arm: "rest" for S s while the
#                                  tracker switches, then "hold up" and S s of measuring with "open" / "close" every
#                                  pace seconds (default 3, same clock in every part). Puts the old tracker back at the end.
#   npu_ab.sh stop                 stop a running test at the next second (it puts the old tracker back)
#   npu_ab.sh arm A|B|C|D          switch to one arm by hand (D = upstream PR 14 as of Dec 24, a test build)
#   npu_ab.sh collect              journal + marks of the last run into ~/npu-ab/result-*.tar.gz for npu_ab_report.py
#   npu_ab.sh restore              the tracker and config from before (prep's backup), tracker restarted
#   npu_ab.sh status
#
# ~/npu-ab holds fht-trackerd.A/.B/.C (each from its build's fht-frame.tar.gz: fht-frame/build/fht-trackerd),
# fht_hmx_bench (from C's bundle), SHA256SUMS of those, and cues/{rest,up,open,close,done}.wav.
set -euo pipefail
ROOT="$HOME/.local/share/frame-hand-tracking"
BIN="$ROOT/bin"
CONF="${NPU_AB_CONF:-$HOME/.config/frame-hand-tracking/handtracking.conf}"
AB="${NPU_AB_DIR:-$HOME/npu-ab}"
BK="$AB/backup"
MARKS="$AB/marks.tsv"
STOP="$AB/STOP"
SYSTEMCTL="${NPU_AB_SYSTEMCTL:-systemctl}"
JOURNALCTL="${NPU_AB_JOURNALCTL:-journalctl}"
PLAYER="${NPU_AB_PLAYER:-pw-play}"
POWER="${NPU_AB_POWER:-/sys/class/power_supply}"
SLEEP="${NPU_AB_SLEEP:-sleep}"   # tests make the waits instant
CUES="rest up open close done"   # rest, "hold up", open, close, "that's all" (render_cues.sh)

say() { printf '[npu-ab] %s\n' "$*"; }
fail() { printf '[npu-ab] FAIL: %s\n' "$*" >&2; exit 1; }
journal_since() { "$JOURNALCTL" --user -u fht-trackerd --since "$1" --no-pager -o cat 2>/dev/null || true; }
backbone_of() { case "$1" in A) echo ncnn_int8;; B|C|D) echo cdsp_hmx;; *) return 1;; esac; }
arms_here() { local x; for x in A B C D; do [ -f "$AB/fht-trackerd.$x" ] && printf '%s' "$x"; done; return 0; }  # e.g. "ABC" or "CD"
is_arm64() { [ "$(od -An -tx1 -j18 -N2 "$1" 2>/dev/null | tr -d ' \n')" = "b700" ]; }

battery_status() {  # Discharging / Charging / Full / Not charging / unknown
    local d t
    for d in "$POWER"/*; do
        [ -r "$d/type" ] || continue
        t=$(cat "$d/type" 2>/dev/null || true)
        if [ "$t" = Battery ] && [ -r "$d/status" ]; then cat "$d/status"; return; fi
    done
    echo unknown
}

battery_capacity() {  # percent, or ?
    local d
    for d in "$POWER"/*; do
        [ "$(cat "$d/type" 2>/dev/null || true)" = Battery ] && [ -r "$d/capacity" ] && { cat "$d/capacity"; return; }
    done
    echo "?"
}

set_backbone() {  # set_backbone VALUE: change only the umetrack_backbone line (added if missing)
    [ -f "$CONF" ] && [ ! -L "$CONF" ] || fail "$CONF is missing or a link"
    local tmp
    tmp=$(mktemp "$CONF.XXXX")
    if grep -q -E '^[[:space:]]*umetrack_backbone[[:space:]]*=' "$CONF"; then
        sed -E "s/^[[:space:]]*umetrack_backbone[[:space:]]*=.*/umetrack_backbone = $1/" "$CONF" > "$tmp"
    else
        cat "$CONF" > "$tmp"; printf 'umetrack_backbone = %s\n' "$1" >> "$tmp"
    fi
    chmod --reference="$CONF" "$tmp" 2>/dev/null || true
    mv -f "$tmp" "$CONF"
}

put_tracker() {  # put_tracker FILE: replace the tracker binary (temp name + rename: the running one isn't touched)
    install -m 755 "$1" "$BIN/.fht-trackerd.npu-ab" && mv -f "$BIN/.fht-trackerd.npu-ab" "$BIN/fht-trackerd"
}

new_frames() {  # stdin = journal: true when a "N frames/s" line (N > 0) comes after the LAST "Started" line, i.e. from
    # the new tracker. --since has 1 s steps, so the old tracker's 10 s line can sit in the restart's second (Dec 23).
    awk '/Started UmeFrame daemon/ { ok = 0; s = 1 } s && /(^|[^0-9])[1-9][0-9]* frames\/s in/ { ok = 1 } END { exit !ok }'
}

restart_tracker() {  # restart; healthy = running and camera frames coming in within 25 s. Prints the since stamp.
    local since
    "$SLEEP" 1
    since=$(date '+%Y-%m-%d %H:%M:%S')
    "$SYSTEMCTL" --user restart fht-trackerd
    for _ in $(seq 1 25); do
        "$SLEEP" 1
        if journal_since "$since" | new_frames; then echo "$since"; return 0; fi
    done
    echo "$since"
    return 1
}

backbone_line() {  # what the tracker said about its backbone since $1
    # only for the log: no match must not fail the caller (with pipefail, grep's "no match" did, Dec 23 17:28)
    journal_since "$1" | grep -E 'umetrack: image backbone|umetrack: umetrack_backbone|cdsp_hmx unavailable|cdsp_hmx: connected|cdsp_hmx failed|consecutive failures|fallback from cdsp_hmx' | tail -3 || true
}

cmd_prep() {  # prep [--new-backup]
    local x ok=1 here newbk=0
    [ "${1:-}" = --new-backup ] && newbk=1
    [ -z "${1:-}" ] || [ "$newbk" = 1 ] || fail "usage: npu_ab.sh prep [--new-backup]"
    here=$(arms_here)
    [ -n "$here" ] || fail "no fht-trackerd.A/B/C/D in $AB"
    for x in $(fold -w1 <<<"$here"); do
        is_arm64 "$AB/fht-trackerd.$x" || { say "$AB/fht-trackerd.$x is not an arm64 program"; ok=0; }
    done
    [ "$ok" = 1 ] || fail "files missing or wrong"
    if [ -f "$AB/SHA256SUMS" ]; then (cd "$AB" && sha256sum -c --quiet SHA256SUMS) || fail "SHA256SUMS don't match"; fi
    for x in $CUES; do [ -f "$AB/cues/$x.wav" ] || say "note: no cue $x.wav (the test still runs, silently)"; done
    if [ "$newbk" = 1 ] && [ -f "$BK/fht-trackerd" ]; then
        # the daily build changed (an install since the last backup): back up the RUNNING tracker instead. Refused while
        # an arm is installed, because then the running tracker is a test build, not the daily one.
        for x in $(fold -w1 <<<"$here"); do
            cmp -s "$BIN/fht-trackerd" "$AB/fht-trackerd.$x" && fail "arm $x is installed now, not the daily build: run restore or reinstall first"
        done
        local old
        old="$BK.$(date +%Y%m%d-%H%M%S)"
        mv "$BK" "$old"
        say "old backup kept as $old ($(sha256sum "$old/fht-trackerd" | cut -c1-16))"
    fi
    mkdir -p "$BK"
    if [ -f "$BK/fht-trackerd" ]; then
        say "backup kept from before: $(sha256sum "$BK/fht-trackerd" | cut -c1-16) (not overwritten)"
    else
        cp -p "$BIN/fht-trackerd" "$BK/fht-trackerd" && cp -p "$CONF" "$BK/handtracking.conf"
        say "backup: tracker $(sha256sum "$BK/fht-trackerd" | cut -c1-16) and handtracking.conf -> $BK"
    fi
    for x in $(fold -w1 <<<"$here"); do say "arm $x: $(sha256sum "$AB/fht-trackerd.$x" | cut -c1-16), umetrack_backbone = $(backbone_of $x)"; done
    say "now: tracker $(sha256sum "$BIN/fht-trackerd" | cut -c1-16), $(grep -E '^[[:space:]]*umetrack_backbone' "$CONF" || echo 'umetrack_backbone not set (ncnn_int8)')"
    say "NPU firmware drop-in: $([ -f /etc/systemd/system/dsp_service.service.d/umeframe-hmx.conf ] && echo present || echo MISSING), dsp_service $("$SYSTEMCTL" is-active dsp_service 2>/dev/null || true)"
    say "battery: $(battery_status), $(battery_capacity)% (the worn part needs about 10 min on battery)"
    say "prep OK"
}

cmd_arm() {
    local x="${1:-}" since
    backbone_of "$x" >/dev/null || fail "usage: npu_ab.sh arm A|B|C|D"
    [ -f "$BK/fht-trackerd" ] || fail "run prep first (no backup yet)"
    put_tracker "$AB/fht-trackerd.$x"
    set_backbone "$(backbone_of "$x")"
    if since=$(restart_tracker); then
        say "arm $x running ($(backbone_of "$x"))"
        backbone_line "$since" | sed 's/^/[npu-ab]   /'
    else
        say "arm $x: no camera frames in 25 s (headset asleep? press power once)"
        return 1
    fi
}

cmd_restore() {
    [ -f "$BK/fht-trackerd" ] || fail "no backup in $BK"
    put_tracker "$BK/fht-trackerd"
    cp -p "$BK/handtracking.conf" "$CONF"
    if restart_tracker >/dev/null; then say "restored: tracker $(sha256sum "$BIN/fht-trackerd" | cut -c1-16) and handtracking.conf"
    else say "restored the files, but no camera frames in 25 s (headset asleep?): check 'journalctl --user -u fht-trackerd'"; fi
}

cmd_bench() {
    [ -x "$AB/fht_hmx_bench" ] || fail "no $AB/fht_hmx_bench"
    "$SYSTEMCTL" --user is-active --quiet fht-trackerd && grep -q -E '^[[:space:]]*umetrack_backbone[[:space:]]*=[[:space:]]*cdsp_hmx' "$CONF" &&
        fail "the running tracker uses the NPU: 'npu_ab.sh arm A' first, so the bench has the NPU to itself"
    local out
    out=$(LD_LIBRARY_PATH="$ROOT/onnxruntime/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
          nice -n 5 "$AB/fht_hmx_bench" "$ROOT/models/umetrack" "${1:-200}" 2>&1) || true
    printf '%s\n' "$out"
    if grep -q '\[FAIL\]' <<<"$out" || ! grep -q 'cdsp_hmx = ' <<<"$out"; then fail "bench failed"; fi
    say "bench OK"
}

cmd_check() {  # check [ARMS]: each arm 25 s, unworn (default: every arm in ~/npu-ab)
    local x since log bad=0 arms="${1:-$(arms_here)}"
    [[ "$arms" =~ ^[ABCD]+$ ]] || fail "check: arms are letters A to D"
    for x in $(fold -w1 <<<"$arms"); do
        [ -f "$AB/fht-trackerd.$x" ] || { say "arm $x: FAIL no $AB/fht-trackerd.$x"; bad=1; continue; }
        put_tracker "$AB/fht-trackerd.$x"
        set_backbone "$(backbone_of "$x")"
        if ! since=$(restart_tracker); then say "arm $x: FAIL no camera frames"; bad=1; continue; fi
        "$SLEEP" 25
        log=$(journal_since "$since")
        local want="in ncnn"
        [ "$x" = A ] || want="in CDSP HMX"
        if ! grep -q "image backbone $want" <<<"$log"; then say "arm $x: FAIL backbone not '$want'"; bad=1; fi
        if grep -q -E 'cdsp_hmx unavailable|cdsp_hmx failed|consecutive failures|fallback from cdsp_hmx|whole network runs in ONNX' <<<"$log"; then say "arm $x: FAIL NPU fell back"; bad=1; fi
        if [[ "$x" =~ [CD] ]] && grep -E 'cdsp_hmx: [0-9]+ runs' <<<"$log" | grep -q -v ' 0 failed'; then say "arm $x: FAIL NPU runs failed"; bad=1; fi
        grep -q 'backend spread:' <<<"$log" || { say "arm $x: FAIL no 'backend spread' line (wrong build?)"; bad=1; }
        say "arm $x:"; grep -E 'image backbone|cdsp_hmx|backend spread|battery:' <<<"$log" | tail -5 | sed 's/^/[npu-ab]   /'
    done
    cmd_restore
    [ "$bad" = 0 ] || fail "check failed (old tracker is back)"
    say "check OK (old tracker is back)"
}

cmd_fallback() {  # fallback load|run: arm D's test switches make the NPU fail on purpose; unworn, then the old tracker
    local mode="${1:-}" var val since log bad=0
    case "$mode" in
        load) var=FHT_TEST_CDSP_FAIL_LOAD; val=1;;
        run) var=FHT_TEST_CDSP_FAIL_RUNS; val=1000000;;  # every NPU run fails, so each backbone switches after 3
        *) fail "usage: npu_ab.sh fallback load|run";;
    esac
    [ -f "$AB/fht-trackerd.D" ] || fail "fallback needs arm D (the test build with the failure switches)"
    [ -f "$BK/fht-trackerd" ] || fail "run prep first (no backup yet)"
    trap '"$SYSTEMCTL" --user unset-environment '"$var"' >/dev/null 2>&1; cmd_restore; exit 130' INT TERM HUP
    put_tracker "$AB/fht-trackerd.D"
    set_backbone cdsp_hmx
    "$SYSTEMCTL" --user set-environment "$var=$val"
    if ! since=$(restart_tracker); then say "fallback $mode: FAIL no camera frames"; bad=1; fi
    "$SYSTEMCTL" --user unset-environment "$var"   # only this one start of the tracker sees it
    if [ "$bad" = 0 ]; then
        [ "$mode" = run ] && say "hold one hand in front of the headset now, for about 20 s"
        "$SLEEP" 30
        log=$(journal_since "$since")
        if [ "$mode" = load ]; then
            grep -q 'cdsp_hmx unavailable (cdsp_hmx: test failure' <<<"$log" || { say "FAIL: no 'cdsp_hmx unavailable' line"; bad=1; }
            grep -q 'image backbone in ncnn (ncnn_fp16)' <<<"$log" || { say "FAIL: the backbone didn't come up in ncnn_fp16"; bad=1; }
        else
            grep -q 'consecutive failures (cdsp_hmx: test failure' <<<"$log" || { say "FAIL: no 'consecutive failures' line (was a hand in view?)"; bad=1; }
            grep -q 'falling back to CPU ncnn_fp16' <<<"$log" || { say "FAIL: no switch to CPU ncnn_fp16"; bad=1; }
            # tracking goes on after the switch: a 10 s line with sets tracked, after the switch line
            awk '/falling back to CPU ncnn_fp16/ { s = 1 } s && /[1-9][0-9.]* sets\/s tracked/ { ok = 1 } END { exit !ok }' <<<"$log" ||
                { say "FAIL: no tracked sets after the switch"; bad=1; }
        fi
        [ "$(grep -c 'Started UmeFrame daemon' <<<"$log")" -le 1 ] || { say "FAIL: the tracker restarted by itself (crash?)"; bad=1; }
        say "fallback $mode:"; grep -E 'image backbone|cdsp_hmx|falling back|fallback|sets/s tracked' <<<"$log" | tail -6 | sed 's/^/[npu-ab]   /'
    fi
    trap - INT TERM HUP
    cmd_restore
    [ "$bad" = 0 ] || fail "fallback $mode failed (old tracker is back)"
    say "fallback $mode OK (old tracker is back)"
}

play() {  # play CUE: in the background; the test never waits on the sound
    local f="$AB/cues/$1.wav"
    say "cue: $1"
    [ -f "$f" ] || return 0
    command -v "$PLAYER" >/dev/null 2>&1 || { say "no $PLAYER: silent"; return 0; }
    XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" "$PLAYER" "$f" >/dev/null 2>&1 &
}

wait_s() {  # wait_s SECONDS: 1 s steps, false when stopped
    local i
    for ((i = 0; i < $1; i++)); do
        [ -f "$STOP" ] && return 1
        "$SLEEP" 1
    done
    return 0
}

hands_s() {  # hands_s SECONDS PACE: the measured part, "open"/"close" every PACE s from second 2; false when stopped
    local k n=0
    for ((k = 0; k < $1; k++)); do
        [ -f "$STOP" ] && return 1
        if [ "$k" -ge 2 ] && [ $(( (k - 2) % $2 )) -eq 0 ]; then
            if [ $((n % 2)) -eq 0 ]; then play open; else play close; fi
            n=$((n + 1))
        fi
        "$SLEEP" 1
    done
    return 0
}

cmd_run() {
    local order=ABCCBA hands=75 rest=20 pace=3 cable=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --hands-s) hands="$2"; shift 2;;
            --rest-s) rest="$2"; shift 2;;
            --pace-s) pace="$2"; shift 2;;
            --cable) cable=1; shift;;
            *) order="$1"; shift;;
        esac
    done
    [[ "$order" =~ ^[ABCD]{1,12}$ ]] || fail "ORDER: letters A to D (e.g. ABCCBA)"
    for ((i = 0; i < ${#order}; i++)); do [ -f "$AB/fht-trackerd.${order:$i:1}" ] || fail "no $AB/fht-trackerd.${order:$i:1}"; done
    [[ "$hands" =~ ^[0-9]+$ && "$hands" -ge 30 && "$hands" -le 180 ]] || fail "--hands-s: 30 to 180"
    [[ "$rest" =~ ^[0-9]+$ && "$rest" -ge 15 && "$rest" -le 60 ]] || fail "--rest-s: 15 to 60"
    [[ "$pace" =~ ^[0-9]+$ && "$pace" -ge 2 && "$pace" -le 6 ]] || fail "--pace-s: 2 to 6"
    [ -f "$BK/fht-trackerd" ] || fail "run prep first"
    local bat
    bat=$(battery_status)
    if [ "$bat" != Discharging ] && [ "$cable" = 0 ]; then fail "battery is '$bat': unplug the cable (UmeFrame measures power on battery), or --cable"; fi
    rm -f "$STOP"
    printf 'run\tarm\tstart_unix\tend_unix\tbattery\tplanned_s\tfull\n' > "$MARKS"
    trap 'say "stopping: putting the old tracker back"; cmd_restore; exit 130' INT TERM HUP
    say "order $order, ${hands} s hands up per arm, ${rest} s rest, open/close every ${pace} s; about $(( (${#order} * (hands + rest) + 59) / 60 )) min"
    play rest
    local i x t0 t1 stopped=0
    for ((i = 0; i < ${#order}; i++)); do
        x=${order:$i:1}
        local s0
        s0=$(date +%s)
        if ! cmd_arm "$x" >/dev/null; then say "arm $x didn't start: stopping"; stopped=1; break; fi
        local left=$(( rest - ($(date +%s) - s0) ))
        [ "$left" -gt 0 ] && { wait_s "$left" || { stopped=1; break; }; }
        play up
        t0=$(date +%s.%N)
        hands_s "$hands" "$pace" || stopped=1
        t1=$(date +%s.%N)
        printf '%d\t%s\t%s\t%s\t%s\t%s\t%s\n' "$((i + 1))" "$x" "$t0" "$t1" "$(battery_status)" "$hands" "$((1 - stopped))" >> "$MARKS"
        if [ "$stopped" = 1 ]; then say "run $((i + 1))/${#order} arm $x CUT OFF (stopped early, the report leaves it out)"
        else say "run $((i + 1))/${#order} arm $x done"; fi
        [ "$stopped" = 1 ] && break
        [ $((i + 1)) -lt ${#order} ] && play rest
    done
    play done
    trap - INT TERM HUP
    cmd_restore
    [ "$stopped" = 1 ] && say "stopped early: the finished runs are in $MARKS"
    cmd_collect
}

cmd_collect() {
    [ -s "$MARKS" ] || fail "no marks yet"
    local first out
    first=$(awk -F'\t' 'NR == 2 {print int($3)}' "$MARKS")
    [ -n "$first" ] || fail "no finished run in $MARKS"
    out="$AB/result-$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$out"
    cp "$MARKS" "$out/"
    "$JOURNALCTL" --user -u fht-trackerd --since "@$((first - 120))" --no-pager -o short-unix > "$out/journal.txt" 2>/dev/null || true
    (cd "$AB" && for x in $(fold -w1 <<<"$(arms_here)"); do sha256sum "fht-trackerd.$x"; done) > "$out/trackers.sha256" 2>/dev/null || true
    tar -czf "$out.tar.gz" -C "$AB" "$(basename "$out")"
    say "collected: $out.tar.gz ($(wc -l < "$out/journal.txt") journal lines)"
}

cmd_status() {
    say "tracker: $("$SYSTEMCTL" --user is-active fht-trackerd 2>/dev/null || true), $(sha256sum "$BIN/fht-trackerd" 2>/dev/null | cut -c1-16)"
    say "$(grep -E '^[[:space:]]*umetrack_backbone' "$CONF" 2>/dev/null || echo 'umetrack_backbone not set')"
    [ -f "$BK/fht-trackerd" ] && say "backup: $(sha256sum "$BK/fht-trackerd" | cut -c1-16)"
    say "battery: $(battery_status), $(battery_capacity)%"
}

case "${1:-}" in
    prep) shift; cmd_prep "$@" ;;
    bench) shift; cmd_bench "$@" ;;
    check) shift; cmd_check "$@" ;;
    fallback) shift; cmd_fallback "$@" ;;
    cue) play "${2:-done}"; wait ;;
    run) shift; cmd_run "$@" ;;
    stop) touch "$STOP"; say "stop asked" ;;
    arm) shift; cmd_arm "$@" ;;
    collect) cmd_collect ;;
    restore) cmd_restore ;;
    status) cmd_status ;;
    *) sed -n '2,22p' "$0"; exit 2 ;;
esac
