# Hand finder: hand-off (state of Dec 17, 07:50 CET)

For whoever continues the hand-tracking training work. Read this first, then the files it points to.
Recordings, picture sheets and anything showing people or rooms never go into this repository.

## Goal

Replace the hand finder and the left/right decision inside the UmeFrame tracker with a small model trained on
Frame camera pictures. Root causes and the structural plan are in the research report (linked in project memory,
`hand-tracking-research.md`). The user-facing roadmap page ("Hand tracking roadmap") lists stages, beta scope,
missing recordings and the one-change-at-a-time recording plan. Keep it correct when results change.

## Where things are

| What | Where |
|---|---|
| Code | `train/` on branch `claude/project-thread-gklizd` (draft PR 5): `owl_label.py` (teacher boxes), `finder.py` (`prepare`, `train`, `eval`, `baseline`), `bystander.py` (picture sheets, exclude lists), `overnight.sh` (the resumable chain) |
| Tests | `cd train && python -m unittest test_finder test_owl_label test_autolabel` |
| Recording app | another branch and thread (PR 7, PR 9): groups, spoken cues, guest capture |
| Training PC | distrobox `handtrain`, venv `~/handtrain/venv`, clone `~/Documents/GitHub/frame-hand-tests`, one worktree per commit under `~/handtrain/wt-<hash>` |
| PC data | `/var/home/trolli/hand-shots` (recordings), `hand-boxes-*` (teacher boxes), `hand-cache-*` (training pictures), `hand-runs/<run>` (models, `metrics.json`) |
| Notes outside git | project files `hand-tests/sweeps/` (PROTOCOL.md, OVERNIGHT.md, START-LIGHT.md), `hand-tests/r1/`, `hand-tests/r2/` (reviewed exclude list, review notes, pose label notes) |

The cloud session cannot reach the PC or download model weights. Commands for the PC go through the project
coordinator, and files come back the same way (20 MB per file).

## Rules that are easy to break

- Never delete anything on the PC. Rebuilds go into new folders.
- One heavy job at a time on the PC, at most 4 workers, nice 19, idle IO, 14 GB free memory before a start.
  Ask before using the PC while the owner uses it. `overnight.sh` has a light mode (`$O/LIGHT`) and `$O/PAUSE`.
- Hands of people who did not agree must never train. Every new session is looked through on picture sheets
  (`bystander.py scan`) and doubtful moments go into a reviewed exclude list before `prepare`.
- Guests are person numbers, never names. Their recordings stay on the PC and the NAS.
- Scores are measured against the teacher's boxes, not against hand-checked truth. Say so when reporting.
- One run means little: seed noise is about 5 points on the hard holdout. Compare three-seed averages.
- Check the user's ideas honestly and say when something is unmeasured.

## Pipeline

1. `owl_label.py SHOTS --out BOXES --sessions <texts> --part K/N --model google/owlv2-large-patch14-ensemble
   --min-cover 0.15 --stride 1` (at most two parts side by side).
2. `bystander.py scan SHOTS BOXES --out SHEETS --sessions <texts>`, then look at the sheets (other people, and for
   moving takes the L / R / ? on each box) and write the reviewed exclude JSON.
3. `finder.py prepare SHOTS BOXES --out CACHE --exclude reviewed.json`. Sessions with "sweep" in the name use the
   moving-take label rules (`sweep_labels`); others use the held-pose rules.
4. `finder.py train CACHE [CACHE...] --out RUN [--holdout TEXT] [--seed N] --workers 4`.
5. `finder.py eval RUN CACHE --out file.json` scores a finished model on other pictures, one row per session.

Model: CenterNet-style, 141k weights, grey 384 px input, outputs heat, side and box.

## Results so far (the user's hands only, on the PC)

- Today's tracker finder (MediaPipe) on the round 1 check pictures: finds 70.3%, boxes right 92.2%, side 88.5%.
- Round 1 (75 held poses): finds 96.8% on held-out takes of the same sessions (the easy case).
- Leave one session out, round 1: side on the crossed-hands session 51% (chance: the model read the side from the
  position in the picture); finds at eye height 74.6% (three seeds: 69 to 80).
- More epochs, wider model, 256 or 512 px did not fix unseen positions. More varied data does.
- Round 2 (adds the reviewed moving takes): crossed session side 100% and 99.4% (two seeds); eye height finds
  88.5% (one seed). The remaining seeds are in the overnight chain.

## First test on recordings never trained on (Dec 17 morning, labels unreviewed)

`r2_all` (all reviewed data of the owner; 97.2 / 98.4 / side 98.7 on its own check pictures, threshold 0.4), scored
with `finder.py eval` on the Dec 16 sessions. Finds / boxes right / side right:

| Sessions | Result | Reading |
|---|---|---|
| owner, lamp light, crossing (C_p1 g2) | 97.9 / 96.5 / 100 | holds up |
| owner, sunlight (S_p1 g1) | 85.3 / 93.8 / 91.2 | some loss in new light |
| owner, daylight without lamps (A_p1 g1) | 25.9 / 55.2 / 64.6 | dim pictures; the teacher's boxes look unreliable on the sheets, so not trustworthy either way |
| guest, lamp light, Quick session (C_p2 g1) | 73.3 / 98.8 / 87.2 | a quarter of a new person's hands missed |
| guest, lamp light, crossing (C_p2 g4) | 93.2 / 99.3 / 54.4 | side at chance |

0 false alarms in 776 no-hands pictures. Open questions from the first look at the sheets:

- Guest crossing side 54%: the labels of the one-hand takes (`r_cross_back_sweep`) look right on the sheet. Guess,
  unchecked: back of a right hand on the left side has the outline of a left palm, and training has almost none of
  that. `eval` reports per session only; a per-take breakdown is the next thing to add.
- Lap: about 10,000 camera pictures fall into lap cue windows or lap takes. The teacher boxes few of them: in the
  owner's sunlight lap take one small box at the picture edge, in the guest's lap take none (dark clothes, hands
  at the edge or out of view). More lap recordings of the same kind will not help until lap hands can be labelled.
- Labelling the 30 takes took 5 hours with two labeller parts (02:02 to 07:11). Plan for that.

## Running now

`overnight.sh` at b9bfd6b, started Dec 17 00:18 CET, full power since 00:30. Order: `r2_all` (all reviewed data),
labels + sheets + unreviewed cache + scoring for the Dec 16 sessions (first score on a guest), remaining round 2
seeds, two round 1 baselines, then the stronger-augmentation runs (likely unfinished). Progress in
`~/handtrain/overnight/progress.txt`, summary in `~/handtrain/overnight/SUMMARY.md`. The same start command
resumes it after a crash (see OVERNIGHT.md in the project files).

## Next steps, in order

1. Done: files are in the project files root (SUMMARY.md, progress.txt, r3-label-summary.md, r3-labels.zip,
   r3-manifests.zip, new_sessions.json, r3-sheets-p1-*.zip, r3-sheets-p2-*.zip). Still to report: three-seed
   averages once the remaining seed runs finish.
2. Review the r3 sheets (only four were looked at so far), write `hand-tests/r3/exclude.reviewed.json`, prepare the reviewed cache.
3. Count lap frames per session and how many of them the teacher boxed. Decide whether the lap group is needed.
4. Round 3: train on everything reviewed; "train on the owner, check on the guest" with three seeds; daylight held out.
5. Check how dark the owner's nail polish looks in the infrared pictures (unmeasured so far).
6. Label gaps: sides during two-hand crossings (wants a first-hand-alone start in continuation takes and an end
   anchor from the recording app), touching hands (one box today), long no-hands footage for false alarms.
7. Hand-check a few hundred teacher boxes so the scores mean what they say.
8. Recordings still missing: see the roadmap (other wall, standing, lights off, another room, more guests, exam).
9. Convert the model for the headset, time it there, then build the pick-up module in the tracker. Device tests
   only after offline checks, announced, time-boxed, in one combined update.
10. After the beta: hands holding objects, then hands holding controllers, then fingers and the top cameras.

## Known weak points

- The teacher often misses or merges hands that touch; such frames carry no side or are skipped.
- Continuation takes that start with both hands in view get no sides.
- The upper cameras are not labelled; on the guest they were covered by hair.
- False-alarm numbers rest on very little no-hands footage.

## Read the scores with these limits (overnight review, Dec 18)
- A run without `--holdout` (r2_all, r3_all) is checked on every fifth TAKE of sessions it also trained on: same person, light and room, nearly the same pose. Its "check" numbers are in-session and overstate how it does on new sessions. Only `--holdout` runs (p2, darkbed) are leak-free.
- The epoch and the threshold are picked on the same check pictures that are then reported, so absolute numbers are a little high; comparisons between runs of the same kind are fair.
- Frames of a one-hand take in which the teacher found no lasting hand box are skipped (unknown), never trained as "no hand" (finder.py frame_labels, commit 1105119). Caches built before that commit may still contain such frames from non-sweep sessions (the Dec 14 data); the Dec 15-17 sweep sessions use sweep_labels, which already skipped them.
- train now compares the pictures in the caches with free memory before loading (warning, abort only when they cannot fit).
- owl_label exits 2 when takes failed; merge_boxes reads parts/*.json as well as summary.json (a run without --part overwrites summary.json).

## Before round 4: the trainer holds every picture in RAM (Dec 18)

- What the 25 GB were: decoded 384x384 grey training pictures (147 KB each, about 170,000 of them), not recordings. Neither the raw nor the compressed size of the recordings enters into it, only how many pictures are trained on. The caches are plain `np.savez`, so on disk they are about as big as in RAM.
- Stopgap (755ca45): `finder.py train` keeps every n-th picture of each take when the pictures exceed `--mem-gb` (default 12), n chosen automatically and logged ("keeping every nth frame"). Neighbouring frames are near copies, so the loss is small, but note it next to any score.
- Before round 4 (needed once there is ~100 GB of compressed recordings, which is many times more frames than today): (1) cap or subsample frames per take already in `prepare`, otherwise the cache itself grows to terabytes; (2) store each take as `.npy` and load by `np.load(mmap_mode="r")` (index of take, frame), so RAM holds only the working set and the SSD serves the rest, with a shuffled-chunk sampler to keep reads sequential; (3) keep the bounded-RAM guard and the per-job cgroup cap in `tonight.sh`. Decoding straight from AV1 during training is not planned: too slow for the CPU budget.

## Where to train: PC and laptop (Trolli's rule, Dec 18)

- Training may always run on the laptop when the main PC is busy (gaming, streaming) or offline. Setup and limits: hand-tests/r3/LAPTOP-SETUP.md (nice, RAM, quiet, ports); queue example in TONIGHT.md section K and the Dec 18 `~/lab/queue.sh`.
- Trolli's idea: full models on the laptop (slow, can run for hours), the many small test runs (seeds, holdouts, compression arm) on the PC where the turnaround is fast. Measured Dec 18: the laptop (Quadro T1000) needs about 7 s per 1000 training pictures against 1.8 s on the 4090, about 4x; a 20-epoch run on 30k pictures takes about 70 min.
- Honest limit until the streaming loader (previous section) exists: the whole set (about 25 GB of pictures) does not fit the laptop's RAM budget, so a full model there is trained on a harder subsample (every 2nd to 4th picture) than the PC's headset model (every 3rd of the full set), and results are only comparable between runs with the same `--every`. The split therefore pays off fully after the loader exists; until then use the laptop for same-data side trials and overflow, and the PC for the headset model.

### Staged loading (Trolli's question Dec 18): yes, with one rule

Filling RAM with a chunk, training, dropping it and loading the next works, but only if every chunk is a random mix of the whole set and each epoch visits all chunks in shuffled order. Training chunk A to the end and then chunk B makes the model drift to B (forgetting; the data is no longer shuffled, which hurts training).
Design for the round 4 loader, replacing "mmap only":
1. `prepare` writes shards of about 1-2 GB, each filled with a random sample across all sessions/lights/takes (not one session per shard), with a per-take frame cap.
2. Each epoch: shuffle the shard order, load a few shards at a time (RAM = 2-3 shards), shuffle pictures inside that window, train, drop, next. A background thread loads the next shard while the GPU trains.
3. Check sets stay whole (holdout sessions in their own shards) so scores are unchanged.
4. Simplest first version: `.npy` shards read with `np.load(mmap_mode="r")`, the same sharding, no new dependency; WebDataset-style tar shards only if the data has to be streamed over the network.
Sources (found by web search Dec 18; only the pages' titles and summaries were checked, read them before relying on details): WebDataset sharding and shuffle buffer, https://huggingface.co/docs/hub/en/datasets-webdataset.md ; RINAS on why full dataset shuffling matters for training, https://arxiv.org/pdf/2312.02368 ; effect of shuffling on benchmark results, https://arxiv.org/pdf/2510.12617 . The coordinator's links (webdataset.github.io/webdataset/sharding, huggingface.co/docs/datasets/en/stream) describe the same technique.

## Frozen benchmark (Dec 18)
Plan, guards and metrics: docs/BENCHMARK.md. Guards are in finder.py (`is_benchmark`, `load_cache`), prepare and merge_boxes.py. Sessions with a `_bench` name part are never trained on.
