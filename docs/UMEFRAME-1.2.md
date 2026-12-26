# UmeFrame 1.2 and our fork work (Dec 21)

Status: ported and built, **not run on any device**, "better than ours" **not verified yet** (see section 3).
Fork branch: `claude/project-thread-eeztht` in DerTrolli/trolli-hand-tracking (upstream v1.2.0 = 6d71622, our six
feature branches and the NPU backbone merged on top, plus fork main's two docs commits). Rules:
[PROMOTION-RULES.md](PROMOTION-RULES.md), [STATUS.md](STATUS.md).

## 1. What 1.2 changed (read from the code at v1.2.0, `git diff 95c407a..6d71622`)

| Area | Change | Source |
|---|---|---|
| Packets | Compact **v5**, 1400 bytes (v3 was 930). Same hand layout, then 10 reserved bytes, the sender's clock and one optional motion sample per hand (root, velocity, angular velocity, joint rates, time to limit). Frame and PC must run the same packet version; the PC's hello now carries its version and the settings page says when they differ. | `include/fht/protocol.h`, `src/output/packet.cpp`, commit 5c7e33f |
| Motion | The tracker filters wrist motion and joint angles at camera rate (VR preset below 40 Hz, FMM above), sends samples; **both drivers rebuild the hand at display time** (clock estimate from packet timestamps, plus one display interval and vsync-to-photons). One setting, `prediction_strength_pct` (default 50, per machine). The velocity given to SteamVR is the shown wrist's own motion, smoothed (50 ms), capped. | `src/output/hand_reconstructor.*`, `src/backends/umetrack/hand_motion_filter.*`, `docs/STEAMVR_DRIVER.md` |
| Removed | Standalone MediaPipe tracking (MediaPipe stays as hand finder), EMM look-ahead, firmware extraction, `interp_*` settings, `smooth`/`meta_filter_preset`/`aim_filter`, `send_room_space` (always room space), `synthetic` backend choice (kept as `--backend synthetic` test source). | commits c8d0086, a6c207b, d61b00f |
| Device pose | Wrist bone is the origin, the Index offset goes in `driverFromHead` (fixes wrist "swinging" over Link); left-hand nudge mirrored properly. | 4ed3d64, da12f1a, 0723cbb |
| Hand view | Each hand's overlay is attached to its device (about half a watt back at 144 Hz, upstream's own measurement). | d60e63a |
| Gestures | Dashboard pinch default is instant (`dashboard_hold_ms = 0`), room-view input gate off by default. | config diff |
| Settings page | New "UmeFrame" page in SteamVR Settings (Tracking, Hand model, Gestures tabs); "Fast hands" is now "Tracking frequency". | README, `drivers/steamvr/dashboard_settings.cpp` |
| Tests | `tests/test_main.cpp` grew by about 440 lines: reconstructor (lag at 0/50/100 %, even steps, restarts, old samples refused) and motion filter (still hand, speed caps, jitter, gaps). | commit 79af2a2 |

Our default menu behaviour already matches: Trolli chose the instant dashboard pinch on Dec 18, upstream now ships it.

## 2. What we ported (all seven pieces build on 1.2)

| Piece | Result | Notes |
|---|---|---|
| 0004 menu false-pinch | merged clean | Flip guard stays; `fht_tests` pass. |
| NPU backbone (PR 14) | merged clean | Builds, `fht_hmx_bench` builds. **Not run** (needs the Frame's CDSP). |
| 3D hands (PR 1) | conflict in `fht_handview.cpp`, solved | Upstream now attaches each overlay to its hand's device. A single hand's picture does that; the **merged two-hand picture is placed absolute** (it has no single device). The "still, keep last picture" path no longer re-places an attached picture. |
| Guide hands (PR 2) | merged after PR 1 | HandPacket unchanged except a comment. |
| Hand finder 0007 (PR 4) | two script conflicts, solved | `fht_backend_offline` no longer exists upstream, dropped from the install and bundle lists. The search hook in `mediapipe_backend.cpp` applied untouched (upstream's change there is only the idle pacing, which moved into UmeTrack). |
| Gaze select (PR 6) | redone | The old hunks sat in code 1.2 deleted (interpolation and velocity). The gaze laser now replaces `aim` right after the display-time aim, and zeroes velocity and `poseTimeOffset` after the new smoothed-velocity block. |
| Touch (PR 7) | redone | Same: `update_touch` runs after the display-time aim; the laser-parking and velocity zeroing hang on the new velocity block. The old one-euro helpers (`smooth_meta`, `smooth_aim`, `rebuild_chains`) were upstream's removed code and are not carried. |
| Recorder (test repo) | `fht_wire.py` reads v5 (keeps v2/v3); `record_poses.py` no longer treats packet flag bit 2 as look-ahead on v5; new fixtures from 1.2's own encoder (`recorder/tests/fixtures_v5.bin`, built with `gen_fixtures.cpp -DFHT_PACKET_V5`). |
| Replay bench (test repo) | `bench/fht_replay.cpp` ported to `make_tracker()` + `select_tracking_model()` | Builds against the ported fork. Bench pins UmeFrame in `tools/setup_bench.sh` (still the Dec 11 commit): to run it on 1.2 point `UME_SRC` at the fork branch. |

## 3. Is 1.2 better than ours? What is verified

Verified (this thread, Linux x64, no headset, no GPU):

- fork branch builds: `fht-trackerd`, `fht_tests`, `fht_finder_*`, `fht_findcheck`, `fht_hmx_bench`, `fht_handview`, `driver_fht` (with gaze and touch).
- `fht_tests` (includes 1.2's reconstructor and motion filter tests) pass; finder tests and the finder tool tests pass (17 Python tests); hand view merge check, render check and guide check pass on a software GPU; gaze (hit, lesson) and touch (geometry, logic, 4617 checks) native tests pass.
- Recorder: 36 tests pass with v5 fixtures made by 1.2's encoder.
- Replay bench builds against the ported fork; its fake-session test with the UmeTrack model could not run here (no model files in the cloud).

Not verified yet (needs the PC or the headset):

- Whether 1.2's display-time reconstruction and prediction feel better than 1.1.4 plus our interpolation. Upstream's tests show the code behaves as designed (lag at 0/50/100 %, prediction stops 100 ms past the last sample); that is not a felt-latency or jitter measurement, and I have not found one in upstream's text. A replay cannot show it either: the bench runs without head poses (`head_valid = false`), so the room-space motion filter and upsampling are not exercised by it.
- Whether tracking itself (dropouts, side, held-pose jitter) changed: needs `fht_replay` on the PC's recordings, 1.2 build against the old build, same sessions, same models.
- Whether our NPU, finder, gaze and touch behave on 1.2 on the Frame.
- Frame and PC must update together (packet version); old PC drivers get no hands over Steam Link.

Sensible next steps, in order: (1) PC replay of the same sessions through the old bench and the 1.2 bench (tracking part); (2) one combined headset update of the 1.2 integrated build with all features off, then an A/B of hand motion with `prediction_strength_pct` 0, 50 and 100 (with Trolli's go, one announced test); (3) switch features on one at a time.

## 4. Decisions needed

- Fork main cannot fast-forward to 1.2 (two docs commits). This branch merged fork main in, so a PR to main works; whether main should take the upstream 1.2 now is Trolli's call.
- The ported features are stacked on one branch. Per PROMOTION-RULES each feature should be its own draft branch based on the new upstream; splitting is mechanical and can be done once Trolli agrees to the branch names.

## 5. Upstream PR 19 (overlapping hands with depth) and stacked branches (Dec 22)
- Upstream PR 19 = fork branch `claude/project-thread-6y1xwi`. Rebased onto v1.2.0 and force-pushed twice; head now **d3ab97c** (2 commits; no CI workflow, no `hand_model_merge` setting, as upstream's CONTRIBUTING asks). Earlier heads: 5ebc255 (rebased with workflow and setting), dd26693 (merge version), 5aa5fbe (before 1.2); backup branch `claude/pr19-backup-dd26693`. Drafts of the PR comment and description: `/mnt/project-files/hand-tests/upstream-pr19/PR19-DRAFTS.md` (not posted).
- `claude/port-0006-guide-hands` (fork PR 2) was built on 5aa5fbe and needs a rebase onto d3ab97c (conflicts in `tools/fht_handview.cpp` expected). Not done.
- The Hand view workflow now lives only on `claude/project-thread-eeztht` (fork PR 12). The fork's `tools/sync/features.txt` still names 6y1xwi, so `trolli/integrated` builds from there will lack that CI until the sync uses the eeztht branch or the workflow is re-added in a fork-only branch.
- Also: `hand_model_merge` no longer exists on the PR 19 branch; the combined fork build (PR 12, installed on the Frame) still has it.
