# Hand shape labels from cheap vision agents (pilot)

Status: pilot design (Dec 19). Nothing here goes into training until the pilot is checked by eye.
Test-set rule: the free-play bench session is never trained on; it is only used for this pilot.

## Idea
The teacher (OWLv2) says WHERE a hand is, not what it does. For each teacher track we cut a clip of 6 crops
(every 3rd labelled frame, so movement shows) as ONE contact-sheet jpeg (`train/clips.py`) and ask a Haiku agent
four simple questions. A Sonnet coordinator splits clips into batches, runs each batch twice (two Haiku agents,
independent), merges, and flags disagreements and "unsure" for a human.

## Schema (one JSON object per clip)
| field | values |
|---|---|
| `hand` | `yes` / `no` / `unsure` (`no` = forearm, face, object, clutter) |
| `side` | `left` / `right` / `unsure` (as seen by the wearer, palm or back both possible) |
| `shape` | `open`, `fist`, `pinch`, `point`, `other`, `unsure` (the majority shape in the clip) |
| `facing` | `palm`, `back`, `side_on`, `unsure` |
| `movement` | `still`, `wave`, `snake_wiggle`, `rotate`, `translate`, `other`, `unsure` |
| `conf` | 1-3 (1 = guess) |

Merge: a field is accepted when both runs agree and conf >= 2; otherwise it is `disputed`. Any `unsure`, any disagreement,
or `hand` = `no` goes to the review queue (about 20 clips shown to Trolli for the pilot).

## Cost control
Image is a 576x384 grayscale sheet (about 300 image tokens); 10 clips per agent; fixed short prompt; JSON-only answer.
Token cost per 100 clips is measured in the pilot and recorded in STATUS.

## Privacy
Crops and sheets are private recordings: only in `/mnt/project-files/poses-private-*.zip`, never in git.

## Pilot result (Dec 19, 59 clips, free-play bench, raw teacher tracks, 2 Haiku passes)
Results and prompt (no images) in `docs/haiku-pilot/`. Pass A ascending, pass B reversed order, 30 clips per agent.
| field | A vs B agree |
|---|---|
| hand yes/no | 98% (but 58/59 "yes": little ability to reject) |
| movement | 83% (almost all "translate": little information) |
| shape | 63% |
| side | 54% (39-48 of 59 "unsure") |
| facing | 36% (about half "unsure") |
| number of hands | 39% |
Verdict so far: on these dim fish-eye IR crops Haiku is NOT reliable enough for shape/facing/side without checks; do not scale
up before Trolli's by-eye check of 20 disputed clips shows how often either pass was right. Possible fixes to test: crop to one
hand (box, not a union of two), larger tiles, 3 tiles instead of 6 for shape, a shape-only question per call.
Token cost: each 30-clip Haiku agent used about 70k tokens (cumulative context over 30 image reads), so about 230k per 100 clips
per pass, about 460k for two passes. Fixed overhead of an agent is about 40-50k (12 clips cost 55k), so batches of 30+ are cheaper per clip.

## Pilot 2: single-crop "hand here?" check (Dec 19, 120 crops: 40 confident / 40 low-confidence / 40 random no-detection, 2 passes)
Tool: `train/checks.py` (crops with 3x3 grid; truth manifest kept away from agents). Prompt `docs/haiku-pilot/PROMPT2.md`.
| crop kind | pass A yes/unsure/no | pass B yes/unsure/no | A,B agree |
|---|---|---|---|
| confident teacher box (expect yes) | 28/6/6 | 36/3/1 | 27/40 |
| low-confidence box 0.12-0.35 | 16/18/6 | 15/19/6 | 22/40 |
| random empty crop (mostly no) | 6/11/23 | 15/4/21 | 16/40 |
Overall A/B agree on hand yes/no 65/120 (54%). Recall on confident boxes 70% (A) / 90% (B); "yes" on empty crops 15% / 38% (some may be
real missed hands, unchecked). Low-confidence boxes: about half "unsure", so it does not settle them.
Location: NOT measured. Design flaw: crops are centred on the box, so the true cell is 5 almost always (78/80) and the agents
answered 5 nearly always. Testing localisation needs off-centre crops or whole-frame views. One agent also admitted
reconstructing some answers from memory (A2), a sign that 60 images per Haiku agent is too many.
Token cost: 72-93k tokens per 60-image Haiku agent, about 125k per 100 images per pass.
Verdict: Haiku-as-checker is too noisy to refine boxes or accept labels on its own. Next: Trolli's by-eye check of the clips decides
whether a Sonnet judge on only the low-confidence cases (a few hundred images, not tens of thousands) is worth it.

## Trolli's by-eye check of 20 disputed clips (Dec 19, 17:17 UTC)
Scored leniently (a shape counts if it occurs anywhere in the clip, movement accepted from a set he implied):
| | hands count right | shape ok | movement ok |
|---|---|---|---|
| Haiku A | 12/20 | 11/20 | 12/20 |
| Haiku B | 7/20 | 16/20 | 11/20 |
Findings: (1) Haiku said "translate" for almost everything; Trolli saw waves, heart drawing, fist-open-fist, claw, C shapes, so movement
is weak. (2) Hands count often wrong (B said 1 for most two-hand clips). (3) Real clips change shape inside the 6 tiles
(open -> point -> C -> fist): one label per clip is the wrong unit, per-tile shape would be needed. (4) Crops were upside down
(lower cameras are mounted turned): rotate before showing an agent. (5) His spoken descriptions are good per-tile truth for these 20.

## Pilot 3: upright (rotated 180) crops, per-tile shapes, same 20 clips scored against Trolli's descriptions (Dec 19)
Prompt `docs/haiku-pilot/PROMPT3.md` (per-tile shape list, hands, facing, movement). `clips.py --rotate`, `--like`, `--n 12 --step 1` (dense).
| run | hands right | shape (majority of tiles in accepted set) | movement ok | movement "unsure" |
|---|---|---|---|---|
| Haiku A, 6 tiles | 13/20 | 17/20 | 5/20 | 12 |
| Haiku B, 6 tiles | 15/20 | 15/20 | 0/20 | 20 |
| Haiku A, 12 dense tiles (17 clips) | 9/17 | 14/17 | 5/17 | 9 |
| Haiku B, 12 dense tiles (17 clips) | 7/17 | 14/17 | 6/17 | 5 |
| Sonnet, 6 tiles, one pass | 19/20 | 20/20 | 11/20 | 1 |
Caveats: truth = Trolli's prose, scored leniently (a clip's shape counts if it is among those he named, so "open" often passes);
20 clips, one session, one person. Dense 12-tile sheets did not help Haiku (tiles smaller). Rotation helped hand counts.
Cost: about 60k tokens per 20 Haiku clips, 56k per 20 Sonnet clips (agent overhead dominates; batches of 20).
Verdict: Haiku not usable for movement or hand count; fair for coarse shape. Sonnet one pass looks usable for hands + shape on
upright crops (needs a larger check before trusting). Movement stays weak for both: try finder-joint motion instead.

## Pilot 4: Sonnet vs the recording script (no human dictation), Dec 19
Trolli will not hand-describe clips, so ground truth = the shape the script asked for (take names, `train/score_shapes.py`).
120 rotated clips from the Dec 14 shot sessions (hand-boxes-large), one Sonnet pass, 40 clips per agent (65k tokens each).
Per tile, expected shape -> Sonnet said:
| script asked | tiles | agree | Sonnet answered |
|---|---|---|---|
| open (palm, back, relaxed, cross, turn...) | 432 | 91% | open 396, fist 12, other 12, unsure 6, none 6 |
| fist (fist_back, fist_face) | 66 | 72% | fist 48, open 18 |
| pinch (pinch, pinch_back) | 72 | 0% | open 60, other 12 |
| point | 30 | 0% (5 clips only) | unsure 18, fist 12 |
| hook, half, thumb_up, middle, two, three ("other") | 120 | n/a, not in vocabulary | point 42, fist 42, open 24, unsure 12 |
Clip majority shape right: 74/120 (palm 41/44, back 15/15, fist_back 4/7, pinch 0/12).
Caveats: script truth includes the first moments of each take (hand still arriving); lower cameras, Dec 14 recordings, one person.
Verdict: usable tag for open vs fist; NOT for pinch (thumb-index contact is not visible at this resolution), not for point on these
crops, and not for finer shapes. Movement and hand count: see pilot 3. So a vision-agent labeller adds little beyond the boxes today;
the useful, cheap output is "open/fist + hands count" flags to filter and balance training data, not new classes.
