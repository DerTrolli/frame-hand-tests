# Trolli Tools: status

Last updated 2026-12-18 (night sweep, offline only; no headset step was run for this update). Each piece's own
status document has the detail; this page is the overview a newcomer reads first.

## What works today

| Piece | State | Tried on a Frame? | Detail |
|---|---|---|---|
| Installer menu (`trolli-tools/`) 0.2.0 | Ready for a fresh headset in code and tests. The public link works only after this is on `main`. | 0.1 yes (Dec 14-15, owner's headset). 0.2.0 not yet. | [README](../trolli-tools/README.md) |
| Frame Cord | Voice, chat, camera, Go Live with hardware encoding. frame.24 and a friend-ready installer are in open pull requests. | Yes, up to frame.23. | [frame-cord STATUS](https://github.com/DerTrolli/frame-cord/blob/main/docs/STATUS.md) |
| 3D hands fix (UmeFrame patch 0005) | Works. | Yes (Dec 15). | [umeframe/README](../umeframe/README.md) |
| Guide hands for recording (patch 0006) | Built, offline render checks pass. | Not yet. | [GHOST-HAND](GHOST-HAND.md) |
| Touch | Beta 6c. Tap and scroll work; window handles answer a pinch only. | Yes, several rounds. | [gaze/STATUS](../gaze/STATUS.md), [touch/README](../touch/README.md) |
| Gaze select | Reader and calibration work (1.2 degrees median after calibration). Aim is under test. | Yes, test builds. | [gaze/STATUS](../gaze/STATUS.md) |
| Eye calibration in the Babble fork | Per-eye gaze and eyelid calibration built. | Device tests 1-4 run. | [Babble fork](https://github.com/DerTrolli/Babble-Frame-Runtime) |
| Hand Recording app | In daily use for our own recordings; named rooms, groups, voice commands. German, game modes, the head-tracking watchdog and ghost hands are merged on this branch. | Yes. | [recorder/handrec/README](../recorder/handrec/README.md) |
| Own hand finder (training, patch 0007) | Trained nightly on our recordings; runs inside the tracker behind an off / shadow / assist switch. | Not yet. | [HANDOFF-hand-finder](HANDOFF-hand-finder.md) |
| Tracking test kit (recorder, bench, scoring) | Works. | Live scoring yes. | [TEST-KIT](TEST-KIT.md) |

## Checks on this branch (cloud, 2026-12-18)

| Suite | Result |
|---|---|
| `bash trolli-tools/tests/run.sh` | 157 passed, 0 failed. shellcheck clean. |
| `pytest gaze train` | 80 passed, 3 skipped, 2 failed: both need PyTorch, which is not installed in the cloud runner (they pass on the training PC). |
| `pytest recorder` | 348 passed, 3 failed: `test_record_command_dry_run`, the game-mode run test and the real-panel self-test need generated picture assets (`assets/title.json` from `make_assets.py`). Same on the recording app's own branch; owner: recording app thread. |
| C++ (UmeFrame patches, gaze, touch) | Not rerun tonight. CI builds them on push (`build-handview`, `build-tracker`). |

## Known gaps before this is handed to a friend

1. **Nothing is on `main` yet.** The install link in the README downloads `main`.
2. **UmeFrame must be installed first** (its own installer; it can build the hand models on the headset, no PC
   needed). Plan to fold it into Trolli Tools as one program: [ONE-PROGRAM-PLAN](ONE-PROGRAM-PLAN.md).
3. **The Trolli Tools tab and Hand Recording kit is not downloadable** (built on the PC, about 50 MB).
4. **The hand driver is built for UmeFrame 1.1.4.** On any other version the installer refuses instead of guessing.
   The full hash of the 1.1.4 original still has to be read off a headset (`known-drivers.txt` has its first 8 digits).
5. **Gaze select needs Babble eye tracking running and a calibration.** The menu now says so; there is no guided
   setup yet.
6. **Privacy clean-up in the recorder sources** (a real first name in example data, a home network address in a help
   text) is with the recording app thread. No recordings, serials or tokens are in the repository.
7. Open review findings per piece: `reviews/2026-12-18/HANDOFF.md` in the project files.

## Open pull requests and how they reach main

See [PACKAGE-PLAN](PACKAGE-PLAN.md), section "Getting to main".

## Headset test log (fork features)

Rule: every headset test of a fork feature is written here ([PROMOTION-RULES](PROMOTION-RULES.md)). Newest first.

| Date | Build | What was tested | Result |
|---|---|---|---|
| 2026-12-18 | `trolli/integrated` dev-cf3b68f (driver, trackerd, viewer; finder in assist) | Install on the Frame, then ghost-hand demo | Installed 22:15 CET, ghost demo OK. Follow-up: anchor from level head, pitch removed (ghost thread). |
| 2026-12-18 | Finder shadow test | Finder in shadow mode during a run | Done; report: `hand-tests/finder-live/SHADOW-TEST-DEC18.md` in the project files. |
| 2026-12-18 | Fork PR 1 viewer on older driver | 3D hands, `hand_model = glove`, palm to palm, folded, interlocked | Hands hide each other as 3D models; tracking unchanged. |

Not yet recorded (add when tested): menu false-pinch (PR 3), gaze select (PR 6), touch (PR 7) on the integrated build.
