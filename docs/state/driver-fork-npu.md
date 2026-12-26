# State: driver, fork and NPU

Written 2026-12-21, updated 2026-12-26 (cloud). Sources: GitHub (DerTrolli/trolli-hand-tracking), project memory `umeframe-port.md`,
`finder-live.md`, the fork threads' messages.

## Layout

Fork of Minty245/UmeFrame. Fork `main` is meant to equal upstream; every feature is a branch with a draft PR;
`trolli/integrated` = upstream plus the branches in `tools/sync/features.txt` ([PROMOTION-RULES](../PROMOTION-RULES.md)).
Nothing is at stage 3 (fork `main`).

## On the headset

| Item | Value | Source |
|---|---|---|
| Build | Driver: UmeFrame 1.2 port, fork PR 12 (branch `claude/project-thread-eeztht`, head 9fdda88 = upstream v1.2.0 plus our features), `dev-9fdda88`, installed Dec 21 14:32 CET. Tracker: fork PR 13 (branch `claude/npu-upstream-v2`, head 17234ee), `dev-17234ee`, fht-trackerd 42e4c3c5251ba767, installed Dec 25 about 00:40 CET (was 687ef625e87c1d8c). Unworn checks passed; **not worn-tested**. | install report (coordinator, Dec 21), `hand-tests/umeframe-port/INSTALL-UMEFRAME-1.2.md` |
| Rollback | Tracker: `~/.local/share/frame-hand-tracking/bin/fht-trackerd.before-pr13`. Everything: `~/backup-before-umeframe12-20261221-1426` holds the 3dc2f97 state (driver, bin, viewer, conf, `driver.txt`; the config tar failed) | install report |
| Before | base `trolli/integrated` 3dc2f97, Dec 20 to Dec 21 | project memory |
| NPU | `umetrack_backbone = cdsp_hmx`; HMX firmware drop-in enabled Dec 19 by Trolli (sudo); only `sudo cdsp_hmx_setup.sh disable` returns stock | `umeframe-port.md` |
| Gaze, touch | in the build, off | STATUS |

## Fork PRs (all draft)

| PR | Feature | Stage | Last headset test |
|---|---|---|---|
| 12 | Port of all seven features to UmeFrame 1.2 (installed Dec 21) | test build | installed, not worn-tested |
| 13 | NPU: upstream PR 14's slot mask and `ncnn_fp16` fallback instead of ours; stacked on 12 | test build | installed Dec 25, unworn checks only |
| 14 | Removes 7.5 MB of build output (`build2/`) that sits in the PR 12 branch; also ignores `build*/` | cleanup | n/a |
| 5 | Upstream sync workflow (built for 1.1.x, stale) | 1 | n/a |
| 1, 2, 3, 4, 6, 7, 10, 9 | Per-feature PRs of the 1.1 era (3D hands, guide hands, menu guard, finder, gaze, touch, NPU trial, docs). **Closed Dec 26**: all carried by PR 12 or replaced by 13. Branches kept as the source for the 1.3 port. | closed | see STATUS |

NPU A/B/C on UmeFrame 1.2 (Dec 23, worn ABCCBA, 14 windows per arm, on battery): tracker CPU 66 % (1.2 CPU) vs 32 %
(PR 14) vs 28 % (ours) of one core; backend p95 15.5 vs 11.0 vs 10.75 ms; power no difference shown (A's repeats
1.35 W apart); 0 dropouts, 0 NPU failures. Limit: PR 14's version has no NPU failure counter, so "0 NPU failures" is
counted for ours only (0 of 3,388 runs). Source: frame-hand-tests `docs/NPU-AB-TEST.md` (branch
`claude/project-thread-r50ksl`).

## Upstream

Upstream is at **v1.3.1** (Dec 26); our branches are on 1.2. The port to 1.3 is not started and is a separate task.
Fork `main` is at the 1.1.x base (95c407a) plus two docs commits (promotion rules). Upstream is 30 commits ahead.
A trial merge of upstream into fork `main` applies without conflicts (checked Dec 26, not pushed).

## Open decisions (Trolli)

1. **Fork `main` and the two docs commits.** Options: (a) merge upstream into `main` with a merge commit (no force
   push, clean today, but `main` never fast-forwards again and every sync is a merge); (b) take the promotion-rules
   file off `main` (the test repo already holds the same document), reset `main` to upstream once with a force push
   from the PC, then every sync fast-forwards and GitHub's "Sync fork" works; (c) rebase the two commits onto upstream
   (also a force push, `main` keeps the docs, but still diverged). Recommended: (b). Fallback if no force push is
   wanted: (a). Nothing is pushed until Trolli decides.
2. Promotion to fork `main` for any feature (stage 3) needs Trolli's go and a worn test of the build that would be merged.
3. Branch deletes (the PC does them): list with head shas in `reviews/2026-12-26/BRANCHES.md` in the project files.

## Next fixed tasks

0. Worn minute on the installed tracker (hands in/out, left, right, both, menu pinch, crossing), then worn C D D C
   (runbook `hand-tests/umeframe-port/NPU-CD-RUNBOOK.md` in the project files; run
   `npu_ab.sh prep --new-backup` first; tools in `bench/npu_ab/`, doc [NPU-AB-TEST](NPU-AB-TEST.md)).
1. After decision 1 and the 1.3 port task: re-open per-feature PRs against the new base, one per feature.
2. Known bugs to fix (Dec 18, base tracker): left hand jumps onto the right hand and glitches (accidental clicks, menu
   closes); pinch with the palm facing down or away still closes the menu.
3. Write the headset test for the menu false-pinch guard into STATUS.
