# State: driver, fork and NPU

Written 2026-12-21 (cloud). Sources: GitHub (DerTrolli/trolli-hand-tracking), project memory `umeframe-port.md`,
`finder-live.md`, the fork threads' messages.

## Layout

Fork of Minty245/UmeFrame. Fork `main` is meant to equal upstream; every feature is a branch with a draft PR;
`trolli/integrated` = upstream plus the branches in `tools/sync/features.txt` ([PROMOTION-RULES](../PROMOTION-RULES.md)).
Nothing is at stage 3 (fork `main`).

## On the headset

| Item | Value | Source |
|---|---|---|
| Build | UmeFrame 1.2 port, fork PR 12 (branch `claude/project-thread-eeztht`, head 9fdda88 = upstream v1.2.0 plus our features), `dev-9fdda88`, fht-trackerd 687ef625e87c1d8c, installed Dec 21 14:32 CET. Not worn-tested yet. | install report (coordinator, Dec 21), `hand-tests/umeframe-port/INSTALL-UMEFRAME-1.2.md` |
| Rollback | `~/backup-before-umeframe12-20261221-1426` holds the 3dc2f97 state (driver, bin, viewer, conf, `driver.txt`; the config tar failed) | install report |
| Before | base `trolli/integrated` 3dc2f97, Dec 20 to Dec 21 | project memory |
| NPU | `umetrack_backbone = cdsp_hmx`; HMX firmware drop-in enabled Dec 19 by Trolli (sudo); only `sudo cdsp_hmx_setup.sh disable` returns stock | `umeframe-port.md` |
| Gaze, touch | in the build, off | STATUS |

## Fork PRs (all draft)

| PR | Feature | Stage | Last headset test |
|---|---|---|---|
| 1 | 3D hands (visual only, on) | 2 | Dec 18 |
| 2 | Guide hands (stacked on 1) | 2 | Dec 19-20 recordings |
| 3 | Menu false-pinch guard (`dashboard_arm_ms` 0 = upstream feel) | 2 | not written down |
| 4 | Hand finder, replace mode | 2 | Dec 19 worn replace test |
| 5 | Upstream sync workflow | 1 | n/a |
| 6, 7 | Gaze select, touch | 2, off | not on the port |
| 9 | Docs: stacked-PR exception, headset test log | docs | n/a |
| 10 | NPU backbone (trial of upstream PR 14) | 2 | Dec 19 A/B |
| 12 | Port of our features to UmeFrame 1.2 (installed Dec 21) | test build | installed, not worn-tested |

NPU A/B/C on UmeFrame 1.2 (Dec 23, worn ABCCBA, 14 windows per arm, on battery): tracker CPU 66 % (1.2 CPU) vs 32 %
(PR 14) vs 28 % (ours) of one core; backend p95 15.5 vs 11.0 vs 10.75 ms; power no difference shown (A's repeats
1.35 W apart); 0 dropouts, 0 NPU failures. Limit: PR 14's version has no NPU failure counter, so "0 NPU failures" is
counted for ours only (0 of 3,388 runs). Source: frame-hand-tests `docs/NPU-AB-TEST.md` (branch
`claude/project-thread-r50ksl`).

## Upstream

UmeFrame watch, Dec 20 08:08 CET: upstream `main` moved 95c407a to d60e63a (only `tools/fht_handview.cpp`); our 3D
hands branch conflicts with it in that file. The fork could not be synced because fork `main` has two docs commits
upstream lacks (promotion rules), so it cannot fast-forward. Latest upstream tag still v1.1.4.

## Open decisions (Trolli)

1. **Fork `main` and the two docs commits**: move them to a branch so `main` can fast-forward to upstream, or allow a
   merge commit. Blocks every upstream sync. Recommended: move the docs to a `trolli/docs` branch; the test repo keeps
   the full promotion rules.
2. Promotion to fork `main` for any feature (stage 3) needs Trolli's go.
3. Two branches can be deleted by Trolli on GitHub (cloud deletes are refused): `claude/project-thread-70r7kh`,
   `trolli/integrated-npu` (list: `umeframe-watch/DELETED-BRANCHES.md`). A check on 2026-12-21 shows both are already
   gone from the remote.

## Next fixed tasks

0. Announced worn minute on the 1.2 port (runbook step 6: hands in/out, left, right, both, menu pinch, crossing).
   The PC has no fht driver, so nothing can be checked on the PC side.

1. After decision 1: sync upstream d60e63a, port the 3D hands branch over the `fht_handview.cpp` conflict, rebuild
   `trolli/integrated`, CI green.
2. Known bugs to fix (Dec 18, base tracker): left hand jumps onto the right hand and glitches (accidental clicks, menu
   closes); pinch with the palm facing down or away still closes the menu.
3. Write the headset test for PR 3 (menu false-pinch) into STATUS.
