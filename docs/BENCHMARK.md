# Frozen benchmark (test set) for the hand finder

Idea (Trolli, Dec 18): record a test set in a room that is never used for training, with people who are not in the training data, with harder and more natural movement than the scripted groups. Never train on it. Score every model on it, every round, to get long-term numbers.

## Verdict
Good idea, with four corrections.
1. **Person matters as much as room.** A person who is in the training data tests only "unseen room" in the test room. Only test people who never appear in training (never to be) test "unseen person". Report both slices separately (`person_kind` unseen / seen).
2. **Labels decide the value.** The teacher (OWLv2) is weakest exactly in the hard cases this set is for (dark, lap, fast motion, close hands). Wrong labels make the score meaningless, so every benchmark label is checked by eye (below). Without that, the set is not a benchmark.
3. **Do not tune on it.** If models are chosen by their benchmark score, it becomes a training signal. Model choice stays on the ordinary holdouts; the benchmark is only reported. Keep a small second half "final exam" that is never looked at until a milestone.
4. **Keep it small and frozen.** About 20-30 min of footage in total (a few hundred checked frames per slice), versioned: v1 is never edited; improvements make v2 and every model is scored on both.

## People and slices
Test people are referred to here only as unseen guests A, B (never trained on) and seen people (in the training data). Who they are, their language and hand details are kept in the private project notes, not in this repository. Slices next to `person_kind`: `hand_build` (slim / medium / heavy, said by the wearer, not measured), `nails` (polish / none), `vr_experience` (none / some). These attributes live in the private tags file next to the pictures, never in session names (names carry only a person number). Hand types the training data barely has (slim, heavy) are the point of including several people. People who never used VR get plain-language prompts (no game words, one instruction at a time, no scoring or timers), and a German build for German speakers; their first-contact behaviour (hesitation, odd poses) is part of why the set is hard.

## What is recorded (app side: thread "Build in-headset hand recording app")
- Room: a named test-only room. The session name gets a part starting with `_bench` (room slug `benchroom` or suffix `_bench`). Manifest: `purpose="test"`, `benchmark_version="v1"`, `person_kind`, `lang`, per take `posture` (sitting/standing) and `motion` (known_pose / free / fast), and `light_switch=[{t_s, state}]` for lights switched mid-take, and `free_script` on free takes (1 = a hint every 15 s, until Dec 20; 2 = a short prompt about every 7 s, light announced up front). Compression stays off for these sessions (the set must be free of codec effects).
- Known-pose takes keep the normal take ids so they compare with training takes; free takes are `free_*` (about 60 s, no targets).
- German-speaking guests: German prompts; ghost hand guide only after the ghost is verified. Consent as usual (once per person number; clips carry only a number).

## Pipeline guards (implemented, tested)
- `finder.is_benchmark(session)`: name part `_bench...`. `prepare` refuses a boxes folder that mixes benchmark and training sessions; the cache index is marked `benchmark: true`. `load_cache` (used by train) refuses any benchmark session (SystemExit); only `eval` and `baseline` pass `allow_benchmark=True`.
- `merge_boxes.py` leaves benchmark sessions out by default (`--bench` keeps only them), so the nightly chain cannot pick them up by date.
- The label queue still labels them (teacher boxes are the starting point). Do not copy benchmark sessions into `hand-shots` dated folders used by `tonight.sh` TODAY patterns without `--bench`; the guards above catch it, loudly.
- Bystander review: run on them as for any session.

## Labels
1. Teacher boxes for all takes. 2. One frame in ten (and every frame within 1 s after a light switch) is reviewed by eye: Sonnet reviewers on sheets (about 35 strips each) plus Trolli spot checks on the hardest slices; wrong or missing boxes are corrected by hand in a `bench-labels-v1/` overlay that wins over the teacher. 3. Only reviewed frames are scored; unreviewed frames are not used. 4. Lap frames without a box stay "unknown", never negatives (same rule as training).

## Freezing
`benchmark-v1.json` lists session, take, frame ids, label file hashes, and the checked-frame count per slice; stored with the pictures on the PC and NAS (never git, never uploaded; pictures show a person and a room). Sessions are copied to the NAS read-only.

## Metrics per round
For every model (and r2_all, r3_all as fixed references): finds, boxes right, side right, no-hand false alarms, each overall and per slice: person (unseen / seen), light (bright / dark / switched), posture (sitting / standing), motion (known pose / free / fast), hand position (lap / front / above). Each with a bootstrap interval over takes (the seed alone moved finds by up to 17 points on a hard holdout in the round 1 sweep, so single numbers without an interval are not reported). Report the trend as a table: round x slice.
Open: `bench_eval.py` (runs `finder.py eval` per slice from the manifest tags) is written when the first v1 session exists, so it can be tested on real files.
