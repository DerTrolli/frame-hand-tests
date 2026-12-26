# Trolli Tools: status

Last updated 2026-12-26 (repository cleanup, cloud, no device access; headset rows are the coordinator's reports, not read from the Frame). This page is the overview a newcomer reads first.
Each area has a state doc in [docs/state](state/README.md) with sources, open decisions and the next fixed tasks.
How work is planned and checked: [GUIDEBOOK](GUIDEBOOK.md). Fork features and headset tests are listed here as
[PROMOTION-RULES](PROMOTION-RULES.md) asks (same state as the fork pull requests).

## On the headset (state as reported Dec 21 to Dec 26; nothing of it worn-tested yet unless a row says so)

| Piece | Build | Source |
|---|---|---|
| Hand tracking | Tracker replaced Dec 25 about 00:40 CET by fork PR 13 `dev-17234ee` (fht-trackerd 42e4c3c5251ba767, Release run 51643672064). Driver `dev-9fdda88` (PR 12), config and model unchanged; NPU backbone `cdsp_hmx`, finder replace + always on. Unworn checks passed (NPU 295 runs, 0 failed; fallback tests passed); **worn run still open**. | [state/driver-fork-npu](state/driver-fork-npu.md) |
| Finder model | r4_third_s1 (sha256 ae8b1171..., threshold 0.40) | install report; bench in [state/hand-finder](state/hand-finder.md) |
| Hand Recording | App kit c74aa51 (Dec 23, new training takes thinned to every 3rd frame and compressed). Project notes also record later kits (be59881, 232d561) built Dec 23 and the app stopped that evening: which kit runs now is **not verified**. | coordinator Dec 26; [state/recording-app](state/recording-app.md) |
| Eye recording test | Eye test version 5436284 runs unpackaged from `~/eyes-test` (PR 56, do not merge). Its screen check still fails; a fix is coming. | coordinator Dec 26 |
| Babble fork | `fork-dev` dev 365f04d installed Dec 26 12:16 CET (gaze correction removed Dec 24, eyelids kept, pupil guard v2). Worn check open. | [state/babble](state/babble.md) |
| Frame Cord | frame.23 last confirmed here; frame.24 released Dec 20. Newer state lives in the Frame Cord repository. | [state/frame-cord](state/frame-cord.md) |

Rollback points on the Frame: `~/.local/share/frame-hand-tracking/bin/fht-trackerd.before-pr13` (tracker),
`~/backup-before-umeframe12-20261221-1426` (driver, bin, viewer, conf; the config tar in that step failed),
`handrec.before-mon21` and `*.before-dec23` (app), `finder.onnx.shards2` (model), `~/babble-fork/prev-12261215`
(Babble, the build before 365f04d).
Sources: coordinator reports, runbooks `hand-tests/umeframe-port/INSTALL-UMEFRAME-1.2.md` and `NPU-CD-RUNBOOK.md`.

## Versions

| Piece | Version | Where it is |
|---|---|---|
| Trolli Tools installer menu | 0.2.0 (`trolli-tools/VERSION`) | `main` of this repository |
| Hand Recording (Trolli Tools tab) | 0.4.1; the installed app and all newer work live on the app branch (PR 28, with the eye test on top in PR 56); `main` holds the Dec 18 state | app branch |
| Gaze tools | 0.6.0 (`gaze/VERSION`) | `main`; the headset uses the fork port instead |
| Hand tracking (our UmeFrame fork) | UmeFrame 1.2 port, fork PR 12 (driver dev-9fdda88) plus PR 13 tracker dev-17234ee (on the headset since Dec 25). Upstream is at v1.3.1; the port to 1.3 has not started. | [trolli-hand-tracking](https://github.com/DerTrolli/trolli-hand-tracking) |
| Frame Cord | frame.24 released Dec 20; frame.25 in PR 4 | [frame-cord](https://github.com/DerTrolli/frame-cord) |
| Eye and eyelid calibration (Babble fork) | pull requests 1 to 3, not merged; dev 365f04d installed Dec 26 | [Babble-Frame-Runtime](https://github.com/DerTrolli/Babble-Frame-Runtime) |

## What works today

| Piece | State | Tried on a Frame? | Detail |
|---|---|---|---|
| Installer menu (`trolli-tools/`) 0.2.0 | Ready for a fresh headset in code and tests. The public link works only after this is on `main`. | 0.1 yes (Dec 14-15, owner's headset). 0.2.0 not yet. | [README](../trolli-tools/README.md) |
| Frame Cord | Voice, chat, camera, Go Live with hardware encoding. frame.24 (clean quit) released Dec 20; frame.25 (friend-ready installer) is in PR 4. | Yes, up to frame.23. | [frame-cord STATUS](https://github.com/DerTrolli/frame-cord/blob/main/docs/STATUS.md) |
| 3D hands fix | Works. Now fork PR 1, part of the integrated build. | Yes (Dec 15, and in the integrated build since Dec 18). | [Fork features](#fork-features-hand-tracking) |
| Guide hands (fork PR 2) | In daily use in Hand Recording (anatomy pass Dec 19, fast-move loops in app update 7). | Yes (demo Dec 18, recordings Dec 19). | [GHOST-HAND](GHOST-HAND.md) |
| Touch (fork PR 7) | Beta 6c behaviour ported to the fork; off by default in the integrated build. | Old beta yes; the port not yet. | [gaze/STATUS](../gaze/STATUS.md), [touch/README](../touch/README.md) |
| Gaze select (fork PR 6) | Reader and calibration work (1.2° median after calibration). Ported to the fork; off by default. | Old test builds yes; the port not yet. | [gaze/STATUS](../gaze/STATUS.md) |
| Eye calibration in the Babble fork | Per-eye gaze and eyelid calibration built. | Device tests 1-3 run (Dec 14); no record of test 4 was found. | [Babble fork](https://github.com/DerTrolli/Babble-Frame-Runtime) |
| Hand Recording app | In daily use for our own recordings: named rooms, groups in three families, voice commands, German, game modes, head-tracking watchdog, guide hands, live hand check, test-set mode, guided free play. | Yes (app 09f51c7 since Dec 20). | [recorder/handrec/README](../recorder/handrec/README.md) |
| Hand finder (fork PR 4) | Trained on our recordings; runs inside the tracker behind an off / shadow / assist / replace switch. Model r3_full_shards2 active in replace mode (Dec 19); always on since the Dec 20 base build. | Yes (shadow Dec 18, replace Dec 19). | [FINDER-LIVE](FINDER-LIVE.md) |
| Tracking test kit (recorder, bench, scoring) | Works. | Live scoring yes. | [TEST-KIT](TEST-KIT.md) |

## Checks (cloud, 2026-12-19)

| Suite | Result |
|---|---|
| `bash trolli-tools/tests/run.sh` | 171 passed, 0 failed. |
| `bash touch/device/test_install.sh` | 48 passed, 0 failed. |
| `pytest gaze` | 47 passed. |
| `pytest recorder/handrec` | 187 passed, 3 failed: they need the generated pictures (`assets/title.json`, `card_meta.json` from `make_assets.py`), which are built on the PC. |
| `pytest train` | Several tests need PyTorch, numpy or OpenCV, which the cloud runner lacks; they run on the training PC. |
| C++ (fork features) | Built and tested by the fork's CI on `trolli/integrated` (all four workflows green for 3dc2f97). |

## Known gaps before this is handed to a friend

1. **Release channel.** Everything is on `main` since Dec 18 and the menu follows `main` on every start; a `stable` channel is an open decision ([DECISIONS](DECISIONS.md)).
2. **UmeFrame must be installed first** (its own installer; it can build the hand models on the headset, no PC
   needed). Plan to fold it into Trolli Tools as one program: [ONE-PROGRAM-PLAN](ONE-PROGRAM-PLAN.md).
3. **The Trolli Tools tab and Hand Recording kit is not downloadable** (built on the PC, about 50 MB).
4. **The hand driver is built for UmeFrame 1.1.4.** On any other version the installer refuses instead of guessing.
   The full hash of the 1.1.4 original still has to be read off a headset (`known-drivers.txt` has its first 8 digits).
5. **Gaze select needs Babble eye tracking running and a calibration.** The menu now says so; there is no guided
   setup yet.
6. **Hand tracking for friends.** The menu still shows Hand tracking as "soon": our fork is in headset testing as
   `trolli/integrated`, and nothing of it is on the fork's `main` (promotion stage 3 needs Trolli's go).
7. Open review findings per piece: the Dec 18 bug review and the Dec 19 consistency review (project files, `reviews/`).

## Fork features (hand tracking)

Fork = [DerTrolli/trolli-hand-tracking](https://github.com/DerTrolli/trolli-hand-tracking). Stages as in
[PROMOTION-RULES](PROMOTION-RULES.md): 1 = draft PR, 2 = in `trolli/integrated`, 3 = merged to fork `main`.
Nothing is at stage 3. Since Dec 21 the headset runs the 1.2 port (PR 12, then PR 13) instead of `trolli/integrated`,
which is still on UmeFrame 1.1.x and is not rebuilt. The per-feature PRs 1 to 4, 6, 7 and 10 were closed on Dec 26
as carried by PR 12; their branches stay as the source for the port to 1.3 ([DECISIONS](DECISIONS.md)).

| Feature | Fork PR (state) | Switch (default) | Last headset test |
|---|---|---|---|
| All seven features on UmeFrame 1.2 | [12](https://github.com/DerTrolli/trolli-hand-tracking/pull/12) open, draft | see rows below | installed Dec 21, not worn-tested |
| NPU: upstream PR 14 slot mask and fallback | [13](https://github.com/DerTrolli/trolli-hand-tracking/pull/13) open, stacked on 12 | `umetrack_backbone` | installed Dec 25 (unworn checks); worn C D D C not done |
| Build output removed from the PR 12 branch | [14](https://github.com/DerTrolli/trolli-hand-tracking/pull/14) open | n/a | n/a |
| 3D hands fix | 1, closed (in 12) | `hand_model_merge` (on, visual only) | Dec 18, integrated build |
| Guide hands | 2, closed (in 12) | set by Hand Recording per packet (off) | Dec 19, recordings |
| Menu false-pinch guard | 3, closed (in 12) | `dashboard_arm_ms` (0 = upstream feel) | not written down |
| Hand finder | 4, closed (in 12) | `trolli_finder` (off; the headset config has it on, replace + always) | Dec 19, replace mode |
| Gaze select | 6, closed (in 12) | `gaze_aim` (off) | not on the port |
| Touch | 7, closed (in 12) | `touch` (off) | not on the port |
| NPU backbone, trial of upstream PR 14 | 10, closed (replaced by 13) | `umetrack_backbone` | Dec 19 A/B; Dec 23 ABCCBA |
| Upstream sync workflow | [5](https://github.com/DerTrolli/trolli-hand-tracking/pull/5) open | runs daily once merged | n/a |

Note: `hand_model_merge` defaults to on in the 3D hands feature. That is allowed: it is visual only (promotion rule 2,
Trolli Dec 19); functional features default off.

## Headset test log (fork features)

Every headset test of a fork feature is written here. Newest first.

| Date | Build | What was tested | Result |
|---|---|---|---|
| 2026-12-26 12:16 CET | Babble `fork-dev` dev 365f04d | Install with unworn checks (device-test-7 part A) | Installed. Worn checks (part B) open. |
| 2026-12-25 about 00:40 CET | Tracker dev-17234ee (fork PR 13) | Unworn: NPU load and run fallbacks, install | Passed (30 sets/s kept on `ncnn_fp16` in both fallbacks, no restart; NPU 295 runs, 0 failed). Worn C D D C not done. |
| 2026-12-23 17:33-17:42 CET | UmeFrame 1.2 arms A (CPU), B (upstream PR 14), C (ours) | NPU A/B/C worn, ABCCBA | Tracker CPU 66 / 32 / 28 % of one core, p95 15.5 / 11.0 / 10.75 ms, 0 dropouts; power not settled. See [state/driver-fork-npu](state/driver-fork-npu.md). |
| 2026-12-23 18:08 CET | App kit c74aa51 | First worn group with thinned recording | Thinning passed (about a third of frames kept); compression after set-down failed because the headset slept. Later kits were built; see [state/recording-app](state/recording-app.md). |
| 2026-12-21 14:32 CET | UmeFrame 1.2 port dev-9fdda88 + app kit b01a7df + model r4_third_s1 | Install with unworn checks | Installed. No worn test yet (announced worn minute and the finder replace test are next). |
| 2026-12-20 afternoon | Base `trolli/integrated` 3dc2f97 (NPU on, finder always on) + Hand Recording 4c389e1, later 09f51c7 | Install, then the day's recordings (test room and living room) | Installed; no separate feature test was written down. |
| 2026-12-19 eve | NPU test layer (`trolli/integrated-npu` 9555db5) | NPU backbone A/B, worn | Trolli chose NPU on for daily use. New base 3dc2f97 (integrated + NPU + finder `--always`) built, waits for the headset. |
| 2026-12-19 17:08 CET | `trolli/integrated` 23fb7fa + Hand Recording update 6 | Finder replace mode, worn, model r3_full_shards2 vs r3_all | 68 own-hand finds vs 43, fewer false boxes, 0 false hands; side views still weak. |
| 2026-12-19 13:01 CET | `trolli/integrated` dev-fcf7cda (gaze and touch off) + Hand Recording update 5 | Install, then normal use | No hands for about 1 h after install; offline analysis points to backlight from the window, not a stuck tracker. |
| 2026-12-18 22:15 CET | `trolli/integrated` dev-cf3b68f (finder in assist) | Install, then guide-hands demo | Demo OK. Follow-up: anchor from a level head (done in PR 33). |
| 2026-12-18 19:00 CET | Finder shadow test (patches 0001-0007 build) | Finder watching only, during a run | Found the left hand MediaPipe never confirmed; 11.5 ms per search. |
| 2026-12-18 | Fork PR 1 viewer on the older driver | 3D hands: palm to palm, folded, interlocked | Hands hide each other as 3D models; tracking unchanged. |

Not yet recorded: menu false-pinch (PR 3), gaze select (PR 6) and touch (PR 7) on the integrated build.

## Open pull requests (2026-12-26)

This repository, all drafts: 28 (app branch; 56 eye test is stacked on it, 48 live hardware encode app side as well),
32 (training chain), 39 and 47 (hardware encoder, parked until the worn tests), 42 and 43 (game scoring 2, waits for
Trolli's review), 55 (shrink recordings), 56 (eye test, in use, do not merge). Fork: 5 (sync workflow), 12 and 13 (the
1.2 port, installed), 14 (removes committed build output). Babble fork: 1 (published and installed, in use), 2 and 3
(docs waiting for PR 1). Frame Cord: see its own repository.
Merged to `main` on Dec 26: 50, 41, 52, 54, 45, 53. Closed on Dec 26 as superseded: 35, 51, 37 (replaced by a copy
without a LAN address). Owner and next step of each: [docs/state](state/README.md).
