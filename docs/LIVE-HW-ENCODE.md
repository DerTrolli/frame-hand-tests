# Live hardware-encode recording (test branch `claude/live-hw-encode`)

Status Dec 20 2026: built and tested offline only, **never run on the headset**, off by default (raw stays the default). Stage 0 of
[PROMOTION-RULES.md](PROMOTION-RULES.md): everything is test-repo code (recorder, decoders, tools); no fork change is needed.
Background and measurements: [HW-ENCODER.md](HW-ENCODER.md) (PR 39). This doc is the design, the research behind it, the failure
handling and the headset test plan.

## Why

Raw recording writes ~65 MB/s. Twice (Dec 14 22:02, Dec 15 21:06) that killed SteamVR's compositor (SIGXCPU, dirty pages). The existing
fixes (fdatasync every 0.5 s, nice 19, idle IO) are mitigations. Live H.264 at 16 Mbit/s per camera is ~2 MB/s per camera, ~8 MB/s for four:
about 1/8 of the writes, finished files at the end of the take (no compression pass), and no raw-then-compress CPU peak while the headset is set down.
The measured cost of the *offline* hardware path was 27 ms CPU/frame because of zlib, conversions and the decode check; the live path
has none of those (below). AV1 on the PC remains the smaller archive format (1.9x smaller on real footage), so live is for stability, not for size.

## Research findings (sources in HW-ENCODER.md unless noted)

1. **The cameras already deliver what the encoder wants.** manifest.json of real sessions: slam cameras 0 and 3 are NV12, 1056x1024, **stride 1152**;
   upper cameras 9 and 13 are GREY 640x480, stride 640. iris wants width x128 and height x32 (`iris_venc_s_fmt_input`): 1152 and 1024 pass, 640x480
   passes. No scaling, no pad filter, no gray->NV12 swscale: only a row copy (and a constant chroma plane for GREY). This removes most of the
   27 ms/frame seen offline. (The padded width 1152 holds 96 junk columns; they are zeroed so they cost no bits, and decoders crop to 1056.)
2. **Range.** An NV12 file from `gray->nv12` squeezes 0..255 into 16..235, and decoding to gray expands it again; our first PSNR check compared across
   that. For live frames the Y plane is passed **as is**, and `compressed.json` says `"y_range": "as_is"`; the readers decode with `setparams=range=pc`
   so Y comes back unscaled. Open: whether the hardware encoder clips to 16..235 or applies range conversion: not documented anywhere I found (the one
   ffmpeg ticket, #10805, about wrong range with h264_v4l2m2m on a Raspberry Pi, has no analysis). **Test U1 decides it** with a full 0..255 ramp; if the hardware
   clips, the fallback is the squeeze (Y*219/255+16 in the copy loop, decoder expands as the offline path does).
3. **Frame-exact timestamps.** Rows of `frames.csv` (node, seq, timestamp_ns, w, h, file_offset) are written for exactly the frames handed to the encoder, in
   order, with the virtual `file_offset = k * w * h` the raw readers validate. The encoder gets frames in the same order, so packet k = row k. ffmpeg runs
   with `-fps_mode passthrough` and a synthetic `-r 30` input rate, so it neither drops nor duplicates (offline result: 150 of 150 frames decoded, no
   duplicates, every run). Nothing in the stream's own timestamps is used.
4. **End-of-stream.** One of 70 offline takes lost its last frame (decoder found 661, frames.csv 662): the iris drain appears to lose the last picture. The
   live path sends the last frame twice and accepts n or n+1 packets; readers cut at n.
5. **Concurrency.** iris SM8650 platform data: `max_session_count = 16`, `max_core_mbpf = 8K * 2` ([iris_platform_gen2.c](https://gbmc.googlesource.com/linux/+/a7ed7b9d0ebb038db9963d574da0311cab0b666a/drivers/media/platform/qcom/iris/iris_platform_gen2.c));
   four cameras = four encoder sessions at 4224 macroblocks x 36 fps each, far below it. The offline runs used one session at a time; **four at once is untested** (test U2).
6. **Rate control.** Only VBR and CBR exist (no constant quality) and bitrate controls size; so quality is set by bitrate: 16M matches AV1 crf25 on label agreement,
   8M is within about 2 points (HW-ENCODER.md). Default 16M.
7. **Hard facts from the offline runs that shape the code:** HEVC crashes ffmpeg (H.264 only); about 3 % of takes failed intermittently in the offline
   encoder (frame counts, fine on retry); no QP control for HEVC.
8. **Not used, noted for later:** feeding the camera dmabuf straight into the encoder (zero copy, V4L2 DMABUF import) would remove the 0.9 ms row copy, but
   the iris driver's DMABUF path was not exercised in the upstream compliance runs ("needs --expbuf-device"), and the camtap buffers are mapped read-only in
   our process; worth a later experiment only if the copy shows up in the worn CPU numbers. Also not done: direct V4L2 ioctls from Python (ffmpeg's
   v4l2m2m wrapper already works at this size).

## Design (what is in the branch)

- `recorder/livehw.py`: `LiveTake` per take, one ffmpeg process per camera (`rawvideo nv12 stdin -> h264_v4l2m2m -b:v 16M -g 60 -> bare .h264`), a bounded queue
  (6 frames) and a writer thread per camera. `submit()` runs in the camtap receiver thread (row copy ~0.9 ms per slam frame measured on a PC) and never blocks:
  a full queue drops the frame **before its row is written** and counts it. `finish()` closes the encoders, counts packets (`ffprobe -count_packets`), decodes two
  stored sample frames and compares them with what was sent (spot PSNR, must be at least 28 dB), then writes `compressed.json` (codec `h264_live_b16`,
  same fields as offline `encode_session`, plus `y_range`, `coded`, `packets`, `dropped`).
- `recorder/record_poses.py` `Receiver`: `live_cfg` switches the recording branch; submit and row append happen under one lock so `stop_recording` can never see a frame
  without its row; counts, timestamps and `frames.csv` are the same as for raw. `live_failures`: after two failed live takes `live_disabled` is set and the rest of the
  run records raw again.
- `recorder/record_shots.py`: `--live-hw [--live-bitrate 16M]`; the take check gets a `live encode` line (a failed take is retaken like any failed check); previews
  and the take check use the frames kept in memory (a reservoir of ~24 per camera), or decode sampled frames from `compressed.json` later; the manifest pose
  gets `live: {ok, codec, bytes, dropped}`.
- `train/autolabel.py` `decode_compressed`: honours `y_range: as_is`, cuts the sentinel frame.
- Test-only: `FHT_LIVE_TEE_RAW=1` writes raw **and** live for the same frames (frame-by-frame comparison, test W1); `FHT_LIVE_ENCODER_ARGS` replaces the encoder (CI uses libx264);
  `FHT_LIVE_QUEUE`.
- `tools/hwenc/live_selftest.py`: unworn synthetic test (below).
- `recorder/test_livehw.py` (8 tests, run by CI's discovery): encode, check, unscaled read-back, receiver rows identical to raw, failing encoder fails the take and two failures
  switch to raw, queue-full drops counted, packet-count mismatch fails, tee mode, previews from a live take.

## Failure handling (every case ends in a failed take or raw, never a silent bad file)

| What goes wrong | Result |
|---|---|
| encoder process cannot start / dies mid-take / pipe closes | take fails with the reason; partial files removed; the check shows "live encode FAILED: ..." and the take is retaken |
| encoder too slow, queue full | frames dropped and counted; more than 1 % dropped fails the take |
| packet count is not n or n+1 | take fails |
| a stored sample decodes below 28 dB from what was sent | take fails |
| two failed live takes in a run | `live_disabled`: the remaining takes of the run record raw; the app should show "recording without compression" |
| ffmpeg or the encoder hangs | `finish` kills it after 60 s and fails the take |
| head tracking / compositor trouble | unchanged: `headwatch` stops the run as for raw |

## Hand-off to the app thread (recorder/handrec; nothing changed there yet)

1. Setting `record_mode`: `"raw"` (default) or `"live"`; in live mode the record command gets `--live-hw` (and `--live-bitrate`). Keep the existing `compress`/`compress_codec`
   settings: live takes need no compression (`compress.needs_compress` is already false for a take without raw files).
2. Status/card text for a live take failure and for the switch to raw after two failures.
3. Space estimate (`EST_BYTES_PER_FRAME`) is for raw and stays conservative for live; nothing to change.
4. The review screen and "delete my recording" work on take folders; live takes hold `cam*.h264_live_b16.h264` + `compressed.json` instead of `cam*.raw*`: any code that globs `cam*.raw*`
   needs to include them (grep in handrec showed `compress.py` and the outbox only; confirm).
5. The PC side already reads `compressed.json`; labelling reads through `autolabel.decode_compressed`.

## Test plan (nothing goes on the headset until Trolli says; each step announced, time-boxed, stop on any tracking fault)

Install: copy only `recorder/` and `tools/hwenc/` of this branch to `~/live-hw-test` on the Frame and run from there (no change to the installed app, no SteamVR restart,
no tracker patch). Backups are therefore not needed; remove the folder to undo.

**Gate 0, PC (done / repeat before the headset):** `python3 -m unittest discover -s recorder -p 'test_*.py' -t recorder` all green, CI green, review of the diff by a second pass.

**U, headset on the desk, awake, not worn, no cameras needed (about 15 min):**
- U0 read-only: `bash probe.sh` (already done today), check `fuser /dev/video-enc0` is free.
- U1 (2 min) `python3 -I live_selftest.py --seconds 30`: four synthetic cameras at 36 fps through the real encoder. Pass: take ok, 0 dropped, **range check decoded min/max 0/255 and mean error below 2**
  (this decides item 2 above), spot PSNR above 33, written about 8 MB/s or less, CPU well under one core, submit() median below 2 ms and p99 below 10 ms.
- U2 (3 min) `--seconds 120 --fps 45` (stress, 25 % over the real rate): no drops, no frame-count refusals; repeat 3 times; log any failure text.
- U3 (3 min) failure injection: `--kill-at 10` must fail the take with a reason; `--stall-at 10` (3 s freeze) must either pass with under 1 % dropped or fail with "too slow", never pass with dropped frames uncounted.

**W, worn, short and announced (Trolli in the headset; about 25 min; each step 30-60 s, and I stop at the first tracking or compositor fault):**
- W1 tee (about 20 s of recording): `record_shots.py run --light C --group 1 --auto --live-hw --keep-all ...` with `FHT_LIVE_TEE_RAW=1`, so the same frames go to raw and to live. Pass: take ok, frame counts equal,
  decoded live frames vs raw frame by frame (PSNR above 33, no shifted frames, check_stream.py), `agree` label agreement vs raw on the PC (target within 1 point of the offline 16M result, 98 %). 1.3 GB of raw: delete afterwards.
- W2 live only, 5 minutes, one real group: disk MB/s (`/proc/diskstats` sampled each second; target at most 10 MB/s, raw was 65), `vrcompositor`/SteamVR journal clean (no SIGXCPU, no
  "IMU only"), head tracking state via headwatch, CPU of recorder + ffmpeg (`top`), temperature rise against the baseline, dropped frames 0, take checks all green.
- W3 (only if W2 is clean) one 20-minute free-play session in live mode, then unworn: file sizes, `compressed.json` of every take, PC label agreement on three takes vs a raw reference from W1, checksums.
- Stop rules: any `Head tracking` fault, passthrough glitch, compositor message in the journal, a take failure other than a clean "live encode FAILED", or Trolli's word. After a stop: remove `~/live-hw-test`, the installed app is untouched.

**Results table to fill (docs/STATUS.md or here):** U1 range, U1 MB/s and CPU, U2 failures, W1 agreement, W2 disk MB/s, W2 CPU and temperature, W2 compositor/tracking, W3 label agreement.

**Go criteria for offering live mode in the app (still opt-in):** U1 and U2 clean, W1 agreement within 1 point of raw, W2 disk at most 10 MB/s, no compositor or tracking fault in W2 and W3, no failed live take in W2/W3 (a single failure with a clean fall-back is noted, two are a stop).
**No-go / removal:** per PROMOTION-RULES: keep raw default (it already is), record why in DECISIONS.md, close the PR, keep the branch 30 days.
