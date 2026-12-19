# Patches to UmeFrame's tracker

Changes to UmeFrame (MIT, by Minty and Lumince), applied on top of the commit in `UPSTREAM`; CI (`.github/workflows/build-tracker.yml`) builds the Frame
binary with them. Meant to be offered upstream to UmeFrame once tested on a Frame.

> **Moved to the fork (Dec 18-19).** The live versions of 0004, 0005, 0006 and 0007 are feature branches in
> [DerTrolli/trolli-hand-tracking](https://github.com/DerTrolli/trolli-hand-tracking) on today's UmeFrame, and the
> headset runs `trolli/integrated` built from them (see [STATUS](../docs/STATUS.md#fork-features-hand-tracking)).
> The patches here are frozen on the old pinned commit and kept as history and for this repository's CI checks;
> 0001-0003 were not ported. Change the fork, not these files.

## 0001: left/right test for new hands

**Problem.** A new hand gets its side from MediaPipe's left/right guess, which is unreliable on the Frame's grayscale
cameras (a left palm looks like the back of a right hand). A wrong side sticks, and UmeTrack then tracks the hand
with the wrong skeleton (bad fingers). On the first on-device pose run the left hand was reported as the right one
in every left-hand pose.

**Fix.** When a single new hand is found and the other side is free, it is followed as both sides for 2 frames
(hidden from the output) and the side with the lower mean UmeTrack uncertainty keeps it. Also: a find guessed as a
side already followed elsewhere (> 15 cm away) while the other side is free goes to the other side. Settings:
`umetrack_dual_start` (default 1), `umetrack_dual_start_frames` (2), and for testing `umetrack_test_flip_finds`
(gives every find the wrong side). The log line counts "left/right tests" and how many "changed the side".

**Evidence (offline, this repo's bench).**
- UmeTrack's sample recording, fresh starts from the true and the mirrored side: the lower uncertainty picked the
  true side in 92/92 trials after 1 frame and 90/90 after 2, also from rough seeds (25 mm, 20 deg noise). Mean
  uncertainty 0.0088 (true) vs 0.0165 (wrong); landmark error 9.4 mm vs 52 mm.
- Full pipeline replay of that recording (`bench/tools/convert_umetrack.py`): no change when the finder is right;
  with every find forced to the wrong side, the left hand goes from 0% to 64.5% correct (the remaining wrong-side
  frames are finds of both hands in one search, which the test doesn't cover).
- Cost: one extra hand through the network for 2 frames per new hand.

**On the Frame (2026-12-14) it made things worse; see 0003.** The test picked the right hand in 8 of 10 starts and
at 13:28:53 overruled the finder's "left" into a right hand that then sat beside the head. The original tracker
was put back at 13:30.

## 0002: a second hand isn't a duplicate of the first

**Problem.** UmeFrame skips a find as "a hand already followed" when it lines up within 10 degrees of a followed
hand as seen from *any one* of the 4 cameras (Meta's detector guesses depth, so a re-find of the same hand can land
far from it along a camera ray). Two hands held still side by side often line up from one side camera. On the Frame
(2026-12-14, 13:06-13:07) the right hand touched a panel while the left was found about 8 times and skipped every
time as "already followed", so the left hand was gone for 90 s.

**Fix.** A find counts as the same hand only if it lines up from at least 2 cameras
(`umetrack_duplicate_min_cameras`, 1 = old rule). A find over 15 cm from the followed hand that is still skipped 3
times in a row (at most 3 s apart) while the other side is free is tried as the other hand
(`umetrack_duplicate_retry_after`, 0 = never); UmeTrack's own score drops it if it isn't a hand. The log says
"trying it as a new hand" or "lined up with it from N camera(s) only: kept", and the 2 s summary counts "kept as
new hands".

**Evidence (offline).**
- Geometry simulation with a 4-camera layout (`bench/tools/dup_sim.py`; rough layout, not measured from a Frame): true re-finds of the same hand with
  depth off by x0.6-1.4 line up from 2+ cameras 100% of the time (99% for x0.4-2.0). Two real hands 15-45 cm apart
  are wrongly skipped 5.7% of the time with the old rule and 3.7% with 2 cameras; the retry rule covers hands that
  stay lined up.
- Replay of UmeTrack's sample (one hand): within run-to-run noise (all 67.5-70.1% vs 68.8% before); the new rules
  never fired. UmeFrame's tests pass.

## 0003: left/right test off by default

The uncertainty test from 0001 favours the right-hand model on the Frame's IR cameras (see above), unlike on
UmeTrack's sample recording, so `umetrack_dual_start` now defaults to 0. The occupied-side rule from 0001 (a find
guessed as a side already followed > 15 cm away, while the other side is free, is the other hand) stays on under its
own key, `umetrack_occupied_side` (default 1). The test needs ground truth from the Frame (a guided run with known
left/right steps) before it can come back.

## 0004: Steam menu gesture fires by accident

**Problem.** The dashboard (Steam menu) gesture is "palm towards your eyes, then pinch". On the Frame it often fired
while the *back* of the hand faced the headset during ordinary click pinches (user report, 2026-12-14). In grayscale
a palm and the back of a hand look alike, and the tracker sometimes fits the hand palm-first for a moment; UmeFrame
armed the gesture on that same frame, so a click pinch that started then opened the menu.

**Fix** (`src/gestures/gestures.cpp`, `DashboardGesture`):
- `dashboard_arm_ms` (300): the palm must have faced you this long before the pinch starts. A pinch already going
  when the palm "turns" never counts; let go and pinch again.
- `dashboard_flip_deg` (100) / `dashboard_flip_block_ms` (700): a palm that turns more than 100 degrees between two
  frames (under 100 ms apart) is a palm/back flip by the tracker, and the gesture can't arm for 0.7 s after it.
The gesture itself, its angle (35 deg), openness and hold time are unchanged.

**Evidence (offline).**
- New unit test `test_dashboard_false_pinch`: back-of-hand flip + pinch on the same frame: no menu; flip, then pinch
  200 ms later: no menu; a real 90 deg turn over 330 ms, palm held, pinch after 400 ms: fires once; pinch too soon
  after a real turn: no menu, a second pinch works. UmeFrame's dashboard tests pass (their pinch now starts 0.33 s
  after the palm is shown instead of 0.22 s).
- Real tracking of a moving hand (UmeTrack sample through the full pipeline, `bench/tools/palm_flip_check.py`):
  the palm turned at most 7.4 degrees between frames (99th percentile 4.9), so the 100-degree flip rule has a wide
  margin and doesn't block genuine turns.
- Cost: a little more deliberate: turn the palm, then pinch about a third of a second later.

## 0005: both hands in one picture where they meet (hand model view)

**Problem.** In the SteamVR menu (and with no game running) the hands are drawn by `fht_handview`: each hand is a
real 3D mesh rendered with depth, per eye, but onto its *own* overlay. SteamVR stacks overlays with no depth between
them (same sort order: back to front by distance to the headset, `openvr.h` `SetOverlaySortOrder`), so when the hands
fold, touch palm to palm or interlock, the nearer hand's whole picture covers the other hand. They look like two flat
images sliding over each other.

**Fix.** While the two hands' pictures would overlap (margins included; apart again only once 2 cm clear), both hands
are drawn into the left overlay with one shared depth buffer (all depth first, then color, so only the nearest surface
of either hand shows) and the right overlay is hidden. A second bones buffer per left-overlay slot holds the right
hand. `hand_model_merge = 0` in driver.txt turns it off (applies live; the driver may log the key as unknown, as only
`fht_handview` reads it). No driver or tracker change.

**First try on the Frame (2026-12-15 evening, rev 0be68b6) merged only once in a 15 s interlocked-fingers hold.**
Two causes, both fixed in rev 2:
- *Picture size cap.* Pictures were capped at `--width` (30 cm). The generic hand carries 5.3 cm of flesh around its
  joints, so one hand alone already needs 27-30 cm (34 cm at 1.15x hand size: single hands were being clipped, and the
  log's "overlays 30 cm on average" was the cap), and a pair never fit. Rev 2 adds 640 and 768 px picture sizes (37.5
  and 45 cm at the same pixels per meter); a pair merges up to 45 cm.
- *A hand dropping out while the hands touch* (log: "showing right" for whole 10 s windows). Rev 2 keeps the merged
  state for 0.8 s after both hands were last seen together, the remaining hand staying in the left overlay, so the pair
  is one picture again as soon as the lost hand is back. Long dropouts are the tracker's (second-hand search), not
  fixable here.

**Evidence (offline).**
- `umeframe/tests/test_handview_merge.cpp`: the generic hand's own joints and reach, palm to palm, folded, fingers
  interlocked across, "roof" (interlocked, tips up), and 40 cm apart, at 30 and 45 cm from the eyes and 1x/1.15x hand
  size: every touching pose merges (pairs 27-36 cm), apart stays two pictures; plus the merge state machine (0.3 s
  dropout stays merged, 0.9 s splits, 2 cm hysteresis, too big splits, off switch).
- `umeframe/tests/test_handview_render.cpp`: renders with the real pipeline on a software GPU (lavapipe), a right hand
  crossing through a left one (wrist in front, fingertips behind). Before (two overlays stacked): left hand 6464 px
  visible. After (one picture): 7835 px, the right hand's fingers disappear behind the left palm; drawing order
  doesn't change the solid hand (differences only on the cut line, under 2%). CI uploads both pictures
  (`handview-render-check`).
- Builds with UmeFrame's CMake target, no warnings at `-Wall -Wextra`. CI (`build-handview.yml`) builds the Frame
  binary and runs both checks.

**Cost.** GPU memory for the larger picture slots: about +48 MB. Drawing cost only rises while a picture is larger.

**On the Frame.** To try: replace `~/.local/share/frame-hand-tracking/bin/fht_handview` (keep the `.orig`) and
`pkill -x fht_handview`; the driver starts the new one within a few seconds, no SteamVR restart. Its log
(`fht_handview.log` next to it) prints "hands together: both in one picture" when it merges.

## 0006: guide hands (hand model view)

**Problem.** The recording app (`recorder/handrec`, see `docs/GHOST-HAND.md`) wants to show two see-through hands where
the person should hold theirs, in the card's colors (blue left, orange right), while the tracker is stopped. The only
way to put a hand into the headset is a packet to `fht_handview`, which then draws it as one of *your* hands: in
whatever look `hand_model` says (Trolli's headset: solid dark gray, indistinguishable from a real tracked hand), and with
`hand_model = glove` or a custom `.glb` it would be drawn wrong (those follow the bones, which such a packet doesn't
have).

**In place (Dec 18).** `pad[0] & 2` (with the guide bit) means the app found your hand where the guide is: the
outline, ring and palm dot turn `hand_guide_color_ok` (default 3EA868, Trolli Tools GREEN), marks 1.6x thicker, the
body keeps its side's colour; a changed flag redraws the hand. Checked in `test_handview_guide` section 2c.

**Own slots (Dec 18, after the first headset demo).** Guide packets are kept in their own slot per side, next to the
tracked hand's slot, so a guide never replaces a tracked hand. Each frame draws the tracked hand while it is live (valid,
a packet in the last 300 ms), else the guide while that is live, else whichever was heard from last, so its `valid = 0`
hides it (`pick_slot()`). Before, one slot per side made the guide and a tracked right hand take turns per packet
(the demo ran with tracking on). Trade-off: while your own hand on that side is tracked, its guide is not shown. During
recordings the tracker is stopped, so only the guides are there. Checked in `test_handview_guide` (interleaved 72/60 Hz
packets: no flips).

**Fix.** A packet with `pad[0] & 1` is a guide hand (`pad` was always sent as 0). `fht_handview` draws it with the
generic hand, fitted to the packet's joints, in the ghost look: colour `hand_guide_color_left` / `_right` (default
408CE6 / FF9933), body `hand_guide_body` (0.26), outline `hand_guide_edge` (0.95), whatever `hand_model` is (ghost,
solid, capsules, glove, a custom `.glb`), `hand_color` and `hand_edge_color` don't touch it. Every hand is looked at on
its own, also when two hands share one picture (patch 0005): each draw keeps its own look and colour, so a guide hand and
your own hand can be in one picture, and a guide pair keeps both colours. The flag belongs to the packet, so the next
normal packet makes the slot a normal hand again (and a changed flag makes the hand drawn again even if the joints
didn't move, which "still" would otherwise skip). Without a patch the packet is drawn as your own hand, and the driver
logs the new keys as unknown (it now asks for them in `hand_model_wanted()`, like the other `hand_*` keys). Packets
without the flag are drawn exactly as before (the per-hand look moved into `hand_look()`, the same values). `hand_model =
off` still stops the viewer: no guide then.

**Evidence (offline).**
- `umeframe/tests/test_handview_guide.cpp` on a software GPU (lavapipe), with driver.txt saying `hand_model = solid`:
  a left guide hand is drawn blue (mean 73/145/231, all 9669 of 9670 pixels blueish), a right one orange (255/159/63),
  both translucent (mean alpha 66-72 of 255, no solid pixel), with the same silhouette as the solid hand (areas within
  5%); a normal packet is still solid dark gray (8240 of 9751 pixels opaque, the rest the antialiased rim); a guide
  packet followed by a normal one is a normal hand again; two guide hands in one picture keep blue left and orange right
  (no bleed), and a guide next to a normal hand keeps ghost and solid, in either draw order; the guide ignores
  `hand_color` / `hand_edge_color` and `hand_model = capsules`; key parsing (defaults, a bad colour keeps the default,
  body limited to 0-1). The marks check: right and left guide hand, open / fist / pinch, back and palm to the eye, at 0.38 m and 0.63 m, normal and 1.3x size (48 renders, four sheets `guide_marks_038m[_big].png` / `_063m[_big].png`): when the back faces the eye there is a ring (about 1100 near-white opaque pixels at 0.38 m, 360 at 0.63 m, hollow centre) and no dot, when the palm does a dot (180-260 px at 0.38 m, 58-85 at 0.63 m, filled centre) and no ring; a normal hand shows neither; merged back-facing and palm-facing pairs have each hand's own mark. A guide in front of a real hand in one picture keeps 100% of the real hand's opaque pixels, in either draw order (`guide_over_real_merged.png`), a guide behind it is hidden by it. It writes 12 PNGs; CI uploads them (`handview-render-check`).
- `umeframe/tests/ghost_storyboard.cpp` renders the wearer's view of guide hands from a JSON file with the same code
  (`storyboard_sheet.py` tiles it per take; CI renders the committed `storyboard_sample.json`).
- All seven patches apply in order to a clean clone of the pinned commit; `fht_handview` and the driver build with no
  warnings (`-Wall -Wextra` for the tests).

**Facing cues: ring on the back, dot on the palm.** A see-through hand looks nearly the same palm-on and back-on (only
the thumb's side differs), and palm vs back is a core instruction. A wearer review said "no ring" is not a clear enough
"palm", so a guide hand gets two small near-white marks (`guide_marks()`, neutral white mixed 18% towards the hand's
colour): a ring on the back of the palm (14 capsules, about 3.3 cm across) and a filled dot at the palm's centre on the
palm side (five parallel capsules, about 1.4 cm across, 4 mm thick). Both are drawn after the hand's depth with depth
testing, so the one on the far side is hidden by the hand: back to the eye shows the ring, palm to the eye shows the dot,
never both, for any finger pose. The directions come from the joints alone (across the knuckles x towards the fingers,
sign by side), so mirroring and the 0005 merged picture work (each hand has its own marks). Normal hands are untouched.
Fingernails were tried first and dropped: in a fist or a pinch seen from the back the fingertips are hidden or bent
away, and bent fingertips seen from the palm side let nails peek out at the rim.
- Scale: the marks use the same size clamp as `hand_skin::bones()` (0.7 to 1.4 of the generic mesh's bind
  wrist-to-knuckle length, 9.05 cm), so a big hand does not sink them into the skin (tested at 1.3x).
- Clearance, measured on the generic mesh in bind pose at the palm centre (half way wrist to middle knuckle): the highest
  dorsal surface is 18.4 mm above the wrist-knuckle line within 6 mm, 19.2 mm within 12 mm and 20.0 mm within the ring's
  1.65 cm reach; the palm side is 19.2 mm below it within 7 mm. The ring tube's bottom was 0.7 mm under the 12 mm value
  (so 1.5 mm under the surface at the ring's far rim); the lift is now 22.4 mm (tube bottom 0.2 mm under the 20.0 mm
  surface). The dot sits at 20.5 mm on the palm side (its flat underside 0.7 mm in). Rendered open / fist / pinch at 0.38
  and 0.63 m, no z-fighting or ring sinking visible.
- Debug skeleton: guide hands are skipped by `skeleton_markers()` (the packet has no bones, device or up vectors, so
  `debug_skeleton` drew junk at the origin).
- Guide vs real hands in one picture (0005): the guide's mesh is left out of the depth pre-fill. Real hands' depth and
  colour are drawn first (and capsule hands), then the guide's own depth (tested against them) and colour, so the guide's
  front-surface-only look is kept and it never hides a real hand behind it: the real hand shows through the translucent
  guide, and a guide behind a real hand is hidden by it. Before this, the guide's depth hid 84% of a real hand behind it
  (test: 15.6% of its opaque pixels kept, now 100%). No cost to the look. Two guides in one picture still occlude each
  other (front one wins), as two real hands do.
- Default `hand_guide_body` is 0.26 (0.22 left the blue hand dim on a dark view).
- Loading and following `hand_model_when`: the generic model is loaded eagerly when the first guide packet is seen
  (even if the user's own model is something else); that load is a one-time hitch (once per viewer run, not measured on a Frame;
  while the first guide is drawn). Guide hands follow `hand_model_when` like your own hands: with the default `auto` they
  are hidden while a game is running (only drawn with the dashboard open or no game), `always` shows them in games,
  `dashboard` only on the dashboard. `hand_model = off` shows none.

## 0007: Trolli hand finder next to the palm detector

**What.** Our own hand finder (train/finder.py: ~141k weights, grey 384 px, boxes + left/right, trained on the Frame's
lower cameras) runs in the tracker's hand search, on the same picture as MediaPipe's palm detector. It plugs in where
new hands are found; following a hand (UmeTrack, every frame) is untouched. Code: `src/backends/finder/` and a hook in
`src/backends/mediapipe/mediapipe_backend.cpp` (`run_camera`). It uses the ONNX Runtime the tracker already ships
(1.23.1), so no new runtime on the Frame. Full design and evidence: [docs/FINDER-LIVE.md](../docs/FINDER-LIVE.md).

**Switch.** `trolli_finder = off | shadow | assist` (read at start, default off: not even loaded). It only ever runs
while the window file (`/run/user/<uid>/fht-trolli-finder`: `<shadow|assist> <until unix s> [step]`, at most 120 s
ahead) is open, so every test closes by itself with no restart. shadow only logs; assist sets the side of new hands
from its sure left/right and tries its own boxes as new hands (MediaPipe's landmark model still confirms them), but
only a box the camera's previous search also had and that isn't a still spot (2 px for 5 s: a pale object, not a hand).
The search log also lists every find tried and the landmark model's answer.
Tools: `finder/finder.sh` (install, bench, step, report, rollback on the Frame), `fht_finder_bench` (timing), `fht_findcheck`
(pipe helper for the recording app's live position check: grey frames in on stdin, boxes + gate flags out; CI
artifacts fht-findcheck-arm64 and fht-findcheck-x64; protocol in tools/fht_findcheck.cpp and docs/FINDER-LIVE.md).

**Evidence (offline).** Picture squeeze identical to OpenCV INTER_AREA (0 of 147,456 pixels differ, 1056x1024 and
640x480 to 384); the round-1 model gives the same output in the C++ and in Python ONNX Runtime (max difference 0);
decode matches finder.decode; a full tracker replay (bench/fht_replay, MediaPipe backend, made-up pictures) gives
byte-identical hand output with off, shadow and assist; UmeFrame's tests pass; CI builds and runs it all on arm64.
First headset shadow test Dec 18 (docs/FINDER-LIVE.md): ours found the left hand MediaPipe never confirmed, 11.5 ms
per search.
