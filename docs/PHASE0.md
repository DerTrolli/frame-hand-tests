# Phase 0: Frame recording bench

Goal: record the user's hands once with the Frame's own cameras, labelled by spoken prompts, so every tracker change
can be measured offline on Frame images before it goes near the headset (plan: "Hand tracking on the Steam Frame:
what we know and a structural plan").

## Session (about 16 minutes, 29 prompts, ~4 minutes of camera recording, ~1-2 GB)

    python3 recorder/record_poses.py --set phase0 --hands-free

- Stops the tracker while recording (one camtap listener) and starts it again at the end, also after Ctrl-C.
- Each prompt: one spoken instruction, 10 s to get into position (`--prep`), a spoken "3, 2, 1", a beep, the hold.
- Voice: pre-recorded WAVs in `recorder/voice/` (the Frame has no speech tool). Make them on a PC with
  `python3 recorder/make_voice.py` (espeak-ng) and copy the folder next to `record_poses.py`.
- Segments: each hand alone (palm, back, centre, crossed over), the left hand joining the right and the reverse, two
  hands close / backs / wide, re-finds (one hand or both lowered and raised), the Steam menu gesture (back-of-hand
  pinches and a grab must not open it, a palm pinch must), turn-over, pointing sweep, middle finger, and no hands.
- Labels per pose in `manifest.json`: `extra.hands` (side -> palm: cameras / away / turning / sideways), `motion`,
  `first` / `moving`, `menu_expect`.
- Recordings and calibration stay off GitHub (`.gitignore`); they contain the headset's camera calibration.

## Replay and score (on a PC: the session is too big to move around)

    tools/setup_bench.sh                       # once: pinned UmeFrame, ONNX Runtime, ncnn, builds bench/build/fht_replay
    bench/build/fht_replay --session S --conf S/device/handtracking.conf --out base.csv --models S/device/models
    python3 bench/phase0_score.py --session S --results base.csv --md S/phase0.md

`phase0_score.py` reports per pose and in total: left / right hand tracked when up, correct side with one hand up,
both tracked with two hands up, palm read as facing you while the back faces you (what fires the menu by mistake),
pickup time of a joining hand, the longest gap of a hand that should stay tracked, and hands reported with none up.
Exit criterion for Phase 0: the replay of the stock tracker shows the failures seen live (missed left hand,
wrong-side starts, palm/back flips) before any change is judged on it.

## Training shots, one at a time (`recorder/record_shots.py`)

For training data the session is slower and checked shot by shot. One session is one lighting condition (A facing the
window, B back to it, C room lights, D dark with the headset's infrared); `record_shots.py sheet` prints the shot
sheet (lighting x hand position, seconds per shot).

    python3 recorder/record_shots.py run --light C --set first     # 7 shots to try the kit; without --set: all 37
    python3 recorder/record_shots.py send go                       # from a second shell (SSH): also keep, retake,
                                                                   # skip, say, ref, status, quit

Per shot: spoken instruction, nothing happens until `go`, spoken 3-2-1, the clip, then an automatic check and a wait
for `keep` or `retake`. The check covers: all cameras delivered, the headset's infrared light on or off as the lighting
expects, brightness as at the start of the session, a hand where one is expected (difference to the no-hands shot),
and for hands held on their own side the expected side (compared with the session's own first right-hand and
left-hand shots). It cannot see palm or back, or fingers: `preview/<shot>.png` (all cameras, quarter size) is there
for a person to look at, and wrong shots are redone later with `--only id,id`. The manifest has the record_poses.py
layout plus `light`, `checks` and `check_passed` per shot, so `fht_replay` reads these sessions too.
Voice: `make_voice.py` renders these prompts as well.
