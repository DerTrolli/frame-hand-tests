# Patches to UmeFrame's tracker

Changes to UmeFrame (MIT, by Minty and Lumince), applied on top of the commit in `UPSTREAM`; CI (`.github/workflows/build-tracker.yml`) builds the Frame
binary with them. Meant to be offered upstream to UmeFrame once tested on a Frame.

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

Not yet run on a Frame.

## 0003: left/right test off by default

The uncertainty test from 0001 favours the right-hand model on the Frame's IR cameras (see above), unlike on
UmeTrack's sample recording, so `umetrack_dual_start` now defaults to 0. The occupied-side rule from 0001 (a find
guessed as a side already followed > 15 cm away, while the other side is free, is the other hand) stays on under its
own key, `umetrack_occupied_side` (default 1). The test needs ground truth from the Frame (a guided run with known
left/right steps) before it can come back.
