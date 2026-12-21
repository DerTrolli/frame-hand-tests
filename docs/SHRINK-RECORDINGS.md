# Shrinking training recordings (compressed, labelled frames only)

Status: tool built and unit-tested (synthetic take, AV1 and x265). Not yet run on real data. Trolli's go: Dec 21 2026.

## Plan (Trolli, Dec 21)
1. Copy the raw training sessions NAS -> laptop (`~/lab/shrink/data`), checksum pass. Bench sessions (`_bench[a-z0-9]*(_|$)`, see BENCHMARK.md) are never copied or converted.
2. Convert on the laptop into a NEW folder next to the raw copy: `train/shrink_session.py SRC OUT --codec <switch>`.
3. Overnight training test: compressed + thinned vs raw, same recipe and seeds, scored on the frozen bench.
4. Only after the result and Trolli's go: delete the losing set. The tool never deletes anything.

## What is kept
The labeller's own frame picks (`autolabel.pick_frames`, stride 3), plus every frame number named in the take's label files. The picks are NOT a fixed phase: a skipped dark exposure shifts the following picks (test: kept = 0, 3, 7, 10, ... after dark frame 6). A fixed `index % 3` cut would lose labelled frames, so it is not used.

## Format (backward compatible)
- `frames.csv` is copied unchanged with ALL rows, so frame numbers, seq and timestamps of old boxes and labels stay valid.
- `cam<node>.<codec>.mkv` holds only the kept frames; `compressed.json` lists them (`cameras.<node>.kept`, original frame numbers).
- `autolabel.Clip` maps an original frame offset to its place in the thinned stream and returns `None` for a thinned-out frame. Readers that go through `Clip` need no change.
- `manifest.jsonl`: per take and camera frames, kept, picked, labelled, labelled-not-picked, source/out bytes and sha256, PSNR min/mean of every kept frame against raw.

## Checks per take (otherwise no output is left and exit status is 1)
Decoder frame count = kept; every kept frame at least 28 dB from raw (same floor as `encode_session.py`); source readable; output written to `.part` then renamed.

## Codec switch
`--codec av1_crf25` (only codec tested for finger labels, PR 53), any Matroska codec of `recorder/encode_session.py`, or `hevc_sw_crf<N>` (x265 on CPU, a stand-in for the headset's H.265 until that is researched).

## Risks
- Irreversible once the raw is deleted. No temporal or motion model on consecutive frames afterwards.
- Every-3rd-picture finder training was compared once (one holdout, one seed; RUN-STRIDE.md); the overnight test is the real check.
- Finger labels were tested on AV1 crf25 only, 4 sessions.
