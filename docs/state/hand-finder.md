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
| Active model | r3_full_shards2, sha256 starts 33ec8407, threshold 0.40 | Install log Dec 19 17:08 CET ([STATUS](../STATUS.md) test log). Not re-read after the Dec 20 base install. |
| Mode | replace, always on (`trolli_finder_always=1`) in base build 3dc2f97 | Install Dec 20 afternoon (project memory). |
| Monday update | The thread "Prepare Monday headset update" picks the model for the Dec 21 kit. | That thread's runbook. |

## Latest numbers (read from the files on 2026-12-21)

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

The full test-room run (7 sessions, 25 takes, take check applied, all rounds' models, `bench_all_models.sh`) was
requested on the PC around 00:30 CET on Dec 21; whether it started is **not verified**. The PC was switched off around
00:50 CET. No `bench-*.json` from it is in the project folder, so there is **no full test-room result yet**.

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

1. Which model goes on the headset (the Monday update thread proposes; pick rule: best on the full test room).
2. Old models: no switch back (Trolli, Dec 21); only the best one is installed.

## Next fixed tasks

1. Push or redo the bench-step fix in `train/fullnight.sh` (one `owl_label` call for all bench sessions, or merge
   through `merge_boxes`), with a test.
2. Run the full test-room benchmark for every round's model (r1, r2_all, r3_all, r3_full_shards2, _s2, r4_third_s1)
   on the PC at low priority; publish one table with finds, boxes, side and false alarms per model and per session.
3. Night of Dec 21: transfer Monday's recordings, label, train r4_full_s1 and a second r4 seed, then benchmark.
4. Merge PR 32 and PR 37 to main once green, so the PC runs from `main`, not from a draft branch.
5. Side errors on fast entries and back-of-hand fists are a data problem, not a rule problem (Dec 19 worn test):
   record more of those (see the app's "Still open" list).
