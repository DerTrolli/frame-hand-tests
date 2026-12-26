# State: Babble fork (eye calibration)

Written 2026-12-21 (cloud). Sources: DerTrolli/Babble-Frame-Runtime (PRs, `main`), project memory `babble-fork.md`.

## What it is

Our public fork of Project Babble's Babble Frame Runtime (GPL-3.0) with an optional Calibration page: per-eye gaze
(13 dots, per-eye offset or affine) and guided eyelid calibration (relaxed, wide, closed). Off by default.

## State

| Item | State | Source |
|---|---|---|
| Fork `main` | Equals upstream (latest: "Default mono face calibration to raw and fix auto calibration snapping"). README is upstream's; no fork notice on `main`. | GitHub |
| PR 1 | Calibration feature, branch `claude/project-thread-voxoup`, head 7851721 (Dec 14). Draft. | GitHub |
| PR 2, PR 3 | Fork STATUS/DECISIONS, calibration review, third-party notices (stacked on PR 1). Drafts since Dec 17-18. | GitHub |
| Headset | Device tests 1-3 done Dec 14 (calibration works; countdown flicker in test 3). Test 4 (build 7851721, flicker fix) was prepared for a combined update. Whether test 4 was installed and run: **not verified**. | `babble-fork.md`, `babble-fork/device-test-4.md` |
| CI | Builds on ubuntu-24.04-arm, publishes a `fork-dev` prerelease; weekly upstream-sync workflow (runs only from `main`). | `babble-fork.md` |

No thread has worked on it since Dec 18. Parked.

## Open decisions (Trolli)

1. Keep the fork (merge PRs 1-3 to its `main`), or offer the calibration upstream to Project Babble and drop the fork.
2. Licence of the four models and the VRCFaceTracking module zip is not stated upstream; ask Project Babble before
   advertising the fork ([DECISIONS](../DECISIONS.md) open item 6).

## Next fixed tasks (when un-parked)

1. Read on the headset which Babble build runs (version in its log) and write it here.
2. Rebase PR 1 onto current upstream `main`; CI green; then Trolli's decision 1.
