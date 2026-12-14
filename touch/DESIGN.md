# Hand touch for SteamVR panels: design

Goal: tap, swipe-scroll and (later) poke-type on SteamVR panels with the tracked index fingertip,
like a phone. First target: a fixed panel such as a browser window, and the SteamVR dashboard.
Typing on Full Keyboard comes later, index finger only, deliberate taps.

## Approach: laser emulation

No panel learns about touch. UmeFrame's driver already owns the hand's laser (`/pose/tip`), the
left click (`index_pinch` click -> `/actions/lasermouse/in/leftclick`) and smooth scrolling
(`/input/swipe` x/y -> `/actions/scroll_smooth`), see `vrcompositor_bindings_fht_hand.json`.
While a fingertip touches a panel the driver:

- puts the laser just in front of the touch point, pointing into the panel (so SteamVR's
  lasermouse hits exactly the point under the finger),
- sends the index pinch click for a tap / press-and-hold,
- sends the swipe stick for a drag-scroll (content follows the finger, with a short fling).

So every panel that takes the SteamVR laser gets touch: the dashboard, gamescope windows,
Full Keyboard, Frame Cord's panel.

Priority of the laser: touch (finger at a panel) > gaze_aim > Meta's pointer ray.

## Parts

1. **Driver patch** (`umeframe/touch-v1.1.4.patch`, applied on top of
   `gaze/umeframe/gaze_aim-v1.1.4.patch`): per frame, publishes the index fingertip to
   `/dev/shm/fht-touch-tips`, reads the touched panel's plane from `/dev/shm/fht-touch-planes`,
   runs the touch state machine (`touch_logic.h`) and overrides laser, click and scroll while
   engaged. Config in `~/.config/frame-hand-tracking/driver.txt`, reloaded live:
   `touch = off|right|left|both` (default off) plus tuning keys (see touch_logic.h `Params`).
2. **touchd** (`touchd/`, C++ OpenVR overlay app, arm64): reads the tips, finds the panel under
   each fingertip with `IVROverlay::ComputeOverlayIntersection` (works for any overlay type,
   includes curvature: a local plane at the hit), publishes that plane. Shows a fingertip dot
   on the panel that shrinks as the finger gets closer (panels draw over the hand, so depth is
   otherwise hard to judge). `touchd --list` prints every overlay it can find (the probe).
3. **touch_logic.h**: pure, header-only state machine + math, unit-tested offline with
   simulated finger paths (tap, jitter, swipe, hold-drag, hysteresis, stale data).

Why the split: the driver can't call IVROverlay; an overlay app can't drive another app's
laser. The plane changes slowly, so a one-frame-old plane is fine; depth and the state machine
run in the driver at full pose rate with the current fingertip.

## Coordinates

Everything is in SteamVR's raw tracking space (driver world = `TrackingUniverseRawAndUncalibrated`),
metres. Driver joints `hs.joints[]` after `interpolate()` are in that space.

## Gestures (state machine)

- **Idle -> Hover**: plane valid and fresh, index extended, tip 0..`hover_m` in front.
  Laser follows the finger (hover highlight).
- **Hover -> Contact**: depth < `press_m` (slightly behind the surface, default -4 mm).
  Contact point p0 frozen; laser stays on p0.
- **Contact -> Scroll**: moved > `slop_m` (12 mm) in plane before `hold_s`. No click.
  Stick = finger velocity in panel plane x `scroll_gain`, sign so content follows the finger.
- **Contact -> Hold**: still after `hold_s` (0.5 s): click down at p0, then laser follows the
  finger (drag), click up on release.
- **Release**: depth > `release_m` (+10 mm, hysteresis). From Contact within `tap_max_s`:
  a tap = click down for `click_s` (60 ms) at p0, then up. From Scroll: fling (stick decays
  with `fling_tau_s`). Lost tracking / stale plane: everything released, no click.

## Shared memory

See `touch_shm.h` for both layouts (seqlocked, little-endian, fixed size, magic + version).
