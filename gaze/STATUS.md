# Gaze, touch and Trolli Tools tab: status and decisions

Last reviewed: 2026-12-17 on the branch of draft PR 3 (gaze and touch together). Offline checks that day: `python3 -m pytest gaze` 45 passed, 1 skipped (needs a real driver); C++ tests `gaze_ray`, `gaze_hit`, `lesson` and `touch_logic` (4617 checks), `touch_geom` (34 tests), `touchcal` (1029 checks) all pass.

## State
| Piece | State |
| --- | --- |
| Eye tracker reader (`eyemmap.py`), probe | Works on the Frame: about 15 Hz, about 18 ms latency, both eyes tracked, layout shift 5 (SteamOS 0.4 layout on 0.5.11). |
| Dot calibration (`gazecal.py`, `gazefit.py`) | Works on the Frame: raw median error 2.3 degrees, 1.24 after the saved calibration (max 3.34). Calibrates Gaze select only since Dec 19; Babble's own Eye calibration page (Babble fork) owns Babble's settings. `--clear-babble` removes offsets older versions wrote. |
| Gaze aim (driver patch, `gazed.py`, `gazehit`) | Built and tried in test builds (v4: middle-pinch nudge and lessons). Under test, not final. |
| Touch (driver patch, `touchd`) | Tried on the headset up to beta 6c (rounds A, K, B). Beta 4 "worked a lot better"; 6b and 6c fix window resize and handle problems. Still beta. |
| Trolli Tools tab (mode buttons) | Built. Colours, type and radii now follow the style sheet (this PR); layout is not yet the full style sheet (tile label sizes 46/28 px differ from `btn` 30/22). |

## Known problems
- SteamVR's laser lives on one hand at a time.
- Panels draw over the hand, so the hover dot is the depth cue.
- Never run gaze during a hand test-kit `--live` run (it leaves SteamVR without hands).
- `vrcompositor` coredumps on SteamVR restart are a separate, probably Valve-side problem.

## Decisions
| Date | Decision | Why |
| --- | --- | --- |
| 2026-12-14 | Gaze aim moves the laser pose from head plus gaze; index pinch stays the click | Everything that takes the SteamVR laser then works with gaze |
| 2026-12-14 | Read `eye-server.mmap` read-only | Its other half carries calibration clicks to the eye tracker |
| 2026-12-14 | Never `SetOverlayRaw` (dots are PNG overlays loaded once) | It crashed vrcompositor with SIGBUS |
| 2026-12-14 | No global `laserRayWidthScale 0`; hide the beam per mode with `gazehit` | The global setting also hid the hand laser and needs a SteamVR restart |
| 2026-12-14 | Gaze and touch are independent switches; hand laser only when both are off | User request after the mode menu test |
| 2026-12-14 | Touch emulates the laser (click, scroll) instead of making a new input device | Every panel that takes the laser then takes touch |
| 2026-12-14 | Window grab and resize handles answer a pinch, never a touch | User rule from test 7 |
| 2026-12-17 | Trolli Tools tab images use the style sheet tokens (`docs/STYLE.md` on the recorder branch, PR 7) | One style everywhere |

## Next
1. Combined update run, then gaze and touch tests together (one SteamVR restart).
2. Bring `make_ui.py` fully in line with the style sheet once PR 7 merges (shared theme module).
3. Merge order for this repository's draft PRs: see the top of the repo's PR list; PR 2 and 3 share the `gaze/` files, so merge 3 and close 2.
