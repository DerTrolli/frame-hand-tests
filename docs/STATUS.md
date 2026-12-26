# Trolli Tools: status

Last updated 2026-12-21 (realignment pass, cloud, no device access). This page is the overview a newcomer reads first.
Each area has a state doc in [docs/state](state/README.md) with sources, open decisions and the next fixed tasks.
How work is planned and checked: [GUIDEBOOK](GUIDEBOOK.md). Fork features and headset tests are listed here as
[PROMOTION-RULES](PROMOTION-RULES.md) asks (same state as the fork pull requests).

## On the headset (installed 2026-12-21 14:32 CET, none of it worn-tested yet)

| Piece | Build | Source |
|---|---|---|
| Hand tracking | UmeFrame 1.2 port, fork PR 12 `dev-9fdda88` (fht-trackerd 687ef625e87c1d8c), NPU backbone `cdsp_hmx`, finder replace + always on | install report |
| Finder model | r4_third_s1 (sha256 ae8b1171..., threshold 0.40) | install report; bench in [state/hand-finder](state/hand-finder.md) |
| Hand Recording | app kit b01a7df (kit sha256 93701d8a...), new "Still open" screen, consent still v4 | install report |
| Frame Cord | frame.23 last confirmed; frame.24 released Dec 20 and installs on the next app start | [state/frame-cord](state/frame-cord.md) |

Rollback points on the Frame: `~/backup-before-umeframe12-20261221-1426` (driver, bin, viewer, `handtracking.conf` and
`driver.txt`; the config tar in that step failed), `handrec.before-mon21` (app), `finder.onnx.shards2` (model).
Sources: install report (coordinator, Dec 21) and runbooks `hand-tests/handrec/INSTALL-MON-DEC21.md` sections 0 and 8, `hand-tests/umeframe-port/INSTALL-UMEFRAME-1.2.md`.

## Versions

| Piece | Version | Where it is |
|---|---|---|
| Trolli Tools installer menu | 0.2.0 (`trolli-tools/VERSION`) | `main` of this repository |
| Hand Recording (Trolli Tools tab) | 0.4.1; the installed app 09f51c7 and newer work live on the app branch (PR 28, 48 commits ahead of `main`) | app branch |
| Gaze tools | 0.6.0 (`gaze/VERSION`) | `main`; the headset uses the fork port instead |
| Hand tracking (our UmeFrame fork) | UmeFrame 1.2 port, fork PR 12 dev-9fdda88 (on the headset since Dec 21) | [trolli-hand-tracking](https://github.com/DerTrolli/trolli-hand-tracking) |
| Frame Cord | frame.24 released Dec 20; frame.25 in PR 4 | [frame-cord](https://github.com/DerTrolli/frame-cord) |
| Eye calibration (Babble fork) | pull requests 1 to 3, not merged | [Babble-Frame-Runtime](https://github.com/DerTrolli/Babble-Frame-Runtime) |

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
Nothing is at stage 3.

| Feature | Fork PR | Stage | Switch (default) | Last headset test |
|---|---|---|---|---|
| 3D hands fix | [1](https://github.com/DerTrolli/trolli-hand-tracking/pull/1) | 2 | `hand_model_merge` (on, visual only) | Dec 18, integrated build |
| Guide hands | [2](https://github.com/DerTrolli/trolli-hand-tracking/pull/2), stacked on 1 | 2 | set by Hand Recording per packet (off) | Dec 19, recordings |
| Menu false-pinch guard | [3](https://github.com/DerTrolli/trolli-hand-tracking/pull/3) | 2 | `dashboard_arm_ms` (0 = upstream feel) | Not written down yet |
| Hand finder | [4](https://github.com/DerTrolli/trolli-hand-tracking/pull/4) | 2 | `trolli_finder` (off) | Dec 19, replace mode |
| Upstream sync workflow | [5](https://github.com/DerTrolli/trolli-hand-tracking/pull/5) | 1 | runs daily once merged | n/a |
| Gaze select | [6](https://github.com/DerTrolli/trolli-hand-tracking/pull/6) | 2 | `gaze_aim` (off) | Not yet on the port |
| Touch | [7](https://github.com/DerTrolli/trolli-hand-tracking/pull/7), stacked on 6 | 2 | `touch` (off) | Not yet on the port |
| NPU backbone (trial of upstream PR 14) | [10](https://github.com/DerTrolli/trolli-hand-tracking/pull/10) | 2 | `umetrack_backbone` (`ncnn_int8` = CPU) | Dec 19, A/B; left on by Trolli's choice |

Note: `hand_model_merge` defaults to on in fork PR 1. That is allowed: it is visual only (promotion rule 2, Trolli
Dec 19); functional features default off.

## Headset test log (fork features)

Every headset test of a fork feature is written here. Newest first.

| Date | Build | What was tested | Result |
|---|---|---|---|
| 2026-12-21 14:32 CET | UmeFrame 1.2 port dev-9fdda88 + app kit b01a7df + model r4_third_s1 | Install with unworn checks | Installed. No worn test yet (announced worn minute and the finder replace test are next). |
| 2026-12-20 afternoon | Base `trolli/integrated` 3dc2f97 (NPU on, finder always on) + Hand Recording 4c389e1, later 09f51c7 | Install, then the day's recordings (test room and living room) | Installed; no separate feature test was written down. |
| 2026-12-19 eve | NPU test layer (`trolli/integrated-npu` 9555db5) | NPU backbone A/B, worn | Trolli chose NPU on for daily use. New base 3dc2f97 (integrated + NPU + finder `--always`) built, waits for the headset. |
| 2026-12-19 17:08 CET | `trolli/integrated` 23fb7fa + Hand Recording update 6 | Finder replace mode, worn, model r3_full_shards2 vs r3_all | 68 own-hand finds vs 43, fewer false boxes, 0 false hands; side views still weak. |
| 2026-12-19 13:01 CET | `trolli/integrated` dev-fcf7cda (gaze and touch off) + Hand Recording update 5 | Install, then normal use | No hands for about 1 h after install; offline analysis points to backlight from the window, not a stuck tracker. |
| 2026-12-18 22:15 CET | `trolli/integrated` dev-cf3b68f (finder in assist) | Install, then guide-hands demo | Demo OK. Follow-up: anchor from a level head (done in PR 33). |
| 2026-12-18 19:00 CET | Finder shadow test (patches 0001-0007 build) | Finder watching only, during a run | Found the left hand MediaPipe never confirmed; 11.5 ms per search. |
| 2026-12-18 | Fork PR 1 viewer on the older driver | 3D hands: palm to palm, folded, interlocked | Hands hide each other as 3D models; tracking unchanged. |

Not yet recorded: menu false-pinch (PR 3), gaze select (PR 6) and touch (PR 7) on the integrated build.

## Open pull requests (2026-12-21)

This repository (all drafts unless noted): 28 (app branch), 51 (Monday update kit, installed Dec 21), 32 (training chain), 35 (docs), 37 (finder compare), 39 (hardware
encoder), 41 (explainer), 42 and 43 (game scoring), 45 (finger teacher), 47 and 48 (live hardware encode, test
branches), 49 (menu redesign). Fork: 1 to 7, 9, 10, 12 (UmeFrame 1.2 port, installed Dec 21). Frame Cord: 4. Babble fork: 1 to 3. Owner and next step of each:
[docs/state](state/README.md).
