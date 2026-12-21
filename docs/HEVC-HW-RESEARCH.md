# H.265 (HEVC) hardware encode on the Steam Frame: research and test plan

Status: research done Dec 21 (cloud, no device access); **nothing run on the headset yet**. Owner: thread "Get H.265 hardware encoding working on the headset".
Rule: every number below is either cited or marked "not verified yet".

## 1. What is known from our own tests (docs/HW-ENCODER.md, PR 39; docs/LIVE-HW-ENCODE.md, PR 47)
- Encoder node `/dev/video-enc0` -> video23, driver iris. Rate control only VBR/CBR, HEVC QP 1..51 listed, bitrate 1..245 M.
- `hevc_v4l2m2m` (ffmpeg n8.0.1) segfaults in userspace right after the header, nothing in dmesg. A one-off take did run (HEVC 16 M = 5.3 MB vs H.264 4.9 MB on the same take).
- With ffmpeg, HEVC size ignored QP (identical 16.0 MB). H.264 HW 16 M is as accurate as AV1 crf25 (95.1/96.3 % vs 95.2/94.2 %), but AV1 crf25 is 1.9x smaller.

## 2. Why ffmpeg's HEVC path is the likely culprit (not the hardware)
- A working open-source recorder runs **HEVC (default) and H.264 on this very encoder** (qcom iris, V4L2), directly, with no ffmpeg or GStreamer: [cryptofyre/framecorder](https://github.com/cryptofyre/framecorder) (README, `docs/how-it-works.md`, `src/encoder.rs`; read via fetch tool Dec 21, summary only). Its settings: capture queue HEVC/H.264 fourcc set first, raw queue NV12 (BT.709, limited range), crop rectangle if the driver pads, luma rows padded to 32 lines with chroma at `stride x aligned_height`, header mode 0 (separate), no B-frames, GOP = 2 x fps, **HEVC profile Main, tier and level computed from size/fps/bitrate (Annex A)**, VBR with peak 1.5x target (cap 245 M), or **fixed QP: frame rate control disabled and I/P QP set (HEVC ids 602/603)**, 4 MMAP buffers on the coded side, DMABUF or MMAP on the raw side, drain with the encoder stop command.
- ffmpeg's `libavcodec/v4l2_m2m_enc.c` (master, read Dec 21) only sets header mode SEPARATE, bitrate, frame-level rate control and GOP for HEVC. Profile, level and QP limits are set for H.264 but fall into `default: return 0` for HEVC. So iris is never told profile/tier/level for HEVC, which framecorder always does. That is a hypothesis for the encoder misbehaving; the segfault itself is in ffmpeg userspace and needs a backtrace (not verified yet).
- QP: framecorder's fixed-QP path suggests HEVC QP works when frame-level rate control is off; ffmpeg leaves it on, which would explain "size ignores QP". Not verified yet.
- Kernel side: the iris encoder (H.264 + HEVC, NV12 in) is upstream since 2025 and was tested with `v4l2-ctl` and GStreamer ([LWN cover letter](https://lwn.net/Articles/1034939/)). Hence the first test is `v4l2-ctl` streaming, no ffmpeg.
- Known side reports: HEVC hardware decode problems on the Frame at 7200x3600 ([SteamOS #3174](https://github.com/ValveSoftware/SteamOS/issues/3174), Main10 [#2946](https://github.com/ValveSoftware/SteamOS/issues/2946)); these are decode issues at VR video sizes, not our 1056x1024 grey encode.

## 3. Test plan (all encode tests announced, headset unworn, 1-2 min each)
1. `tools/hwenc/hevc_probe.sh` (read-only): exact control names, coded formats, debugger availability.
2. `tools/hwenc/hevc_direct.sh`: HEVC through `v4l2-ctl` on 1280x720 (aligned): VBR 8 M / 2 M and fixed QP 24 / 34, CPU decode check, PSNR, frame count. Pass = 90/90 frames, PSNR > 35 dB, QP changes size.
3. `tools/hwenc/hevc_ffmpeg_bt.sh`: backtrace of the ffmpeg crash (for the record and an upstream report; not needed if step 2 works).
4. If step 2 passes: 1056x1024 padded to stride 1152 on real takes, then size + label agreement vs AV1 crf25 and H.264 with the PR 53 harness (`train/finger_codec_compare.py`, `tools/finger-codec/RUN-PC.sh`) and PSNR / box agreement (`tools/hwenc/check_stream.py`, PR 39). A small C or Python V4L2 tool (like framecorder's encoder.rs) is the fallback if `v4l2-ctl` cannot set a control.
5. Verdict "near 1:1 replacement for AV1 crf25" only after step 4: same sessions, same metrics, size ratio and finger-shift rule from FINGER-COMPRESSION-TEST.md.

## 4. Why no AV1 encode (hardware), and is there a route?
- The Frame's SoC is a Snapdragon 8 Gen 3 (`qcom,sm8650`, node `qcom,sm8650-iris`), video device `/dev/video-dec0` ([SteamOS #2954](https://github.com/ValveSoftware/SteamOS/issues/2954)).
- Qualcomm's 8 Gen 3 product brief lists only decode for AV1 ("Hardware-accelerated H.265, VP9, AV1 decoder") and **HEVC** for video capture/encode; AV1 encode is not listed ([product brief](https://docs.qualcomm.com/bundle/publicresource/87-71408-1_REV_C_Snapdragon_8_gen_3_Mobile_Platform_Product_Brief.pdf); the product page only says "AV1 codec for video playback").
- Android Authority (Snapdragon 8 Elite Gen 5 launch): only Pixel 10 phones support AV1 encoding for video capture, "neither Qualcomm nor MediaTek supports this option" ([article](https://www.androidauthority.com/qualcomm-snapdragon-8-elite-gen-5-3599341/)). Qualcomm's newer chip adds APV capture instead. So it is a Qualcomm product decision (no AV1 encode block in this VPU generation), not a Valve driver gap.
- On the Frame, even AV1 **decode** is not exposed by Valve's iris fork (kernel 6.18), although mainline iris has it since Linux 7.0 and the firmware `vpu33_4v.mbn` contains AV1 decoder functions ([#2954](https://github.com/ValveSoftware/SteamOS/issues/2954)). The same issue gives no hint of an AV1 **encoder** in the firmware; "no encoder block" is the reading from Qualcomm's own lists, not verified on the device (a `strings` check of the firmware for `av1Enc` is a cheap read-only test, not run yet).
- Routes: (a) none for true hardware AV1 encode; a driver change cannot add a missing hardware block. (b) GPU/compute encode is not a realistic route (no AV1 encode path on Adreno in Mesa/Vulkan; not verified in depth). (c) HEVC hardware encode is the practical hardware path; AV1 stays a PC job (our PC encodes in ~70 s) or SVT-AV1 on the Frame CPU (56.7 mJ and 22.6 ms CPU per frame measured Dec 20, vs 3.1 mJ and 0.7 ms for H.264 HW).

## 5. Probe results on the Frame (Dec 21 ~19:33 CET, read-only)
- Coded formats H264 and HEVC; raw input NV12 and Q08C (QCOM compressed), 96x96 to 8192x8192, step 1.
- Control names: `sequence_header_mode` (0 Separate, 1 Joined, default 1), `hevc_i_frame_qp_value` (1-51, default 20), `hevc_p_frame_qp_value`, `hevc_b_frame_qp_value`; `video_b_frames` max 1, gop default 59, bitrate mode VBR/CBR, bitrate and peak up to 245M, `frame_level_rate_control_enable` default 1, `hevc_profile` Main / Main Still / Main 10, `hevc_level` 1.. (default 5), `prepend_sps_and_pps_to_idr`, `frame_skip_mode`, ltr, intra refresh.
- ffmpeg `hevc_v4l2m2m` exposes only num_output/capture_buffers. gdb, valgrind, coredumpctl present; no ffmpeg core dump listed.
- Firmware `vpu33_4v.mbn`: `av1enc` count 0 (supports "no AV1 encoder in the VPU firmware"; absence in a string count is not proof on its own).

## 6. Real-frame test (Trolli's ask, Dec 21): every 3rd camera picture, HW HEVC on the headset, vs AV1
Tool: `tools/hwenc/hevc_take_test.py` (frame step on the Frame, pc step on the PC). It takes one raw take (gray w x h per frame, as recorded), keeps every 3rd picture (like r4_third_s1's cache), pads to the encoder layout (1056x1024 -> 1152x1024, checked against the layout `v4l2-ctl` reports, stops on mismatch), encodes with the iris encoder directly (fixed QP 22/26/30/34, VBR 4/8/16 M), then the PC decodes, compares the Y plane to the original (median/min PSNR per picture), and encodes the same pictures as AV1 crf25 and crf30 (libsvtav1 preset 10, as the recorder). Offline check with a synthetic take and software x265 stand-ins passed the PC step (the Frame step is untested until run). Not yet included: finder box agreement and finger shift on the decoded pictures (next, with the PR 53 harness, after sizes and PSNR look sane). AV1 here is encoded from the every-3rd pictures too, so the size comparison is like for like; note that the every-3rd stream has 3x larger motion between pictures than the recorder's normal stream, which can change both codecs' sizes.

## 7. Real take results and usability plan (Dec 21)
Take g5 both_lap_rest_1, node 0, every 3rd picture, 150 pictures 1056x1024 (raw gray 162,201,600 B). Headset hardware HEVC (fixed QP, via v4l2-ctl, encode CPU 0.08-0.12 s for all 150 pictures) vs AV1 (libsvtav1 preset 10 as the recorder), Y-plane PSNR per picture, median / min:
| arm | bytes | ratio | PSNR p50 / min |
|---|---|---|---|
| hevc qp22 | 41,877,450 | 3.9x | 36.80 / 36.32 |
| hevc qp26 | 26,197,424 | 6.2x | 33.51 / 33.32 |
| av1 crf25 | 27,536,000 | 5.9x | 33.53 / 33.10 |
| av1 crf30 | 17,491,164 | 9.3x | 31.43 / - |
| hevc qp30 | 12,981,402 | 12.5x | 30.70 / 30.60 |
| hevc vbr16 | 10,327,428 | 15.7x | 29.35 / - |
| hevc vbr8 | 5,379,361 | 30.2x | 28.27 / - |
| hevc qp34 | 3,758,888 | 43.2x | 28.47 / 28.36 |
| hevc vbr4 | 2,952,210 | 54.9x | 27.23 / - |
Reading: qp26 equals av1 crf25 in size and PSNR on this take; fixed QP is better than VBR at the same size (vbr8 5.4 MB 28.27 dB vs qp34 3.8 MB 28.47 dB). One take, PSNR only.
Next: `tools/hwenc/RUN-PC-HEVC.sh` (steps 1-4): software x265 / AV1 crf35-45 arms on the same pictures, then finger shift + tier (WiLoR + RTMPose, PR 53 tools) on decoded frames only, for hevc qp26/30/34 vs av1 crf25/30/35 against raw, with the PR 53 rule set (p50<=.005, p90<=.02, tips p90<=.03, keep->keep>=.90, keep->drop<=.03). Box agreement (finder) is a separate step via finder eval on the same arm folders.

### Step 1 result (PC, same 150 pictures): software HEVC and AV1 arms
Table (bytes / PSNR p50): hw qp22 41.9 MB 36.80; x265 medium crf20 40.5 MB 36.27; av1 crf25 27.5 MB 33.53; hw qp26 26.2 MB 33.51; x265 m crf24 25.3 MB 32.52; av1 crf30 17.5 MB 31.43; x265 veryslow crf28 14.5 MB 30.51; hw qp30 13.0 MB 30.70; x265 m crf28 11.6 MB 29.55; av1 crf35 8.2 MB 29.19; hw vbr8 5.4 MB 28.27; hw qp34 3.76 MB 28.47; x265 m crf32 3.32 MB 27.76; av1 crf40 3.31 MB 28.00; av1 crf45 0.92 MB 27.28; x265 m crf36 0.46 MB 27.01.
Reading: the hardware encoder is not worse than software x265 medium at the same size (about 1 dB better at ~13 MB and ~26 MB) and about equal to x265 veryslow; a PC x265 encode at a size-matched setting gives the same quality class, not identical files. Caveat: hardware streams carry Y as is, the AV1/x265 arms go gray -> yuv420p (limited-range squeeze) and back, which costs a little PSNR at high quality; the recorder's AV1 has the same squeeze, so this is the real comparison for the recorder but not a pure codec comparison. At about 28 dB AV1 crf40 and hw qp34 are equal (3.3 vs 3.8 MB, 28.0 vs 28.5 dB); at ~29 dB hw interpolates to ~5.6 MB vs av1 crf35 8.2 MB (interpolation, not measured). One take, PSNR only.

### Step 2-4 first run unusable, rerun plan (Dec 21)
The first run used both_lap_rest_1 (4 labelled crops, 1 on a decoded frame, n=1). Rerun on takes with many labelled rows: g5 sweep_turned both_low_use_1 (858) and both_low_use_2 (713), g3_sweep both_cross_right_first_1 (757), sitting-g1 both_palms (717); the whole take is encoded (MAX=0) so every labelled row can fall on a decoded frame (every 3rd). Run sheet now takes TAKES="session/take ..." and HWROOT/<take>/qp*.hevc. Open: av1_crf25 arm folder was 1.3 GB vs 621 MB for the others (unexplained; the run sheet now prints the cam raw size of every arm, which must be identical).

### Step 1 on three whole takes (PC, Dec 21 19:13), PSNR p50 / bytes
- low_use_1 (199 pictures, raw 215,187,456 B): hw qp26 35.6 MB 33.52 dB vs av1 crf25 37.7 MB 33.61; hw qp30 18.0 MB 30.67 vs av1 crf30 24.2 MB 31.39 (av1 crf35 11.6 MB 29.12); hw qp34 5.4 MB 28.36 vs av1 crf40 4.8 MB 27.90.
- cross_right_first_1 (271 pictures, raw 293,044,224 B): hw qp26 47.8 MB 33.46 vs av1 crf25 50.8 MB 33.73; hw qp30 24.1 MB 30.66 vs av1 crf30 32.9 MB 31.41 (crf35 16.2 MB 29.15); hw qp34 7.4 MB 28.34 vs av1 crf40 6.7 MB 27.87.
- both_palms (180 pictures, raw 194,641,920 B; little motion): hw qp26 3.18 MB 36.41 vs av1 crf25 2.07 MB 36.05; hw qp30 0.62 MB 35.49 vs av1 crf35 0.35 MB 35.63 and crf30 0.76 MB 35.82; hw qp34 0.217 MB 34.84 vs av1 crf40 0.221 MB 35.49.
Reading: on the two moving takes hardware HEVC is about equal to AV1 at the crf25-equivalent point and somewhat smaller than AV1 crf30-35 at equal PSNR; on the nearly static take AV1 is clearly smaller (about 1.5-1.8x at the same PSNR). Finger/box results still pending.

## 8. Finger check, hardware HEVC vs AV1 (PC, Dec 21 19:47): 1,258 matched rows pooled over three takes
Reference: raw frames, same boxes, WiLoR + RTMPose, decoded every-3rd pictures only. Rule set (fixed before the result, FINGER-COMPRESSION-TEST.md): p50<=.005, p90<=.02, tips p90<=.03, keep->keep>=.90, keep->drop<=.03.
| arm (size-matched pair) | WiLoR p50 / p90 | fingertips p90 | keep->keep | keep->drop | tier changed |
|---|---|---|---|---|---|
| hw hevc qp26 | .0011 / .0165 | .0184 | .9956 | 0 | 1.59 % |
| av1 crf25 | .0010 / .0169 | .0191 | .9947 | 0 | 1.59 % |
| hw hevc qp30 | .0023 / .0166 | .0183 | .9885 | 0 | 2.23 % |
| av1 crf30 | .0016 / .0170 | .0199 | .9921 | 0 | 2.15 % |
| hw hevc qp34 | .0031 / .0186 | .0212 | .9735 | 0 | 3.50 % |
| av1 crf35 | .0025 / .0182 | .0206 | .9815 | 0 | 3.50 % |
**Verdict (qp26 vs crf25):** hardware HEVC qp26 is indistinguishable from AV1 crf25 on finger labels (differences in the third decimal, tier changes identical) and passes every rule; qp30 and qp34 also pass but drift a little more than their AV1 partners in p50 and keep->keep. Together with the PSNR results (equal on moving takes, AV1 about 1.5-1.8x smaller on a near-static take) hardware HEVC qp26 is a usable near-1:1 replacement for AV1 crf25 for what the finger labeller sees. Limits: three takes, one person, proxy teacher (no finger student yet), finder box agreement not yet run, p50 values are lower than the Dec 21 AV1 test because only decoded every-3rd pictures with labelled rows are compared (not verified to be the only reason). Steps 6-7 (software x265 medium crf22, the archive codec) pending.

## 9. Archive codec check: software x265 medium crf22 vs raw (PC, Dec 21 22:27, same 1,258 rows, 3 takes pooled)
WiLoR all points p50 .00086 / p90 .0146 / p99 .0251; fingertips p90 .0156 / p99 .0439. RTMPose all points p90 .0085 / p99 .0410; fingertips p90 .0089 / p99 .0614. keep->keep .9974, keep->drop 0, tier changed 1.27 %.
Verdict: passes every rule (p50<=.005, p90<=.02, tips p90<=.03, keep->keep>=.90, keep->drop<=.03) and is slightly tighter than hw qp26 (keep->keep .9956, tips p90 .0184) and av1 crf25 (.9947, .0191). Size (PSNR runs): about 17 % larger than AV1 crf25 on the lab sweep. Same limits as section 8: three takes, one person, proxy teacher, finder box agreement not run. Basis for the bulk conversion decision, which is Trolli's (nothing deleted).
