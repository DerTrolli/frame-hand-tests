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

Not yet run on a Frame.
