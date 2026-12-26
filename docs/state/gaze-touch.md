# State: gaze select and touch

Written 2026-12-21 (cloud). Sources: [gaze/STATUS](../../gaze/STATUS.md), project memory `gaze-pinch.md`,
`hand-touch.md`, fork PRs 6 and 7.

## What they are

- **Gaze select:** the laser follows the eyes (from the Frame's eye service), the pinch clicks. Includes a 13-dot
  calibration (`gazecal.py`): raw about 2.3 to 1.2 degrees after calibration in the Dec 14 test.
- **Touch:** tap and scroll SteamVR panels with the index finger.

## State

| Item | State |
|---|---|
| Code in the test repo | `gaze/` and `touch/` on `main` (gaze PR 2 merged Dec 18). Gaze tools 0.6.0. |
| Fork ports | Fork PR 6 (gaze) and PR 7 (touch, stacked on 6), both in `trolli/integrated`, **off** by default. |
| Headset | Old test builds tried Dec 14 (gaze aim worked; double blink toggle worked; about 2 degrees). The fork ports have **never** run on the headset. |
| Babble overlap | Since Dec 19, Babble's own Eye calibration page owns Babble's settings; `gazecal` no longer writes them. Device to-do: `gazecal.py --clear-babble`, restart SteamVR, redo Babble's calibration. |

Parked: hand tracking comes first (Trolli, Dec 16).

## Open decisions (Trolli)

1. When to test the ports (announced, time-boxed, one feature at a time).
2. Fullscreen calibration screen (Steam's menu covers overlay dots) is wanted but not built.

## Next fixed tasks (when un-parked)

1. Announced 30-second test of gaze select on the integrated build, then touch, results into STATUS.
2. Run the Babble clean-up step above once the new `gazecal` is on the Frame.
