# Using the Frame's hardware video encoder for recording

Status: research + untested kit (Dec 19 2026). Nothing here has been run on the headset yet. Goal: compress the hand-recording
camera frames (8-bit grey, 4 cameras, today raw, AV1 on the PC afterwards) on the headset without the CPU load that knocked head
tracking to IMU-only on Dec 17 (software AV1: 112-134 % CPU, worn).

## What we know (with sources)

| Fact | Evidence |
|---|---|
| Frame = Snapdragon 8 Gen 3 (SM8650); mainline device tree arrives in Linux 7.4 | [Phoronix](https://phoronix.com/news/Steam-Frame-FR-Linux-7.4) |
| Its video block is driven by the mainline **iris** V4L2 driver. SM8650 decode is tested upstream; `/dev/video-dec0` is visible on the SteamOS host | [iris 10-bit series, SM8550/SM8650](https://ratatoskr.run/linux-arm-msm/2026/06/17076781/t), [Valve Lepton decoder item](https://mixed-news.com/en/valve-steam-frame-lepton-hardware-video-decoder-work-item/) |
| iris **encoder** (H.264 + H.265, NV12 in, MMAP, no USERPTR) was added upstream in 2025; v4l2-compliance 54/54 on SM8250 and SM8550. Upstream tests used `v4l2-ctl` and GStreamer `v4l2h264enc`/`v4l2h265enc`, not ffmpeg | [LWN cover letter](https://lwn.net/Articles/1034939/) |
| Encoder control batch 2 (intra refresh, LTR, B-frames, layers) tested on SM8650-HDK in places; no AV1 encode, no lossless, no 10-bit encode in any of it | [iris encoder batch2 v7](https://ratatoskr.run/linux-arm-msm/2026/05/8998395/t) |
| **Input alignment**: the driver rounds the NV12 input to width x128 and height x32 (`iris_venc_s_fmt_input`, `bytesperline = ALIGN(width,128)`); Qualcomm's NV12 layout is stride align 128, scanlines align 32 (Y), 16 (UV) | [iris_venc.c](https://codebrowser.dev/linux/linux/drivers/media/platform/qcom/iris/iris_venc.c.html), [msm_media_info.h](https://android.googlesource.com/kernel/msm/+/android-wear-7.1.1_r0.20/include/media/msm_media_info.h) |
| iris maps min/max QP and I/P/B QP controls and `V4L2_CID_MPEG_VIDEO_BITRATE_MODE`; which modes are allowed is per-platform (not confirmed from source for SM8650) | [iris_ctrls.c](https://codebrowser.dev/linux/linux/drivers/media/platform/qcom/iris/iris_ctrls.c.html) |

Not found on the web (the probe answers these): the SteamOS kernel version on the Frame, whether the encoder node is
`/dev/video-enc0`, the allowed rate-control modes on SM8650. Valve's kernel is not public in a way I could confirm; do not guess.

## What we measured on the Frame already (project files, Dec 14-16)

- ffmpeg n8.0.1 on the Frame has `h264_v4l2m2m`/`hevc_v4l2m2m`, libx265, libsvtav1, rav1e, libaom, vulkan; no VAAPI driver; GStreamer 1.28.1 installed ([frame-ffmpeg-bench.txt](/mnt/project-files/frame-ffmpeg-bench.txt), [frame-encoder-raw.txt](/mnt/project-files/frame-encoder-raw.txt)).
- Frame Cord's H.264 path **works and is cheap**: 1280x720 NV12 from `scale_vulkan`, `h264_v4l2m2m -b:v 2500000`, ~11 % of one core while streaming ([frame-cord-hw-golive.md](/mnt/project-files/frame-cord-hw-golive.md)). Output decodes as normal High profile. Caveats there: no extradata, so SPS/PPS only once; "driver does not permit changing the time per frame".
- On our camera frames (width 1056, grey -> `format=nv12`) the same encoders **produced decodable but wrong pictures (PSNR 12.5 dB)**, HEVC size stayed 3.25x whatever `-qmin/-qmax`, H.264 12.3x, CPU 140-350 % of a core ([codec run 3 log](/mnt/project-files/hand-tests/codec/run3_encode_hw.log)). The 140-350 % is suspicious for hardware: it probably includes ffmpeg's own gray->NV12 conversion and copies, which the new test separates from the encoder.

## Working theory (to be proved by step B)

1. **Stride bug, not a broken encoder.** 1280 is a multiple of 128 (Frame Cord works); 1056 is not (driver stride 1152). ffmpeg's `v4l2m2m` wrapper writes rows at the frame width, the driver reads rows at 1152, so rows shear: PSNR ~12 dB. The earlier "pad to 64" try (RUN2b step d) was not enough: it needs **128 wide, 32 high**. Fix: `pad=ceil(w/128)*128:ceil(h/32)*32` before the encoder, and `crop=w:h:0:0` after decoding (the decoder side of `codec_test.py` now does this, a no-op for unpadded files).
2. **QP ignored**: ffmpeg only passes `-qmin/-qmax` as min/max QP limits; in bitrate-controlled VBR/CBR the rate controller can ignore them. A constant-QP or constant-quality mode, if iris exposes one, has to be set as `video_bitrate_mode` (ffmpeg cannot set it) or via GStreamer `extra-controls`. If no such mode exists, use CBR at a high bitrate (still ~3-12x smaller) or give up on quality control.
3. **CPU**: the encode itself should be near zero; the conversion `gray -> nv12` costs CPU unless done as a plain pad (chroma plane constant 128). The recorder can write NV12 directly: Y plane = camera frame, UV = constant, no conversion.

## Risks and rules

- Hardware HEVC on SM8650 is reported flaky ("HEVC issues reported on 8 Gen 3", from the Dec 19 hand-off; not re-verified): prefer H.264 first, HEVC second. H.264 Main/High only supports 8-bit 4:2:0, fine for grey.
- Lossless is not possible: NV12 + 8-bit H.264/H.265 lossy only. Our PC checks show the finder matches raw up to HEVC QP30 / AV1 crf35, so lossy is acceptable ([COMPRESSION-DECISION.md](COMPRESSION-DECISION.md)), but this must be re-checked on HW output (step 4 below).
- All tests unworn, headset on the desk and awake, one job at a time, `nice 19`. A bare stream only (no `.mkv`: no extradata, the muxer hangs; always kill after a timeout).
- Do not run on the headset while a recording or SteamVR session is active (encoder is shared with the compositor's video use? unknown: probe shows who holds the node).

## Test order (one conversation, about 10 minutes of Frame time)

Files: `tools/hwenc/probe.sh` (read-only), `tools/hwenc/hwtest.sh` (steps A-E). Each prints `RESULT ...` lines.

1. **Probe** (read-only, 5 s): `bash probe.sh | tee hwenc-probe.txt`. Answers kernel, nodes, iris module, formats, all rate-control controls, ffmpeg/GStreamer elements, who has the node open.
2. **A** (1 min): 1280x720 testsrc, H.264 + HEVC round trip. Pass = PSNR above 35 dB. If A fails, the encoder is not usable at all right now and we stop.
3. **B** (2 min): the stride test on our own take, padded 1152 wide, with and without padding the height. Pass = PSNR above 35 dB and the unpadded control stays near 12 dB. This is the key test.
4. **C** (3 min): bitrate sweep 1/4/16/60 M and qmin=qmax 16/28/40, both codecs. Shows whether size/PSNR respond. If sizes are identical, QP is ignored; go to E.
5. **E** (3 min, only if C shows no control, and the probe lists the controls): GStreamer with explicit `video_bitrate_mode` (0 VBR, 1 CBR, 2 CQ if offered).
6. **D** (about 1 min): full take at the best setting for CPU %, fps, size; compare with software AV1 lp2 (119 fps, 280 % CPU) and the Dec 17 incident.
7. **PC side**: copy `hwtest-out` back; import with the existing tool: `codec_test.py import hwtest-out/<setting> RUN --codec frame_hw_<setting>` (the file names `<stream>.h264|hevc`, `times.tsv` optional), then the label-agreement check from the AV1 test (finder raw vs compressed, `compare_labels.py`, same sessions as `COMPRESSED-VS-RAW-GUEST.md`; the "Fix labelling of hands in the lap" thread owns the labeller). Target: agreement within the ~5 % flicker floor (AV1 crf25 was 95.2/94.2 %).

Decision rule: ship HW encode in the recording app only if B passes, D shows < 15 % of one core while written to disk with the headset worn-equivalent load, and the agreement check matches AV1 crf25 within noise. Otherwise stay on raw + PC compression.

## Open questions the probe/test will close

Kernel version; node names; allowed rate-control modes; whether ffmpeg or GStreamer or direct V4L2 (`v4l2-ctl --stream-*`, the upstream test method) is the right integration for the app; how many instances can run at once (4 cameras = 4 sessions; iris supports several instances but the firmware has a macroblocks-per-second budget); whether the compositor's use of the video block conflicts.

## Before HW takes reach labelling (from the Dec 19 consistency review, D7)

The crop for padded streams is only in `codec_test.py` and `codec_files.py`. `train/autolabel.py` and `recorder/encode_session.py` read takes their own way and would reject or mis-read padded hardware-encoded takes. If step B passes and HW encode is adopted, first add one shared decode helper (decode, crop to the take's width/height, check frame count) and use it in all four places. Not done yet, because nothing hardware-encoded exists to feed them.

## First device run, Dec 20 2026 (headset unworn, battery, screen on)

Raw outputs are in the project files (`hwenc-*-20261220.txt`). Settled:
- Node `/dev/video-enc0` -> video23 (iris_driver); ffmpeg n8.0.1 has h264/hevc/vp8 `v4l2m2m`; no `v4l2h264enc` / `v4l2h265enc` in GStreamer (so step E is dead: ffmpeg is the integration route).
- Controls: bitrate_mode 0..1 only (VBR default, CBR), bitrate 1..245 M, HEVC QP 1..51. **No constant-quality mode.**
- **H.264 works**; step A: aligned 1152x1024, PSNR 51.7 dB, 1343 fps. **HEVC (`hevc_v4l2m2m`) segfaulted in ffmpeg right after the header on testsrc2** (no iris messages in dmesg: a userspace crash); on our take it ran. Treat HEVC as unreliable; use H.264.
- Bitrate controls size for both codecs. QP controls size only for H.264 (qp16 12.4 MB .. qp40 0.31 MB); HEVC size ignores QP (identical 16.0 MB). The unpadded control reproduces the old failure (12.4 dB), so the stride theory holds for the failure.
- 1056x1024 take, 90 frames, 162 MB raw: H.264 16 M = 4.9 MB (33x), HEVC 16 M = 5.3 MB (31x).
- **Not settled**: quality. The PSNR helper compared bare-stream timestamps; one file gave 29.1, 38.3 and 44.0 dB. Fixed offline (decode to raw, compare by index). Needs the rerun.
- CPU: the 275-340 % is mostly ffmpeg's own pad + gray->NV12 + file read at 400-700 fps, not the encoder. Step F measures the encoder alone.
- Energy, first (flawed) run: encode windows were only ~9 s (sw) and ~4 s (hw), so the table's averages were mostly idle. Reading the raw csv by hand: software AV1 ~+10 W over the 7.7 W idle for ~1600 frames (~60 mJ/frame), hardware ~+4.5 W for ~1800 frames (~10 mJ/frame, includes ffmpeg pad/convert): about 5-6x lower, indicative only (4 samples). Battery watts are noisy (+-1.5 W per second); `energy.sh` v2 gives the proper figure.

## Rerun, Dec 20 2026 (battery, unworn): efficiency settled, quality check next

Energy v2 (baseline 7.56 W discharging; windows 34 s sw, 36 s hw; project files `hwenc-energy2-rerun.txt`, `hwenc-power-rerun.csv`):

| | fps | net watts | mJ per frame | CPU ms per frame (process) |
|---|---|---|---|---|
| software AV1 (svt p10 crf35, lp2, grey in) | 178 | +10.1 | 56.7 | 22.6 |
| hardware H.264 16 M (padded NV12 in) | 621 | +1.9 | 3.1 | 0.7 |

About 18x less energy and 32x less CPU per frame. At the recorder's ~130 frames/s (4 cameras) that is ~2.9 cores for AV1 against ~0.09 core for the hardware encoder (the app must hand over padded NV12; ffmpeg's own pad/convert costs ~2.6 cores at 450 fps, so write NV12 directly or accept ~0.3-0.7 core).
Step F (encoder only, padded NV12 in, 16 M): 647 fps, 58 % of the process, PSNR 39.9 dB, 33x smaller than raw in B.
PSNR in step B stays unstable (same file 29.1 / 38.9 dB between runs) even though the decode is now by frame index: suspect decoded frames that are broken or shifted (hardware rate control dropping frames, missing parameter sets), which a mean hides. `tools/hwenc/check_stream.py` (PC, numpy + ffmpeg) prints per-frame PSNR, the worst frames, decode determinism (1 vs 4 threads) and the nearest reference frame.
`recorder/encode_session.py` has a new codec `h264_hw_b16` (pad to x128/x32 before the encoder; decoders crop back, also in `train/autolabel.py`); it only runs on the Frame.

Go/no-go stays the label-agreement check against raw on the same two sweep sessions as the AV1 curve (crf25: 95.2 / 94.2 %): see the run sheet.

## Bitrate sweep and failures, Dec 20 2026 (label agreement vs raw, finder r1)

| | S1 same | S2 same | ratio S1/S2 | IoU S1/S2 | PSNR S1/S2 |
|---|---|---|---|---|---|
| HW H.264 2 M | 92.6 % | 94.3 % | 128x / 129x | .943 / .959 | 34.2 / 38.6 |
| HW 4 M | 93.2 % | 94.8 % | 65x / 65x | .946 / .963 | 34.6 / 39.2 |
| HW 8 M | 93.4 %* | 95.1 % | 32x / 33x | .943 / .966 | 35.4 / 40.0 |
| HW 16 M | 95.1 % | 96.3 %* | 16x / 16x | .962 / .974 | 36.7 / 41.4 |
| AV1 crf25 | 95.2 % | 94.2 % | 43x / 357x | .958 / - | 35.5 / - |

\* one take of S1 (8 M) or two of S2 (16 M) failed to encode and are missing from that set, so the frames compared differ. The finder's own flicker floor is ~5 %, so differences of one point are noise; S1 (fast sweeps) is the more sensitive one.

Reading: hardware rate control is roughly constant-bitrate, so the ratio is fixed (32x at 8 M) whatever the picture, while AV1 reaches 357x on static content. AV1 stays the smallest option; hardware H.264 wins on CPU and energy while it runs. 16 M matches AV1 crf25 quality; 8 M is within ~2 points on S1 and equal on S2; 4 M and 2 M lose 2-3 points on S1.
Failures are intermittent (2 of 14 takes at 16 M, 1 of 42 take-encodes in the sweep, a different take each run, none when re-run alone), the error text was lost. `encode_session.py` now keeps `encode.log` in every session (one block per attempt with the full ffmpeg error), retries a hardware take once, then falls back to AV1 when `--fallback` is given.

## Real footage, Dec 20 2026 afternoon (8 sessions, 38.7 GB raw, h264_hw_b16, headset on charger, unworn)

Files: `hwenc-today-agree-b16-20261220.json`, `hwenc-today-enc-logs-20261220.tar.gz`.
- Size 10.5x on every session (38.7 GB -> 3.68 GB): hardware rate control is ~constant bitrate, so no gain on static scenes. Earlier AV1 crf25 gave 43x (S1) to 357x (S2) on sweeps.
- Speed 67-77 camera frames/s per session; 54-134 s wall, ~2 cores busy, ~27 ms CPU per camera frame, temperature 40-48 -> 56-63 C. 1 failure in 70 takes ("decoder finds 661 frames, frames.csv lists 662", g14 both_top_near_1), fine on the automatic retry.
- Agreement "same" 96.2-98.7 %, PSNR 33-39.5, IoU 0.93-0.96 except living g9 0.837.

**The "same" metric is dominated by empty pictures.** `same_as_raw` counts every picture, including those where neither version finds a hand (94 % of g9's pictures). Lost/extra are normalised by the *raw hand count*, which is small: g9 has 0.058 hands per picture = ~180 hands over 3088 pictures, so "15.2 % lost" is ~27 hands and the IoU 0.837 is a mean over those 180. Hand counts per picture agree (g9 0.058 vs 0.053, g8 0.122 vs 0.130), so there is no systematic loss, only flicker around the 0.3 threshold on rare, probably small or edge hands. The honest comparison is the same session through AV1 crf25: if AV1 shows the same g9 lost/IoU, it is the finder, not the codec.

**Why 27 ms CPU per frame, not 0.7 ms.** The 0.7 ms was ffmpeg alone, reading a prepared NV12 file (step F). `encode_session.py` also: decompresses `.raw.z` in Python, pipes 1.1 MB frames to ffmpeg, lets ffmpeg pad and convert gray to NV12, then runs the safety check = a full software H.264 decode (`-count_frames`), three spot decodes (each decodes from the start) and a second pass over the raw file; plus sha256. encode.log now prints encode and check ms per frame separately (commit after 5b8b2cf), so the split is measured on the next run. Expected: the hardware encoder is a small share; the check costs about as much as encoding.

At ~2 cores, this pipeline is not lighter than AV1 with one thread (115 % CPU, 46 fps, Dec 16). The hardware advantage (18x energy, 32x CPU per frame) only exists on a path that feeds camera frames to the encoder without zlib, conversions or a decode check.

## AV1 control on the same real sessions, and the recommendation (Dec 20 2026)

| session | AV1 crf25: ratio / same / lost / extra / IoU / max err | HW H.264 16M: same ratio columns |
|---|---|---|
| g8 | 22.2x / 98.2 / 7.5 / 7.5 / 0.910 / 113 | 10.4x / 98.0 / 5.0 / 11.4 / 0.932 / 75 |
| g9 | 23.5x / 98.6 / 17.4 / 6.2 / 0.820 / 112 | 10.5x / 98.7 / 15.2 / 6.7 / 0.837 / 77 |
| g14 | 12.1x / 99.2 / 3.9 / 3.4 / 0.946 / 94 | 10.5x / 98.7 / 5.3 / 6.8 / 0.929 / 90 |

AV1 totals 569 MB against 1086 MB for hardware (raw 11.38 GB): AV1 is ~1.9x smaller on these takes (not 4x: real footage is busier than the sweeps). g9's high loss and low IoU appear with both codecs, so they come from the session (rare, small or edge hands), not the codec. Quality is equal within noise. The PC encoded the three sessions with AV1 at 4 threads in 62-77 s.

**Recommendation.**
1. Default stays AV1 crf25, compressed unworn (as the app does today, on the headset when set down, or on the PC). Hardware H.264 is no better in quality, ~2x larger, and the current pipeline still uses ~2 cores.
2. Keep `h264_hw_b2/b4/b8/b16` as an opt-in setting (`compress_codec`), automatic retry + AV1 fallback, `encode.log` always on. No UI, no default change.
3. Worth building only as a live path (camera frames straight to the hardware encoder while recording, NV12 prepared once, no raw write, no decode check): cuts disk writes from ~65 MB/s to a few MB/s (raw writes killed the compositor on Dec 14/15) and costs ~0.5 core by estimate. That is a recorder change and a decision for Trolli; it must be measured worn before any default.
4. Open: HEVC crash cause, the intermittent frame-count failure (1 in 70 takes, fine on retry; stress run in the run sheet).
