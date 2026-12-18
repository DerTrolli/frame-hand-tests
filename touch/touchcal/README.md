# touchcal

A short, record-only calibration run for hand touch on the Steam Frame. It measures how the tracked index fingertip
lines up with dots on a panel. It does not touch anything else: no input is injected, `/dev/shm/fht-touch-planes` is
never written, and the pictures are plain PNG files (`SetOverlayFromFile`, never `SetOverlayRaw`).

## What you see and do

1. Start it with SteamVR running and the headset on. One 35 cm panel appears about 45 cm in front of you, a little
   below eye level and tilted toward your eyes. It stays fixed in the room.
2. 3 s "get ready" (all dots grey, step `0/7`).
3. Then 7 dots light up green with a ring, one at a time, 5 s each (step `1/7` .. `7/7`):
   centre, the four corners, left middle, right middle.
4. **Touch the green dot with your right index fingertip and hold it there until the next one lights.** Touch it only
   when your finger is really on it: do not poke through the panel and do not hover far away. Keep the finger still
   and visible to the cameras. The first 2 s of each dot are for moving over; the last 3 s are what is measured.
5. A 2 s "done" frame (all dots dim green), then it exits by itself (40 s in total).

It also stops on Ctrl+C / SIGTERM and when SteamVR quits, and never runs longer than 60 s. If SteamVR is not running
it exits with code 2 and a message.

## Run

    touchcal [--duration S] [--out FILE.csv]

- `--duration S`: hard limit in seconds (default 45, clamped to 60; the run itself takes 40 s).
- `--out FILE.csv`: default `~/handtouch/touchcal-<unixtime>.csv`. The summary goes next to it as
  `<name>.summary.json`.

Build (arm64 for the headset, or native as a compile check), from the repo root:

    OPENVR=/path/to/openvr touch/touchcal/build.sh            # touch/touchcal/build/touchcal
    OPENVR=/path/to/openvr touch/touchcal/build.sh native     # touch/touchcal/build/touchcal-x86

On the headset it loads SteamVR's own `libopenvr_api.so`. Unit tests (no OpenVR), from the repo root:

    g++ -std=c++20 -Wall -Wextra -Werror -I touch touch/test_touchcal.cpp -o /tmp/test_touchcal && /tmp/test_touchcal

## Output

- CSV: one row per sample at 60 Hz. Columns: `t`, `phase` (ready / dot / done), `dot` (0..6, -1 outside the dot phase),
  dot centre in raw space, panel normal in raw space, then for R and L: flags, state, age (ms), tip xyz (raw),
  dir xyz, signed depth from the panel plane (+ = in front), in-plane offset from the lit dot (`dx` right, `dy` up,
  metres), and finally the current raw-to-standing matrix (`r2s_RC`, refreshed once a second).
  Depth/offset are blank when that hand is not tracked or the sample is stale (> 0.25 s).
- Summary JSON and a short table on stdout: per dot and per hand, over the last 3 s of that dot: sample count, median
  and p10/p90 depth, median in-plane error (mm), the fraction of samples with |depth| < 1 cm and lateral error
  < 1.5 cm (of the tracked samples, and of all samples); overall tracked fraction; peak IVR calls per second.

Fingertips are in raw tracking space and overlays live in Standing; the panel is converted with
`GetRawZeroPoseToStandingAbsoluteTrackingPose` (once a second), as touchd does.
