#!/usr/bin/env bash
# One overnight run on the training PC. Start it once; it does every step that needs no person, one heavy job
# at a time, and writes $O/SUMMARY.md. Start it again after a crash or reboot and it carries on where it stopped
# (finished steps are skipped, an interrupted training run starts again in a new folder: nothing is deleted).
#
#   inside the handtrain box, from this folder:   bash overnight.sh
#
# Steps, most useful first:
#   1  r2_all             the finder trained on all REVIEWED recordings (Dec 14 poses + reviewed sweeps)
#   2  label3             teacher boxes for the new sessions ($SES3), lower cameras
#   3  sheets3            picture sheets with L / R / ? for the review (other people in the room, sides)
#   4  prepare3           training pictures of the new sessions, UNREVIEWED: used for scoring only, never trained on here
#   5  eval3              score r2_all on every new session (first test on another person's hands)
#   6  seeds              the remaining round 2 runs (three seeds per held-out session, baselines)
#   7  r1d                the stronger-augmentation runs on round 1 data (lowest priority)
#
# Light mode, for when somebody still uses the PC: while the file $O/LIGHT exists, training runs with 2 loader
# workers instead of 4 and steps 2-5 (the teacher fills the graphics card) are put off: the script goes on with
# step 6 and looks again after every run. Remove the file for full power; a run in progress keeps its setting.
# Steps 2-5 run before step 7 in any case. While $O/PAUSE exists no new job starts (the current one finishes).
set -u
P=${P:-$HOME/handtrain/venv/bin/python}
S=${S:-/var/home/trolli/hand-shots}
R=${R:-/var/home/trolli/hand-runs}
C=${C:-/var/home/trolli/hand-cache-large}
C5=${C5:-/var/home/trolli/hand-cache-large-512}
C2=${C2:-/var/home/trolli/hand-cache-r2b}
B3=${B3:-/var/home/trolli/hand-boxes-r3}
Y3=${Y3:-/var/home/trolli/hand-bystander-r3}
C3=${C3:-/var/home/trolli/hand-cache-r3-unreviewed}
O=${O:-$HOME/handtrain/overnight}
SES3=${SES3:-"20261216_1 20261217"}          # session name texts of the recordings not yet labelled
NEED_GB=${NEED_GB:-14}
WAIT_OTHERS_MIN=${WAIT_OTHERS_MIN:-20}
TEACHER=${TEACHER:-google/owlv2-large-patch14-ensemble}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$O/state" "$O/log" "$O/eval"
cd "$HERE" || exit 2

say() { echo "$(date '+%m-%d %H:%M') $*" | tee -a "$O/progress.txt"; }

# Heavy jobs of anybody: a python that runs one of our tools (the command line starts with the python itself, so a
# shell that merely mentions these names does not count).
others() { pgrep -af '^[^ ]*python[0-9.]* +(-[^ ]+ +)*(owl_label\.py|finder\.py +(train|prepare|eval)|bystander\.py)' || true; }

need() {   # free memory, and nobody else's heavy job (ours run one after the other, so anything found is foreign)
    local waited=0 told=0
    while [ -f "$O/PAUSE" ]; do
        [ "$told" = 1 ] || { say "paused ($O/PAUSE exists)"; told=1; }
        sleep 60
    done
    while [ -n "$(others)" ]; do
        if [ "$waited" -ge "$WAIT_OTHERS_MIN" ]; then
            say "BLOCKED: another heavy job is still running after $WAIT_OTHERS_MIN min: $(others | head -3)"
            summary
            exit 3
        fi
        sleep 60; waited=$((waited + 1))
    done
    while [ "$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)" -lt "$NEED_GB" ]; do sleep 60; done
}

low() { nice -n 19 ionice -c3 "$@"; }
light() { [ -f "$O/LIGHT" ]; }
workers() { if light; then echo "${LIGHT_WORKERS:-2}"; else echo 4; fi; }

run_dir() {   # prints the folder of a finished run of this name, or nothing
    local s
    for s in "" _b _c _d _e; do
        if [ -f "$R/$1$s/metrics.json" ]; then echo "$R/$1$s"; return; fi
    done
}

train() {     # train NAME ARGS...   skipped when finished; an interrupted run starts again in NAME_b, NAME_c, ...
    local name=$1 out="" s; shift
    if [ -n "$(run_dir "$name")" ]; then say "skip $name (finished: $(run_dir "$name"))"; return 0; fi
    for s in "" _b _c _d _e; do
        if [ ! -e "$R/$name$s" ]; then out="$R/$name$s"; break; fi
    done
    if [ -z "$out" ]; then say "FAILED $name: no free folder name left"; return 1; fi
    need
    local w; w=$(workers)
    say "start $name -> $out ($w workers)"
    if low "$P" finder.py train "$@" --out "$out" --workers "$w" > "$O/log/$(basename "$out").log" 2>&1; then
        say "done $name: $(grep '^done:' "$O/log/$(basename "$out").log" | tail -1 | cut -c1-200)"
    else
        say "FAILED $name (see $O/log/$(basename "$out").log)"
        return 1
    fi
}

step() {      # step NAME COMMAND...   runs once; the marker is written only on success
    local name=$1; shift
    if [ -f "$O/state/$name.done" ]; then say "skip $name (done)"; return 0; fi
    need
    say "start $name"
    if "$@" > "$O/log/$name.log" 2>&1; then
        touch "$O/state/$name.done"; say "done $name: $(tail -1 "$O/log/$name.log" | cut -c1-240)"
    else
        say "FAILED $name (see $O/log/$name.log)"; return 1
    fi
}

label3() {    # two labellers side by side count as the one heavy job
    local k rc=0
    for k in 1 2; do
        # shellcheck disable=SC2086
        low "$P" owl_label.py "$S" --out "$B3" --sessions $SES3 --part $k/2 --model "$TEACHER" \
            --min-cover 0.15 --stride 1 > "$O/log/label3_$k.log" 2>&1 &
    done
    for k in 1 2; do wait -n || rc=1; done
    for k in 1 2; do tail -n 1 "$O/log/label3_$k.log"; done
    return $rc
}

eval3() {
    local m
    m=$(run_dir r2_all)
    [ -n "$m" ] || m=$(run_dir r2_lo_noceil-g5_s1)
    [ -n "$m" ] || { echo "no finished round 2 model to score with"; return 1; }
    echo "model: $m"
    low "$P" finder.py eval "$m" "$C3" --out "$O/eval/new_sessions.json" --sheets "$O/eval/new_sessions_check"
}

summary() {
    "$P" - "$R" "$O" > "$O/SUMMARY.md.tmp" 2>> "$O/log/summary.log" <<'PY' && mv "$O/SUMMARY.md.tmp" "$O/SUMMARY.md"
import glob, json, os, sys, time
R, O = sys.argv[1:3]
print(f"# Overnight run, written {time.strftime('%b %d %H:%M')}\n")
print("## Steps\n")
print("```")
try:
    print(open(os.path.join(O, "progress.txt")).read().strip())
except OSError:
    print("(no progress file)")
print("```\n")
print("## Training runs (scored on their held-out pictures, against the teacher's boxes)\n")
print("| Run | Hands found | Boxes right | Side right | False alarms | Best epoch | Minutes |")
print("|---|---|---|---|---|---|---|")
for p in sorted(glob.glob(os.path.join(R, "*", "metrics.json"))):
    name = os.path.basename(os.path.dirname(p))
    if not name.startswith(("r2_", "lo_", "d_")):
        continue
    try:
        m = json.load(open(p)); c = m["check"]
        print(f"| {name} | {c['recall']*100:.1f}% | {c['precision']*100:.1f}% | {c['side_acc']*100:.1f}% of {c['side_n']} | "
              f"{c['empty_alarm']}/{c['empty_frames']} | {m.get('best_epoch')} | {m.get('minutes')} |")
    except Exception as e:
        print(f"| {name} | unreadable: {e!r} | | | | | |")
p = os.path.join(O, "eval", "new_sessions.json")
print("\n## Round 2 model on the new sessions (labels there are NOT reviewed yet: provisional)\n")
if os.path.isfile(p):
    e = json.load(open(p))
    print(f"Model: {e['run']}, threshold {e['threshold']}, {e['pictures']} pictures.\n")
    print("| Session | Pictures | Hands found | Boxes right | Side right |")
    print("|---|---|---|---|---|")
    for name, g in [("all", e["all"])] + sorted(e["all"]["groups"].items()):
        print(f"| {name} | {g['frames']} | {g['recall']*100:.1f}% | {g['precision']*100:.1f}% | {g['side_acc']*100:.1f}% of {g['side_n']} |")
else:
    print("not there (the step did not finish; see the steps above).")
print("\n## For the review in the morning\n")
print("Send to the project files: this file, the sheets folder of step sheets3 (zips under 20 MB, the guest's sessions")
print("in their own zip), the label summary of step label3, a zip of its *.jsonl + summary.json without overlays,")
print("the manifest.json of every new session, and eval/new_sessions_check_*.jpg.")
PY
}

say "overnight run starts (pid $$), state in $O"
step tests "$P" -m unittest test_finder test_owl_label test_autolabel || { summary; exit 2; }

new_sessions() {   # steps 2-5; every step has its own marker, so calling this again is harmless
    # shellcheck disable=SC2086
    step label3 label3 && \
        step sheets3 low "$P" bystander.py scan "$S" "$B3" --out "$Y3" --sessions $SES3 && \
        step prepare3 low "$P" finder.py prepare "$S" "$B3" --out "$C3" && \
        step eval3 eval3
    summary
}
told_light=0
when_free() {      # steps 2-5 as soon as light mode is off
    [ -f "$O/state/eval3.done" ] && return 0
    if light; then
        [ "$told_light" = 1 ] || { say "light mode: new sessions (steps 2-5) put off until $O/LIGHT is removed"; told_light=1; }
        return 0
    fi
    new_sessions
}

train r2_all "$C" "$C2"
summary
when_free
for s in 2 3 1; do
    train "r2_lo_noceil-g4_s$s" "$C" "$C2" --holdout noceil-g4 --seed "$s"; when_free
    train "r2_lo_noceil-g5_s$s" "$C" "$C2" --holdout noceil-g5 --seed "$s"; when_free
    summary
done
train r2_old_on_sweep "$C" "$C2" --holdout sweep; when_free
for s in 2 3; do train "lo_noceil-g5_s$s" "$C" --holdout noceil-g5 --seed "$s"; when_free; done
summary
new_sessions       # by now it is morning: light mode or not

for h in noceil-g5 noceil-g4; do
    train "d_shift30_$h" "$C" --holdout "$h" --shift 0.3
    train "d_shift30_turn45_$h" "$C" --holdout "$h" --shift 0.3 --turn 45
done
train d_px512_noceil-g5 "$C5" --holdout noceil-g5 --batch 48
train d_px512_shift30_noceil-g5 "$C5" --holdout noceil-g5 --batch 48 --shift 0.3
train d_px512_shift30_turn45_noceil-g5 "$C5" --holdout noceil-g5 --batch 48 --shift 0.3 --turn 45
say "overnight run finished"
summary
