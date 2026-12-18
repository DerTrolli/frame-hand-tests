# Compression decision: tonight's tests and morning data (Dec 17)

Trolli's plan: train round 3 on raw, repeat the compressed-vs-raw tests overnight on today's fresh data, and if compression makes no difference, keep only compressed copies and convert the existing recordings (about 240 GB) to save disk.

## Tonight's chain, after raw round 3 (in this order)
1. `codec_test.py agree` (finder r2_all, raw vs AV1 crf25) on every take of today's sessions. Laptop, CPU, under a minute per take. Report per session and per kind (palms, backs, crossing, lap, no-hands, dark).
2. Compressed-cache training: build a cache from the AV1 crf25 decoded frames of the same sessions and files as raw round 3, same split, same seeds (3). Score on the raw check pictures and on the compressed ones. PC, one heavy job at a time.
3. Compare to raw round 3 per seed: finds, boxes, side, and the hard holdouts (guest, new rooms, dark). Seed spread is about +-5 on the hard holdout, so a difference under that is no difference.

## Pass rule (set before the result)
Compression is "no difference" when, on every holdout, the compressed-trained mean is within seed spread of raw, and agree stays at 93% or more on hand-in-view takes. Lap and dark takes are judged separately: the lap take measured 84.6% on the guest recording, so those may need to stay raw or lossless.

## Morning decision table (fill with measured numbers)
| Option | Expected size of 240 GB | Risk |
|---|---|---|
| Keep raw (.raw.z, about 2x) | 240 GB (today's state) | none, costs disk |
| Lossless FFV1 | about 2.8x vs raw: roughly 85 GB if the 240 GB is uncompressed raw; less saving if it is already .raw.z | none for models; slower to write |
| AV1 crf25 | 19-64x measured on guest takes: roughly 4-13 GB | small flicker, lap detail untested |
| Hybrid: AV1 for hand takes, FFV1 for lap, dark and anything for finger models | between the two | needs the lap/dark result tonight |

Caveat: the measured ratios were against the app's raw frames. The owner recordings on the PC are mostly .raw.z (zlib, about 2x), so real savings against what is on disk are about half of the ratios above for owner data. Measure the on-disk size per session before quoting a number.

## Rules for the conversion (when approved)
Convert a copy first, check count and spot frames (`encode_session.py` does this), verify agree and scores, and only then replace originals. Never delete on the PC without Trolli's explicit go; the NAS stays a 1:1 copy of the final set (Dec 16 plan). Finger-model work (Dec 16 decision doc) keeps FFV1 masters until fingers are tested on compressed frames.
