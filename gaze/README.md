# Gaze + pinch (experimental)

Current state, results and decisions: [STATUS.md](STATUS.md).

Goal: look at something and pinch to select it, as a toggle next to UmeFrame's hand tracking.

## What's here

- `eyemmap.py`: a read-only reader for `/dev/shm/eye-server.mmap`, which SteamVR's eye tracker
  writes on the Frame. The layout is undocumented. Offsets come from Frametop's `ft-gaze.cpp`
  (MIT, DeeJanuz). The live layout is detected at start, including small shifts after updates.
  The file is never written to, because its other half carries calibration clicks to the eye tracker.
- `gazeprobe.py`: a 10 s on-headset check of the feed: sample rate, latency, jitter, eyes lost.
- `gazefit.py`: the per-user calibration fit. It takes 5 to 9 dots with a pinch on each and fits
  offset, gain and tilt, with a leave-one-out error estimate.
- `gazecal.py`: the dot calibration on the headset. Look at each dot and pinch. It saves
  `~/.config/trolli-tools/gaze-calibration.json` for Gaze select (the old `~/.config/gazepinch/calibration.json` is still read; see [SETTINGS](../docs/SETTINGS.md)). It no longer touches Babble Frame Runtime:
  Babble's own Eye calibration page (our Babble fork) owns Babble's settings (Dec 19). `--clear-babble`
  removes offsets older versions wrote there. `--check` measures the error with the saved calibration.
- `gazedot/`: a tiny OpenVR overlay helper (C++, arm64) that shows the dot (a PNG, loaded once:
  never SetOverlayRaw, whose buffer crashed vrcompositor with SIGBUS after the helper quit) fixed to your view and
  reports trigger presses (UmeFrame's index pinch). Build: `OPENVR=<sdk> gaze/gazedot/build.sh`.
- `test_gaze.py`: offline tests (`python3 -m pytest gaze/`).

## Measured on the user's Frame (2026-12-14, SteamOS 0.5.11, SteamVR 2.19.5)

The layout is the SteamOS 0.4 one (shift 5). The tracker sends about 15 Hz (SteamVR's default rate)
with about 18 ms latency. Both eyes were tracked almost the whole time, with a range of about ±40°.

## How it fits together (plan)

1. **Gaze source.** SteamVR's own eye tracker, the same one Babble Frame Runtime reads. It
   self-calibrates (improved in SteamOS 0.5.8), which is fine for foveated rendering but not for
   clicking. Frametop measured about 2.7° median error raw and about 1.7° after a dot calibration.
2. **gazed** (built, see below): a small user service reads the mmap, applies the user's correction,
   smooths fixations, drops blinks, and publishes the corrected head-relative gaze ray to
   `/dev/shm/gazepinch-ray` (timestamp, yaw, pitch, valid).
3. **UmeFrame "gaze aim" toggle** (driver patch): while it's on, the laser pose
   (`/pose/tip`, the pointer ray in `driver_fht.cpp`) comes from the head pose plus that ray
   instead of the hand. Index pinch stays the trigger. Everything that already takes the laser
   then works with gaze: the SteamVR dashboard, Steam, overlays, and the Frame Cord window.
   Frametop found that a SteamVR device holding the laser is the way to do this. Steam's
   virtual controller can't be used for it (`docs/gaze-controllers.md` in Frametop explains why).
   UmeFrame's hands are SteamVR devices, so they don't hit that problem.
4. **Calibration**: dots on a headset-locked overlay. Look at each dot and pinch to confirm it.
   The pinch locks the gaze from about 75 ms before the fingers close, because the eyes move on as
   the hand closes (Frametop's finding).
5. **Precision**: snapping to the nearest target isn't possible generically through the laser.
   Instead, a held pinch nudges the ray at 0.3× hand movement after a 4° dead zone, and the
   release clicks there. Each nudge can feed back into the correction.

Never run this during a hand test-kit `--live` run (`local_driver=0` leaves SteamVR without hands).

## Gaze aim (first test build)

- `gazed.py` publishes the calibrated, steadied gaze ray in `/dev/shm/gazepinch-ray` (blinks are
  held for 0.4 s, and the calibration is reloaded when gazecal writes a new one).
- `umeframe/gaze_aim-v1.1.4.patch` + `umeframe/gaze_ray.h` + `umeframe/trolli_mode.h`: UmeFrame v1.1.4 driver change.
- `trollimode.py` / `umeframe/trolli_mode.h`: the input mode switches (gaze select and touch can be on together; hand laser only with both off) in `/dev/shm/trolli-mode`,
  kept in `~/.config/trolli-tools/mode`. Gaze aim only runs while gaze select is on; a double blink toggles it.
- `trolli-tools/`: the Trolli Tools tab in the SteamVR menu (three mode buttons). `build.sh` cross-builds it and runs
  its native test; `make_ui.py` draws the pictures. Install on the Frame with `trolli-tools --install`;
  `trolli-tools --set gaze` switches from a shell; `--minutes N` is a time-boxed trial that ends in hand mode.
- `gazehit/` + `umeframe/gaze_hit.h`: in Gaze select only, measures how far the looked-at panel is (known overlay
  keys, visible ones only, 30 Hz) into `/dev/shm/gazepinch-hit`; the driver then starts the gaze laser at
  `gaze_hide_beam_frac` (0.9) of that distance so no beam shows. No overlay handle scanning (it starved
  XRService in a touch test). `gaze_hide_beam_frac = 0` turns it off.
- `device/package.sh` builds the installer payload (`VERSION`, bin/, lib/, tab/, systemd/, SHA256SUMS).
  `gaze_aim = right` (or `left`, `both`, `off`) in `~/.config/frame-hand-tracking/driver.txt` makes
  that hand's laser start at the head and follow the gaze. Its pinch still clicks. The setting is
  reloaded live. With no fresh gaze, the hand's own laser comes back.
- Cross-build (no Frame needed): copy both files into an UmeFrame v1.1.4 checkout, apply the patch,
  then `cmake -S . -B build-arm -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=aarch64
  -DCMAKE_CXX_COMPILER=aarch64-linux-gnu-g++ -DCMAKE_C_COMPILER=aarch64-linux-gnu-gcc
  -DOPENVR_INCLUDE_DIR=<dir with openvr_driver.h v2.15.6> -DFHT_BUILD_SETTINGS=OFF -DFHT_BUILD_TESTS=OFF
  "-DCMAKE_SHARED_LINKER_FLAGS=-static-libstdc++ -static-libgcc -Wl,--exclude-libs,ALL"`
  and `cmake --build build-arm --target driver_fht`.

## Learning from use (v4)

- A **middle pinch** (thumb to middle finger) locks the cursor where you looked and lets the hand nudge it,
  without clicking. On release the driver writes a lesson (`/dev/shm/gazepinch-lesson`: where the cursor
  was and where you moved it, head-relative). The nudged spot is held 1.5 s so an index pinch clicks there.
- `gazed.py` keeps the lessons (`~/.config/trolli-tools/gaze-lessons.jsonl`; the old `lessons.jsonl` is copied over at the first start) as a correction field over the view:
  near a lesson the gaze moves by sum(w·d)/(1+sum(w)), with w falling off over 12° and halving every hour.
  Newer lessons win, since SteamVR restarts its eye model on every restart. Moves over 10° don't count.
- **No beam:** the beam is hidden per mode by starting the laser just before its hit (`gazehit`, above). A global
  `gazedot --laser-width 0` (SteamVR's `dashboard.laserRayWidthScale`, applied at the next SteamVR start) was dropped
  on Dec 14 because it also hides the hand laser; `gazedot --laser-width 1` puts the default back.

## Credits

- The eye-server.mmap field offsets in `eyemmap.py`, and the idea of hiding the beam by starting the laser just
  before its hit, come from Frametop (github.com/DeeJanuz/frametop), MIT License, Copyright (c) 2026 DeeJanuz.
- `gazecal.py --clear-babble` edits settings of Babble Frame Runtime (GPL-3.0). No Babble code is included:
  `babble_angles` is our own model of how its yaw/pitch/roll offset settings act, checked against its output.
- `gazedot`, `gazehit` and `trolli-tools` build against Valve's OpenVR SDK (BSD-3-Clause) headers; the
  `umeframe/` patch applies to UmeFrame (github.com/Minty245/UmeFrame, MIT).
