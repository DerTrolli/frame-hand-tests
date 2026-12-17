# Hand finder: hand-off (state of Dec 17, 01:30 CET)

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

## Running now

`overnight.sh` at b9bfd6b, started Dec 17 00:18 CET, full power since 00:30. Order: `r2_all` (all reviewed data),
labels + sheets + unreviewed cache + scoring for the Dec 16 sessions (first score on a guest), remaining round 2
seeds, two round 1 baselines, then the stronger-augmentation runs (likely unfinished). Progress in
`~/handtrain/overnight/progress.txt`, summary in `~/handtrain/overnight/SUMMARY.md`. The same start command
resumes it after a crash (see OVERNIGHT.md in the project files).

## Next steps, in order

1. Collect SUMMARY.md, the r3 sheets, the label summary and the manifests. Report three-seed averages.
2. Review the r3 sheets, write `hand-tests/r3/exclude.reviewed.json`, prepare the reviewed cache.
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
