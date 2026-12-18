# Game modes for the hand recording app

Status: offline only, never run on the headset. Default is **Off**: nothing changes until a mode is picked on the
tab (Home, "Game mode"). Written Dec 18, 2026. Code: `recorder/handrec/gamemodes.py` (logic), hooks in `handrec.py`,
tests in `test_gamemodes.py` and `test_handrec.py` (Flow, SelfTest).

## Why
Recording is long and plain for guests. Trolli wants people to stay longer and compare (own score, local board),
and wants a guest to try a different mode each run and vote for a favourite. Options were researched in the page
"Making hand recording fun" (copy: /mnt/project-files/gamify/index.html). Trolli chose beat and statues and
score after each take, and ruled out party games and any shared or online board.

## The three modes (one scoring engine, three feels)
All modes score the same way, so the local board compares like with like.

| Mode | What you notice |
|---|---|
| Stars | A chime when a take is kept (a longer one for a clean take), "Streak n" on the card, a weekly goal of 3 groups, badges at 10, 25, 50, 100, 250, 500 kept takes. |
| Beat | A slow beat (60 BPM, accent every 4th) while the hands move. When a cue stays the same for 3 s it is a hold: the beat stops, a low tone plays and the card says "Freeze". The card shows "Beat 1..4". |
| Score | The points and the reasons appear at once after each take ("+20 points. Clean take. New pose.") and in the green bar ("Saved ✓ · +20"). |

"Rotate" (a setting, not a mode) gives each person the mode they played least, so a guest sees a different one each
visit. One visit keeps one mode and one score, also over "Record more groups".

## Points (no finder involved)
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
- Sounds go through `record_poses.tone` (pw-play). Untested on the Frame: check the beat is audible and that the
  voice listener ("yes", "next", "stop") does not hear it. The Sounds setting switches all game sounds off.
- Beat ticks are timed from the status file (about 0.1 s granularity). Fine for a slow beat, not for rhythm scoring.
- No spoken lines for the modes yet (voice needs make_voice). German: UI strings are English only.
- The ghost hand (PR 13) is not used yet. A later Beat version could move the ghosts on the beat.
- "Pick the highest-need group automatically" (from the training side) is not part of this change: it belongs to
  the need-sorted group list. The coverage bonus above already points people at new rooms and lights.

## Sources
Beat Saber scoring (accuracy is 15 of 115 points): https://bsmg.wiki/ranking-guide.html . Citizen-science games
(points and a board kept more players; story rewards invited cheating): https://crowston.syr.edu/sites/default/files/chb2016.pdf .
Weekly goals instead of daily streaks (Supernatural): https://www.engadget.com/supernatural-vr-workout-app-goals-streaks-update-150011981.html .
Streak downsides (secondary): https://thedecisionlab.com/insights/consumer-insights/streak-creep-the-perils-of-too-much-gamification .
