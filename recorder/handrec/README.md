# Trolli Tools tab and Hand Recording

One SteamVR dashboard tab, **Trolli Tools**, for the Frame's hand tools:

- **Input**: hand laser, gaze select, touch (the shared mode file `/dev/shm/trolli-mode`, same format as
  `gaze/trollimode.py`; a double blink changes it too and the tab follows). Gaze and touch show "not installed"
  until the installer has put them on the headset.
- **Hand tracking** on or off (`fht-trackerd`), with a confirm page before switching off.
- **Settings**: how shots start (when the pose is held still, or after a pause), the pause, voice on or off.
- **Record hand training data**: the recorder below. Works offline: every spoken line is a bundled WAV.

`trolli-tab run|try N|stop|mode X|status` drives it (the Trolli Tools installer calls these). `install.sh` copies
only; `install.sh --autostart` also registers the tab with SteamVR (app key `trolli.tools`, which replaces the
older gaze tab). `uninstall.sh` stops it and removes the registration, keeping recordings and settings.

## Hand Recording

Records training clips of hands on the Steam Frame without a PC or SSH: the tab walks a person through the
recording, and a card floats in front of them while the hand tracking is off. Built for recording several people in
several rooms (guest mode), and fine for the owner too. Each shot waits until the pose is held up and still (the
hand tracker is off while recording, so the cameras' picture against the no-hands shot decides), then counts down.

## What a person sees

1. **Trolli Tools** tab in the SteamVR dashboard: *Record hand training data*.
2. **Who is recording?** A number (P1 to P10). No names are stored.
3. **Where are you?** Room 1 to 6, the light (room lights, dim lamp, daylight facing or with the back to the window,
   dark with the headset's infrared light) and sitting or standing.
4. **Before we start.** The consent text is shown and spoken; *I agree* stores the text and the time in every session's
   manifest.
5. **Pick the groups.** 18 small groups in three families: General, Focus and Hand shapes. *Quick session* picks
   1 to 3 (palms, backs, crossing); *Still missing here* suggests what this person has not recorded in this room and
   light. Every family always lists the same groups; one that can't run here is greyed out with the reason (sitting
   only, standing only, test set rooms only). The installed list: `handrec.py groups`.
6. **Recording**, hands-free. The tracker stops; a card in front of the head shows a picture of the pose, the
   instruction and the phase (get into position, 3-2-1, recording, kept). The voice says every instruction. A failed
   check is retaken once, then kept with its failed checks. A moved head gets a new no-hands shot first. Two shots in a
   row without a hand pause the run (the person stopped or left).
7. **Saved.** Every finished group is already on disk. *Record more groups*, *Save and finish*, or *Delete my
   recording* (everything of this visit).

Storage: *Storage and SD card* shows the free space and moves finished
sessions to the SD card: copy, sha256 check of every file, then delete on the headset. It waits while the headset is
worn (proximity sensor), so press *Move* and take the headset off.

## Takes, pieces and the card (since 0.4.0)

- A take's setup is said before its recording starts; the recording holds only short cues and the moves.
- Each take is cut into pieces, one file each (for example palms near, then palms far). Between pieces the hands stay
  up and hold still for a moment, the file closes, and the next piece starts at once (`extra.continues` names the
  piece before; only the first piece has `extra.first`). No piece is longer than a minute.
- The floating card shows, for every step: a progress bar for the group, the spoken text, where the hands go (blue L,
  orange R dots), a status bar with a running clock, and a bar for how far the take is.
- Camera loss or SteamVR standby is said aloud and shown on the card. The run waits up to a minute for the cameras;
  a cut take whose cameras stopped skips its remaining pieces. The standby timeout is raised only with the
  `keepawake` setting or `record --keepawake`.
- `handrec.py record --group 1 [--keep-all] [--keepawake] [--minutes N]` runs groups with the card and voice but no
  menu (checks over SSH). `--keep-all` is the dry run with nobody in the headset: every take is kept, no retakes.
  The panel helper logs `card <shown> <degrees from the gaze>` once a second into the journal.

## Before any headset delivery
`docs/DELIVERY-CHECKS.md`: the workflow walk (`handrec/test_workflow.py`: every group, both postures, menu picks,
spoken order, camera windows), full suite, menus, panel build. No kit goes to the headset until it passes.

## Languages
English and German. The home screen's top-right button switches (it names the other language: "Deutsch" /
"English"); the choice is saved as `lang` in the settings and passed to the recorder as `HANDREC_LANG`. Cards and
menus are translated when drawn (`recorder/lang.py`, table `recorder/lang_de.json`), the voice plays
`voice/de/<same file name>.wav` (falls back to the English recording if a German one is missing), and voice commands
are „ja“, „weiter“, „nochmal“, „stopp“, „Pause“ with the small German Vosk model in `vosk-model-de/`. Render the
German voice with Piper: `PIPER_PY=<python with piper-tts> PIPER_DE=<path>/de_DE-thorsten-high.onnx ./finish-on-pc.sh ...`
(or `make_voice.py --lang de --piper MODEL`). `test_lang.py` checks every spoken and drawn line has German, fits,
and never says a command word the English doesn't.

## Data

Every group is one session, in the layout training reads (`record_shots.py`, see
`/mnt/project-files/hand-tests/recorder-handover/HANDOVER.md`):

- `~/hand-shots/<time>_<light>_<person>_<place>_g<group>/`, starting with the no-hands `ref` shot.
- `manifest.json` adds `person`, `place`, `position`, `group`, `consent`, `outcome`, and
  `capture` = `{cameras: ["0", "3"], frames: "lit30", mode: "guest"}`; every pose and rejected take lists `dropped`
  frame counts.
- Guest capture: only the two lower (slam) cameras; the upper ones see the room and other people. One lit frame per
  group of three (about 30 a second per camera, picked by brightness, never by position): about 65 MB/s instead of
  200.

Guests' recordings stay on the headset, the SD card, the PC and the NAS. They never go to GitHub or a shared cloud.

## Parts

| File | Runs on | What |
| --- | --- | --- |
| `handrec.py` | Frame | the app: screens, recording runs, storage, `stop`, `render`, `move-to-sd` |
| `canvas.py`, `theme.py` | Frame | pictures without Pillow: pre-drawn glyphs, rounded boxes, PNG writer |
| `texts.py` | both | every sentence the app speaks |
| `panel/handrec-panel.cpp` | Frame | OpenVR helper: dashboard tab, floating card, clicks, worn state (stdin/stdout lines) |
| `make_assets.py` | PC | glyph strips (Pillow) and pose pictures cut from kept takes |
| `package.sh` | PC/CI | builds `hand-rec-kit-<version>.tar.gz` |
| `../make_voice.py` | PC | every sentence to WAV, espeak-ng or a Kokoro TTS server (`--kokoro URL --voice bm_fable`) |

## Build, finish, install

```
OPENVR=~/openvr recorder/handrec/package.sh /tmp/out          # cross-builds the helper, fonts, stand-in pictures
cd /tmp/out/hand-rec-kit-<ver> && ./finish-on-pc.sh ~/hand-shots http://<tts-host>:8880 ~/hand-boxes-large
                                                               # pose pictures + voice, then SHA256SUMS + tarball
rsync -a /tmp/out/hand-rec-kit-<ver>/ frame:hand-rec-kit/
ssh frame hand-rec-kit/trolli-tab try 15                       # first trial: closes itself after 15 minutes
```

### Head-tracking watchdog (Dec 17)

Every recorder run watches SteamVR's tracking service through `../headwatch.py`. If XRService's vision accelerator (CVP)
stops answering, or head tracking stays on IMU only for more than 4 s, the run stops at once and keeps the finished
takes. The card shows "Head tracking stopped" and the voice asks for a SteamVR restart. A broken XRService gets no new
run until SteamVR restarts. The evidence and the rules are in `docs/TRACKING-CRASH.md`.

`trolli-tab run` (start.sh) runs the app as the user unit `handrec`, which starts the hand tracker again however the app ends.
`handrec.py stop` (over SSH) stops a recording after its current shot and keeps what was recorded.

## What is still missing here (Dec 18)
After person, place and light, the group screen offers "Still missing here": the groups this person has not recorded
in this room and light yet, ranked by (1) not done here, (2) not done by this person anywhere, (3) focus groups,
(4) fewest recordings by anyone here. coverage.py reads finished sessions' manifest.json files; the app merges the
headset's own sessions with `~/.local/share/trolli-tools/handrec-private/coverage.json`, made on the PC from all
recordings:

    python3 coverage.py scan ~/hand-shots "/mnt/nas/Trolli/Handtracking Data/recordings" --out coverage.json
    scp coverage.json frame:.local/share/trolli-tools/handrec-private/coverage.json

The file holds only person numbers, room slugs, light codes, positions, group numbers and dates. If the quick set is
already done here, its picks are replaced by the missing groups; picks a person already changed are kept.

## Still open (Dec 21)
Help area -> "Still open": over every training room, the four light states of the place screen (natural light only,
natural + lamps, lamps only, dark) and both postures, the settings with the fewest recordings come first, each with
the groups nobody has recorded there (`coverage.still_open`; focus groups first, about 10 minutes, standing never lists
lap groups, free play and test rooms never count; sessions with the old light codes B and E count as natural light
only and lamps only). It reads the same list as the group screen. The last line says what was counted, and says
"Not verified" when `coverage.json` has not been copied from the PC, because then only the headset's own sessions are
known. `coverage.py scan` writes the date it was made into the file; copy a fresh one after every transfer to the PC.

## Tests

`python3 -m pytest recorder/handrec/test_handrec.py` draws every screen, checks the guest frame filter against the
measured camera timing, clicks through the menus, records two groups against the fake camera feed, stops a run, deletes
a visit, and moves sessions to a fake SD card. `panel/build.sh` runs the helper's own checks (card placement, mouse y).
`python3 -m unittest recorder/test_headwatch.py` replays the Frame's real XRService logs through the watchdog and
runs the recorder with a fake journal.
`python3 handrec.py render OUT` writes every screen and card as PNGs for a look on a PC.

### Real pose pictures (owner's headset only)

The kit ships stand-in pose pictures. If `~/.local/share/trolli-tools/handrec-private/poses/` exists (or `HANDREC_PRIVATE`
points elsewhere), pictures found there are shown first, so reinstalls and updates of the kit keep them. Recordings
are written to `~/hand-shots` (`HANDREC_ROOT`), never inside the installed kit, which uninstall removes.

## Game modes (offline build, default Off)
Home, "Game mode": Stars, Beat, Score or Rotate. Design, points and privacy: docs/GAME-MODES.md.
