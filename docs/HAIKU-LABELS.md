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
