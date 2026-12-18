# Bedtime run (PC): one command, everything automatic

`train/bedtime.sh` does, in order, each step with a timeout and skip-on-failure: update the code from git, stop the laptop queue, label the day's new sessions (`label_queue.sh`, 2 labellers), run `tonight.sh` (raw arm, shard A/B with all frames, AV1 arm, extra seeds as time allows, each job capped at 6 h and 20 GB), write `~/handtrain/MORNING.md` (every 30 min and at the end: problems, every run's scores, A/B table, compare table, labelling, rim test, laptop runs, disk/RAM).

Go (inside the handtrain box; detached, survives a dropped connection and the router restart at about 03:20 because nothing after the first two steps needs the network):

    cd ~/Documents/GitHub/frame-hand-tests && git fetch -q origin main claude/rim-and-bedtime && cd ~/handtrain/wt-r3 && git checkout -q origin/claude/rim-and-bedtime -- train
    cd ~/handtrain/wt-r3/train && bash bedtime.sh --check          # starts nothing; fix any FAIL line first
    setsid nohup systemd-inhibit --what=idle:sleep --who=bedtime --why=train --mode=block bash bedtime.sh > ~/handtrain/bedtime.out 2>&1 < /dev/null &

Status: `tail -5 ~/handtrain/overnight/progress.txt ; tail -3 ~/handtrain/bedtime.log ; ls -la ~/handtrain/MORNING.md`. Stop: `touch ~/handtrain/overnight/PAUSE` (no new job), or kill the `bedtime.sh` and `tonight.sh` processes by pid.
After a lost connection: reconnect and read MORNING.md; nothing needs restarting. Tests: `test_morning_report.py`; the whole flow was simulated with stub scripts (no GPU).
