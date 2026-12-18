#!/usr/bin/env bash
# Round 3 on the training PC, one self-running chain (Dec 17 night). Start once with the command in
# hand-tests/r3/TONIGHT.md; it survives a dropped connection (setsid nohup) and carries on after a crash or reboot
# when started again (finished steps are skipped, an interrupted training run starts in a new folder; nothing is deleted).
#
#   0  gate    waits until the label queue is empty, the sheet review is done ($O/REVIEW_DONE) and the reviewed exclude file exists
#   1  boxes   one boxes folder per use (symlinks only)
#   2  prepare caches: C4A = Dec 16 sessions (raw in both arms), C4N = today's sessions raw, C4Z = today's sessions through AV1
#   3  train   raw arm: r3_all + holdouts x 3 seeds (seed 1 of all holdouts first, then seed 2, then seed 3)
#   4  train   compressed arm: same runs, today's sessions from AV1
#   5  compare per-seed table, written to $O/R3-COMPARE.md; then $O/R3-SUMMARY.md
# While $O/PAUSE exists no new job starts. One heavy job at a time, nice 19, idle IO, no deletes.
set -u
P=${P:-$HOME/handtrain/venv/bin/python}
S=${S:-/var/home/trolli/hand-shots}
R=${R:-/var/home/trolli/hand-runs}
C=${C:-/var/home/trolli/hand-cache-large}
C2=${C2:-/var/home/trolli/hand-cache-r2b}
BQ=${BQ:-/var/home/trolli/hand-boxes-r4}          # label_queue.sh output (today's sessions)
B3=${B3:-/var/home/trolli/hand-boxes-r3}          # Dec 16 sessions, first labelling
B3B=${B3B:-/var/home/trolli/hand-boxes-r3b}       # relabel with --max-area 0.45 (wins over B3 where both have a take)
BN=${BN:-/var/home/trolli/hand-boxes-r4-all}      # symlink merge for today's sessions
BA=${BA:-/var/home/trolli/hand-boxes-r3-merged}   # symlink merge for the Dec 16 sessions
EXCL=${EXCL:-$HOME/handtrain/exclude.reviewed.json}   # copy of hand-tests/r3/exclude.reviewed.json
C4A=${C4A:-/var/home/trolli/hand-cache-r3a}
C4N=${C4N:-/var/home/trolli/hand-cache-r3n-raw}
C4Z=${C4Z:-/var/home/trolli/hand-cache-r3n-av1}
ENC=${ENC:-/var/home/trolli/hand-codec-r3}        # codec_test.py encode output
CODEC=${CODEC:-av1_crf30}                         # harsher than the headset default (crf25): a pass here covers it
Q=${Q:-$HOME/handtrain/labelq}
O=${O:-$HOME/handtrain/overnight}
TODAY=${TODAY:-20261217}
DEC16=${DEC16:-20261216}                          # name text of the earlier sessions that train in C4A
HOLDOUTS=${HOLDOUTS:-"p2:_p2_ darkbed:203303,203827,204255"}   # name:session-name-text, add dark:<text> when that session exists
SEEDS=${SEEDS:-"1 2 3"}
NEED_GB=${NEED_GB:-14}
# Dry run (DRY=1, see tonight_dry.sh): no gate, no waiting for other jobs, no old caches, CPU, 1 epoch, scratch folders.
DRY=${DRY:-0}
BASE=${BASE-"$C $C2"}            # caches every run trains on besides the round 3 ones
XTRA=${XTRA:-}                    # extra finder.py train arguments
ENC_ARGS=${ENC_ARGS:-}            # extra codec_test.py encode arguments
export PATH="$HOME/handtrain/bin:$PATH"     # wrapper to the host ffmpeg (the box has none)
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$O/state" "$O/log"
cd "$HERE" || exit 2
say() { echo "$(date '+%m-%d %H:%M') $*" | tee -a "$O/progress.txt"; }
# MEMMAX (default 20G): hard cgroup cap per job, so a runaway job is killed instead of freezing the PC.
# Falls back to no cap when systemd-run --user is not usable (then the NEED_GB check is the only guard).
MEMMAX=${MEMMAX:-20G}
JOB_LIMIT=${JOB_LIMIT:-21600}     # seconds: no single job may hang the night (a runs ends with FAILED and the chain goes on)
if systemd-run --user --scope -q -p MemoryMax=$MEMMAX true >/dev/null 2>&1; then
    low() { timeout -k 120 "$JOB_LIMIT" nice -n 19 ionice -c3 systemd-run --user --scope -q -p MemoryMax=$MEMMAX -p MemorySwapMax=0 "$@"; }
else
    low() { timeout -k 120 "$JOB_LIMIT" nice -n 19 ionice -c3 "$@"; }
fi
hold() { [ -n "$1" ] && echo "--holdout ${1//,/ }"; }   # name:text1,text2 = several session texts   # empty text = no holdout (dry run)

need() {
    [ "$DRY" = 1 ] && return 0
    while [ -f "$O/PAUSE" ]; do sleep 60; done
    while pgrep -af '^[^ ]*python[0-9.]* +(-[^ ]+ +)*(owl_label\.py|finder\.py +(train|prepare|eval)|bystander\.py|codec_test\.py|codec_files\.py)' >/dev/null; do sleep 60; done
    while [ "$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)" -lt "$NEED_GB" ]; do sleep 60; done
}
step() { local n=$1; shift
    [ -f "$O/state/$n.done" ] && { say "skip $n"; return 0; }
    need; say "start $n"
    if "$@" > "$O/log/$n.log" 2>&1; then touch "$O/state/$n.done"; say "done $n: $(tail -1 "$O/log/$n.log" | cut -c1-200)"
    else say "FAILED $n (see $O/log/$n.log)"; return 1; fi
}
run_dir() { local s; for s in "" _b _c _d _e; do [ -f "$R/$1$s/metrics.json" ] && { echo "$R/$1$s"; return; }; done; }
train() { local name=$1 out="" s; shift
    [ -n "$(run_dir "$name")" ] && { say "skip $name"; return 0; }
    for s in "" _b _c _d _e; do [ ! -e "$R/$name$s" ] && { out="$R/$name$s"; break; }; done
    [ -n "$out" ] || { say "FAILED $name: no free folder"; return 1; }
    need; say "start $name"
    if low "$P" finder.py train "$@" --out "$out" --workers "${WORKERS:-2}" $XTRA > "$O/log/$(basename "$out").log" 2>&1; then
        say "done $name: $(grep '^done:' "$O/log/$(basename "$out").log" | tail -1 | cut -c1-200)"
    else say "FAILED $name (see $O/log/$(basename "$out").log)"; return 1; fi
}

gate() {
    [ "$DRY" = 1 ] && return 0
    local told=0
    while true; do
        [ -f "$O/PAUSE" ] && { sleep 60; continue; }
        if [ -f "$O/REVIEW_DONE" ] && [ -f "$EXCL" ] \
           && [ -z "$(pgrep -af 'label_queue\.sh|owl_label\.py' || true)" ]; then return 0; fi
        [ "$told" = 1 ] || { say "waiting for: label queue empty, $O/REVIEW_DONE, $EXCL"; told=1; }
        sleep 120
    done
}
prep_all() {
    # one summary.json per merged folder; the first source wins per take (relabelled r3b before r3)
    "$P" merge_boxes.py "$BN" "$BQ" --only "$TODAY" || return 1
    "$P" merge_boxes.py "$BA" "$B3B" "$B3" --only ${DEC16:-20261216} || return 1
    low "$P" finder.py prepare "$S" "$BA" --out "$C4A" --exclude "$EXCL" || return 1
    # raw arm never waits on the encode
    low "$P" finder.py prepare "$S" "$BN" --out "$C4N" --exclude "$EXCL"
}
prep_av1() {
    ffmpeg -hide_banner -encoders 2>/dev/null | grep -q libsvtav1 || { echo "FAIL: no ffmpeg with libsvtav1 on PATH"; return 1; }
    export CODEC_TMP=${CODEC_TMP:-$HOME/handtrain/tmp}; mkdir -p "$CODEC_TMP"
    # file-based ffmpeg with timeouts (codec_files.py): no pipe through the host relay, a stall ends in an error
    low "$P" codec_files.py encode "$S" --boxes "$BN" --sessions "$TODAY" --codecs "$CODEC" --out "$ENC" $ENC_ARGS || return 1
    low "$P" codec_files.py cache "$BN" "$ENC" --codec "$CODEC" --cache "$C4Z" --exclude "$EXCL"
}
compare() {
    "$P" - "$R" "$O" > "$O/R3-COMPARE.md" <<'PY'
import glob, json, os, statistics as st, sys
R, O = sys.argv[1:3]
def m(name):
    for s in ("", "_b", "_c", "_d", "_e"):
        p = os.path.join(R, name + s, "metrics.json")
        if os.path.isfile(p):
            return json.load(open(p))["check"]
print("# Round 3: raw against compressed (today's sessions), per seed\n")
print("Pass rule: every holdout within seed spread (about 5 points) in mean, hands found, boxes right, side right.\n")
print("| Holdout | Seed | Raw found | AV1 found | Raw boxes | AV1 boxes | Raw side | AV1 side |")
print("|---|---|---|---|---|---|---|---|")
names = sorted({os.path.basename(os.path.dirname(p))[len("r3_raw_"):].rsplit("_s", 1)[0] for p in glob.glob(os.path.join(R, "r3_raw_*", "metrics.json"))})
for h in names:
    d = {k: [] for k in ("rf", "zf", "rp", "zp", "rs", "zs")}
    for s in (1, 2, 3):
        a, b = m(f"r3_raw_{h}_s{s}"), m(f"r3_av1_{h}_s{s}")
        if not (a and b): continue
        row = [a["recall"], b["recall"], a["precision"], b["precision"], a["side_acc"], b["side_acc"]]
        for k, v in zip(d, row): d[k].append(v * 100)
        print(f"| {h} | {s} | " + " | ".join(f"{v*100:.1f}" for v in row) + " |")
    if d["rf"]:
        print(f"| **{h} mean** | | " + " | ".join(f"{st.mean(d[k]):.1f}" for k in d) + " |")
PY
}

say "round 3 chain starts (pid $$)"
step tests "$P" -m unittest test_finder test_owl_label test_autolabel test_codec_test test_merge_boxes || exit 2
gate
step prepare prep_all || exit 3
# Order (Dec 18, runs take ~85 min each): seed 1 raw for every holdout, the headset model r3_all,
# then seed 1 of the compressed arm, and only then the extra seeds for the spread.
FIRST=${FIRST_SEED:-1}; ONLY_ALL=${ONLY_ALL:-0}
arm() { local arm=$1 cache=$2 s=$3 h n t
    for h in $HOLDOUTS; do n=${h%%:*}; t=${h#*:}
        train "r3_${arm}_${n}_s$s" $BASE "$C4A" "$cache" $(hold "$t") --seed "$s"
    done; }
[ "$ONLY_ALL" = 1 ] || arm raw "$C4N" $FIRST     # ONLY_ALL=1: just the headset model, then stop (PC stays free)
train r3_all $BASE "$C4A" "$C4N" --seed 1
[ "$ONLY_ALL" = 1 ] && { say "ONLY_ALL: headset model done, chain stops here"; exit 0; }
# A/B against the every-3rd-frame runs: all frames through memory-mapped shards, same number of steps
# (20 epochs of 3x the pictures = 60 epochs of 1/3), same holdout and seed as r3_raw_darkbed_s1.
SHARDS=${SHARDS:-/var/home/trolli/hand-shards-r3}
if [ "${SHARD_AB:-1}" = 1 ]; then
    step shardify low "$P" finder.py shardify $BASE "$C4A" "$C4N" --out "$SHARDS" && \
        for h in $HOLDOUTS; do n=${h%%:*}; t=${h#*:}; [ "$n" = darkbed ] && \
            train "r3_shard_${n}_s1" "$SHARDS" $(hold "$t") --seed 1 --epochs 20; done
fi
AV1_OK=1; step prepare_av1 prep_av1 || AV1_OK=0
if [ "$AV1_OK" = 1 ]; then arm av1 "$C4Z" $FIRST; else say "AV1 arm skipped: prepare_av1 failed"; fi
for s in $SEEDS; do
    [ "$s" = "$FIRST" ] && continue
    arm raw "$C4N" $s
    [ "$AV1_OK" = 1 ] && arm av1 "$C4Z" $s
done
compare
say "round 3 chain finished"
