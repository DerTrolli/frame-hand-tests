# Gaze + pinch (experimental)

Goal: look at something and pinch to select it, as a toggle next to UmeFrame's hand tracking.

## What's here

- `eyemmap.py`: a read-only reader for `/dev/shm/eye-server.mmap`, which SteamVR's eye tracker
  writes on the Frame. The layout is undocumented. Offsets come from Frametop's `ft-gaze.cpp`
  (MIT, DeeJanuz). The live layout is detected at start, including small shifts after updates.
  The file is never written to, because its other half carries calibration clicks to the eye tracker.
- `gazeprobe.py`: a 10 s on-headset check of the feed: sample rate, latency, jitter, eyes lost.
- `gazefit.py`: the per-user calibration fit. It takes 5 to 9 dots with a pinch on each and fits
  offset, gain and tilt, with a leave-one-out error estimate.
- `test_gaze.py`: offline tests (`python3 -m pytest gaze/`).

## How it fits together (plan)

1. **Gaze source.** SteamVR's own eye tracker, the same one Babble Frame Runtime reads. It
   self-calibrates (improved in SteamOS 0.5.8), which is fine for foveated rendering but not for
   clicking. Frametop measured about 2.7° median error raw and about 1.7° after a dot calibration.
2. **gazed** (next): a small user service reads the mmap, applies the user's correction,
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
