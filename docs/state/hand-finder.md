# State: hand finder training

Written 2026-12-21 (cloud, no device access). Every line names its source. "Not verified" means nobody has read the
value from its source after the last change.

## What it is

Our own small hand finder (about 141k weights) replaces MediaPipe's palm search inside the tracker
(`trolli_finder=replace`). It is trained on the PC from our own recordings; an open-vocabulary teacher (OWLv2) draws
the boxes. Pipeline explained in [HAND-FINDER-EXPLAINED](https://github.com/DerTrolli/frame-hand-tests/pull/41)
(PR 41) and [FINDER-LIVE](../FINDER-LIVE.md).

## On the headset

| Item | Value | Source |
|---|---|---|
| Active model | r4_third_s1, sha256 starts ae8b1171, threshold 0.40, installed Dec 21 14:32 CET | install report (coordinator, Dec 21) |
| Mode | replace, always on (`finder.sh allow replace --always`) on the UmeFrame 1.2 port | same |
| Previous model | r3_full_shards2 (33ec8407), kept on the Frame as `finder.onnx.shards2` (one-line rollback in `INSTALL-MON-DEC21.md` 5.4) | runbook |
| Worn test | **Not done yet.** Next: worn replace test in 30 s windows, compared with the Dec 19 shards2 table | runbook 5.5 |

## Full test-room benchmark (Dec 21 14:22 CET)

All 7 test sessions, 25 takes, 9,219 pictures (256 empty), threshold 0.4, same cache for all models, no take check
(`bench-full2-<run>.json`, checked against the files on 2026-12-21):

| Run | F1 | Recall | Precision | Side right | Empty-room alarms | False boxes |
|---|---|---|---|---|---|---|
| r4_third_s1 (installed Dec 21) | 89.38 | 83.2 | 96.6 | 2051 of 2056 | 4 of 256 | 443 |
| r3_full_shards2 (previous) | 88.28 | 80.5 | 97.7 | 1969 of 2024 | 4 of 256 | 278 |
| r3_full_shards2_s2 | 86.47 | 77.9 | 97.2 | 1770 of 1975 | 3 of 256 | 342 |
| r3_all | 81.46 | 74.2 | 90.4 | 1904 of 1974 | 2 of 256 | 1183 |

The 1.1-point F1 lead of r4_third_s1 is inside seed noise (two seeds of the shards2 recipe differ by 1.8). It is better
on side and on recall in 6 of 7 sessions, worse on guest p4 group 14 (recall 67.2 vs 77.9) and has more false boxes.
r1 and r2 models are not in this run. 4,308 frames without a teacher box were skipped (from the runbook, not re-checked).

## Earlier numbers (Dec 20, read from the files on 2026-12-21)

**Check set** = 41,439 pictures from all recording days, 1,464 of them empty, threshold 0.4
(`fullnight-dec20-eval-<run>.json` in the project folder):

| Run | Finds (recall) | Boxes right (precision) | Side right | F1 | Empty pictures with a false box |
|---|---|---|---|---|---|
| r4_third_s1 (Dec 20, every 3rd frame, all data incl. TV days) | 98.18 % | 99.08 % | 98.80 % | 98.63 % | 10 / 1,464 |
| r3_full_shards2_s2 (Dec 19, seed 2) | 98.57 % | 98.63 % | 98.77 % | 98.60 % | 42 / 1,464 |
| r3_all (Dec 18 headset model) | 98.65 % | 98.14 % | 98.60 % | 98.39 % | 46 / 1,464 |

What this set covers: whether each picture was held out of each model's training is **not verified**. r4_third_s1 saw
Dec 19-20 recordings in training, r3 models did not, so the set is not equally unseen for all three.

**Test room** (frozen benchmark, never trained on): `fullnight-dec20-bench-<run>.json` covers **only 841 pictures of
one take group** (guest p4, group 14), not the whole test room. r4_third_s1 67.2 % finds, r3_all 58.5 %,
r3_full_shards2_s2 50.8 %. These are not test-room results.

The full test-room result is the Dec 21 table above.

## Data

- Training sessions labelled for round 4: 22 (fullnight log, Dec 20 19:06 CET: "labelling done: 22 listed, failed 0").
- Test set: 7 bench sessions, 25 takes; take check: 23 match, 1 partial, 1 mismatch (pinch take skipped)
  (`hand-tests/r3/takecheck/takecheck.json`).
- Dec 19 living-room sessions show a TV; `tv_filter` runs as information only.
- Raw recordings and boxes live on the PC and the NAS, never in a repository.

## Code and branches

| PR | Branch, head | What | State |
|---|---|---|---|
| 32 | `claude/rim-and-bedtime`, 0b41c27 (Dec 20 20:47 UTC) | fullnight chain, morning report, empty-folder fix | draft, 22 commits ahead of main, 4 behind |
| 37 | `claude/project-thread-r50ksl`, 8e18e49 | `bench/compare_finders.py` | draft |
| 41 | `claude/project-thread-ft9za2`, 55ed260 | explainer doc | draft |

Finding on 2026-12-21: the training thread reported at 23:35 UTC Dec 20 that a fix for the bench step (one labelling
call for all bench sessions) was pushed to PR 32. GitHub shows no commit after 0b41c27 on that branch.
**The fix is not on GitHub.**

## Open decisions (Trolli)

1. Keep r4_third_s1 after the worn test, or roll back to shards2.
2. Old models: no switch back (Trolli, Dec 21); only the best one is installed.

## Next fixed tasks

1. Push or redo the bench-step fix in `train/fullnight.sh` (one `owl_label` call for all bench sessions, or merge
   through `merge_boxes`), with a test.
2. Add r1 and r2 models to the test-room table; add a second r4 seed so the gap can be told from seed noise.
3. Night of Dec 21: transfer Monday's recordings, label, train r4_full_s1 and a second r4 seed, then benchmark.
4. Merge PR 32 and PR 37 to main once green, so the PC runs from `main`, not from a draft branch.
5. Side errors on fast entries and back-of-hand fists are a data problem, not a rule problem (Dec 19 worn test):
   record more of those (see the app's "Still open" list).
