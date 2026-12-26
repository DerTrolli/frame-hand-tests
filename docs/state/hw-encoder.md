# State: the headset's hardware video encoder

Written 2026-12-21 (cloud). Sources: project memory `hw-encoder.md`, the encoder thread's messages, GitHub.

## Facts measured on the Frame (Dec 20)

- Encoder node `/dev/video-enc0` (iris driver). H.264 works. HEVC crashes in ffmpeg userspace right after the header.
  No AV1 hardware encode. Rate control only VBR or CBR.
- Energy per frame (battery, unworn): H.264 hardware 3.1 mJ and 0.7 ms CPU, software AV1 56.7 mJ and 22.6 ms.
- Quality: after fixing a range mismatch, median PSNR 38.3 dB (minimum 34.9), no duplicate frames.
- Label agreement against raw (two test sessions S1/S2): H.264 16 Mbit/s 95.1 % / 96.3 %, AV1 crf 25 95.2 % / 94.2 %.
- Size on 8 real sessions (38.7 GB raw): hardware 16 Mbit/s 10.5x smaller, AV1 crf 25 is 1.9x smaller again.

## Decision so far

Recordings stay raw on the headset; the PC encodes AV1 (default). Hardware encode is opt-in only. Since Dec 22 new training takes are thinned and hardware-H.265 compressed on the headset ([HEADSET-TRAINING-FORMAT](https://github.com/DerTrolli/frame-hand-tests/blob/claude/project-thread-lpgvfl/docs/HEADSET-TRAINING-FORMAT.md), app branch). PR 54 (HEVC research and test scripts) merged to `main` Dec 26. Trolli said yes
(Dec 20 evening) to a **live** hardware-encode recording path as a test branch, off by default.

## Code

| PR | Branch, head | What | State |
|---|---|---|---|
| 39 | `claude/project-thread-heoee0`, 2c6d1fa | research, test kit, opt-in H.264 in `encode_session` | draft |
| 47 | `claude/live-hw-encode`, 1aab622 | live encode in the recorder (`record_shots --live-hw`), self-test | draft, test branch, CI green on 1aab622 |
| 48 | `claude/live-hw-app`, d2e8384 | app side (`record_mode raw|live`) | draft to the app branch, **do not merge**, conflicts with its base since Dec 20; project notes call it superseded by the headset H.265 format (Dec 22) |

Unworn tests U0-U5 on the Frame (Dec 20, build 229d971): passed. U2: 2 minutes at 45 fps on 4 cameras, 0 drops,
44 % of one core, 2.8 ms per frame; hottest zone about 70 °C. Worn tests W1-W3 wait for Trolli's go.

## Frame Cord

Frame Cord already uses hardware H.264 for Go Live since Dec 14; see [frame-cord.md](frame-cord.md).

## Next fixed tasks (parked until Trolli picks it up)

1. Worn tests W1-W3 (announced, time-boxed) with Trolli's go.
2. If they pass: decide whether live encode becomes an app setting; otherwise close PR 47/48 with the reason in
   DECISIONS.
3. Root cause of the intermittent offline encode failures (about 3 % of takes, fine when rerun alone).
