# Bedtime run (PC): one command, everything automatic

`train/bedtime.sh` does, in order, each step with a timeout and skip-on-failure: update the code from git, stop the laptop queue, label the day's new sessions (`label_queue.sh`, 2 labellers), run `tonight.sh` (raw arm, shard A/B with all frames, AV1 arm, extra seeds as time allows, each job capped at 6 h and 20 GB), write `~/handtrain/MORNING.md` (every 30 min and at the end: problems, every run's scores, A/B table, compare table, labelling, rim test, laptop runs, disk/RAM).

Go (inside the handtrain box; detached, survives a dropped connection and the router restart at about 03:20 because nothing after the first two steps needs the network):

    cd ~/Documents/GitHub/frame-hand-tests && git fetch -q origin main claude/rim-and-bedtime && cd ~/handtrain/wt-r3 && git checkout -q origin/claude/rim-and-bedtime -- train
    cd ~/handtrain/wt-r3/train && bash bedtime.sh --check          # starts nothing; fix any FAIL line first
    setsid nohup systemd-inhibit --what=idle:sleep --who=bedtime --why=train --mode=block bash bedtime.sh > ~/handtrain/bedtime.out 2>&1 < /dev/null &

Status: `tail -5 ~/handtrain/overnight/progress.txt ; tail -3 ~/handtrain/bedtime.log ; ls -la ~/handtrain/MORNING.md`. Stop: `touch ~/handtrain/overnight/PAUSE` (no new job), or kill the `bedtime.sh` and `tonight.sh` processes by pid.
After a lost connection: reconnect and read MORNING.md; nothing needs restarting. Tests: `test_morning_report.py`; the whole flow was simulated with stub scripts (no GPU).

## Full-data night (Dec 20): `train/fullnight.sh`
Labels every unlabelled 20261219*/20261220* session (never `*_bench*`; the queue skips benchmark sessions), applies whole-take exclusions for the Dec 19 TV-edge takes (143536 both_sweep_beyond_1/2, 142701 both_cross_right_first_1), prepares + shardifies the new sessions into `~/hand-shards-r4b`, trains `r4_full_s1` (shards r3 + r4a + r4b, 20 epochs, all frames, check takes held out by name hash), evals it against `r3_full_shards2_s2` and `r3_all` on the same check takes and on the test-room free play, optional second seed if `DEADLINE` (epoch s) leaves room, then MORNING.md. Check: `bash fullnight.sh --check`; go: see the header of the script.
