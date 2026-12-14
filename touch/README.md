# Hand touch (experimental)

Tap, drag-scroll and press-and-hold on SteamVR panels with the index fingertip, like a phone.
Design: [DESIGN.md](DESIGN.md). Status: built and tested offline only; not yet tried on the headset.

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
`touch_hold_s` 0.5, `touch_scroll_gain` 6, `touch_scroll_natural` 1. Beta 4: `touch_scroll_mode` drag|stick (default drag), `touch_tip_back_m` 0.008.

Known limits:
- SteamVR's laser lives on one hand at a time; the first tap with the other hand may only switch the laser to it.
- Panels draw over your hand, so the fingertip dot is the depth cue.
- Poses with the fingertip pointing away from the cameras track worse (baseline test), so poke from slightly above.
