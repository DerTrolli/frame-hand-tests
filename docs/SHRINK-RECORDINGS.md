# Shrinking training recordings (compressed, labelled frames only)

## STATUS WARNING (Dec 22): the compressed archive can NOT yet replace the raw recordings

First codec test on the full raw test room (9,219 pictures, source: PC eval files bench-full2-*, relayed): raw A1 f1 0.894, raw A2 0.889, H.265 twin B1 f1 0.833 with 67/256 alarms on empty pictures (raw: 4 and 3). That is outside the 1.8-point rule fixed beforehand; the loss is about 1,700 extra false boxes, nearly all in three sweeps. On its own compressed check pictures B1 scores 0.986. One seed so far (B2 still running). Update Dec 22 11:28 UTC: Trolli's goal is that compressed recordings are the storage format even if each picture is worth less (about 1/50 of the size, more recordings instead); the 1.8-point rule therefore measures what compression costs, not whether we compress. This is not a go to delete: raw stays until the gates in docs/STORAGE-PLAN.md are done and Trolli says so. Tools for the cause: `train/twin_stats.py` (read-only: signed mean, noise, high-frequency loss, range per day) and `finder.py train --noise-sigma` plus `tools/shrink/noise_run.sh` (one run, strength measured on the training takes only). The noise idea is a hypothesis, not a finding.

Status: tool built and unit-tested (synthetic take, AV1 and x265). Not yet run on real data. Trolli's go: Dec 21 2026.

## Plan (Trolli, Dec 21)
1. Copy the raw training sessions NAS -> laptop (`~/lab/shrink/data`), checksum pass. Bench sessions (`_bench[a-z0-9]*(_|$)`, see BENCHMARK.md) are never copied or converted.
2. Convert on the laptop into a NEW folder next to the raw copy: `train/shrink_session.py SRC OUT --codec <switch>`.
3. Overnight training test: compressed + thinned vs raw, same recipe and seeds, scored on the frozen bench.
4. Only after the result and Trolli's go: delete the losing set. The tool never deletes anything.

## What is kept
The labeller's own frame picks (`autolabel.pick_frames`, stride 3), plus every frame number named in the take's label files in the folders given with `--labels` (the bulk script gives `labels/`). `finger-labels/` is NOT kept by default: its dense pass has about one row per frame in places, so keeping every named frame would undo the every-3rd decision (`KEEP_FINGER_FRAMES=1` opts in). `train/shrink_label_loss.py ARCHIVE LABEL_DIR...` counts, read-only, how many label rows (per sub-folder: boxes, canon, finger ...) would lose their picture; Trolli decides on that number before any deletion. The picks are NOT a fixed phase: a skipped dark exposure shifts the following picks (test: kept = 0, 3, 7, 10, ... after dark frame 6). A fixed `index % 3` cut would lose labelled frames, so it is not used.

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

## Bulk run (laptop) and NAS copy
`tools/shrink/shrink_all.sh` (CODEC, JOBS; resumable, per-session logs, summary at the end) and `tools/shrink/to_nas.sh` (copies to a NEW NAS folder `recordings-<codec>-thinned`, never into `recordings/`, then a checksum dry-run). The raw copy under `~/lab/shrink/data` is never written.

## Overnight test: do compressed (thinned) caches train like raw caches? (rule set before the result)
What is held equal: the finder recipe of r4_third_s1 (caches r3 + r4a + r4b, `--every 3`, 60 epochs, same flags, seed 1), the same boxes/labels/exclusions, the same frozen bench (raw frames, `finder.py eval`, bench-full2 files). Only the pictures in the three training caches change: they are rebuilt with `finder.py prepare` from the thinned archive instead of the raw sessions.
Why this isolates the codec: `prepare` takes exactly the frames the label files name, and the archive keeps all of them (`labelled_not_picked` is recorded), so both caches hold the same frames; only the codec noise differs. Before training, per take the picture count of the new cache must equal the old cache's (index.json); any difference is reported and decides nothing until explained.
Runs: A1 = r4_third_s1 (exists, bench f1 89.38). B1 = same recipe on compressed caches, seed 1. A2 = r4_third_s2 (raw, seed 2). B2 = compressed, seed 2.
Pass (rule of RUN-STRIDE.md). Source of the 1.8 margin: the f1 difference between two seeds of ONE recipe (r3_full_shards2 s1 88.28 vs s2 86.47, bench-full2 files, 9,219 pictures). It is one measured pair, not a confidence interval; two more seeds per arm would tighten it: mean bench f1 of B (B1, B2) is no more than 1.8 points below mean of A (A1, A2), AND recall and side accuracy are not lower by more than their own seed spreads (A1 vs A2). If A1 and A2 differ by more than 1.8 f1, add a third seed before deciding. Fingers are NOT covered by this test (finder only); the finger check on the codec is separate (PR 53 for AV1; x265 crf22 on the PC).
Logged training time: r4_third_s1 105.7 min (RUN-STRIDE.md). Not verified yet: time of the three `prepare` runs from the archive and of the B runs; read the first log lines before reporting "running".

## Revised overnight test (supersedes "rebuild the caches with prepare")
Problem found on the PC: the r3 shards come from four caches of which one is gone and r4a's build command is not logged, so rebuilding them with `prepare` could differ from the originals for reasons that are not the codec.
Design: `train/twin_shards.py`. For every picture that `train --every 3` uses from the EXISTING shards, find its camera by recomputing the picture from the raw frame (INTER_AREA at the shard size) and demand an exact pixel match, then store the same frame from the archive, resized the same way. Takes with any non-exact picture are left out of the twin and of the raw view (reported). Raw arm = a view of the existing shards (symlinks, no copy) trained with `--every 3`; compressed arm = the twin trained with `--every 1`. Same pictures, boxes, take order and check split (`is_val` is by session/take name); only codec noise differs. `compare` checks takes, labels and picture counts before training.
Runs: A1 = r4_third_s1 (exists). A2 = raw seed 2 (starts at once, needs no archive). B1 = twin seed 1. B2 = twin seed 2 only if time allows. No seed spread of this recipe has been measured (s2, s3 failed at start earlier: read the first log lines of A2). With two seeds per arm only a difference larger than the A1-vs-A2 gap can be detected; a smaller one means "not distinguishable", not "equal".
