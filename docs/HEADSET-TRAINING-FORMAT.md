# Training recordings on the headset: every 3rd frame, hardware HEVC (Dec 22)

**Decision (Trolli, Dec 22 15:13 CET):** one data set. Every training recording is kept as every 3rd frame, compressed; new
recordings are saved that way by the app; test-room (benchmark) sessions stay lossless. This page is the app side.
Archive side: `docs/STORAGE-PLAN.md`, `train/shrink_session.py` (PR 55). Encoder facts: `docs/HEVC-HW-RESEARCH.md` (PR 54).

## What the app does
| Step | Where | What |
|---|---|---|
| Record | `record_poses.Receiver` (`record_shots.py --keep-every 3`, set by the app for every non-test run) | The cameras and the lit15 capture are unchanged. Of the recorded frames, every 3rd is written to `cam<n>.kept.raw` (`thin_pick`: the labeller's `pick_frames` rule; a frame darker than 0.6 x the running median of the last 40 is skipped and the next one taken). `frames.csv` still lists every recorded frame, `file_offset = k * w * h` as in a full raw take. `thinned.json` = `{stride, cameras: {node: {file, frames, kept, width, height}}}`, written last. |
| Take checks | `record_shots.clip_frames` | Read the kept frames (thinned.json). The live hand check and the card's pictures use `Receiver.snapshot`, which still sees every frame. |
| Encode | `handrec/compress.py` -> `encode_session.py --codec hevc_hw_qp26` | Only when the headset is set down (not worn, head still 10 min, no run, not on the review screen); paused (SIGSTOP) as soon as it may be worn. Pinned to cpus 0-3, nice 19, idle IO. Frames are padded to width x128, height x32. The driver's layout is read back (`hw_layout`): with an output crop rectangle v4l2-ctl reads crop-size NV12 frames and places them at the driver's stride itself; without one it reads a whole buffer (Size Image) per frame, so the driver's padding goes into the file (iris rounds Size Image up to 4 KiB: 462,848 for the 640x480 upper cameras; Dec 22 headset selftest). Any other layout is refused, sent through `v4l2-ctl` in runs of 150 frames (fixed QP 26, no B-frames, GOP 60), joined, then `hevc_metadata` writes crop + full range into the stream headers. |
| Check | `encode_session.check_all` | EVERY kept frame is decoded and compared with its raw frame (ffmpeg psnr, min 28 dB); frame count = len(kept); mean signed difference of 3 spot frames recorded (a range or padding mistake shows as an offset). |
| Result | take folder | `cam<n>.hevc_hw_qp26.hevc` (bare HEVC, decodes with `-pix_fmt gray` to the original w x h), `compressed.json` in the archive's shape (`cameras[node] = {file, frames, kept, width, height, bytes, sha256, source, source_bytes, source_sha256, psnr_min, psnr_mean, mean_diff}`, plus `codec`, `stride`), `frames.csv`, `thinned.json`. `cam<n>.kept.raw` is deleted only after every camera of the take passed. |
| Test set | `record_shots.keep_every` | `--purpose test` always keeps every frame, raw (the PC makes the lossless FFV1 copy, STORAGE-PLAN section 3). The compressor never touches full-raw takes. |

There is no setting to record training sessions raw again (the old `compress` / `delete_raw` settings are gone).

## If encoding fails, nothing is lost
- A take whose encode or check fails keeps `cam<n>.kept.raw` + `thinned.json`; no `compressed.json` entry is written for that camera and the session does not go to the outbox. The app retries at its next start (`add_pending`).
- The same take can be finished on the PC with the archive's software codec: `python3 recorder/encode_session.py SESSION --codec hevc_sw_crf22` (x265 medium crf 22, same compressed.json). Copying a session with kept frames to the PC is fine.
- Hardware encoder busy or missing, `v4l2-ctl`/`ffmpeg` missing, a different encoder layout, a cut kept file, a frame below 28 dB: all end the same way (frames kept, logged).

## Load
- While recording: writes drop to about a third (only kept frames are written); the pick costs one ~260-byte sample sum per frame (the guest filter already did the same).
- Encoding runs only when the headset is set down (Dec 17 rule: an encode while worn cost head tracking). The hardware encoder itself uses almost no CPU (PR 54: 0.08-0.12 s CPU for 150 pictures); the CPU work is padding the frames (Python) and the full decode check (ffmpeg). Off-device stand-in run: 45 kept frames of three cameras in 5 s CPU. **The real time per session on the headset is not measured yet** (headset test step 3).

## Tests
`recorder/test_thinned.py` (pick rule vs `pick_frames`, receiver layout, kept frames on disk, live view unchanged, test set keeps all, hardware path through `recorder/fake_v4l2ctl.py`, chunk joins, x265 fallback, failure keeps frames, layout mismatch, the iris 4 KiB padding with and without a crop rectangle, cut file), `handrec/test_compress.py`, `handrec/test_workflow.py` TrainingFormat + the real run in PracticeRun. A thinned take encoded this way was read with PR 55's `autolabel.Clip`: `pick_frames` picks exactly the kept frames, missing frames read as None.

## Headset test (unworn self-test, then one short recording)
`/mnt/project-files/hand-tests/handrec/INSTALL-DEC22-TRAINING-FORMAT.md`.
