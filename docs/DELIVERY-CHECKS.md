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
| Live hardware encode (test branch): raw is the default, settings record_mode "live" passes `--live-hw`; a failed live take shows "Not saved · once more"; two failed live takes switch the run to raw (manifest `live_switched_to_raw`, status `record_mode`, card "saving normally") and the run goes on; review, delete and the PC encoder handle live take folders | Dec 20: a failed live take crashed the run (preview read a removed raw file) |
| Rooms: no new room may show the same name as another (German "Schlafzimmer" = Bedroom); Rename moves a room's id only while it has no recordings, otherwise it sets a shown name (`room_labels`, used as typed in every language); a test room's tile says "test set only" | Dec 20: two rooms both shown "Schlafzimmer", Bedroom set to test only by mistake |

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
