# Eyes test run

Spec: `/mnt/project-files/eye-tracking/EYES-RECORDING-SPEC.md` (Dec 25). Code: `recorder/handrec/eyes.py`, command
`handrec.py eyes`. Tests: `recorder/handrec/test_eyes.py` (fake capture server). Trolli OK'd building it on Dec 25; install and first check are coordinated by the eye-tracking thread.

## What it is
One spoken run of eye expressions (12 steps, 242 s: relaxed with five gaze points, talking, slow closing, looking down,
half closed, wide, laugh, evil squint, sun squint, sad, shut and wink, relaxed) for three wears by Trolli, to learn
whether the Frame's eye cameras tell a laugh squint from an evil squint. No camera code: Babble Frame Runtime records
the eye cameras; the app is a client of its capture socket (`$XDG_RUNTIME_DIR/babble-frame-runtime/capture.sock`,
protocol 2, read from the runtime's source `runtime/src/capture/capture_protocol.cpp` and `main.cpp`).
One Babble session per run, one `segment` per part with `step` and `phase` (`ramp`, `hold`, `rest`; times are
CLOCK_MONOTONIC ns). The instruction is spoken before each step, only short cues inside it.

## Privacy
- Never sent: the `upload` op, and `consent` in Babble's `start` (Babble refuses to upload without it). `Client.send`
  refuses both; a test checks every message the fake server received.
- Our own eye consent (version `eyes-1`, English wording approved by Trolli on Dec 25, German in `lang_de.json`) goes in our
  manifest `~/eye-shots/<session>/manifest.json`, with person number, room id, light, wear, app version, the segments
  and their cues. No names.
- "Delete": `handrec.py eyes --delete <session>` removes Babble's folder only if our manifest names it for that session
  id, it lies directly in Babble's captures folder and Babble's `session.json` has the same id; then our folder.

## How it runs (smallest version, differs from the spec)
- Command line only (over SSH), no screens: `handrec.py eyes --switch on` (needs the Help area on), then
  `handrec.py eyes --person p1 --place bedroom --light C --agree` after the consent text was read out (without `--agree`
  it prints the text and stops). It runs until three wears are kept, saying "Take the headset off, then put it on
  again" between them; a wear is new only if the proximity sensor saw it come off (state `~/.local/state/trolli-tools/handrec/eyes.json`).
- Eye and hand recording never at once: the eye run holds `$XDG_RUNTIME_DIR/handrec-eyes.lock` (pid); a hand run does
  not start a group while it is held; the eye run does not start while `record_shots.py` runs.
- A run counts only if Babble's `stopped` event says `status: complete` with more than 0 eye frames; anything else
  (failed, 0 frames, no event within 60 s) is outcome `failed` and does not count. Kept runs are counted from the
  finished manifests on disk, so `--delete` frees the place for a new run.
- Babble stopping by itself mid-run (a `stopped` event we did not ask for, e.g. low disk) ends the run at once
  (`babble_stopped`), no more instructions.
- `handrec.py stop`, SIGTERM or Ctrl+C: the run stops Babble's session within about 0.1 s and ends (`cancelled`, kept on
  disk, does not count, can be deleted).
- Headset off: a watcher polls the proximity state every 0.1 s for the whole run, also while a sentence plays, so off
  and on again during an instruction still ends the run. Limit: an off shorter than one poll (0.1 s) or one the panel
  never reports is not seen.
- Failure paths, each with a plain message: no socket, busy (retried 3 times, 1 s apart), other protocol, no encoder,
  eye cameras not streaming, start refused (busy, disk, io, no_source), headset off mid-run (run stopped and deleted),
  connection lost (kept, marked lost), dropped frames (number in the message and the manifest).

## First check and probe
- `handrec.py eyes --probe`: hello + status only, never `start`; no panel, headset need not be worn, works with eye
  runs off. Prints protocol, `recording`, the eye source and whether it streams, or Babble's refusal (busy...).
- `handrec.py eyes --check [S]` (needs `--agree` like a run): one worn run of a 20.4 s script with settle (relaxed,
  laugh, evil squint, wide), stopped by itself once S s (55) of recording are reached, by a limit outside the step script. The
  limit is checked between spoken lines, so a sentence being spoken can push it a few seconds over; with the spoken
  instructions it records 32.15 s in English (measured on the PC), plus up to 19 s of live check, inside 55 s. Outcome
  `check`: never one of the three runs. Prints and saves in our manifest: eye frames, dropped, frames per second (over
  our start answer -> stopped event), folder size, CPU busy share 1 s before and while recording, head tracking drop
  (headwatch). Files are kept; it prints the `--delete` command.
- Head tracking (headwatch.py, as for hand takes) is watched during runs and checks: a fault at the start means no
  start; a fault during a run stops Babble's session within ~0.1 s, outcome `head_tracking` (kept, does not count, no
  further run), with headwatch's own message. If the journal can't be read it says head tracking is not watched and
  goes on.
- The eye switch lives in `~/.local/state/trolli-tools/handrec/eyes.json` (`_enabled`), not in handrec.json: an
  installed app that doesn't know a settings key drops it at its next save.
- Only one panel can run (fixed overlay key `trolli.tools`; handrec-panel refuses a second). A kit run from its own
  folder needs the installed app closed first (`trolli-tab stop`) and started again after (`trolli-tab run`); `--probe`
  needs no panel.

## Gaze dots, positions, face spacer (Dec 25)
- Step `gaze_dots` (GAZE-DOTS-SPEC; in version 2 after the normal open / relaxed steps): "Follow the dot with your
  eyes, normally open. Keep your head still." 13 dots (kDots13 of the Babble fork, yaw + right, pitch + up) around a centre 5 degrees below straight
  ahead, 2 m away, shown twice in two orders fixed per wear number (`dot_orders`). Per dot 0.25 s grow, 0.6 s settle,
  1.0 s hold; the hold is one segment `gaze_dot` (phase `hold`). 26 x 1.85 s = 48.1 s. No click or pinch.
- Panel: `dot-file <ring.rgba>` loads the ring once (GL), `dot <yaw> <pitch> <m> <grow s>` only moves it
  (handrec::dot_transform, checked against an independent angle calculation), `dot-hide`. It reports `dot <yaw>
  <pitch> <ns>`, `dot off <why> <ns>` and `ipd <m>`. Same clear-itself rules as the screen (quit, EOF, signal, 2 s
  without `alive`, 8 min). If the ring isn't loaded, nothing is started (outcome `dots`); a dot error mid-run stops it.
- Manifest `dots`: every dot's index, round, shown yaw and pitch from the head centre, distance, asked/shown/start/end
  (CLOCK_MONOTONIC ns), plus IPD (if SteamVR gives it), when vrserver started, wear, layout pitch. After a kept run
  `valve_eye_bytes` (Babble's SteamVR gaze file); missing or empty adds a warning. Nothing is fitted or corrected.
- Positions (Trolli): run 1 "as you always do", run 2 "a little higher", run 3 "a little lower" (`meta.fit` usual |
  higher | lower), counted from the kept runs, so a repeat asks for the same position again.
- `--face-spacer yes|no` goes into every manifest (`meta.face_spacer`); without it "not given".
- `--then-screen-test`: once all runs are kept, "Next, a short screen test..." and a 5 s pause, then the screen test
  with the headset still on. Not if the runs ended early or the headset came off in the pause; a failing screen test
  leaves the kept runs alone.
- Length: `eye_run_length.py` adds the real voice files (WAV durations) to the script. Script holds: run 317.1 s
  (version 2), check 19.0 s, screen test 67.0 s. Spoken time not measured in the cloud (no voice files here).

## Screen brightness test (Dec 25)
Trolli doubts the Frame's screens are bright or dark enough to change pupils or lids; their pupils also glitch to
tiny when they squint. This tests that first; the full 12-step run does not change.
- handrec-panel `screen <level 0..1> <seconds>`, `screen-off <seconds>`, `screen-alive`: one plain overlay fixed to
  the head (0.5 m in front, 4 m wide, sort order 30, no input), a 4x4 white GL texture loaded once, level =
  SetOverlayColor, opacity = SetOverlayAlpha. Never SetOverlayRaw. Without GL there is no screen (`error screen`).
- The panel enforces the glides (handrec::ScreenGlide, test_panel_core): level and opacity change at most one full
  step per 3 s, in proportion for less, and it reports `screen <level> <opacity> <CLOCK_MONOTONIC ns>` every update.
  It hides at once on quit, stdin EOF, a signal, 2 s without a screen line (the app sends `screen-alive` twice a
  second), or after 8 minutes shown. Showing starts from the scene (opacity 0 -> 1 over 3 s); `screen-off` glides the
  opacity back to 0 over 3 s, then hides.
- `handrec.py eyes --screen-test` (needs `--agree`, eye runs on, headwatch, hard limit 85 s): one worn recording,
  relaxed eyes straight ahead: fade in to black 3 s, black 15 s, squint 4 s ("Squint."), relaxed 3 s ("Relax."),
  glide to white 5 s, white 15 s, the same squint, glide back 5 s, black 10 s = 67 s of recording plus the short
  cues. Outcome `screen_test`: never one of the runs. Every part is its own segment with the screen level at its end;
  the manifest keeps every asked change and every 10th panel report (CLOCK_MONOTONIC ns). The screen glides off at
  every end (finished, stopped, failed, taken off, head tracking, Babble gone or stopping).
- `handrec.py eyes --screen-check`: records nothing, needs no consent and no Babble: black, grey, white (3 s glides,
  4 s each), off; about 17 s. Prints the reports and how it cleared. For the unworn safety test, before anyone wears
  it: --screen-check, then kill -9 of handrec-panel while white (SteamVR must remove the overlay), compositor
  process unchanged before and after. Not verified yet.
- Not measured: the screens' real brightness (nits), and whether the eye cameras see the screen light at all (they
  use infrared LEDs); the test shows it.

## Eye video layout
`eye.mkv` is 800x400: two raw 400x400 halves side by side, and the right half is upside down.
- To look at it: turn the right half by 180 degrees.
- To train or compare the way Babble does (`BabbleEye::canonical`): flip the right half vertically (the 180-degree
  turn plus a mirror), so both eyes look like the same side of the face.
- From a comment in Babble's `babble_eye.cpp`: the left half is the wearer's right eye, the right half the left eye.
  Not verified on a recording yet (the winks will show it).
- Every manifest has `eye_layout` with this. The video stays as Babble writes it; code that shows or exports eye
  pictures turns the right half.

## Graphics (GL), room and light
- The screen, the dots (and the card drawing) need the panel's GL path. Over ssh there is no DISPLAY and
  eglInitialize fails (0x3001, headset Dec 25); as a user unit (`systemd-run --user --wait --pipe --collect ...`)
  it works. Every eye command prints `GL: works` or `GL: NOT available: <why>`; the runs, `--screen-test` and
  `--screen-check` refuse without GL before anything is said or recorded. `--check` runs without it.
- `--place` and `--light` are "not given" unless given.

## Run version 2 and the eye card (Dec 25, EYE-RUN-V2-SPEC + EYE-CARD-SPEC)
- Routine `eyes-v2`. Three parts with a 15 s break (`break`, "Short break. Blink and relax.") between them:
  1. normal open 5 s ("Look at me, as if we're talking.") and relaxed 5 s ("Relax, as if you're watching TV.") ahead,
     then 3 s each up and down; gaze dots (48.1 s, asked with normally open eyes); slow close 20 s; half closed 4 s
     each up / middle / down / left / right; wide 3 x (4 + 1) s. `relaxed_dots` and `look_down` are gone.
  2. one repeat = ramp 2 s, hold 3 s, rest 1 s. Ahead: laugh 2x normal + 2x strong ("Harder."), evil squint 2x light +
     2x strong ("Stronger."), frown 2x (new label: brows pulled together, eyes open), sad 2x. Up, then down: laugh
     (normal), evil squint (light), frown, sad, once each. 20 repeats, 120 s.
  3. sun squint 2x, both shut 5 s, wink left 5 s, wink right 5 s, talk 10 s, relaxed 5 s.
  Parts 269 s + dots 48.1 s = 317.1 s; 287.1 s without the breaks (tested). Spoken intros come on top
  (`eye_run_length.py`, not measured in the cloud).
- The rests after an expression or a wide hold are sent to Babble as label `rest` (manifest: `after` names the
  expression), never as relaxed samples. Every segment has `part`, `direction` (ahead | up | down, none in looking
  steps), `strength` and `repeat` where they apply, and `card` (shown, shape, motion, yaw, pitch, distance).
- The eye card is the hand card (docs/STYLE.md section 16): the drawing of the eyes in the view box, the title, the
  status bar ("Recording · Hold" red; "Relax" grey) and the take bar (red only while a hold counts). The instruction
  text shows only before a step; during ramp, hold and rest there is nothing to read.
- The card is fixed to the head, 1.3 m away (the hand card's near distance), and placed so that the **drawing's
  middle**, not the card's centre, is at the look direction: ahead (0, -5), up (0, +15), down (0, -25) degrees. The
  drawing's middle is 0.2768 m left and 0.0393 m above the card's centre (`DRAW_DX_M`, `DRAW_DY_M`; the panel's
  `eyecard_transform` is tested by turning the matrix back into angles). It stays put within a block.
- Hidden in the gaze dots, half closed and talk, and in the screen test and the check. Every end hides it, like the
  dot and the screen. A card error stops the run (outcome `card`).
- Drawing (eyecard.py, made in code): the base of every ramp and rest is relaxed; relaxed < normal open < wide in
  openness, half closed lower than relaxed. Before each new expression the drawing plays it once while the line is
  spoken (not a segment). Slow close: the drawing shuts and opens once per part.
- Panel: `eyecard <card.rgba> <yaw> <pitch> <m> <dx> <dy>` (picture and place in one line), `eyecard-hide`; reports
  `eyecard <yaw> <pitch> <ns>` and `eyecard off <why> <ns>`. Same clear-itself rules as the dot. The app redraws only
  when something on it changed (about 20 pictures per part at most).

- Settle (eye thread review): a hold with no ramp before it (normal open, relaxed, each half-closed point, wide, both
  shut, the winks; in the check relaxed and wide) starts only after its cue was spoken, plus 0.7 s. That time is its
  own segment `settle` (manifest: `before` names the step), never the expression. The check shows the same card.

## Before every run, card check, check limit (eye thread review of 780099e)
- Before every run (the first too, and the check and screen test): the headset must be on 5 s without a break, then
  Babble's `status` must say the eye cameras stream: `streaming: true` AND `state: "Streaming"` (while it still
  searches it says streaming true with state "Searching"), held 1 s without a break, 90 s at most (a failed search
  took about 15 s on the headset, then about 25 s of Backoff). Asked every 0.25 s; nothing is recorded. Coming off in
  between starts the wait again; an off there does not end the run. Only after the 90 s: `no_source` as before.
  Manifest `ready_wait` (waited_s, camera_wait_s, restarts, state). `eye_run_length.py` lists it apart (6-95 s while
  worn). `--probe` prints the state and says "streaming yes" only for "Streaming".
- `eyes --card-check`: no consent, no Babble, records nothing, about 15 s (needs GL): the card ahead, up and down,
  then three dots, then both hidden. Prints every panel report and error and whether both were hidden; exit 1 if
  anything is wrong. The unworn check before a person puts the headset on.
- `--check` limit and cap 55 s (measured on the PC with the English voice: 32.15 s recorded, plus up to 19 s live
  check). A run measured the same way: 410.83 s recorded in English (416.42 s in all), 388.42 s in German (392.6 s),
  before the live check's waits (up to 181 s) and the wait before the run.
- The breaks show the grey "Short break · blink" bar with a grey take bar (Babble still gets label `break`).

- The panel gone (killed, crashed: its "bye"; eye thread, Dec 26): every eye command ends at once. A run, the check
  and the screen test stop Babble's session and end with outcome `panel_gone` (never a kept run, no further run);
  `--screen-check` and `--card-check` print "NOT OK: ..." and exit 1.

## Live check (EYE-RUN-V2-SPEC sections 2 and 6; Babble fork f001e5e)
- On only if Babble's hello lists `features: ["live"]`; then `{"op":"live"}` is asked every 0.1 s from its own thread
  (the client's sends are locked). Today's Babble, an `unavailable` error or no answer: the run goes on without it and
  the manifest says `live_check: off (<why>)`; every hold then has `fit: off`.
- Reference: each eye's median lid, widen and squint during the first normal open hold straight ahead (not relaxed).
- Before every hold with a rule (table `LIVE_RULES`, limits `LIVE_LIMITS`, times `LIVE`, all first guesses in eyes.py):
  wait until the rule holds for 0.3 s (only values that came during the wait count). Relaxed, normal open, frown, sad,
  light evil squint, dots: not shut (rel > 0.3); wide: rel > 1.0 or widen above normal; half closed 0.1 < rel < 0.9
  (no upper limit at "Down."); shut rel < 0.4; winks: the named eye 0.3 lower than the other (lid only); laugh, strong
  evil squint, sun squint: rel < 0.95 or squint above normal. Looking down: only "not shut", except half closed.
- After 1.5 s without a fit one hint per step, spoken and in the warn bar, with the target drawing: "Open your eyes."
  (wide, half closed too far), "Close them a little more." (half closed, squints), "Close your eyes." (shut). Relaxed,
  normal open and the winks get none. After 4 s in all it goes on with `fit: no`; otherwise `fit: yes`, or `no_data`
  when no fresh values came within 0.5 s. It never blocks for longer, stops, repeats or deletes anything; a started
  hold always runs to its end.
- Gaze: before the first part of each block (the card moved) it waits until the mean gaze is within 12 degrees of
  the drawing, 3 s at most (`gaze_wait` on the block's first segment). Dots: `gaze_far_off: true` only when every
  value in the 1 s hold was more than 20 degrees away; nothing waits on it.
- Every answer goes to `live.jsonl` next to our manifest (our time, Babble's t_ns, age, both eyes' values). Laugh and
  evil squint can't be told apart this way, and nothing claims so.
- Longest the check can add to a run: 181 s (4 s before each of the holds with a rule + 3 s per block;
  `eye_run_length.py`). Not measured with a real Babble.

## Version 3: two runs, eyes and faces (Dec 26, EYE-RUN-V3-SPEC)
`handrec.py eyes --run eyes` (lids and pupils, forehead at rest) and `--run faces` (the whole face, acting cues) are
`eyes3.py`; each keeps its own three runs (usual, higher, lower; `kept_runs(person, "eyes-v3" | "faces-v3")`), V2
(without `--run`) is unchanged and its recordings still list and load. Routines `eyes-v3`, `faces-v3`, manifest version 3.
- Every step: the cue (the drawing plays it), 1.5 s of silence, 3-2-1 with a soft tick each, the move (ramp 2 s), the
  hold (3 s), "Relax" (rest 2 s). Faces: later repeats are "Again", one tick and 1 s (eye thread, Dec 26).
- A dot in every step: at the card's distance (1.3 m) whenever the card shows, at 2 m for the 13 gaze dots and the
  moving dot. Its yaw, pitch and distance are in every segment.
- Live check during the hold: not fitting for 1 s in a row ends the part as phase `broken` (kept), the hint is said
  once and the hold starts again once; a second miss goes on. `fit_share` per hold. Rules without a hint (relaxed,
  normal open, winks) never restart. The faces run starts with its own reference points (eye thread, Dec 26: every
  run is scaled by its own open and shut eyes): normal open 3 s, five gaze dots in a vertical line ((0,20), (0,9),
  (0,0), (0,-9), (0,-24), once each, the 13 dots' timing) and both eyes shut 3 s; never cut.
- During the hold only the dot and the red bar (hold view "none", eye thread Dec 26); `--hold-view small` keeps the
  drawing small above the dot.
- Half closed: a target bar (0.4-0.7 of this wear's normal open lid; looking down: of normal open looking down) until
  it held 0.5 s, then the start tone and the hold. No live values: "Halfway, like when you're sleepy." and the count.
- Sounds (`eyesound.py`, all generated, 48 kHz): the hum (330 Hz open, 165 Hz shut, one phase, S-shaped glide) for
  slow close and blinks, the drawing on the same curve; tick, start and done tones. The app's Sounds switch leaves out
  ticks and tones, not the hum. Loudness `SOUND_RMS_DBFS` is a first guess until the voice is measured.
- The moving dot (`FollowPath`): a figure eight, yaw +-20, pitch -20..+15 around the layout centre, at most 15 degrees a
  second, slower in the turns, 1 s still in the middle at both ends, asked and logged 30 times a second.
- Faces order: chunks of at most two repeats, mixed per wear number (seeded, in the manifest), never one label twice in
  a row of chunks. Cut order when a run is too long with the real voices (`eyes3.auto_cut`, from the voice files on
  the headset; nothing is cut when a file is missing): eyes = second blink round, winks, second normal/relaxed pair;
  faces = third repeats ahead (laugh, frown, evil squint), second sun squint, smile (changed Dec 26 after the
  levels run). Limits: eyes 7 min, faces 8 min, live waits not counted.
- Live values: asked every 0.04 s; an answer with a picture time (t_ns - age_ms) already saved is dropped. The check
  and the screen test save them too, never judged ("saved only, not judged").
- Pictures: `eye_render3.py OUT` (every screen EN/DE, the two hold views, the down layout).
- Section 9 (quick dark/bright change) is replaced by the pupils run below.

## Version 3: the pupils run (Dec 26, EYE-RUN-V3-PUPILS)
`handrec.py eyes --run pupils [--no-flash]` (`eyes_pupils.py`), routine `pupils-v3`, its own three runs and manifest.
- The full-view screen (the screen test's overlay) is on from the first step to the end; no card and no drawing, only
  the gaze dot at 2 m. Levels are settings (dark 0, mid 0.5, bright 1), never measured brightness.
- Parts: 0 reference at mid (open 5, shut 3, open 3); 1 quick changes dark 8 / bright 5 / dark 8 / bright 5 / dark 8
  (warning line first; `--no-flash` leaves it out); 2 per level a 3 s glide, 8 s to get used to it, then open 5,
  laugh 4, open 4, angry squint 4, open 4, laugh 4, open 4, angry squint 4, open 5 (level order by wear: dark-mid-bright,
  mid-bright-dark, bright-dark-mid); 3 slow close with the hum x3 at mid; 4 dot down 0..-30 and two laughs looking down;
  5 dot outward 12..24 degrees both sides.
- The voice speaks only in open parts: a part that has a line before a squint grows so that its last 2 s are quiet,
  then one tick 1 s before the squint. Live values saved, never judged (no hints, no restarts, no fit waits).
- Every segment: level, level_name, since_change_s, part, repeat, dot (shown degrees, no layout offset added).
  Laugh and squint holds also get `onset_s: 1.0` (they start at the tone; the first second still moves).
- Quick changes: panel command `screen-quick <level>` (0.3 s). The panel refuses one within 4 s of the last and more
  than 6 per showing (`error screen-quick refused gap|count|not-shown`); the app checks the same before it asks
  (`eyes.QuickLimit`) and ends the run on a refusal. The slow glide keeps its 3 s minimum. Everything that cleared the
  screen before still does. Needs the unworn panel check again (quick changes, kill while bright, compositor).
- Length: `python3 eyes3.py --lang en|de` prints eyes, faces and pupils from the voice files there. Speech not counted:
  287 s (253 s with `--no-flash`). Limit 6 min with the real voices; cut order part 5, then the second laugh/squint
  pair of every level in part 2.

## Version 3: levels run and the neutral check (Dec 26, EYE-RUN-V3-LEVELS, the eye thread's proposal)
Its own commit, so it can be dropped. Not for the headset before Trolli has seen it.
- Neutral before the count (eyes, faces, levels): "Keep your eyes normally open until the count ends." once at the
  start of the steps. In the count's last second the lid (mean of both eyes / this run's normal open) is taken from
  the live values; median under `NEUTRAL_MIN` 0.85: "Eyes open first." and the count once more, then it goes on. The
  count segment gets `start_neutral` yes | no | no_data, `count_attempt`, `neutral_lid`. Half closed and relaxed are
  not checked (relaxed was 0.82-0.97 of normal open).
  The eyes and faces step lists are unchanged (pinned by test); only the line, and a repeat count when not neutral, add
  time.
- `handrec.py eyes --run levels`, routine `levels-v3`, at most 3.5 min with the real voices. Straight ahead, card and
  dot at 1.3 m: normal open 3 s (reference), both eyes shut 3 s, full laugh and full evil squint (V3 move, "All the
  way"), then laugh and evil squint twice each as two steps ("Just a little." 2 s move, 2 s hold, "Now all the way."
  2 s move, 2 s hold, rest 2 s) and twice each slow (4 s there with a soft tick a second, hold 2 s, 4 s back with
  ticks, phase `back`), mixed per wear (seeded, never one label three times in a row), half closed at the end.
  Segments carry `strength` little | full and `pace` normal | slow. No live restarts in two-step and slow holds.
  The drawing follows (`range:a:b` motion, "a little" = strength 0.4 of the drawing). No hum.
- Speech not counted: levels 164 s; eyes 302.1 s and faces 456.25 s as before.

## Faces in two parts, shorter levels lines (Dec 26, eye thread, after the real voice lengths)
With the voices faces took 9.80 / 9.36 min (EN / DE, 8.48 / 8.10 with every cut) and levels 3.93 / 3.63 min.
- `--run faces1` and `--run faces2` ("Faces 1", "Faces 2", routines faces1-v3 / faces2-v3, each its own three runs);
  `--run faces` is refused and names the two. Each part alone: its intro, normal open reference, five dots in a line,
  both eyes shut, the neutral line, one 15 s break in the middle. Both: laugh, smile, frown, evil squint, sad, sun
  squint and brows up / normal / down straight ahead, once each. faces1 adds puppy eyes x2, shocked x1 and laugh,
  frown, evil squint, sad looking down; faces2 puppy x1, shocked x2 and laugh, frown, evil squint looking up. Third
  repeats ahead are gone (levels covers them). My reading: talk and the smiling moving dot end faces1, the angry
  moving dot ends faces2. Repeats are numbered across both parts; order mixed by part and wear, never one label twice
  in a row except a repeat pair. Limit 6 min each, never cut automatically. The old faces script stays for old runs.
- Levels: the full cue the first time per expression and kind, then "Laugh, just a little." / "Very angry, just a
  little." / "Laugh, slowly." / "Very angry, slowly."; limit 4 min.

## Several runs per headset position (Dec 26, eye thread)
`eyes --run levels,faces1` (any listed V3 runs, in order; one name works as before). Kept runs stay counted per routine.
The position is the lowest one a listed run still misses (FITS: usual, higher, lower); at it every listed run that
misses it runs with the headset on, 10 s and "Short break. Blink and relax." between two of them (each run keeps its
own ready wait). Headset off in a run or in the break: that position's missing runs again on a new wear, same fit. A
restart of the program always counts as a new wear and skips what is already kept. The manifest meta gets fit, wear,
run_set, set_index and set_position. "All done. Thank you." only at the very end (a single run keeps "All three eye
runs are done.").

## Pause, closed eyes, live hints, lens distance (Dec 26 evening, Trolli's first German try)
(The pause part of this section is replaced by "Pause and the headset off" below, Dec 27 evening.)
- **Pause:** say "Pause" (German) / "pause" (English) at any time in a V3 run, or `handrec.py eyes --pause` over ssh.
  Babble's session stops and is kept as outcome `paused` (never counted; the interrupted section's segments carry
  `interrupted`, plus one `interrupted` segment from its start to the pause). "weiter" / "next" or
  `eyes --continue` goes on: the usual ready wait, a new Babble session with the reference holds again (look ahead,
  look down where the script had it, eyes shut), then the interrupted section from its start. The new part's
  manifest has `meta.resume` (continues, first_section, repeated_references, off_in_pause, sections). A pause in a
  break or after the last section waits before the next run. The pupils run starts again from its beginning.
  Voice: the hand app's Vosk listener (offline), our own voice never counts, **English only**: the PC's check
  (Dec 26) heard 18 of the 683 German app lines as a lone "pause" and 50 as "weiter", so German has no spoken
  pause (the voice says only "Pause."; `eyes --continue` goes on). "stop" by voice does nothing in eye runs (a
  false stop would cost the run); stopping is `handrec.py stop`.
  That PC check used `voicecmd.py check` (a command word anywhere in a phrase) on our own lines, which an eye run
  ignores while they play (eye thread, Dec 26). `voicecmd.py replay --lang de FILE.wav ...` runs 16 kHz WAVs
  through the listener's real rule (the word alone, 0.5 s in the partials or a whole phrase; pause and weiter at
  any time, no stop); `voicecmd.py listen 300 --eyes --lang de` does the same live on the headset. German voice
  pause comes back only after those numbers (tools: eye-tracking/tools/voice-pause-de-check.sh).
- **Eyes shut:** "Close both eyes now. Keep them closed until I say: open your eyes." No count, no ticks, no tones:
  1.5 s + 1.5 s silent ("count" segment, count "none"), the hold (never restarted), then "Open your eyes." and a
  silent rest. Same in the pupils run.
- **No spoken correction** during a laugh, squint, smile or any face: only "wide" can restart with a hint. The
  neutral check before a count is recorded only (no "Eyes open first.", no second count).
- **Red dot:** "Look at the red dot." once at the start of every V3 run and in the check's first line.
- **Check:** each step's line once, then only "Now."; it ends with "Eye check done" ("Augen-Check fertig") and
  nothing starts after it.
- **Lens distance (IPD):** every manifest has a top-level `ipd` (start_m, end_m, changes with CLOCK_MONOTONIC ns,
  full float from SteamVR; "unknown" when SteamVR gave none). The panel reports it at start and on every
  VREvent_IpdChanged; every change is saved, and a V3 run pauses ("The lens distance changed.") only when it is
  0.3 mm or more from that part's start and the spoken pause works (else nobody could say "weiter"). Before the runs the line
  "lens distance (IPD): ..." is printed and, 0.3 mm or more off the person's target (`eyes --ipd-target 65.0`)
  or else their last recording, "The lens distance is not at your usual setting." is said (never blocks). 0.3 mm
  is a choice, not measured.

## Section check (Dec 26 evening, after 4d685a8's worn try)

Trolli kept the eyes open during "close both eyes" on purpose, and the run went on (manifest `fit_share 0.0`,
nothing acted on it). Now every V3 run (and the pupils run's shut hold) checks the sections it can check honestly,
with limits agreed with the eye thread (`eyes.CHECK`) and measured on the PC with `eye_holdstats.py`.

Measure: Babble's raw lid (`lid_raw`; the calibrated lid stops near 1) divided by the run's own normal-open
reference, per eye. "More open eye" = the higher of the two, "less open eye" = the lower.

| Section | Fails when | What happens |
| --- | --- | --- |
| Shut (all runs, pupils too) | more open eye >= 0.5 for 1 s in a row, or as the hold's median | "Your eyes are still open. Once more." and the cue again; 3 tries, then flagged |
| Normal open, relaxed | more open eye's median < 0.5 (first reference: raw lid < 0.5) | after the hold: "Keep your eyes open. Once more." and the cue; one repeat, then flagged. A failed first reference is taken again. |
| Laugh, evil squint (normal / full strength, not "just a little", not slow) | less open eye's median > 0.93 (nothing moved) | after the hold: "Once more, all the way."; one repeat (the two-step's full part: flagged only) |
| Half closed | more open eye's median < 0.25 or > 0.95 | flagged only (recorded as before) |
| Gaze dots | more open eye's median < 0.5 | flagged only |

Nothing is said during a laugh or squint hold, and no hint ever shows in a hold. No live values or no reference:
`no_data`, never a fail. Every checked segment has `check` (ok | no_data | not_checked | repeat | failed, shut also
open) and `check_value`; failed sections go to the manifest's `flagged` [{run, step, section, label, why}], the
run says "Some parts did not work and will not be used." before its last line, and the result message names them.
**Training must skip every segment named in `flagged`** (the run still counts as finished). A run whose shut hold
failed can borrow the shut reference of another run of the same person and `meta.wear` (same headset-on).

Measured (PC, 8985a15, three full recordings + the open-eyes try 20261226-220453): good shut holds 0 of 3 flagged at
any limit 0.3 to 0.9 (more open eye p50 0.12, p99 0.219 over 147 pictures); the try flagged at every limit (p50
1.058). **Only three good shut holds (one person, one evening), so the false alarm rate is not proven.** Night5: 10
of 152 pictures marked shut reached 0.5 on their own, so the shut check never acts on a single picture (1 s in a
row, or the median). **Known limit:** a squint or a half closed eye can pass as shut (evil squint medians 0.30 to
0.63, half closed down to 0.33); the check catches open eyes, not every wrong face. Good recordings, hold medians of
the more open eye: normal open 0.98 to 1.08, relaxed 0.90 to 1.01, laugh 0.38 to 0.88, half closed 0.33 to 1.02
(so the half-closed limits will flag some good holds; they only flag).

## Pause and the headset off (Dec 27 evening, from b54145f)
Why: on 3af0a61 a German video playing in the room paused an English eyes run three times, "next" was hard to get
heard, going on played the whole intro again (it sounded like starting over), and taking the headset off threw the
run away. Built with the eye thread (reviewed in four rounds, OK on b54145f). No new voice lines.
- **Spoken pause is off.** Only `eyes --voice-pause` switches it on. Then only finished phrases count (no partials),
  every word at least `voicecmd.EYE_MIN_CONF` (0.95, **not measured**) sure, and every heard phrase is logged with its
  confidences. The PC job `eye-redesign/tools/voice-pause-replay.sh` measures the limit on German and English video
  sound (`voicecmd.py replay --show --thresholds 0.8,0.9,0.95,0.97,0.99`); real "pause"/"next" takes need Trolli.
- **Pausing:** take the headset off (any V3 run; the finished steps stay, outcome `paused`), or `eyes --pause` from
  outside (also with the headset on). The voice says "Pause."
- **Going on:** the headset back on for `BACK_ON_S` (2 s), or `eyes --continue`. `--continue` while the headset is
  still off waits until it is back on, and counts as an off. The next part waits `RESUME_WORN_S` (1 s, not 5 s)
  plus the cameras, says only "Okay, next." and starts with the interrupted step: no intro, no red-dot line, no
  "before each step". The pupils run still starts again from its beginning.
- **Left off:** off `OFF_LIMIT_S` (180 s) in a row, in a pause, in the break between runs or while a part gets
  ready, ends the run there: the finished parts are kept (outcome `paused`, message `off_limit`) and nobody who puts
  the headset on later is recorded. A first part that never gets worn ends with outcome `off_limit`. Waiting for the
  headset back on between positions is limited the same way. A pause by command with the headset on has no limit.
- **Labels (eye thread decision):** headset stayed on: the same wear, no reference holds, the earlier part's
  reference carried (`meta.resume.references` "carried", `references_from` = the part that measured it). Off and on:
  a new wear (the same fit), its own open and shut references (and look down if a down step is still to come),
  `references` "repeated". The step order stays the first part's (`meta.order_wear`), so the resume point is the
  same step. Lid values are never compared across an off. Interrupted steps count in neither part. Every part's
  manifest lists all parts in `run_parts` (part, session, off_in_pause_before). A restart of the command is a new
  wear (V2 too).
- **Several runs in one sitting** (`--run levels,faces1,faces2,eyes,pupils`): between two runs the voice says "Short
  break. Blink and relax." and "Take the headset off, then put it on again for the next run."; the wearer decides
  when: off and on (a new wear, the same fit) or `eyes --continue` (the same wear). No fixed 10 s any more.

## Rehearsal without a person (Dec 27 evening)
`python3 recorder/handrec/rehearse_eyes.py --lang both` runs the real `handrec.py eyes --fake` command against the
stand-in Babble (tests' FakeBabble) with a wearer whose eyes follow the card (shut, half closed, faces, winks), on
a shortened clock. Scenarios: `sitting` (all five runs back to back, off/on and `--continue` between them),
`pauses` (eyes run: `--pause` + `--continue`, headset off/on, `--pause` + off/on), `half` (levels: half closed
swinging 1.5 s before it settles, an off in the angry looks), `left` (faces1: off past the limit, someone puts it on
later). It checks outcomes, wears, references, parts, that the intro is said once, nothing untranslated in German,
and no upload or consent request. About 6 minutes; CI runs it as the job `eye-rehearsal` beside the kit build.
Rule (coordinator, Dec 27): no eye run goes to Trolli before it passes. It can't show real eyes or Babble's real
values, the real panel and SteamVR, real voice lengths, spoken pause, the headset's sensor or its sleep.

## Before the next install (after January 11)
Which commit is decided then. Candidates: b54145f (eye thread OK for eyes, levels, faces1, faces2) or 3b81b64
(b54145f plus tools and tests only). Panel code unchanged since 24ebab6. CI green on both, rehearsal 8/8 on 3b81b64.
Still to do, in order, none done yet for these commits:
1. Panel rebuild on the headset, then the unworn checks as before: `eyes --look-check` (card and dot over the grey,
   readback alpha screen 1.0 / eyecard 0.85 / dot 1.0) and the crash fade (kill -9 of the recorder: the grey fades
   over 3 s, panel "bye", nothing left).
2. Unworn: a V3 run's pause by the headset sensor can't be tried unworn; check at least that `eyes --pause` /
   `--continue` reach a running command (it refuses without one).
3. **pupils:** its own unworn check first (screen and quick light changes, `eyes --screen-check`), as the eye thread
   asked; pupils is not cleared for a worn run until then.
4. Then, on Trolli's go only: one worn eyes run (eye thread: nothing else needs recording for this test). Watch:
   time from back on to the first instruction, the cameras after an off, `run_parts` in the manifests.

## Pictures and the script walk (before the kit)
- `python3 eye_render.py OUT --pairs`: every step with a card at the start, middle and end of each part, its intro,
  settle and hint, English and German, plus the check; `pairs/` puts eye screens next to the matching hand cards.
- `eye_run_length.walk()` gives the whole script in order (line, German, who waits, card place, segment, script time);
  tested to hold every line and the same length as `length()`.

## Voice
55 lines (`eyes.spoken_lines()`), all in `make_voice.py all_texts()` and in German in `lang_de.json` (tested).

## Only the headset can answer
1. Does the installed Babble answer on the socket with `recording: true` (an encoder present)? Is its own capture app
   installed and holding the socket (then we get "busy")?
2. Are eye frames recorded while Valve's tracker and Babble's own model run, and how many are dropped?
3. CPU load and head tracking while recording (Babble's encoder: 3 threads on cores 5-7). The eye cameras pause when
   unworn, so an unworn load check is open.
4. Real file size per run (camera rate not verified).
5. Are the pictures sharp, both eye corners in view?
6. Does the panel's proximity "worn" arrive reliably between wears (the wear counter depends on it)?
