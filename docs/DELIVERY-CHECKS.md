# Checks before any headset delivery (recording app)

Rule (Trolli, Dec 20): the owner checks only what needs a person in the headset. Everything that can be seen by
walking the workflow is checked here first. **No kit goes to the headset until every line below passes.**
The coordinator asks for this list's result before relaying install steps.

## 1. Workflow walk (must pass)

```
python3 -m pytest -q recorder/handrec/test_workflow.py
```

It walks every group, sitting and standing, start to finish, the way a person goes through it:

| What | Catches (real misses) |
|---|---|
| Menu: pick one group the way a person does (into a family, back, into another family, pick, Start) -> only that group runs, and the Start button names it | Dec 20: picked group 17, the preselected Palms/Backs/Crossing ran first |
| Every move take: a hand not used next is told to go down ("Right hand down."), with at least `MOVE_SWITCH_S` before the next line | Dec 20: right hand waving, then "Now your left hand", no "right hand down" |
| Every move exists for the posture its group runs in | wall moves while sitting |
| Every step of every group: a goal out of the view gets a camera window; the window's pictures come from the hand's side (left camera left, right camera right; both sides -> one picture per side); every hand out of the view has its dot in the window | Dec 20: hands out left and right showed two left pictures on the left; waving over the head had no window |
| The recorder keeps the camera pictures fresh during move steps | same |
| High waves stay inside the view and the words don't say "above your head"; a move out of the view shows its whole loop in the window | Dec 20: had to tilt the head up to find the ghost; the window's dot lagged a 0.8 s wave |
| A person's height is asked once and sets the ghost's arm; "Change height" and "Don't know" work | Dec 20: stretched crossing went past the generic arm |
| Ghost pairs: in every step of every group, both postures, the two ghost hands stay at least `HAND_CLEAR_M` (3.5 cm) apart; every "Pinch" step shows a pinch | Dec 20 test room: thumbs clipped with backs facing, hands lay on each other at the hips, group 14 pinch had no ghost |
| Free play: a short, concrete prompt at least every 8 s that fits before the next one, no ghost or dots, the light announced in the first take, the light take says who switches and cues exactly at `light_switch`, every line German without command words, takes carry `free_script` | Dec 20: one hint per 15 s, Trolli didn't know what to do and switched the light himself |
| Practice run: someone who never recorded (or is new to VR in the test set) gets "First time?" before the first real take; Back returns to the groups; the practice runs the first hand takes (under 90 s, both postures) with a grey bar, writes no camera file, leaves no session, no results and no game, then offers the real run, which records | Dec 20: the stepdad had no try-out before the test set |
| Guest words: three rules in the brief; the start says how to stop and that the hands can't tap menus; "Round n of m" + minutes left between groups (2+ groups only); the end line says it stays on the headset, nothing is sent without an OK, it can be deleted; first-timers hear plain group names, no "ghost/take/group/infrared"; consent v5 in short points, the room first; every new line has German (test_workflow GuestWords) | Dec 20 first-time walkthrough (menu redesign) |
| Rooms: no new room may show the same name as another (German "Schlafzimmer" = Bedroom); Rename moves a room's id only while it has no recordings, otherwise it sets a shown name (`room_labels`, used as typed in every language); a test room's tile says "test set only" | Dec 20: two rooms both shown "Schlafzimmer", Bedroom set to test only by mistake |
| Still open: the Help area has a "Still open" tile; it lists up to five settings (room + light + sitting/standing) with the groups nobody has recorded there, focus groups first, about 10 minutes, never a lap group standing, never free play, never the test set or a test room; it counts the PC's `coverage.json` plus the headset's sessions and says "Not verified: the PC has not sent its list yet" when the list is missing; both languages, no cut line | Dec 21 (Trolli): "a list of what would actually help, like living room, dark, standing, groups 1, 3, 5" |
| Eyes test run (draft): off by default (Help area + `eyes --switch on`), consent text before `--agree`, never `upload` or `consent` to Babble, one segment per part with step and phase inside the session, every failure path with a plain message, delete only the run's own folders, never at the same time as a hand run (test_eyes, test_handrec no_hand_run_while_an_eye_run_records). V2: the card's drawing middle at the look direction, hidden in looking steps, cleared at every end (test_eyes Card, panel eyecard_transform); settle before holds without a ramp; live check never blocks past 4 s and runs without `live` (LiveCheck); the whole script walk (eye_run_length.walk, Walk) and eye_render.py pictures EN/DE looked at | Dec 25: Trolli, eye expression test runs |
| Eyes V3 (`eyes --run eyes|faces`): each run keeps its own three runs and V2 recordings still list; every step = cue, 1.5 s silence, 3-2-1 ticks (faces repeats: one tick), move, hold, rest; a dot in every step at the card distance (2 m only for the gaze dots and the moving dot); live check during the hold restarts once and keeps `broken`; half-closed bar never in a hold; hum one phase; faces order seeded, never one label three times in a row, its own reference points never cut; live values one per picture, saved but not judged in the check and screen test; the whole script walk (eyes3.walk, WalkV3, /mnt/project-files/eye-tracking/EYE-SCRIPT-WALK-V3.md) and eye_render3.py pictures EN/DE looked at; real length with the voices from `eyes3.py --lang en|de` (test_eyes3) | Dec 26: EYE-RUN-V3-SPEC |
| Training format: every non-test run records with --keep-every 3 (cam<n>.kept.raw + thinned.json, frames.csv lists all frames), the test set keeps every frame raw; the encoder queue is hevc_hw_qp26, only when set down; every kept frame is checked before kept.raw goes; a failed encode keeps the frames; set down = unworn and still 60 s (also since the app start), never raises SteamVR's screen timeout, sleep inhibitor only while encoding with time cap and battery limit, suspend once after the hold only if unused, a wake from standby is no pick-up, work_seconds, a run cut off anywhere is finished later, retries and a stuck-encoder watchdog (test_thinned, test_compress, test_handrec CompressHolds, test_workflow TrainingFormat + PracticeRun real run) | Dec 22: Trolli, one data set every 3rd frame compressed; Dec 23: the headset slept before the 10-minute wait ended |

A new group, take, move or window rule gets its line in this test **in the same change**.

## 2. The rest (must pass)

1. Full suite: `timeout 900 python3 -m pytest -q recorder`.
2. Menus, both languages: `HANDREC_LANG=en|de python3 recorder/handrec/render_menu.py /tmp/OUT` -> `0 problems`.
3. Panel build + its tests: `OPENVR=/tmp/openvr recorder/handrec/panel/build.sh`.
4. New spoken lines: English and German entries; the kit build renders them (Kokoro EN, Piper DE) and the
   voice counts in the install runbook match.
5. Group names in any message to Trolli come from the installed build: `handrec.py groups`.

## 3. After install (self-check, unworn, before telling Trolli)

`handrec.py groups` on the Frame, kit sha256, voice counts, app starts, panel tab opens upright twice.
