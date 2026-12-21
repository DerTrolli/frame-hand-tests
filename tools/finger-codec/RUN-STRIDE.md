# Finder: every 3rd picture vs all pictures (PC GPU, after RUN-PC.sh step 3 finishes; one job at a time, nice 19)
Uses finder.py `train --every N` (keeps every N-th picture of each take) on the same cache + recipe as the current best run.
1. Find the recipe of the current best finder: `ls ~/hand-runs/r4_third_s1/` and read its args/log (cache dirs, --sessions/--holdout, epochs, width, seed). Send me the header lines.
2. Same command three times, only --out and --every change, seeds 1 2 3:
   `nice -n 19 python3 finder.py train <same cache dirs> <same flags> --every 1 --seed S --out ~/hand-runs/stride1_sS`   (all pictures)
   `... --every 3 --seed S --out ~/hand-runs/stride3_sS`   (every 3rd)   optional `--every 9` too.
   Note `--every 0` is auto (subsamples only when pictures exceed --mem-gb); give 1 explicitly for the control.
3. Score each on the frozen raw bench: `finder.py eval ~/hand-runs/<run> <bench cache> --takecheck <TC> --keep-partial --out bench-<run>.json` (as bench_all_models.sh does).
Accept stride 3 when every bench number (finds, boxes, side) of the stride-3 mean is inside the seed spread of stride 1 (hard holdouts +-5 points).
