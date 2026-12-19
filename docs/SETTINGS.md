# Settings

One folder and one prefix for our tools (decided 2026-12-19, [DECISIONS](DECISIONS.md)).

## The rule

- Our tools keep their settings in `~/.config/trolli-tools/`. `TT_CONFIG` moves the folder.
- Environment variables for our tools start with `TT_`. `FHT_` stays for the tracker fork's own files, and the
  `/dev/shm` names stay as they are, because the installed driver uses them.
- A tool reads the new name first, then the old variable, then the old file. It writes only the new place and
  never deletes an old file.
- A variable that moves the folder (`TT_CONFIG`, or an old one) also switches off the look at the old default folder.
  Tests rely on this.

## Table

| Setting | Path (in `~/.config/trolli-tools/`) | Variable | Old names still read | Owner |
|---|---|---|---|---|
| Settings folder | `~/.config/trolli-tools/` | `TT_CONFIG` | `TROLLI_CONFIG`, `GAZEPINCH_CONFIG` (Gaze select only) | all tools |
| Input mode | `mode` | `TT_MODE_FILE` (the `/dev/shm` file) | `TROLLI_MODE_FILE` | Trolli Tools menu, `trollimode.py` |
| Hand recorder | `handrec.json` | `HANDREC_CONFIG` (to move to `TT_`) | none | recorder |
| Game modes | `handrec-games.json` | `HANDREC_GAMES` (to move to `TT_`) | none | recorder |
| Eye calibration (Gaze select) | `gaze-calibration.json` | `TT_CONFIG` | `calibration.json` in the same folder; `~/.config/gazepinch/calibration.json` | `gazecal.py`, `gazed.py` |
| Gaze lessons | `gaze-lessons.jsonl` | `TT_CONFIG` | `lessons.jsonl`; `~/.config/gazepinch/lessons.jsonl` (copied over once at the first start) | `gazed.py` |
| Touch config | `touch.conf` | `TT_CONFIG` | `~/.config/fht-touch/touchd.conf` | `touchd` |
| Eye tracking data file | `/dev/shm/eye-server.mmap` | `TT_EYE_FILE` | `GAZEPINCH_EYE_FILE` | Babble (read only) |
| Calibration dot helper | next to `gazecal.py` | `TT_GAZEDOT` | `GAZEPINCH_GAZEDOT` | `gazecal.py` |

New variables for Gaze select that are not listed take the form `TT_GAZE_<NAME>`.

Babble's own settings (`~/.config/babble-frame-runtime/`) and the tracker's (`~/.config/frame-hand-tracking/`) belong to those
projects and stay where they are.

## Still to move

The recorder still uses `HANDREC_CONFIG`, `HANDREC_GAMES`, `TROLLI_MODE_FILE` and `TROLLI_CONFIG` in its own code, the outbox
in `~/.local/state/handrec`, and the old `~/gazepinch` style folders in the home folder. They work as before.
