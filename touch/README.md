# Hand touch (experimental)

Tap, drag-scroll and press-and-hold on SteamVR panels with the index fingertip, like a phone.
Design: [DESIGN.md](DESIGN.md). Status: tried on the headset (beta 4 "worked a lot better", tests up to beta 6c); offline tests pass. Details: [../gaze/STATUS.md](../gaze/STATUS.md) and [DESIGN.md](DESIGN.md).

- `touch_logic.h`: the touch state machine (tap, scroll with fling, hold-drag), header-only.
  Tests: `g++ -std=c++20 -Wall -Wextra -Werror -I touch touch/test_touch_logic.cpp -o /tmp/ttl && /tmp/ttl`
- `touch_shm.h`: the two `/dev/shm` files between driver and touchd.
- `umeframe/`: the UmeFrame v1.1.4 driver patch (on top of `gaze/umeframe/gaze_aim-v1.1.4.patch`) and
  `build.sh`, which cross-builds ONE `driver_fht.so` with both gaze aim and touch.
- `device/`: `package.sh` (beta package: stripped driver, touchd, unit, scripts, SHA256SUMS, BETA.md), `install.sh` / `uninstall.sh`
  (run on the Frame as `steamos`; `--dry-run`; back up and roll back the driver), `test_install.sh` (fake-HOME test).
- `touchd/`: the overlay helper (finds the panel under each fingertip, shows the fingertip dot). See its README.

Switch on in `~/.config/frame-hand-tracking/driver.txt` (reloaded live): `touch = right` (or `left`, `both`, `off`).
Tuning keys: `touch_hover_m` 0.06, `touch_press_m` -0.004, `touch_release_m` 0.010, `touch_slop_m` 0.012,
`touch_hold_s` 0.5, `touch_hide_laser` 1 (touch mode hides the hand laser), `touch_scroll_gain` 6, `touch_scroll_natural` 1. Beta 4: `touch_scroll_mode` drag|stick (default drag), `touch_tip_back_m` 0.008. Beta 5: `touch_tip_pad_m` 0.007
(touch point toward the finger pad; 0 = off).

Known limits:
- SteamVR's laser lives on one hand at a time; the first tap with the other hand may only switch the laser to it.
- Panels draw over your hand, so the dot (shown while hovering, shrinking as you approach) is the depth cue; once you touch,
  SteamVR's own cursor marks the spot (one pointer, beta 5).
- Grab (beta 5): pinch (index + thumb) with the fingers within 15 cm in front of a panel (or up to 12 cm behind it) and the
  click is held with the cursor at the pinch point, following it 1:1; open the fingers to release. A pinch far from any
  panel passes through as before. Tap and drag-scroll are unchanged.
- Poses with the fingertip pointing away from the cameras track worse (baseline test), so poke from slightly above.
- Beta 6 (after test 7):
  - A press, drag, hold or grab keeps the panel it started on until it ends, so dragging past an edge no longer aborts.
  - Each panel's plane reaches `margin_m` (12 cm) past its edge, for a pinch only: SteamVR's window handles sit there.
    Reach the handle from the window (the margin starts from the last point over the panel). Beta 6b: taps work there too.
  - Beta 6b (after rounds A, K, B): past an edge a press may tap but never drag or hold (the buttons under a window live
    there; a tap on a handle does nothing); keyboards are tap-only too (a drag held a key down and it repeated); no new
    press within 0.25 s of a tap; the hover dot is 4-15 mm (was up to 4 cm); a lost panel stays tracked for 1 s so a
    pinch right after a loss can still grab.
  - Beta 6c (round B: a touch resized a window to its smallest size, a touch on the grab handle pulled a window away):
    built-in pinch-only boxes for the Steam bar's grab handle and a desktop window's resize corner and grab handle; past
    a desktop window's or the bar's edge only a pinch works; after any click the laser stays at the click for 0.15 s
    (SteamVR may see the laser move before the button-up; a parked laser then dragged the resize). A grab follows the
    pinch in the panel's plane only, so Steam's push/pull acceleration is never triggered.
  - `pinch_only = key[@u0/v0/u1/v1]` in `touch.conf` marks spots where a pinch may grab but a finger may not press.
  - More panels: Steam's gamepadui overlays (main, floatingfooter = the bar under a window, keyboard, ...), Full Keyboard
    (`org.framekeyboard.panel`), and Steam's menus (`valve.steam.gamepadui.barpopup.<N>0001`, `.frame.menu.<N>0005`),
    whose session id <N> touchd reads from the floatingfooter's overlay name (no handle scanning).
  - touchd logs `overlay N = key` for every panel it finds; `--record FILE` also writes `FILE.keys`. The record's hit
    column holds the plane flags (1 valid, 2 pinch-only, 4 held, 8 margin).
