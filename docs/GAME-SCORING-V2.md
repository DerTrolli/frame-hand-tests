# Game scoring and sounds, version 2 (design, revised after judge review)

Status: design only, nothing built, nothing on the headset. Dec 20, 2026. Replaces the scoring part of
`docs/GAME-MODES.md` once agreed. Origin: Trolli played Stars only; points felt "weird and not understandable"; he asked
for pop-ups at the hands when a pose finishes, a rising "pling" while hands are held in the right spot, a sound set
that is not the start/stop beep, and clear rules for multipliers over takes, runs and sessions.
Review: an Opus game-design judge scored v1 of this doc 6/4/5/7/6/5 (enjoyment, clarity, coming back, loop, sound, data
integrity). This version applies its fixes; section 9 lists what changed and what was not taken.

## 0. The rule everything is judged by
The game exists to get more, more varied, cleaner hand data. Variety beats volume; finishing a group beats starting
many; nothing rewards hurrying, leaving the view or fooling the finder; **no number ever goes down**. A guest must be
able to say in one breath why they got a score: **"Take 10, clean +5, spot up to +10, then a bonus for something new."**

## 1. What the live check can do (measured Dec 18-19, `docs/FINDER-LIVE.md`, `docs/GHOST-HAND.md`)
- Two looks per second per camera; a "hit" = box centre within 12% of picture width of the projected ghost hand,
  judged after the ghost's 1.2 s glide; green after 1 hit, off after 2 misses. State changes at most every 0.5 s.
- Palms/backs sitting 97-100% green, standing 88-100%. Blind: hanging (4-7%), lap, overhead, crossing sides, daylight
  without lamps, fast moves. Blind = unknown, never wrong. No depth. It stays 2 Hz; the game works with it off.
So the check can only ever **add** a little, on top of a floor that everyone gets.

## 2. Points per take (four numbers, nothing else)
| Part | Points | Source |
|---|---|---|
| Kept take | 10 (5 if this person already recorded this take in this room and light: "Seen before") | recorder |
| Clean take (all checks passed, first try) | +5. A retake that ends clean also gets it. | recorder |
| Spot | 7 to 10. Everyone gets 7 (floor). The live check adds 0 to 3 when it sees the hands in place. | check |
| Moves (groups 17/18 and takes the training side marks rare) | +5 | recorder |
Take points = (10 + 5 + spot [+5]) x **visit multiplier**. Parts of a take count once, on the last part. Practice and
"ref" never score. The spot is paid **per take, whole numbers**; pop-ups show the hand's rounded share, the card the total.

## 3. Visit multiplier (the only multiplier)
x1.0 for the first group of a visit, x1.2 after one finished group, x1.4 after two, x1.5 from three on. Card shows
"x1.2 (2nd group)". Visit = one opening of the game; "Record more groups" keeps it. Nothing carries over to the next
day: **no daily streak, no streak multiplier.** (The Stars "Streak n" text stays as a plain count of clean takes in a
row for fun: it multiplies nothing and a failed take just starts it again, quietly.) Bonuses are flat, never multiplied.

## 4. Bonuses (flat, each shown in green with its own pop-up)
| Bonus | Points | Rule |
|---|---|---|
| New pose | +10 | First time ever for this person (one profile = one person; no new-pose pay for a second name). |
| New room | +10 | Paid when a **group is finished** in a room this person never recorded in; once per room, test rooms excluded. |
| New light | +5 | Same, per light, at most 3 new lights per room. A light answer is checked against recorded brightness where the recorder has it (open question to the app thread). |
| Group finished | +30 | Recorder says finished, once per group. |
| Weekly goal | +25 | Third group in an ISO week, once. |
No "welcome back" payment (it rewards absence). Room and light bonuses pay on finished groups, not takes, so changing a
label mid-group earns nothing.

## 5. Coming back: a collection grid, levels, coverage badges
- **Collection grid** (new Home tile and the end screen): poses x rooms x lights. A cell fills when a take is kept
  there. Empty cells are visible, so "what is left" is always on screen. End screen line: "Cells 14 of 90 · next: Fists,
  Bedroom, daylight" (the top missing group from `coverage.suggest`, also named on the intro card).
- **Board** (local, headset only): each person shows best points and cells filled. Recommendation: rank by **cells**
  (variety), points second. Trolli decides.
- **Levels**: 1 per 500 points, rising 10% each; only grow.
- **Badges** reward variety, not volume: 3 rooms, 2 lights in one room, every group once, every group in 2 rooms. The old
  "kept takes 10-500" badges are dropped.
- Weekly goal stays (3 groups, no loss message when missed).

## 6. The pling and the pop-ups (where the check works)
- **Hold goals** (ghost still 3-5 s): the pling starts counting **when the ghost starts moving into place** (glide
  included) so a 4 s hold reaches step 5. Step rule: first hit = step 1, then one step per further hit pair at 2 Hz,
  about every second. Five notes C5 D5 E5 G5 A5. Leaving the spot drops one step silently; no buzzer. At the end,
  "ka-ling" and the spot pop-up (+1, +2 or +3 bonus, or "7 base" shown in dim).
- **Move goals**: one "ting" per pose reached, no climb.
- **Pop-up**: a number rises 30 px from the detected hand (card and camera window; the 3D viewer only draws shapes),
  BLUE = left, orange (ACCENT) = right, GREEN = bonus. The card keeps "L 4 · R 5" for the take.
- **Blind poses and check off or lost mid-take**: no pling, no pop-up, no number; the take just gets the floor of 7
  (card text "Spot 7"). If the check drops out during a hold the climb pauses and the floor stays; nothing is lost.
- Cheating the check: a wrong object boxed adds at most 3 points. Not worth guarding.

## 7. Sounds (style sheet "Sound" section to be added)
Principles: related sounds as one family, rising = success, never a harsh fail, strongest sound for the rarest event,
test fatigue over long sessions (https://www.audiokinetic.com/en/approaching-ui-audio-ui-design-perspective-2).
- **System family (unchanged)**: start/stop/pause beeps: single flat tones, mean "the recorder did something".
- **Game family**: soft **bell** (sine plus a quiet 2x partial **only below 2 kHz**, 150 ms tail, about -14 dB below
  voice), notes only from the C major pentatonic (C D E G A), always rising or level, ±1% pitch variation. Top note
  1568 Hz (nothing higher, nothing shrill near the ear). The longer bell tail keeps hold-1 from sounding like a beep.
| Name | Notes (Hz) | When |
|---|---|---|
| hold 1-5 | 523, 587, 659, 784, 880 | each step of the hold |
| ka-ling | 784, 1047 | hold complete |
| ting | 1047 | move goal |
| kept | 1047, 1319 | take kept |
| clean | 1047, 1319, 1568 | clean take |
| new | 1047, 1319, 1568 plus a soft shimmer | new pose/room/light |
| group | 784, 1047, 1319, 1568 | group finished |
| record | chord 523+784+1047, then 1568 | new best (end screen only) |
(The old 988 Hz was not in the scale; replaced by 1047.)
- **Priority at take end**: play only the highest of group > new > clean > kept; nothing for the visit multiplier
  stepping up (shown on the card, no sound).
- **Never** while the voice speaks, within 400 ms before a line, or during a countdown; max one game sound per 250 ms
  (the lower one is dropped, not delayed). Lost streak, missed spot, failed check = silence.
- **Fatigue**: per visit, after 40 plings the climb shortens to steps 1, 3, 5. Sounds setting turns the game family off.
- Left sounds panned left, right sounds right, only if pw-play can pan (untested).
- Needs from the app: a tone generator with timbre/tail; a headset check that the voice listener ignores these.

## 8. Guardrails and test
Take ids, order, the square path, the two light questions, consent, "stop = discard" stay. No timers; nothing lost;
the check never decides whether a take is kept; scores stay local (BOXRR-23 re-identification of 94% from 100 s of
motion, https://arxiv.org/pdf/2310.00430). Test-set room never plays. v1 runs stay listed "Before" (new scale).
**Playtest target**: a first-time guest explains their last score correctly in 4 of 5 tries (Trolli or Philipp asks "why
that number?" after a take, the app logs nothing).

## 9. Changes after the judge, and what was not taken
Taken: streak multiplier and "Fresh ground" cut; one visit multiplier; spot floor 7 (+0-3); per-take whole numbers;
room/light pay after a finished group with a cap; retakes keep "clean"; coverage badges; collection grid; board by cells
(as recommendation); sound fixes (scale, shrillness, bell tail, priority, per-visit fatigue); pling starts at glide;
welcome-back cut; one-profile rule.
Not taken as stated: halving the streak is gone with the streak, so the "visible loss" worry is moot. Spot is not
a pure 0-10 detector score, so the 35% dependence is now 0-3 of 20 (15%). Brightness check for lights stays a question
until the recorder is shown to carry it.

## 10. Answers from the app thread (code at 58136ff) and what they change
- **Holds**: no take holds one spot 3-5 s. Each staged step is a spoken line, then a 4 s wait with fixed dots, after a
  ~1.2 s glide: so a **step** is the unit (2-6 steps per take in groups 1-10 and 12-14). The pling climbs per step and
  starts when the cue index changes (same moment the glide starts). True holds: group 11 (pray, folded, cover 6 s).
  No holds and no check: groups 15, 16, 17/18 (moves), ref. Those get the spot floor of 7.
  Spot per take is split over its steps (rounded for the pop-up, whole at the take).
- **Pop-ups**: card = smooth rise (GL). Camera window = a static number with a green ring for about 1 s at the box
  centre (the window is a PNG redrawn at 3 Hz, a rise would jump).
- **Tones**: `rp.tone` is a mono sine WAV via pw-play, blocking, +120 ms, one at a time (tone_lock). A bell timbre
  (partials 1 / 2.76 / 5.4 with exponential decay; keep partials under 2 kHz) and L/R gains are easy to add. Panning
  on the Frame speakers is untested. 2 Hz steps fit; faster would not. Needs one announced headset check that the
  voice listener ignores the tones.
- **Light check**: every take has measured brightness per camera and ir_light; IR Auto changes brightness by itself, so
  compare with that room's own earlier takes, never a fixed threshold.
- **Grid**: feasible per take from coverage.json (person, place, light, position, group, take ids).
- Still open: Ghost thread: does the ring colour arrive early enough; Finder: blind list after round 4.

## Sources
Beat Saber multiplier steps and halving on a mistake (we chose not to copy halving): https://bsmg.wiki/ranking-guide.html .
UI sound families and fatigue: https://www.audiokinetic.com/en/approaching-ui-audio-ui-design-perspective-2 .
Weekly goals over daily streaks: https://www.engadget.com/supernatural-vr-workout-app-goals-streaks-update-150011981.html .
Citizen-science game points: https://crowston.syr.edu/sites/default/files/chb2016.pdf .
