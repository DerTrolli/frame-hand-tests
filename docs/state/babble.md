# State: Babble fork (eye calibration)

Written 2026-12-21, updated 2026-12-26 (cloud). Sources: DerTrolli/Babble-Frame-Runtime (PRs, `main`), project memory `babble-fork.md`.

## What it is

Our public fork of Project Babble's Babble Frame Runtime (GPL-3.0) with an optional Calibration page: guided eyelid
calibration (relaxed, wide, closed) and a pupil squint guard. The per-eye gaze calibration (13 dots) was built, but
Trolli decided on Dec 24 to remove it from use: a fitted correction shifted gaze about 10 and 6 degrees to the left
(measured Dec 24), so `gaze::kCalibrationApplies` is false and the Gaze row is hidden. Eyelids are kept. Off by default.

## State

| Item | State | Source |
|---|---|---|
| Fork `main` | Equals upstream V1.4-Release-2 (4c9d94b, checked Dec 26 on the fork; upstream not read). README is upstream's; no fork notice on `main`. | GitHub |
| PR 1 | Calibration, pupil guard and eye capture socket, branch `claude/project-thread-voxoup`, head 365f04d (Dec 26). Draft, **in use**: published and installed, the thread that owns it keeps changing it. CI builds and tests on each push; `fork-dev` is published only by a manual workflow run. | GitHub |
| PR 2, PR 3 | Fork STATUS/DECISIONS, calibration review, third-party notices (stacked on PR 1). Drafts since Dec 17-18. They still describe the removed gaze calibration: rewrite them after PR 1 settles, then merge or close. | GitHub |
| Headset | `fork-dev` dev 365f04d installed Dec 26 12:16 CET (device-test-7 part A, unworn checks passed); worn checks (part B) open. Earlier builds installed Dec 25: 974b619 (gaze correction removed), eb461de (worn check passed, 15.0 eye frames/s for 51 s). Way back: `~/babble-fork/prev-12261215`. | project notes, `babble-fork/device-test-7.md` |
| CI | Builds on ubuntu-24.04-arm, publishes a `fork-dev` prerelease; weekly upstream-sync workflow (runs only from `main`). | `babble-fork.md` |

The fork thread works on it daily since Dec 22 (eye expressions, pupil guard).

## Open decisions (Trolli)

1. Keep the fork (merge PRs 1-3 to its `main`), or offer the eyelid calibration upstream to Project Babble and drop the fork. Not before the worn check of dev 365f04d.
2. Licence of the four models and the VRCFaceTracking module zip is not stated upstream; ask Project Babble before
   advertising the fork ([DECISIONS](../DECISIONS.md) open item 6).

## Next fixed tasks (when un-parked)

1. Worn check of dev 365f04d (part B), then rewrite PRs 2 and 3 for the eyelid-only feature.
2. Rebase PR 1 onto current upstream `main` (upstream still V1.4-Release-2 on Dec 24); CI green; then Trolli's decision 1.
