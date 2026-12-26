# Finder: every 3rd picture vs all pictures (PC GPU, ONE job at a time, nice 19; run after nothing else heavy is running)
Facts checked in finder.py / run files (Dec 21):
- `--every N` keeps every N-th picture of each take of the CACHE (training AND check pictures); 0 = automatic (only when the caches exceed --mem-gb).
- Deployed r4_third_s1 = caches hand-shards-r3 + r4a + r4b, seed 1, 60 epochs, every 3 (56,942 train / 13,831 check pictures, 105.7 min, bench f1 89.38).
- Earlier A/B (Dec 20 MORNING.md, ONE holdout "darkbed", seed 1, own check pictures): every-3rd 55,249 train pictures found 87.9% / side 92.5% vs all 165,533 pictures 86.9% / 88.8%. One holdout, one seed, different check sets (48 vs 138 empty frames): direction only.
- Seed spread on the full bench (9219 pictures): r3_full_shards2 s1 f1 88.28 vs s2 86.47 (recall 80.5 / 77.9) = 1.8 f1 points.
- Not known: which earlier runs used every 1. r3_full_shards2 had every=0 (automatic).

## Runs (same caches, same flags as r4_third_s1; only --every, --epochs, --seed, --out change)
Cheapest fair design = SAME NUMBER OF STEPS (same compute, only the picture diversity differs):
  A  r4_all_e20_s1   --every 1 --epochs 20 --seed 1      (all pictures, 20 epochs = same step count as every-3 at 60)
  B  r4_all_e20_s2   --every 1 --epochs 20 --seed 2
  C  r4_third_s2     --every 3 --epochs 60 --seed 2      (seed pair for the deployed recipe; r4_third_s1 exists)
Optional D  r4_all_s1 --every 1 --epochs 60 (3x the steps; upper bound, only if A shows a gap).
Launch with the same wrapper as fullnight.sh:122, e.g. `train r4_all_e20_s1 1 6500 --epochs 20 --every 1` (read lines ~100-125 first: confirm the function does not already hard-code --every).
Direct form (inside the handtrain box): `cd /var/home/trolli/wt-r3/train && nice -n 19 ionice -c3 python3 finder.py train /var/home/trolli/hand-shards-r3 /var/home/trolli/hand-shards-r4a /var/home/trolli/hand-shards-r4b --out /var/home/trolli/hand-runs/<run> --epochs <E> --every <N> --seed <S> --workers 2 --mem-gb 12 --eval-every 5`
Memory: every 1 holds 3x the pictures; finder.py refuses/warns if they exceed free RAM. Read its first log lines (picture count, GB) before leaving it; "running" only after epoch lines appear.
## Score all runs on the SAME frozen bench (not on their own check pictures)
`finder.py eval /var/home/trolli/hand-runs/<run> $HOME/hand-cache-bench.all --takecheck $HOME/hand-boxes-bench/takecheck.json --keep-partial --out bench-<run>.json` (as r3/bench_all_models.sh).
## Decision rule (set before results)
Every-3rd is accepted when the mean bench f1 of the every-3 runs (r4_third_s1, C) is no more than 1.8 points below the mean of the every-1 runs (A, B), AND recall and side accuracy are not lower by more than their own seed spreads. If A and B differ from each other by more than 1.8 f1, add a third seed before deciding. Nothing is deleted on the result.
