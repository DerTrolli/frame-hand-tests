# Game modes for the hand recording app

Status: offline only, never run on the headset. Default is **Off**: nothing changes until a mode is picked on the
tab (Home, "Game mode"). Written Dec 18, 2026. Code: `recorder/handrec/gamemodes.py` (logic), hooks in `handrec.py`,
tests in `test_gamemodes.py` and `test_handrec.py` (Flow, SelfTest).

## Why
Recording is long and plain for guests. Trolli wants people to stay longer and compare (own score, local board),
and wants a guest to try a different mode each run and vote for a favourite. Options were researched in the page
"Making hand recording fun" (copy: /mnt/project-files/gamify/index.html). Trolli chose beat and statues and
score after each take, and ruled out party games and any shared or online board.

## The modes (one scoring engine)
All modes score the same way, so the local board compares like with like. Beat was built and dropped on Dec 18:
Trolli's first try found it useless ("random beeping"). Stars is his favourite (it gets people to do the full run and
new hands); Score stays as the plainer alternative.

| Mode | What you notice |
|---|---|
| Stars | A chime when a take is kept (a longer one for a clean take), "Streak n" on the card, a weekly goal of 3 groups, badges at 10, 25, 50, 100, 250, 500 kept takes. |
| Score | The points and the reasons appear at once after each take ("+20 points. Clean take. New pose.") and in the green bar ("Saved ✓ · +20"). |

"Rotate" (a setting, not a mode) now alternates Stars and Score: each person gets the mode they played least, so a guest sees a different one each
visit. One visit keeps one mode and one score, also over "Record more groups".

## First real try (Trolli, Dec 18) and what changed
Trolli played Stars (via Rotate, in German): one take plus the group bonus gave "40", nothing showed during the take,
a song played at the end, and nothing said what 40 meant. Cause: not a bug. The group had one two-part take (10 +
5 clean + 5 new = 20) plus the group bonus 20; the per-take chime exists but one chime is easy to miss; the chip was
a small "N pts" and Stars only showed a streak from the second clean take. The unit was also confusing next to the
mode name "Stars" (there are no stars to collect; the unit is always points, there is no maximum, nothing is lost).
Fixes (this change):
- A game card at the start of a run: the mode's name, three short sentences, and "Best to beat · N" (or "First run").
- Every mode shows points after a take: the Saved bar ("Saved ✓ · +20 · streak 2") and the card text
  ("+20 points. Clean take. New pose.").
- The group bonus is paid and shown when the recorder says "finished" ("Group done · +20", "Group bonus: 20 points. 40
  points in all."), once per group.
- The end screen says what the score means: the total, against your best ("Your best is 62 points. 23 more to beat
  it." / "New best!" / "First run."), your place on the board, then the mode's line (weekly goal, streak, badge).
- The Game mode screen has "How points work".
- German for all of it (lang_de.json). No spoken line for the game intro yet (voice files are rendered on the PC).

## Where the most points are (Dec 18, Trolli: "the game tells them which setting earns the most")
- "New" now comes from what is really recorded: the coverage records (the PC's list plus this headset's sessions) are
  imported when a game starts, so a take recorded before the game existed is not "new" again. A take in another
  room or light is new again.
- The done screen ends with a tip: "Most points next time · <room> · <light>", the room and light this person has
  recorded least (a room or light never recorded comes first; test-only rooms never count). `gamemodes.best_setting`.
- The group screen already suggests the groups still missing here (coverage.suggest); those are exactly the groups with
  the most new points. Not built yet: the tip before the run (on the room and light screens) and fingers-per-group hints
  ("do fists"). The group-level tip comes from coverage.suggest, so a next step is naming the top group on the intro card.

## Scoring 2 (Dec 20) - supersedes the points section below
Built from docs/GAME-SCORING-V2.md (design, judge-reviewed): kept take 10 (5 if seen before in this room and light),
clean +5, spot 7 (floor; the live check may add 0-3 through `spot_extra`, not wired yet), fast-move groups 17/18 +5;
one multiplier by finished groups this visit (x1.0, 1.2, 1.4, 1.5); flat bonuses new pose +10, new room +10 and new
light +5 (paid when a group is finished), group done +30, weekly goal +25. No streak multiplier (the streak is shown
for fun). Board ranks by grid cells (Trolli's choice, Dec 20), points break ties; runs from before are not compared
(`scoring: 2`). Badges: 3 rooms, 2 lights, 10 groups. Sounds stay in the C pentatonic, nothing above 1568 Hz, one
sound per take (new > clean > kept).
Pling and pop-ups (stars mode, needs the live check on = Settings "Ghost hands: Check"): `gamemodes.Spot` takes the
check's state every look (2 Hz). One note of C D E G A per look with the hands in place, one step down (silent) per
miss; a staged step in which a hand had at least 2 in-place looks pays that hand +1 (a "+1" in the hand's colour above
its dot for 1.2 s, then "ka-ling" when all judged hands made it). A take's spot = 7 + the mean of the judged hands'
steps made, at most +3; blind poses and check off give no sound and no pop-up, just the 7. Sounds wait while the voice
speaks; after 40 plings a visit the climb sounds only on notes 1, 3, 5. The card line adds "Left n, right n.".
Grid screen: Game mode > Grid (rooms x four lights, counts of takes, "Grid cells · N" and the tip). Not built:
pop-ups in the camera window (app thread: static ring, later), bell timbre and L/R panning in `rp.tone` (still sine
beeps), the grid screen's empty-cell hints per group, spoken lines.

## Points (version 1, before Dec 20)
- Kept take 10. Clean take (all checks passed on the first try) +5. New pose +5, where new means this person, this
  take, this room and this light combination has not been recorded before (so a second room or another light pays
  again, which is the coverage the training side needs most). Group finished without a stop +20.
- Combo: each clean take in a row adds 0.1 to the multiplier, up to 1.5. A take with failed checks or a retake
  restarts it quietly. Points never go down and "stop" costs nothing.
- Everything comes from the recorder's own status file (phase kept, ok, failed checks, attempt). The hand finder is
  not used. Score after take from the finder (option 4 on the page) is NOT built: it needs the shadow-test numbers
  and a PC pilot first. A hook for it: add a bonus line in `Game._take` once a per-take finder result exists.

## Data rules kept
Take ids, order and the default square path are untouched. No timers to race, nothing rewards hurrying or leaving
the view, no change to the two light questions, Facing, consent or "stop = discard". The game writes nothing into a
session folder. Tested: `test_game_mode_run_scores_kept_takes_and_plays_tones` records a whole group with a mode and
checks the same takes in the same order and no game file in the session.

## Privacy
Scores, names, ratings and favourites live in `~/.config/trolli-tools/handrec-games.json` on the headset. That
file is outside the recordings folder, so `pc_pull.sh` never copies it. It holds names (from the names setting),
numbers and ratings, never motion. Motion data is identifying (BOXRR-23: over 55,000 VR users re-identified at
94% from 100 s of motion, https://arxiv.org/pdf/2310.00430), so there is no shared or online board.

## Rating and favourite
The done screen has "Rate the game": 1 to 5 stars for the mode just played and a favourite pick (per person). The
Game mode screen shows the average per mode and the local board (best run per person).

## Open items for the headset test
- Sounds go through `record_poses.tone` (pw-play). Untested on the Frame: check the chimes are audible and that the
  voice listener ("yes", "next", "stop") does not hear it. The Sounds setting switches all game sounds off.
- No spoken lines for the modes yet (voice needs make_voice).
- Ghost distance (Trolli, Dec 18): with arms stretched out the ghost hands sit too far away, so a distance check
  would never give full marks. Any future distance or position scoring needs the ghost targets recalibrated from
  recorded tracking data first. Fingertips at the bottom edges point outwards in the ghost, which a person on a
  chair with armrests cannot do (fingers should point towards the centre). Both are ghost-hand (PR 13) items.
- The ghost hand (PR 13) is not used yet by the game.
- "Pick the highest-need group automatically" (from the training side) is not part of this change: it belongs to
  the need-sorted group list. The coverage bonus above already points people at new rooms and lights.

## Sources
Beat Saber scoring (accuracy is 15 of 115 points): https://bsmg.wiki/ranking-guide.html . Citizen-science games
(points and a board kept more players; story rewards invited cheating): https://crowston.syr.edu/sites/default/files/chb2016.pdf .
Weekly goals instead of daily streaks (Supernatural): https://www.engadget.com/supernatural-vr-workout-app-goals-streaks-update-150011981.html .
Streak downsides (secondary): https://thedecisionlab.com/insights/consumer-insights/streak-creep-the-perils-of-too-much-gamification .
