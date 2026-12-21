# Finger labels on compressed recordings: test plan (Dec 21 2026)

Question (Trolli): hand finding survived compression (see COMPRESSION-DECISION.md); do finger labels? If yes, store training data compressed only
(maybe only every 3rd frame) and keep full-size raw only for the test set.

## What is measured so far (not verified again today; from project memory and docs)
- Hand boxes: retrained finders on HEVC / AV1 matched raw within seed noise up to 835x; finder agreement raw vs AV1 crf25 94-95%, vs H.264 HW 16M 95-96%.
- Fingers: **never tested.** COMPRESSION-DECISION.md keeps FFV1 masters "until fingers are tested on compressed frames". All finger labels so far
  (WiLoR + RTMPose, `wilor_label.py`) were made on raw / lossless frames. So the honest answer today is: not measured yet.
- Why fingers can differ: fingertips are a few pixels wide; codecs smooth fine texture and motion-blurred fast moves lose most. The finder only needs a box.

## Test (label level, one GPU job of ~minutes per arm; PC only after the dense pass finishes)
Same boxes, same frames, three frame sources, then compare the label files.
1. Pick sessions that stress fingers: g5 turned (lap rim), g3 crossed, g17 fast waves, one dark/low-light session, one normal sitting session.
2. Work on a COPY of each session (encode_session deletes raw unless `--keep-raw`; never point it at the originals):
   `cp -r SESSION /scratch/ft/S_av1 && python recorder/encode_session.py /scratch/ft/S_av1 --codec av1_crf25` (production codec); arm B = `--codec ffv1`
   (control: must give ~0 shift); arm C optional = H.264 HW 16M (`h264_hw_b16`, PR 39 branch only).
3. Label each copy with the same command as the bulk pass, `--sessions` limited, `--per-take` as in the raw run, own `--out` and `--claims` dirs
   (so the shared queue is untouched). Raw reference = existing output of the dense pass for the same takes (or relabel raw into its own out dir).
4. `python train/finger_codec_compare.py REF_OUT TEST_OUT --json result.json` (tool + test in this PR).
Output: shift of the 21 points and of the fingertips (fraction of crop side, same unit as the teacher-vs-teacher `dist`), tier flips, keep survival.

## Decision rule (written before any number exists; proposal, Trolli can change it)
Reference scale: WiLoR vs RTMPose differ by p50 1.4-1.8% of the crop (FINGER-TEACHER.md), keep band is <2%. A codec shift must be well under that.
Compressed-only storage is accepted for a session class when, for AV1 crf25 on that class:
- WiLoR all-point shift: p50 <= 0.5% and p90 <= 2%; fingertips p90 <= 3%;
- keep -> keep >= 90% and keep -> drop <= 3%;
- the FFV1 control shows p90 < 0.3% (otherwise the pipeline, not the codec, causes differences and the test is invalid).
A class that fails (likely fast waves or lap rim) stays FFV1; the rest can go AV1. Per class, not one global yes/no.
Weak spot: shift against a teacher is a proxy. The real check is a student trained on compressed labels/frames and scored on the raw check set (stage 2, once a finger student exists).

## Every 3rd frame (separate question, not answered by the label test)
Dense labels already use stride-3 boxes, so labels do not need the in-between frames. But the finder trains on all frames; dropping 2 of 3 is untested for it.
Cheap test (PC, ~12 min per run like r1): finder retrain on a cache with every 3rd frame only vs all frames, same split, 3 seeds, scored on raw test sessions.
Accept when inside seed spread (hard holdouts +-5 points). Finger student: same comparison later. Until then no frames are removed, and nothing is deleted without Trolli's explicit go.

## Run notes (Dec 21, PC)
- `~/finger/w/bin/python` is a symlink into the `handtrain` distrobox (python 3.12, torch 2.16.0+cu132); it resolves only inside the box. Run step 3 with `distrobox enter handtrain -- ...` (the PC used a user unit at nice 19).
- Step 2 ran with N=4 takes per session (77 GB free): raw 19 GB, FFV1 12 GB, AV1 crf25 1.9 GB. One g3 take is the no-hands ref take.
- Crops per arm: sitting-g1 2729, g3 2268, g5 2555, g17 795 = 8347 (25041 over three arms). Measured labelling rate about 965 rows/min (18:45-18:47 CET).
- The handtrain box has no ffmpeg: without it every FFV1/AV1 take is skipped ("No such file: 'ffmpeg'"). Put a shim on PATH (`exec distrobox-host-exec /usr/bin/ffmpeg "$@"`, host ffmpeg 9.0.3); RUN-PC.sh step 3 now refuses to start without ffmpeg on PATH.
- Raw arm wrote 6358 rows for 16 takes (the 8347 above counts crops before the 400-per-take cap); the comparison only uses rows present in both arms.
- Control that the FFV1 pipeline is lossless: `train/check_lossless.py RAW_TAKE FFV1_TAKE` (RUN-PC.sh step 5) compares decoded FFV1 with the raw bytes frame by frame. Unit-checked on a synthetic take (0 frames differ); real takes not run yet.

## Result (Dec 21, PC, 4 sessions, 16 takes, 6358 rows per arm; tool at 0f72cb8)
Shift vs raw as fraction of crop side. FFV1 arm: exactly 0 in every session, and 0 differing frames in the bit-exact check (control valid).
AV1 crf25 (WiLoR; rule: p50 <= .005, p90 <= .02, tips p90 <= .03, keep->keep >= .90, keep->drop <= .03):
| Session (kind) | rows | all p50 | all p90 | tips p90 | keep->keep | keep->drop | rule |
|---|---|---|---|---|---|---|---|
| sitting-g1 (normal) | 2729 | .0045 | .0173 | .0208 | .958 | .0012 | pass |
| g3 sweep (crossed, dark D) | 1255 | .0022 | .0103 | .0099 | 1.0 | 0 | pass |
| g5 turned (lap rim, dark D) | 1579 | .0040 | .0189 | .0228 | .955 | 0 | pass |
| g17 sweep (fast waves) | 795 | .0049 | .0144 | .0193 | .958 | 0 | pass (p50 close to limit) |
| pooled | 6358 | .0040 | .0161 | .0197 | .968 | .0006 | pass |
Not in the rule but noted: RTMPose fingertips on g5 lap rim p90 .0378 (above 3%), RTM all-points p90 .0282 there; tier changes 13% on g5 and g17 (crops sitting near the 2% line move across it); tails p99 .09-.12 pooled.
Sizes of the 16 takes: raw 19 GB, FFV1 12 GB, AV1 crf25 1.9 GB (10x smaller than raw here).
Limits: 4 sessions, one person (nail polish), no H.264 HW arm, shift against the teacher is a proxy (no finger student yet), every-3rd-picture test not run.
Verdict: by the pre-set rule AV1 crf25 is acceptable for finger-training data in all four kinds. Nothing is deleted without Trolli's explicit go; test sets stay raw/FFV1.
