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
- scrolls by dragging (default `touch_scroll_mode = drag`: click held, the laser follows the finger 1:1, like a
  pinch-drag) or, with `touch_scroll_mode = stick`, by sending the swipe stick (content follows the finger, with a fling).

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

- **Idle -> Hover**: plane valid and fresh, index extended, tip 0..`hover_m` (15 cm) in front (up to `start_behind_m`, 5 cm,
  behind: a finger further behind never hovers or presses). The laser follows the projected fingertip. Leaves above `hover_exit_m` (16 cm).
- **Hover -> Contact (press start)**: depth < `press_m` (the press zone, 6.5 cm) AND the depth fell by at least
  `approach_m` (3 cm) within the last `approach_s` (0.4 s). A finger resting near the panel, drifting toward it or
  moving away never presses (no approach). The depth history is cleared by tracking loss, stale plane, a plane flip,
  a panel change and by a frame gap > 0.1 s, so a press always needs a fresh, observed approach. The point `p0`
  where the press started is the aim point; the laser stays on it.
- **Tap** (Contact -> click): depth rises above `d_min + pull_m` (2.5 cm), or above the zone exit `release_m`
  (8.5 cm), within `tap_max_s` (0.6 s) of the press start, and no Scroll happened. Click down at `p0` for `click_s`
  (60 ms), laser frozen there.
- **Contact -> Scroll**: in-plane distance from `p0` above `slop_m` (3 cm) while pressed, before a tap or hold. Two modes
  (`scroll_mode`):
  - **Drag** (default): this is the Hold drag entered by motion instead of stillness. The click goes DOWN with the laser
    still at `p0` (output state Scroll; at least this one frame at `p0`, so the UI sees press-then-move). From the next
    frame the laser is the projected fingertip plus a fixed in-plane offset chosen so it started exactly at `p0`: it
    follows the finger's in-plane movement 1:1 (a word under the finger stays under it, minus the 3 cm travelled before
    the slop was crossed). No stick, no fling: the panel's own drag scrolls. Ends when depth > `d_min` + `scroll_pull_m`
    (4 cm) or > `release_m`; the click goes up with the laser at the dragged position. A drag is never a tap: it has no
    Contact click, and a frame that is both past the slop and a pull-back gives neither tap nor drag.
  - **Stick** (the old way): no click; stick = finger velocity in the panel plane x `scroll_gain`, sign so content follows
    the finger. Ends like the drag: fling (the stick decays with `fling_tau_s`) if the stick is still moving.
- **Contact -> Hold**: still (in-plane within `slop_m` and depth within +-`hold_depth_band_m` (1.5 cm) of where the
  stillness began) for `hold_s` (0.6 s) with depth < `hold_m` (4 cm): click down at the resting point, then the laser
  follows the finger (drag). Released (no extra click) when depth > `d_min + pull_m` or > `release_m`.
- **Push-through**: with no surface the finger sometimes goes through the panel. A press, scroll or hold lasts down to
  `behind_max_m` (12 cm) behind the plane and is released (no click) deeper; touchd accepts hits down to the same depth
  (`touch_geom.h` `kDepthMin`), so the plane survives. A NEW press or hover still needs depth >= -`start_behind_m` (5 cm)
  and a fresh approach, so a finger arriving from behind never presses. The pull-back rules measure from
  `max(d_min, pull_floor_m)` (-1 cm): after a push-through the finger has to come back to the plane, not just 2.5 cm.
- A press that is neither (longer than `tap_max_s`, depth still >= `hold_m`) is dropped back to Hover with no click;
  a pull-back after `tap_max_s` releases with no click. After any release a new press needs a new approach.
- Safety, unchanged: tracking loss, stale plane, NaN, time going back, plane flip, panel change, `enabled` off: all
  release at once with no click. `extended` is needed to hover and to START a press, not to continue one.

Parameter names the driver reads, and what they mean now: `hover_m` hover zone depth; `press_m` press zone depth
(was the press threshold behind the surface); `release_m` zone exit (was the release threshold); `slop_m` in-plane
travel that makes a Scroll (3 cm: taps wander up to 2.5 cm in-plane inside the zone because the fingertip arcs);
`hold_s`, `scroll_gain`, `scroll_natural` as before. New: `approach_m/_s`, `pull_m`, `scroll_pull_m`, `hold_m`,
`hold_depth_band_m`. Beta 4: `scroll_mode` (drag | stick), `start_behind_m`, `behind_max_m` 12 cm, `pull_floor_m`, and
`tip_back_m` (driver only: 8 mm, `touch_tip_back_m`; the tracked tip is moved back along the finger, distal -> tip, because
the dot floated 0.5-1 cm in front of the real fingertip; it feeds both the state machine and touchd's dot).

How the values were chosen (recordings in `tests_data/`, `test_replay.cpp`): the press zone must contain the shallowest
tap (5.9 cm; a 5.5 cm zone loses 2 of 21) so it is 6.5 cm. `slop_m` 2 cm turned 3 of 21 taps into scrolls (worst
in-plane wander 2.5 cm), 3 cm is the smallest round value that does not. `pull_m` 1.5-4 cm all give 21 taps (taps pull
back 3-30 cm); 2.5 cm sits well above the +-3 mm tip jitter. `approach_m` 2-5 cm all give 21 taps. The click point is
`p0` (zone entry), not the in-plane point of `d_min`: on the recorded taps the click point at `d_min` deviates up to
3.0 cm from the median (deep presses slide down in y by up to 2.5 cm as the finger dips), at the zone entry 1.75 cm.
Beta 4 replays: `try-observe` (touchd --record, about 36 taps) gives 35 taps, no drag misread as a tap; `try-live` gives
10 taps and 13 drags. A resting finger (tiprec1, depth 0; tiprec2, depth 3.3 cm) gives no press at all, as it never approached.

## Shared memory

See `touch_shm.h` for both layouts (seqlocked, little-endian, fixed size, magic + version).
