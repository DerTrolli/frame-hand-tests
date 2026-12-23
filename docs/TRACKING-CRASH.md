# Head tracking dying during recordings: investigation and safeguard (Dec 17, 2026)

**Short version.** Twice during a hand recording, SteamVR's tracking service (XRService) lost the Qualcomm vision
accelerator its head tracking uses: the **CVP** stopped answering and never came back. XRService kept running on stale
data, head tracking got worse for about ten minutes, then fell to IMU only and stayed there. You see this as black or
frozen passthrough, no Steam menu, and hand tracking that won't come on. Only a SteamVR restart fixed it.

The trigger isn't proven: two cases are too few. The fix has two parts:

1. A **watchdog** (`recorder/headwatch.py`). It sees the CVP timeout the moment XRService logs it, about ten minutes
   before anything is visible. It stops the run, keeps every finished take, says what happened and refuses to start
   another run on that broken XRService.
2. **Fast hands off.** Fast hands is the one non-standard thing running inside the process that failed (see below). Trolli
   chose this on Dec 17. If no CVP hang comes back over the next recording sessions, it was the likely trigger.

## Evidence

Sources: the Frame's journal (`journalctl -t XRService`, Dec 12-17), `vrserver.txt`, the camtap control log, and the
recording app's journal. Copies are in project files: `logs-dec17-2050-*`, `tracking-crash-diag1.txt` and
`tracking-crash-xr-since-dec12.txt.gz`. The test fixtures in `recorder/tests/headwatch/` are excerpts of these
(XRService lines only).

### Incident 2, Dec 17 20:33-20:44 CET (group 5, lap, dark room, no copy, no encode)

| Time (CET) | What XRService logged |
| --- | --- |
| 20:32:53 | `[CVPWrapper] 320000 CVP operations completed, average wait 0.35ms` (one such line about every minute since 20:16) |
| 20:33:03 | the recording app starts the recorder for group 5 |
| 20:33:30 | `[CVP] Timed out after waiting for a response to a packet for more than 500 ms` |
| 20:33:30 on | `Keyframe processing queue is full` exactly once a second, `Buffer is older than 250 ms ... HmdTrackerQ` twice a second, until 20:44. **No `CVPWrapper` progress line ever again.** |
| 20:43:51 | `less than 10 close points are tracked for more than 500 milliseconds` |
| 20:44:07 | `[IMUFallback] Enabled, type: DIPr`; vrserver: `receive imu fallback pose`, dummy universe 424242. It never recovered. |

Ruled out at the time: CPU load (load average 2, XRService at 22%), heat (CPU 45-49 °C), memory (no OOM, about 2 GB
free at 20:34), compression and copying (both off), and kernel errors (no CVP, SMMU or watchdog messages).

### The same signature on Dec 15 20:11 CET

This was the g9 sweep with a Wi-Fi copy running, the one remembered as "the headset crashed". It's the only other
`[CVP] Timed out` line since Dec 12. The same pattern followed: keyframe queue full, tracking lost at 20:11:51, and a
SteamVR restart at 20:17 brought a fresh CVP.

### Not the same thing

- **Dec 17 18:02** (incident 1): an ordinary loss of visual tracking (`<10 close points`) about 20 s after the
  on-headset AV1 encode started while the headset was worn (112-134% CPU). There was no CVP timeout. It's fixed
  already: the encoder runs only when the headset is unworn and still (10 minutes until Dec 22; since Dec 23 60 s for the
  hardware encoder, which needs little CPU, paused again at once on any movement or "worn").
- **17:42:40 and 19:02:05**: the IMU-only moment XRService logs every time the headset wakes from standby. It recovers in
  about 3 s and is harmless.
- **20:20:38**: a 1 s IMU-only moment in the dark while the cameras switched gain mode (`Using LCG`). It recovered by
  itself.

### Fast hands 60

UmeFrame's "Fast hands 60" has been saved since Dec 13 (`~/.config/frame-hand-tracking/fast_hands` = `60`). camtap
reapplies it inside XRService a few seconds after every start: configured streaming mode 1 -> 4, SLAM camera rate 3,
written in XRService's memory. In that mode the lower cameras give 60 scene and 30 dark frames a second, and the upper
cameras 30 + 30. XRService then logs `Frame type mismatch between cameras 0 and 2/3 ... replaced with a dummy frame`
about 30 times a second per upper camera: its SLAM keeps replacing the upper cameras' frames with dummies.

Fast hands has been on for the whole log history. So the logs can't compare against normal mode, and the CVP load
(about 18,000 operations a minute) is the same in every session. It's a suspect, not a proven cause. Trolli's Dec 14
test found it didn't improve his hand tracking, so turning it off costs nothing.

### What the two CVP hangs have in common

Both happened during recorder runs, with Fast hands 60 on, about 70-110 minutes after XRService started. One was in a
bright room with heavy Wi-Fi I/O, the other in a dark room with no extra load. The camtap shim can't block XRService:
its sends are non-blocking (`MSG_DONTWAIT`, `src/camtap/camtap_shim.cpp`). The recorder only reads the camera buffers,
and it reads fewer frames than the hand tracker does.

## The watchdog (`recorder/headwatch.py`)

It follows `journalctl -f -t XRService -g <pattern>`. When the run starts it also reads the log back to XRService's
start. If `-g` isn't supported it reads unfiltered, and only the last 30 minutes for the read-back.

| Fault | Rule | Clears |
| --- | --- | --- |
| `cvp` | any `[CVP] Timed out` | only when a new XRService starts (`[CVP] System initialization done`) |
| `backlog` | 3 `Keyframe processing queue is full` within 10 s | new XRService |
| `lost` | IMU only (`SLAMConsole: [IMUFallback] Enabled`) for more than 4 s; one that starts within 20 s of waking (or of a new XRService) is timed from the end of that window; never in standby | when tracking is back |
| `unstable` | 3 IMU-only drops shorter than 4 s within 2 minutes | new XRService |

`record_shots.py run` handles faults like this:

- **Before recording.** Any fault means nothing is recorded, the exit code is 4, and stderr shows
  `ERROR: head tracking: ...`. No empty session folder is left behind.
- **During a run.** The take being recorded is cut and set aside (`rejected/`, reason `camera: head tracking`), and
  finished takes stay. The voice says "Head tracking stopped working, so I stopped the recording. Your finished takes
  are saved." The outcome is `head tracking` with exit code 4, and `manifest.json` gets a `head_tracking` summary.
- **The app.** It ends the visit, shows "Head tracking stopped / Restart SteamVR before recording again" on the card and
  the done screen, and says `texts.HEAD_RESTART`.
- **Switches.** `--no-headwatch` or `FHT_NO_HEADWATCH=1` turns the watchdog off. If the journal can't be read, the
  watchdog never blocks a run.

Replaying every classified XRService line from Dec 14-17 (`tests/headwatch/all-dec14-17.log`) gives 2 `cvp` faults (the
two hangs) and 3 `lost` faults (Dec 15 00:02, Dec 15 23:00, Dec 17 18:02, all real). It raises nothing at the dozens
of standby wake-ups.

`python3 recorder/headwatch.py --seconds 10` prints the state now. It only reads, so it's safe while the headset is worn.

## Still open

- Whether Fast hands off prevents the hang. Watch the next recording sessions. If a CVP hang comes back with Fast hands
  off, report it to Valve with the log excerpt: it would then be an XRService or CVP firmware bug.
- On-device check of the watchdog: `headwatch.py --seconds 10` is read-only, so it can run during the next unworn gap.
  Then one short group with the watchdog on.
- A button in the app that restarts SteamVR after a `cvp` fault. Today the person restarts it by hand.
