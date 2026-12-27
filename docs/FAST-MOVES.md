# Fast movements with the ghost hands (Dec 19)

Trolli (Dec 19): a group of predefined fast movements. The ghost hands move fast at a steady pace and the person
follows them: waves above the head (right, left, both), lower, fast near the body, and drawing shapes on a wall with the
fingers pointing at it. Why: free play showed the hand finder losing hands in fast natural movement, and fast moves
were never recorded on purpose.

## Pieces

- `recorder/handrec/moves.py`: the moves. Each is one loop of keyframes per hand (dot targets, or wall points) with a
  period; `paths(name, posture, tempo)` makes the wrist goals, `path_line()` the panel line.
- Panel `ghost L|R path ...` (ghost_core.h `Hand::set_path`): plays the loop at a steady speed until the step ends,
  both hands in step (protocol in GHOST-HAND.md).
- `ghost.Ghost.update()`: a card state with `move: <name>` (and optional `move_tempo`, 0.5..1.5) sends the loops
  instead of goals; the next ordinary step glides straight from wherever the loop was.
- Checks (`test_ghost.FastMoves`): every keyframe comfortable and every segment possible for a real arm (anatomy.py),
  0.25..1 m/s, wall moves with the index tip on the wall and never through it, panel line format; panel
  `test_ghost_core.cpp test_path` (parse, steady speed, both hands in step, glide in, end on goal/hide/off).

## Moves (seconds per loop at tempo 1)

| move | hands | what | loop |
|---|---|---|---|
| wave_up_right / _left / _both | R / L / both | wave side to side at the top of the view (hands up high, not over the head: Dec 20), palm forward | 0.8 s |
| wave_chest_both | both | wave at chest height | 0.7 s |
| wave_low_both | both | wave low (bottom of the view) | 0.7 s |
| shake_both | both | fists up and down in front (shaking something) | 0.6 s |
| circles_both | both | circles in front of the chest, palms forward, mirror images | 1.2 s |
| punch_both | both | fists forward and back, taking turns | 0.9 s |
| wall_circle_right / _left | R / L | index finger draws a circle on the wall (standing) | 1.6 s |
| wall_square_both | both | squares on the wall (standing) | 2.0 s |
| wall_eight_both | both | lying figure eights on the wall (standing) | 2.4 s |

Hand speeds 0.27-0.72 m/s. Suggested flow per step: first loops at tempo 0.6 to learn the move, then 1.0 (and 1.5 if
the person keeps up).

## Proposed groups (for the recording app thread: GROUPS, voice, card)

1. **Fast moves** (sitting and standing), steps of ~8 s each, words short:
   "Right hand up above your head. Wave, follow the ghost." (wave_up_right) / "Now your left hand." /
   "Both hands." / "Hands down to chest height. Wave fast." / "Lower. Keep waving." (wave_low_both) /
   "Make fists. Shake them up and down." / "Open hands. Draw circles." / "Fists. Punch forward, take turns."
2. **Draw on a wall** (standing only): "Face a wall. Touch it with your fingertips, elbows slightly bent. Say ready."
   then "Point with your right index finger. Draw a circle on the wall." / left / "Both hands. Draw squares." /
   "Draw figure eights."

The card shows no dots for move steps (the ghost carries it); the live hand check skips them (moving targets).

## The wall: why no room sensing yet

- The Frame has no depth sensor (four grayscale tracking cameras + IR) and SteamVR on the Frame offers no scene, plane
  or anchor API to apps; the chaperone is a 2D outline, STAGE bounds 1x1 m
  ([Wikipedia: Steam Frame](https://en.wikipedia.org/wiki/Steam_Frame),
  [FramePort runtime reference](https://frameport.app/docs/frame-runtime/),
  [FramePort issue 355](https://github.com/spoopyghosty0/frameport/issues/355), both read Dec 19 2026).
- SteamVR does build a live mesh for its 3D Room View. FramePort records it through an undocumented interface
  (`IVRBlockQueue_005`, paths `/xrservice/roomview3d/meshData` and `/meshLayout`). Reading it from our panel could find
  the real wall; it needs a read-only probe on the Frame first and may break with any SteamVR update.
- Until then the person sets the wall: fingertips on it, elbows slightly bent, which puts it `moves.WALL_M` = 0.50 m
  in front of the shoulders (an estimate; tune from the hand-check traces).
