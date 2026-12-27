# 3D ghost hands: the pose guide in the recording app

Status: built and checked offline (Dec 17, 2026); not yet on the headset. Owner thread: "Show ghost hand pose guide in recordings".
Research that led here: `/mnt/project-files/hand-tests/handrec/research-dec17/GHOST-HAND.md`.

## Goal

While a person records hands (`recorder/handrec`, the tracker is off), show two see-through 3D hands where their
hands should be, in the shape they should hold: blue left, orange right, as the card's L/R dots. The hands move
along the take's path when the take moves. The card, its dots and the voice stay as they are; the ghost is an extra
and never contradicts them, because it is computed from the same state as the dots.

## Facts it rests on (checked in UmeFrame 622600e, our pinned upstream)

- `tools/fht_handview` draws hands from `debugview::HandPacket`s (`include/fht/debug_view.h`) sent to
  127.0.0.1 UDP 27873: side, valid, 26 joint positions in SteamVR's raw tracking space
  (`TrackingUniverseRawAndUncalibrated`). The ghost and solid looks fit Ultraleap's GenericHand to the joint
  positions only (`tools/hand_skin.h`); bones and rotations are only used by Valve's glove (`hand_model = glove`).
- A hand is hidden 300 ms after its last packet (`fht_handview.cpp`, `live = ... < 300 ms`).
- The viewer is started by the SteamVR driver (`driver_fht.cpp` `manage_handview`), not by `fht-trackerd`, so it
  should keep running while a recording has the tracker stopped (to confirm on the headset, read-only).
- The driver sends a packet per frame only while a hand is tracked and one `valid = 0` when it is lost. With the
  tracker stopped it sends nothing, so our packets don't fight it.
- The viewer draws in `hand_model_when = auto` while no game runs or the dashboard is open. The Trolli Tools panel
  is an overlay app, not a game. Trolli's driver.txt has `hand_model = solid`, `hand_model_when = always`.
- Overlays are only in the headset's display: the outside cameras never see the ghost, so recordings stay clean.

## Pieces

| Piece | Where | Does |
| --- | --- | --- |
| Pose library + placement | `recorder/handrec/ghost.py` (stdlib only) | hand shapes, where each dot target is in 3D, which way the hand faces, what to send |
| Sender | `recorder/handrec/panel/ghost_core.h` + `handrec-panel.cpp` | anchors to the head, glides, sends packets at 10-60 Hz |
| Guide look | fork PR 2 ([guide hands](https://github.com/DerTrolli/trolli-hand-tracking/pull/2)) | packets flagged "guide" are drawn as the ghost in the side's colour, whatever `hand_model` says |
| Storyboard | fork `tests/handview/ghost_storyboard.cpp` + `recorder/handrec/ghost.py storyboard` | renders every step of every take offline (lavapipe) as the wearer would see it |
| Demo | `handrec-panel --ghost-demo`, `handrec.py ghost-demo` | a 30 s scripted look at the ghost, for the first headset check |

## Conventions (all pieces)

- Joints: OpenXR order (`fht/hand.h`): 0 palm, 1 wrist, 2-5 thumb (metacarpal, proximal, distal, tip), 6-10 index
  (metacarpal, proximal, intermediate, distal, tip), 11-15 middle, 16-20 ring, 21-25 little. Meters.
- Hand frame (shapes): a RIGHT hand, wrist at the origin, fingers along -Z, back of the hand +Y, thumb on -X
  (UmeFrame's `make_synthetic_hand` frame). A left hand is the right hand mirrored: x -> -x.
- Anchor frame (goals): origin at the eye midpoint, -Z forward, +Y up, +X right (OpenVR head convention), taken from
  the head when the ghost is placed. Two variants:
  - `v` (view): the head's yaw and pitch (no roll). For targets inside or near the view.
  - `b` (body): yaw only, level. For the lap, hips, belly, hanging arms and above the head, which belong to the body.
- A goal is `(shape, frame, pos, rot)`: the hand's joints in the anchor frame are `pos + rot * shape_joint`, with the
  left hand's shape mirrored. `ghost.py` gives the LEFT hand's pos and rot already mirrored (pos' = M pos,
  rot' = M rot M, M = diag(-1, 1, 1)), so the sender never mirrors anything but the shape.

## Placement: dot target -> 3D

A dot target is `[x, y]` or `[x, y, size]` in the view box (0..1, outside = past the edge; `step_targets` in
`record_shots.py`). The set of values is small and known; each maps as below. All numbers live in one table,
`ghost.MAP`, so a headset check can tune them.

- Distance from the eyes: `D = 0.38 m / size` (size 1 = "about a forearm away"; 2 = close to the face 0.19 m;
  0.75 = a bit further out 0.51 m; 0.6 = arms almost straight 0.63 m). The dot's size is the hand's apparent size,
  so this is the same rule.
- In the view (`-0.05 <= y < 0.95`), frame `v`: azimuth `(x - 0.5) * 100 deg`, elevation `-8 - (y - 0.5) * 95 deg`.
  Centre of each half (0.33 / 0.67) = -17 / +17 deg, side edges (0.06 / 0.94) = -44 / +44 deg, top edge (0.08)
  = +32 deg, bottom edge (0.92) = -48 deg, chest height (0.72) = -29 deg. The Frame's display is "up to 110 x 110
  deg" (Valve's spec sheet, https://vr.org/steam-frame-specs), so the edges sit just inside +-50 deg.
  First draft had the centre at -18 deg (from the body words): the picture review found "top edge" hands a third of
  the way down the view, contradicting the words, so the edges now win. Open: tune on the headset (demo "edges").
- Two uncrossed hands in the view stay at least 0.17 m apart (palm to palm, sideways only): close to the face the
  angles alone put them 11 cm apart and the ghosts overlapped. The card pushes its dots apart the same way.
- A palm out of arm's reach (0.75 m from the shoulder; only the stretched top edge) is pulled in along the line of
  sight: same direction, a bit closer.
- Body targets, frame `b`, offsets from the eye midpoint (x right, y up, z forward is -Z):
  - lap / thighs (y 1.06, sitting): down 0.55, forward 0.32, x offset `(x - 0.5) * 0.7`.
  - in front of the hips (y 1.06, standing): down 0.65, forward 0.22, same x.
  - belly (y 0.98): down 0.45, forward 0.30, same x.
  - arms hanging (y 1.08): down 0.75, forward 0.03, x offset `(x - 0.5) * 1.3` (beside the legs).
  - above the head (y <= -0.06): up 0.22, forward 0.12, x offset `(x - 0.5) * 0.8`.
- The palm joint goes on the target; the hand is placed around it.

## Hand shape and facing

From the words said so far, like the card's badge: the take's instruction, then each spoken step up to the current
one; the last named shape and the last named facing win (the brief's rule "keep each hand shape until I name a new
one"). A sentence that starts with "Right hand." or "Left hand." changes only that hand. Without words, the take's
`hands` value decides: cameras = palm, away = back, sideways = side, down = down, in = hang.

Shapes (right hand, procedural): `open`, `relaxed`, `fist`, `pinch`, `point`, `thumb_up`, `middle`.
Facings (right hand; `d` = eye-to-hand direction):

| facing | back of the hand points | fingers point |
| --- | --- | --- |
| palm (palm facing you) | along d (away from you) | up |
| back (back facing you) | against d | up |
| down (palm down) | up, leaning 35 deg towards the eyes in the view | forward, along d made level |
| up (palm up) | down, the palm leaning 35 deg towards the eyes in the view | forward |
| side (palm in, fists forward, thumbs up) | outward (+x for the right hand) | forward |
| side_up (palms facing each other: clap, pray) | outward | up |
| hang (palm towards the leg) | outward | down |

A level flat hand seen from the eyes is edge-on, an unreadable sliver (picture review), hence the 35 deg lean in the
view; on the thighs the hands lie flat. Judgement calls, each tested: a palms-up in the lap is undone by "straight up /
back to the centre" (the take's own facing again); a hanging hand lifted to belly height turns palm-in, fingers
forward; "Thumbs up" is always palm-in; a sentence naming "Right hand." / "Left hand." changes only that hand.

Low and lap lines (Trolli's feedback and the app's rewrite d3cd3ac/456f81c, Dec 17): "belly height, half an arm in
front of you" (keyboard) = 0.40 m below and 0.38 m in front of the eyes, palms down, fingers forward. A tap is a
movement: pinch while the step says tap ("Keep tapping" too), open again at the next step unless a shape is named;
"Right hand, tap ..." scopes that sentence. "Slide forward on your thighs / away from your body" moves the lap hands
0.10 m forward, "close to your body" 0.08 m back, until a new place is named (the dots can't show depth).
"hang", "hanging", "palms to your legs" = palm to the leg; "palms forward" = back of the hand to you.

Pieces: a take split into parts (`record_shots.PARTS`, e.g. `both_sweep_fists` and `both_sweep_fists_2`) is one take
to the person. The later piece starts with only "Next part", so the words of the earlier pieces come first
(`ghost.earlier_words`, used by `App.said`; review, Dec 17): fists stay fists, pinches stay pinches into part 2.
The badge reads the same words, so it carries over too.

## When the ghost shows

Exactly when the card shows dots, with the dots' targets (`guide_state` / `view_targets` in `handrec.py`, shared
with the card): staged takes while getting ready, asking, counting and recording; the practice after the brief; the
GL preview walk. Hidden: brief, ref, no-hands takes, a hand the step does not name (behind the back), stopped,
paused, saved/kept, camera alerts, the end. Holds without dots (group 11) get a ghost only where it is simple and
checked by eye: `both_pray`, `both_clap`, `both_cover_left`, `both_cover_right`; `both_folded` keeps the picture.
A change of target glides over 1.2 s (smoothstep: the dots' time), position lerp, rotation slerp, shape blend. A hand
that appears is placed at once. Hiding is at once (`valid = 0`).

The ghost is on only during a run (the tracker is stopped then) and the setting `ghost` (default off until the first announced headset check passes; then the app thread flips it on and adds a Settings row). The panel turns
it off on `ghost off`, on quit and when its input closes; the viewer hides a hand 300 ms after its last packet anyway.

## Anatomy pass (Dec 19)

Trolli's sitting run (Dec 19): fingers pointing outwards at half an arm, the right hand turning palms up -> down the
impossible way in the lap, crossed hands at the same depth moving through each other. Old code: 314 of 604 staged
hand poses were outside a real arm's range, 259 glides too.

- `recorder/handrec/anatomy.py`: a two-bone arm (upper arm 0.31 m, forearm 0.25 m; estimates near the ANSUR II
  medians) and the wrist's/forearm's range of motion. Angles in the order a real arm builds them: forearm roll from
  thumb-up, then flexion/extension, then radial/ulnar deviation. Limits comfortable/hard: flexion and extension
  40/60, radial 12/20, ulnar 25/35, pronation and supination 70/85 (+ up to 25 from the shoulder at a nearly
  straight elbow, an estimate). `check()` finds the best elbow; `move_check()` samples a glide with an elbow that may
  only swing 25 deg per sample (a free elbow hid turn-overs through thumb-down) and counts fingers sweeping outwards
  past 25 deg as a failure.
- `ghost.orient()` sends every arm facing (palm, back, down, up, side, hang) through `anatomy.natural()`: the pose
  closest to the wished palm direction that stays 2 deg inside the comfortable limits, never fingers > 10 deg outwards.
- Crossed hands (`crossed()`): the higher hand 10 cm further out than the lower one (Trolli: "if I have my right hand
  higher, the right hand has to be further outwards"; forearm thickness, estimate), within an easy reach of 0.52 m
  from the shoulder (elbow bent). Crossing and uncrossing glide through a via that bows the top hand out and the
  other in: closest palm-to-palm pass 15 cm (was 10 cm before the review, through each other before the pass).
- Slides forward on the thighs stop at 0.56 m from the shoulder (no locked elbow).
- Standing depth (Trolli, Dec 19: "sometimes a bit too close or too far, especially standing, inconsistent"): a fixed
  0.34 m from the eyes put the palm 0.27-0.42 m in front of the shoulders depending on the dot. Now every standing dot
  in the view is `MAP standing front_m` = 0.36 m in front of the shoulders along its eye ray (reach still caps far
  corners). Sitting is unchanged.
- Tests: `test_ghost.Anatomy` (every staged pose comfortable, every glide possible, lap turn through thumb-up, fingers
  never outwards), `Crossing`, `StandingLiveCheck.test_standing_depth_is_the_same_everywhere`. Now 0 of 604 poses and
  0 glides outside the limits.
- Review: an independent Sonnet pass (Dec 19) checked the sign conventions with worked examples and flagged the
  turn-over flips, an outward finger sweep in "Arms down", 10 cm crossing clearance, locked elbows and the old 50 deg
  shoulder roll allowance; all fixed above.

Sources: Physio-pedia, "Range of Motion Normative Values" (pronation/supination 80-90, wrist flexion/extension
60-80/60-70, radial/ulnar 20/30), https://www.physio-pedia.com/Range_of_Motion_Normative_Values ; Gates DH et al.
2016, "Range of motion requirements for upper-limb activities of daily living", Am J Occup Ther,
https://pmc.ncbi.nlm.nih.gov/articles/PMC4690598 ; Ryu J et al. 1991, "Functional ranges of motion of the wrist
joint", J Hand Surg Am 16(3):409-419 ; ANSUR II (Gordon et al. 2014, NATICK/TR-15/007) for segment lengths.
Estimates (not sourced): elbow swivel range, crossing depth, the shoulder roll allowance, the reach caps.

## Bedroom runs (Dec 20)

- Stretched crossed arms: the ghost hands came 8-14 cm towards the face when crossing (a hand reaching far across the
  body can't also reach far forward with the generic arm). Now, with stretched dots (size < 1), the wrists cross just
  past the middle (`CROSS_STRETCH_X` 0.03 view widths), the depth gap is 6 cm (`CROSS_STRETCH_DEPTH_M`, wrists are
  thinner than forearms) and the top hand may use the full reach.
- Arm length: the generic arm (0.31 + 0.25 m, palm reach 0.57 m) is near the ANSUR II women's medians (stature
  ~1.63 m); longer arms reach further. `ghost.set_arm_scale(k)` scales every reach cap and the anatomy arm together;
  `arm_scale_for_height(m)` = height / 1.63, clamped to 0.85..1.20 (segment lengths scale with stature: an
  estimate). The app sets it per person (height asked once).
- Fast waves "up" are at the top of the view (y 0.10), not over the head: over the head Trolli had to tilt his head
  up to see them.

## Test-room recording (Dec 20 afternoon)

- Crossing with stretched arms: the higher hand lies ON the lower one, so from the eyes it is in FRONT
  (CROSS_STRETCH_DEPTH_M nearer); with bent arms at eye height the higher hand stays further out (Dec 19). The crossing
  glide bows the hand that is further out when crossed (`far_side`) out and the other in.
- No two ghost hands touch (`goal_pair`, HAND_CLEAR_M 3.5 cm between any joints): uncrossed hands move apart
  sideways, crossed ones in depth, 1 cm at a time. Found by a sweep of every staged step: thumbs touching when hands
  come "in" to the middle (backs facing), hands lying on each other in front of the hips.
- "Pinch thumb and index finger. Let go." in one step shows the pinch; the next step opens (like a tap).

## Panel protocol (stdin, one line each)

```
ghost-shapes <file>        load the shape library (lines: "shape <name> <78 floats>", '#' comments)
ghost on | ghost off       on: anchor at the head now. off: both hands valid = 0 at once, nothing more is sent
ghost-recenter             a new take: glide the anchor back in front of the head if it is > 5 deg off
ghost <L|R> hide
ghost <L|R> ok 1|0         in place (live position check): the viewer tints that guide green; ignored while off or
                           hidden; a repeat does nothing; cleared by hide, off and every new hand line (send again)
ghost <L|R> <glide_s> <shape> <v|b> <px> <py> <pz> <qw> <qx> <qy> <qz> [via <px> <py> <pz> <qw> <qx> <qy> <qz>]
```
`ghost <L|R> path <period_s> <shape> <v|b> <n> <n poses of px py pz qw qx qy qz>` (fast movements, Dec 19): a
loop through n = 2..24 wrist poses, at a steady speed (time per segment in proportion to its length, 0.05 m per radian
turned), `period_s` (0.2..60) per loop, round and round until the next hand line, `hide` or `off`. A shown hand glides
into the loop over 0.4 s; a hidden one appears on it. A loop that starts while the other hand runs one with the same
period takes over its clock, so both keep step (reverse a hand's keys to put it half a loop off: punches). Sent at
60 Hz while a loop runs. Moves and their checks: `recorder/handrec/moves.py`, docs/FAST-MOVES.md.

`via` (anatomy pass, Dec 19): the glide passes through this wrist pose at its middle. Position: the quadratic Bezier
through it at s = 0.5; rotation: two slerps (from -> via, via -> to), shape joints halfway. Sent for crossings (sweep
out and across) and for turns the straight slerp would take the impossible way (palms up <-> down through thumb-up).
stdout: `ghost <n> shapes` after loading, `error ghost ...` on a bad line.

Anchor: placed at `ghost on`, then it stays at that pose. It glides (time constant 0.15 s) only when the head's YAW
turns more than 45 deg away from it or the head moves more than 0.35 m; `ghost-recenter` (a new take) glides it back
when the yaw is more than 30 deg off. While the head pitches more than 45 deg up or down, its yaw is ignored (a tilted
head looking down has an unstable yaw). The anchor is LEVEL (pitch 0, Trolli after the Dec 18 demo: "If I look up
to start with, that doesn't mean that my eye line starts up there. It should find the neutral spot when it is level"),
so looking up or down when the ghost starts never raises or lowers the hands; frames v and b now agree. Before Dec 18
evening it followed any 15 deg of head motion: in Trolli's live check the hands swung along when he looked down at them, and around his hips with a small tilt. The card placer in the app uses
the same rule (yaw only, 45/30 deg, frozen while steep). The head pose for the anchor is read in
`TrackingUniverseRawAndUncalibrated`, the viewer's space (the card uses Standing; the two differ).

Robustness (panel review, Dec 17): the head is cleared on `ghost on`/`off`, hand lines are ignored while off, the
sender sleeps on a condition variable (no busy polling), lines with |pos| > 5 m, a non-unit quaternion or non-finite
numbers are refused with `error ghost ...`, and a shape file that yields no shapes keeps the old library
(`error ghost no usable shape ...`). The app logs any `error ghost` line instead of quitting (a guide is never worth
a recording); on "no usable shape" it turns the guide off for the session. An exception in the app's ghost code
sends `ghost off` and disables it for the run; writing the shapes file failing means no ghost, the app runs on.

Packets: `HandPacket` v3 as in `debug_view.h` (same size), `pad[0] = 1` (guide; 3 = guide in place, only on a shown hand), joints only, bones zero, `device`
the identity pose (`device[3] = 1`, so no look can build a NaN rotation from it). A `valid = 0` goes only to a hand
the ghost actually showed, so it never blanks a real tracked hand for a frame.
Sent at 60 Hz while anything glides, else 15 Hz (keep-alive under the 300 ms timeout, 4 packets of margin). Head poses wake the sender only for the first one after `ghost on`; later ones are read at the next tick (review, Dec 18).

## Patch 0006: guide hands (fht_handview)

`pad[0] & 1` in a packet = a guide hand. It is drawn with the generic hand in the ghost look, fitted to the joints,
in `hand_guide_color_left` / `hand_guide_color_right` (default 408CE6 / FF9933, the Trolli Tools BLUE and ACCENT),
body `hand_guide_body` 0.26 and edge `hand_guide_edge` 0.95, with a near-white ring on the back of the hand and a
filled dot on the palm (both depth-tested, so you see the ring only when the back faces you and the dot only when the
palm does: a see-through palm and back otherwise look the same; fingernails were tried and dropped, a fist or pinch
hides them; size follows the hand, clamped 0.7-1.4). Guides skip the debug skeleton markers and are drawn after the
real hands, so a guide never hides a real hand in front of it (render check: 100% of the real hand's pixels kept), whatever `hand_model` is (except off: then the viewer
is not running and the card's dots are the guide). Without the patch the guide still shows, in the user's own look
(solid gray on Trolli's headset), and with `hand_model = glove` it would be wrong (zero bones): the panel only
sends when the installed viewer has the patch or the look is ghost/solid (`ghost.viewer_ok()`).

In place (Dec 18, live position check v1): `pad[0] & 3 == 3` turns the guide's outline, ring and dot
`hand_guide_color_ok` (default 3EA868, Trolli Tools GREEN, "done"); the marks get 1.6x thicker. The body keeps its
side's colour, so left and right stay readable. Render check: green pixels appear, same silhouette, body still blue.

Tracked hands win (Dec 18): the viewer keeps guide packets in their own slot per side and draws the tracked hand
while it is live, else the guide (no flicker when tracking is on, e.g. the demo). `ghost-demo` also stops the tracker
for its 30 s (app thread).

Headset group 2 (Trolli, Dec 18): (1) stretched-out hands were out of reach. A palm may now be at most 0.57 m from
the shoulder (`REACH_M`): about 88 % ("almost straight") of a 0.65 m shoulder-grip length, the ANSUR II women's median
(men's median 0.71 m, women's 5th percentile 0.60 m; NCSU Ergonomics Center summary tables of Gordon et al. 2014,
https://www.ergocenter.ncsu.edu/wp-content/uploads/sites/18/2017/09/Anthropometric-Summary-Data-Tables.pdf). Next step
if it still feels far: measure each person's reach from tracked hands while the tracker is on (practice). (2) At the
bottom corners the fingertips pointed outwards (straight up in 3D), which a seated arm with armrests can't do: "fingers
up" for palm/back hands now leans towards the view's middle below its height (`fingers_up_at`, about 27 deg at the
bottom corners, 0 at and above the middle, not for lap/hips/hanging).

Live check standing (Trolli, Dec 18 evening): standing, the view's middle at -8 deg and 0.38 m put the hands at eye
level, 0.48 m from the shoulder (~74 % of an arm): too far, stretching added only 9 cm, and the practice line "at chest
height" (dot y 0.5) showed at eye height. A standing head looks level, so standing (`MAP["standing"]`) the middle goes
down to -30 deg and in to 0.34 m (0.38 m from the shoulder, ~58 %; stretched adds 17 cm); the top and bottom edges
stay where they were and the elevation between them is piecewise linear (`elevation()`). Sitting is unchanged. The
live check projects the same goals, so its target moved too. Overhead "wider" did spread (x 0.14 -> 0.40 m); those
hands are far outside the display, and turning the head to see them made the old anchor follow, so they never looked
apart: fixed by the anchor rule above (not yet checked on the headset).

## Storyboard file (ghost.py storyboard -> ghost_storyboard)

```
{"eyes": [[-0.032,0,0],[0.032,0,0]],
 "takes": [{"id": "g1_quick_palms_sit", "take": "quick_palms", "group": "1", "posture": "sitting",
            "frames": [{"text": spoken line, "left": [[x,y,z] x26] | absent, "right": ...,
                        "dots": [{"side": "L"|"R", "p": [x,y,z]}]}]}]}
```
Anchor frame at the identity head. `ghost_storyboard` writes `<id>_<NN>.png`; `storyboard_sheet.py` tiles a take.

## Checks before any headset step

1. `test_ghost.py`: shapes (bone lengths, a right hand is right-handed, mirror), facings (palm normal and finger
   direction per facing, at every target), placement table, reach (palm within 0.75 m of the shoulder), every step of
   every take in GROUPS for both postures gives a pose or a deliberate hide, the ghost hides whenever the dots do,
   commands are only sent on change.
2. `panel/test_ghost_core.cpp`: shape file parsing, glide (smoothstep, slerp the short way), appear/hide, anchor
   follow thresholds, packet layout = `debug_view.h`, rates; a CLI compared with `ghost.py`'s own math.
3. Patch 0006 render check: a guide packet is drawn blue/orange ghost while driver.txt says solid; a normal packet is
   unchanged.
4. Storyboard: every take's steps rendered from the eyes, contact sheets checked by eye (Sonnet, Trolli's rule) and
   attached for Trolli.
5. Full `test_handrec.py`, panel build, kit build.

## Known limits (user-view review, Dec 17; accepted or open)

- Hands near the face ("top and close" takes) render big: that is how near they are; the dots have the same place.
- The lap, hips and above-the-head ghosts are mostly outside the view, like the hands themselves; the card's words
  and dots lead there. Placement in the lap is a body estimate (no lap tracking).
- A pinch seen from the back hides the pinching fingers; the words say "pinch".
- In `both_cover_left/right` the covering hand hides the one under it (by design: that is the pose).
- The edge mapping (view_y, az_per_x) is from the Frame's stated FOV, not measured on the headset: check in step 2
  below whether "top edge" hands sit at the top edge, then tune `MAP` in `ghost.py` (one place; tests follow it).
- No heartbeat: if the panel dies mid-run, the viewer hides the guide after 300 ms by itself.
- Suggested voice line for the app (not added here): "Put your hands inside the ghost hands."

## Headset steps (through the coordinator, in a combined update, announced, time-boxed)

1. Read-only, during a normal recording: `pgrep -a fht_handview` and its log's last lines: is it still running with
   the tracker stopped?
   **Done Dec 17 ~19:54 CET: yes.** With fht-trackerd stopped, the driver-started viewer (`--from-driver`, 0.6% CPU,
   45 MB) kept running and logged 0 packets/s, showing nothing; the same process drew again (~20 packets/s) when the
   tracker came back. So the guide packets reach a live viewer during a run.
2. `handrec.py ghost-demo` (30 s, ends by itself and hides the ghost; refuses while a recording runs, and when the
   viewer can't draw the guide look unless `--force`; hands down, because the tracker is on and a tracked real hand
   would flicker with the guide): both palms at the centre, edges, lap, fist,
   pinch. Trolli says whether the hands are where the words say and look like hands.
3. Then a short group (group 2, Backs) with the ghost on.

## Camera projection (live position check v1, Dec 18)

`ghost.project(side_or_(goal, side), st, calib, cam, posture, head)` gives the pixel where a ghost hand shows in a
camera picture, or None (no goal for that hand, behind the lens or off the picture). `calib =
ghost.load_calibration(<session>/xrservice.json)` reads the cameras exactly as UmeFrame's tracker does
(`src/common/frame_calibration.cpp`: the headset's cv `config.json` when found, else the file's CAD block; KB4
fish-eye from `camera_model.h`). `test_ghost.Projection` compares 32 pixels with UmeFrame's own C++ on
`recorder/handrec/testdata/fake_frame_calib.json` (made-up, Frame-shaped; max difference 7e-5 px). The hand's point is
the mean of its 26 joints, since a finder box's centre covers the whole hand, not just the palm.

Limits of v1: the goal lives in the panel's anchor frame, so `head` defaults to "the head is where the anchor was placed
and looks level". That is right while the person looks straight ahead, as the cards ask. The panel holds the real
anchor-to-head pose. For full accuracy it can print it (`ghost-anchor ...`) and the app passes it as `head`. Judge a
hand only after its glide has ended. Review notes: /mnt/project-files/hand-tests/handrec/research-dec18/LIVE-POSITION-CHECK-review-ghost.md.
