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
