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

Why not "press through the surface": with no physical surface the user stops 0-6 cm *in front of* the plane
(21 recorded taps on the Steam button: closest depth -0.4..5.9 cm, mean 3.2 cm; the old rule, press at -4 mm and
release at +10 mm, almost never fired, and then on noise). A tap is an **approach followed by a pull-back**.
`depth` = signed distance in front of the plane; `d_min` = deepest depth of the current press.

- **Idle -> Hover**: plane valid and fresh, index extended, tip 0..`hover_m` (15 cm) in front (up to `behind_max_m`
  behind). The laser follows the projected fingertip. Leaves above `hover_exit_m` (16 cm).
- **Hover -> Contact (press start)**: depth < `press_m` (the press zone, 6.5 cm) AND the depth fell by at least
  `approach_m` (3 cm) within the last `approach_s` (0.4 s). A finger resting near the panel, drifting toward it or
  moving away never presses (no approach). The depth history is cleared by tracking loss, stale plane, a plane flip,
  a panel change and by a frame gap > 0.1 s, so a press always needs a fresh, observed approach. The point `p0`
  where the press started is the aim point; the laser stays on it.
- **Tap** (Contact -> click): depth rises above `d_min + pull_m` (2.5 cm), or above the zone exit `release_m`
  (8.5 cm), within `tap_max_s` (0.6 s) of the press start, and no Scroll happened. Click down at `p0` for `click_s`
  (60 ms), laser frozen there.
- **Contact -> Scroll**: in-plane distance from `p0` above `slop_m` (3 cm) while pressed, before a tap or hold. Stick =
  finger velocity in the panel plane x `scroll_gain`, sign so content follows the finger. Ends when depth > `d_min` +
  `scroll_pull_m` (4 cm) or > `release_m`: fling (the stick decays with `fling_tau_s`) if the stick is still moving.
- **Contact -> Hold**: still (in-plane within `slop_m` and depth within +-`hold_depth_band_m` (1.5 cm) of where the
  stillness began) for `hold_s` (0.6 s) with depth < `hold_m` (4 cm): click down at the resting point, then the laser
  follows the finger (drag). Released (no extra click) when depth > `d_min + pull_m` or > `release_m`.
- A press that is neither (longer than `tap_max_s`, depth still >= `hold_m`) is dropped back to Hover with no click;
  a pull-back after `tap_max_s` releases with no click. After any release a new press needs a new approach.
- Safety, unchanged: tracking loss, stale plane, NaN, time going back, plane flip, panel change, `enabled` off: all
  release at once with no click. `extended` is needed to hover and to START a press, not to continue one.

Parameter names the driver reads, and what they mean now: `hover_m` hover zone depth; `press_m` press zone depth
(was the press threshold behind the surface); `release_m` zone exit (was the release threshold); `slop_m` in-plane
travel that makes a Scroll (3 cm: taps wander up to 2.5 cm in-plane inside the zone because the fingertip arcs);
`hold_s`, `scroll_gain`, `scroll_natural` as before. New: `approach_m/_s`, `pull_m`, `scroll_pull_m`, `hold_m`,
`hold_depth_band_m`.

How the values were chosen (recordings in `tests_data/`, `test_replay.cpp`): the press zone must contain the shallowest
tap (5.9 cm; a 5.5 cm zone loses 2 of 21) so it is 6.5 cm. `slop_m` 2 cm turned 3 of 21 taps into scrolls (worst
in-plane wander 2.5 cm), 3 cm is the smallest round value that does not. `pull_m` 1.5-4 cm all give 21 taps (taps pull
back 3-30 cm); 2.5 cm sits well above the +-3 mm tip jitter. `approach_m` 2-5 cm all give 21 taps. The click point is
`p0` (zone entry), not the in-plane point of `d_min`: on the recorded taps the click point at `d_min` deviates up to
3.0 cm from the median (deep presses slide down in y by up to 2.5 cm as the finger dips), at the zone entry 1.75 cm.
A resting finger (tiprec1, depth 0; tiprec2, depth 3.3 cm) gives no press at all, as it never approached.

## Shared memory

See `touch_shm.h` for both layouts (seqlocked, little-endian, fixed size, magic + version).
