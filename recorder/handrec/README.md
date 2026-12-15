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
5. **Pick the groups.** Groups 1 to 5 are the short set (about 20 shots, 5 minutes); 6 to 8 hold the rest of the shot
   sheet. Any subset is fine.
6. **Recording**, hands-free. The tracker stops; a card in front of the head shows a picture of the pose, the
   instruction and the phase (get into position, 3-2-1, recording, kept). The voice says every instruction. A failed
   check is retaken once, then kept with its failed checks. A moved head gets a new no-hands shot first. Two shots in a
   row without a hand pause the run (the person stopped or left).
7. **Saved.** Every finished group is already on disk. *Record more groups*, *Save and finish*, or *Delete my
   recording* (everything of this visit).

Storage: *Storage and SD card* shows the free space (about 8 GB per person for groups 1 to 5) and moves finished
sessions to the SD card: copy, sha256 check of every file, then delete on the headset. It waits while the headset is
worn (proximity sensor), so press *Move* and take the headset off.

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

`trolli-tab run` (start.sh) runs the app as the user unit `handrec`, which starts the hand tracker again however the app ends.
`handrec.py stop` (over SSH) stops a recording after its current shot and keeps what was recorded.

## Tests

`python3 -m pytest recorder/handrec/test_handrec.py` draws every screen, checks the guest frame filter against the
measured camera timing, clicks through the menus, records two groups against the fake camera feed, stops a run, deletes
a visit, and moves sessions to a fake SD card. `panel/build.sh` runs the helper's own checks (card placement, mouse y).
`python3 handrec.py render OUT` writes every screen and card as PNGs for a look on a PC.

### Real pose pictures (owner's headset only)

The kit ships stand-in pose pictures. If `~/.local/share/trolli-tools/handrec-private/poses/` exists (or `HANDREC_PRIVATE`
points elsewhere), pictures found there are shown first, so reinstalls and updates of the kit keep them. Recordings
are written to `~/hand-shots` (`HANDREC_ROOT`), never inside the installed kit, which uninstall removes.
