#!/bin/bash
# PC chain, ONE distrobox unit (inside the handtrain box), started by a host-only waiter AFTER the pilot unit ended. Gated, resumable, nothing deleted.
#   0 pilot verdict must be PILOT PASS   1 fetch the plain archive from the lab   2 full relabel (owl_label --stride 1 --resume, slices, per-session flags)
#   3 prepare + shardify into NEW folders   4 SET GATE (as much training data as now, per session)   5 train seed 1, seed 2 (+ eval on the frozen raw bench)
# Fingers are NOT in this chain (cannot be made safe tonight). No model goes on the headset. Pause: touch $HOME/hand-runs/PAUSE (checked between slices and stages).
# usage: TRAIN_PREFIX='<exact start of the A2 command: wrapper, nice/ionice, python3 .../finder.py train>' FLAGS=<flags.tsv> nohup ./relabel_chain.sh > relabel.log 2>&1 &
# flags.tsv: lines "<regex on the session name><TAB><owl_label flags>" (e.g. --model ... --max-area 0.45 --min-cover 0.15 --fp16); the first matching line wins and
# EVERY session must match one, otherwise the chain stops before labelling. The flags of the run that made the current boxes are not recorded in the repo.
set -u
H=${H:-/var/home/trolli}; R=$H/hand-runs; CODE=${CODE:-$(cd "$(dirname "$0")/../.." && pwd)}; PILOT=${PILOT:-$H/hand-pilot-relabel}; RL=${RL:-$H/hand-relabel}
ST=$RL/chain.status; LAB=${LAB:-lab}; LABROOT=${LABROOT:-lab/shrink/compressed/hevc_sw_crf22_final/recordings}; PLAINROOT=${PLAINROOT:-lab/shrink/compressed/hevc_sw_crf22/recordings}; LABRAW=lab/shrink/data/recordings
PARTS=${PARTS:-2}; SLICE=${SLICE:-20}; SIZE=${SIZE:-384}; EVERY_NEW=${EVERY_NEW:-2}; EVERY_MAP=${EVERY_MAP:-'(^|/)(2026)?12-?1[56]_=1;(^|/)(2026)?12-?14_=3'}; MINRATIO=${MINRATIO:-0.90}
OLD_SHARDS=${OLD_SHARDS:-"$H/hand-shards-r3 $H/hand-shards-r4a $H/hand-shards-r4b"}
EXCLUDES=${EXCLUDES:-"$H/handtrain/exclude.reviewed.json $H/handtrain/exclude.r4b.json"}
BENCH=${BENCH:-$H/hand-cache-bench-full2}; EVAL_PREFIX=${EVAL_PREFIX:-python3 $CODE/train/finder.py eval}
T0=$(date +%s); mkdir -p "$RL"; say() { echo "$(date -Is) $*" | tee -a "$ST"; }; stop() { say "STOP: $*"; exit 1; }
pausecheck() { local n=0; while [ -e "$R/PAUSE" ]; do [ $n -eq 0 ] && say "paused (remove $R/PAUSE to continue)"; n=1; sleep 30; done; [ $n -eq 1 ] && say "resumed"; return 0; }
ram_ok() { [ "$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)" -ge "$1" ] || stop "less than $1 GB RAM available"; }
disk_ok() { local free; free=$(df -B1 --output=avail "$2" | tail -1); [ $((free / 1000000000)) -ge "$1" ] || stop "disk: need $1 GB free on $2, have $((free / 1000000000)) GB (nothing is deleted to make room)"; }
done_() { [ -e "$RL/.done_$1" ]; }; mark() { touch "$RL/.done_$1"; }
: "${TRAIN_PREFIX:?set TRAIN_PREFIX}"; : "${FLAGS:?set FLAGS to the flags.tsv}"; [ -f "$FLAGS" ] || stop "$FLAGS missing"
# 0 pilot verdict
# the verdict file's last line must be "PILOT PASS" OR a line "GATE OK <date> <why>" that the coordinator appends after reading the ablation (docs/RELABEL-ON-ARCHIVE.md section 9)
case "$(tail -1 "$PILOT/pilot_eval.txt" 2>/dev/null)" in "PILOT PASS"|"GATE OK"*) ;; *) false;; esac || stop "no pilot verdict PILOT PASS in $PILOT/pilot_eval.txt (last line: $(tail -1 "$PILOT/pilot_eval.txt" 2>/dev/null))"
[ -n "$(find "$PILOT/pilot_eval.txt" -mmin -1440 2>/dev/null)" ] || stop "pilot verdict is older than 24 h"
pgrep -f "finder.py (train|prepare|shardify|eval)|owl_label.py|label_queue.sh" > /dev/null && stop "another GPU job is running"
say "gate passed; chain starts (codebase $(git -C "$CODE" log -1 --format=%h 2>/dev/null))"
# 1 fetch
if ! done_ fetch; then
  ram_ok 6; arc=$(ssh -o ConnectTimeout=10 $LAB "du -sb $LABROOT | cut -f1") || stop "lab not reachable"; disk_ok $((arc / 1000000000 + 15)) "$H"
  ssh $LAB "cd $LABROOT && ls -d */*/" | sed 's|/$||' | sort > "$RL/sessions.txt"; [ -s "$RL/sessions.txt" ] || stop "empty archive list"
  mkdir -p "$RL/shots"
  while read -r ps; do ses=${ps#*/}; pausecheck
    rsync -a "$LAB:$LABROOT/$ps/" "$RL/shots/$ses/" || stop "fetch $ps"; rsync -a "$LAB:$LABRAW/$ps/manifest.json" "$RL/shots/$ses/manifest.json" || stop "manifest $ps"
    mkdir -p "$RL/plain_meta/$ses"; rsync -a --include='*/' --include='compressed.json' --exclude='*' "$LAB:$PLAINROOT/$ps/" "$RL/plain_meta/$ses/" || stop "plain meta $ps"; cp "$RL/shots/$ses/manifest.json" "$RL/plain_meta/$ses/"
  done < "$RL/sessions.txt"
  n_here=$(find "$RL/shots" -name compressed.json | wc -l); n_lab=$(ssh $LAB "find $LABROOT -name compressed.json | wc -l")
  [ "$n_here" = "$n_lab" ] || stop "fetched $n_here takes, lab has $n_lab"
  say "fetched $n_here takes, $(du -sh "$RL/shots" | cut -f1)"
  # the archive is the FINAL one (plain every-3rd frames plus the frames the old training shards use). Label only the REGULAR every-3rd frames = the plain archive's kept frames.
  python3 "$CODE/tools/shrink/archive_audit.py" superset "$RL/plain_meta" "$RL/shots" > "$RL/superset.txt" 2>&1; tail -2 "$RL/superset.txt" | tee -a "$ST"; tail -1 "$RL/superset.txt" | grep -q "SUPERSET OK" || stop "the final archive lacks frames of the plain one (see $RL/superset.txt)"
  python3 "$CODE/tools/shrink/frames_file.py" --archive "$RL/plain_meta" "$RL/frames_regular.json" --cameras slam --spf "${SPF:-0.254}" | tee -a "$ST" || stop "frames list"
  cp "$RL/frames_regular.json" "$RL/shots/frames_regular.json"; mark fetch
fi
# 2 relabel
if ! done_ label; then
  python3 - "$FLAGS" "$RL" <<'PYEOF' || stop "flags: a session has no matching line in $FLAGS (or file unreadable)"
import os, re, sys
rules = [l.rstrip("\n").split("\t", 1) for l in open(sys.argv[1]) if l.strip() and not l.startswith("#")]
sess = sorted(os.listdir(os.path.join(sys.argv[2], "shots")))
groups, miss = {}, []
for s in sess:
    for rx, fl in rules:
        if re.search(rx, s):
            groups.setdefault(fl.strip(), []).append(s)
            break
    else:
        miss.append(s)
if miss:
    sys.exit("no flags for: " + " ".join(miss[:10]))
os.makedirs(os.path.join(sys.argv[2], "groups"), exist_ok=True)
for i, (fl, ss) in enumerate(sorted(groups.items())):
    open(os.path.join(sys.argv[2], "groups", f"{i}.sessions"), "w").write("\n".join(ss) + "\n")
    open(os.path.join(sys.argv[2], "groups", f"{i}.flags"), "w").write(fl + "\n")
    print(f"group {i}: {len(ss)} sessions, flags: {fl}")
PYEOF
  export FFMPEG=${FFMPEG:-$H/bin/ffmpeg-host} CODEC_TMP=${CODEC_TMP:-$H/handtrain/tmp}; mkdir -p "$CODEC_TMP"; [ -x "$FFMPEG" ] || stop "FFMPEG wrapper $FFMPEG missing"
  for g in "$RL"/groups/*.sessions; do b=${g%.sessions}; say "relabel group $(basename "$b"): $(wc -l < "$g") sessions, flags $(cat "$b.flags")"
    while true; do pausecheck; ram_ok 6; disk_ok 10 "$H"; rem=0; pids=""
      for k in $(seq 1 $PARTS); do
        nice -n 10 python3 "$CODE/train/owl_label.py" "$RL/shots" --out "$RL/boxes" --sessions $(cat "$g") --frames-file "$RL/frames_regular.json" $(cat "$b.flags") \
          --part $k/$PARTS --resume --limit $SLICE > "$RL/owl_$(basename "$b")_$k.log" 2>&1 &
        pids="$pids $!"
      done
      t=0; while :; do okc=0                                  # real progress within 10 min: a "[n/N]" line (or REMAINING / no takes for a part with nothing left)
        for k in $(seq 1 $PARTS); do grep -qE '^\[[0-9]+/[0-9]+\]|^REMAINING|no takes found' "$RL/owl_$(basename "$b")_$k.log" && okc=$((okc+1)); done
        [ $okc -eq $PARTS ] && break; sleep 15; t=$((t+15))
        [ $t -lt 600 ] || { kill $pids 2>/dev/null; stop "no labelling progress line after 10 min (see $RL/owl_$(basename "$b")_*.log)"; }
      done
      wait $pids
      for k in $(seq 1 $PARTS); do lg="$RL/owl_$(basename "$b")_$k.log"
        grep -qE '^FAILED|\] FAILED' "$lg" && stop "a take failed in $lg"
        if grep -q '^REMAINING' "$lg"; then rem=$((rem + $(grep '^REMAINING' "$lg" | tail -1 | awk '{print $2}')))
        elif grep -q 'no takes found' "$lg"; then :                    # this part has no takes in this group
        else stop "owl_label part $k ended without REMAINING (see $lg)"; fi
      done
      say "slice done, remaining takes in this group: $rem"; [ $rem -gt 0 ] || break
      # time budget (e.g. one night): MAX_HOURS=8 ends the chain cleanly after a slice; start it again later with the same command, it resumes (--resume, markers)
      [ -z "${MAX_HOURS:-}" ] || [ $(( $(date +%s) - T0 )) -lt $(( ${MAX_HOURS%.*} * 3600 )) ] || { say "time budget of ${MAX_HOURS} h reached: stopped after a slice; run the same command again to resume"; exit 0; }
    done
  done
  python3 -c "import json,glob;r={};[r.update({(x['session'],x['take']):x for x in json.load(open(f))}) for f in glob.glob('$RL/boxes/parts/*.json')];print(len(r),'takes labelled')" | tee -a "$ST"
  mark label
fi
# 3 prepare + shardify (new folders; a failed earlier attempt is moved aside, never deleted)
if ! done_ prep; then
  pausecheck; ram_ok 10
  need=$(python3 -c "import json;r=json.load(open('$RL/boxes/summary.json'));f=sum(st['frames'] for x in r for st in x['cameras'].values());print(int(2*f*$SIZE*$SIZE*1.15/1e9)+5)")
  say "disk estimate for cache + shards: $need GB (2 x analysed frames x $SIZE^2 x 1.15 + 5)"; disk_ok "$need" "$H"
  python3 - $EXCLUDES > "$RL/exclude.merged.json" <<'PYEOF' || stop "exclude files unreadable"
import json, sys
out = {}
for f in sys.argv[1:]:
    for s, takes in json.load(open(f)).items():
        for t, spans in takes.items():
            cur = out.setdefault(s, {}).setdefault(t, [])
            cur += [x for x in spans if x not in cur]
print(json.dumps(out))
PYEOF
  [ -e "$RL/cache.new" ] && mv "$RL/cache.new" "$RL/cache.failed-$(date +%s)"; [ -e "$RL/shards.new" ] && mv "$RL/shards.new" "$RL/shards.failed-$(date +%s)"
  nice -n 10 python3 "$CODE/train/finder.py" prepare "$RL/shots" "$RL/boxes" --out "$RL/cache.new" --size $SIZE --exclude "$RL/exclude.merged.json" > "$RL/prepare.log" 2>&1 || stop "prepare failed (tail: $(tail -2 "$RL/prepare.log" | tr '\n' ' '))"
  grep -q '^done:' "$RL/prepare.log" || stop "prepare did not print done: (see $RL/prepare.log)"; mv "$RL/cache.new" "$RL/cache"
  nice -n 10 python3 "$CODE/train/finder.py" shardify "$RL/cache" --out "$RL/shards.new" > "$RL/shardify.log" 2>&1 || stop "shardify failed"; mv "$RL/shards.new" "$RL/shards"
  say "prepare: $(grep '^done:' "$RL/prepare.log" | head -c 200)"; mark prep
fi
# 4 SET GATE
python3 "$CODE/train/set_compare.py" --old $OLD_SHARDS --new "$RL/shards" --old-every 3 --new-every $EVERY_NEW --new-every-map "$EVERY_MAP" --min-ratio $MINRATIO > "$RL/set_gate.txt" 2>&1; rc=$?
tail -3 "$RL/set_gate.txt" | tee -a "$ST"; [ $rc -eq 0 ] || stop "SET GATE failed: the new set has less training data than the old one (full table: $RL/set_gate.txt)"
[ "${STOP_AFTER_GATE:-0}" = 1 ] && { say "STOP_AFTER_GATE=1: relabel, prepare and set gate done, training not started"; exit 0; }
# 5 train + eval
run() { local name=$1 seed=$2; shift 2; [ -e "$R/$name" ] && stop "$R/$name exists"; pausecheck; ram_ok 10
  $TRAIN_PREFIX "$RL/shards" --out "$R/$name" --epochs 60 --every $EVERY_NEW --every-map "$EVERY_MAP" ${NOISE_SIGMA:+--noise-sigma $NOISE_SIGMA} --seed $seed --workers 2 > "$R/$name.log" 2>&1 & local pid=$! t=0
  until grep -q "training pictures" "$R/$name.log" 2>/dev/null; do sleep 15; t=$((t+15)); kill -0 $pid 2>/dev/null || stop "$name died at start ($R/$name.log)"; [ $t -lt 900 ] || { kill $pid; stop "$name: no picture line after 15 min"; }; done
  say "$name running: $(grep -m1 'training pictures' "$R/$name.log")"; wait $pid || stop "$name failed ($R/$name.log)"; say "$name finished"
  $EVAL_PREFIX "$R/$name" "$BENCH" --out "$R/bench-full2-$name.json" > "$R/eval-$name.log" 2>&1 && say "$name evaluated" || say "eval of $name failed (see $R/eval-$name.log)"; }
run r5_archive_s1 1; run r5_archive_s2 2
say "chain finished"
