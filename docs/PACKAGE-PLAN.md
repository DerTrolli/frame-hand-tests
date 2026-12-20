# Trolli Tools: package plan

Written 2026-12-18. Goal: hand a friend with a Steam Frame one link and have it work, look like one product, and be
honest about what is finished and whose work it builds on.

## 1. What was checked

**Licences** (full table: [THIRD-PARTY-NOTICES](../THIRD-PARTY-NOTICES.md)). The starting assumption "the bases are
all MIT" is wrong:

| Base | Licence | Consequence |
|---|---|---|
| UmeFrame, Frametop | MIT | We may rename and ship our patched builds, with their copyright line and licence text. |
| Vesktop, Vencord (Frame Cord) | GPL-3.0-or-later | Frame Cord stays GPL-3.0 with public source. It can be renamed; it cannot become MIT. |
| Babble Frame Runtime | GPL-3.0 | Same. Our fork stays GPL-3.0. |
| Baballonia (Babble's desktop app) | Own non-commercial licence | Copy nothing from it. |
| UmeTrack models | CC BY-NC 4.0 | Never redistribute. Friends build them with UmeFrame's installer. |

Before tonight no repository had a notices file, and the driver files in `payloads/` shipped without the UmeFrame,
OpenVR, ONNX Runtime and ncnn licence texts. Fixed: `THIRD-PARTY-NOTICES.md` and `LICENSES/` travel in the same download
as the payloads.

**How others do it** (sources checked 2026-12-18):
- [WayVR](https://github.com/galister/wlx-overlay-s) and [OpenVR Advanced Settings](https://github.com/OpenVR-Advanced-Settings/OpenVR-AdvancedSettings):
  one repository with a folder per part; README order is pitch, install, usage, troubleshooting, licence. Advanced
  Settings organises one dashboard overlay as tabs, one per topic. WayVR documents its log path and has a Steam Frame
  section.
- [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader): a one-line install and a one-line uninstall in
  Konsole, a stable and a pre-release channel, "run the installer again" as the repair step, a short safety note.
- [UmeFrame](https://github.com/Minty245/UmeFrame): installer asks which parts to install; `--uninstall`; a "Credits
  and licences" README section naming every upstream and its licence, and an AI disclosure. We copy that layout.
- Eye calibration flows and text and target sizes in other headsets: a second pass found sources; see
  [RESEARCH-calibration-and-panels](RESEARCH-calibration-and-panels.md). Short version: gaze targets of 3 degrees
  (6.8 cm at 1.3 m), keep our 13 dots and affine fit, add a validation pass with a plain verdict.

**Fresh-headset audit of the installer**: six blockers. Four are fixed in 0.2.0 (private-repository wording, no UmeFrame
check, blind driver swap, gaze without eye tracking; see [DECISIONS](DECISIONS.md)). Two remain: `main` is empty, and
the tab kit and own hand tracking are not downloadable yet.

## 2. Shape of the package

- **One product, three repositories.** This repository is the hub (installer, hand tools, style sheet, docs).
  `frame-cord` and `Babble-Frame-Runtime` stay separate because they are GPL-3.0. The installer downloads each.
- **One name per thing**: [STYLE.md](STYLE.md) section 13. **One look**: STYLE.md for panels, section 14 for terminals,
  one helper `trolli-tools/lib/style.sh`.
- **Each tool declares itself** in `components/<id>/component.conf`: name, status, description, needs. The menu, the
  README table and (later) the dashboard tab read the same file.
- **Every README**: pitch, install, what it changes and how to undo, troubleshooting with log paths, credits and
  licences, AI disclosure.

## 3. Getting to main

Done on Dec 18: PR 21 was squash-merged, so `main` now holds all of it. Kept as history: the integration branch `claude/project-thread-wwnfhm` already
contains, merged in the Dec 17 plan's order with conflicts resolved: PR 7 (with 1 and 9, and the recording app's
combined Dec 18 state: game modes, German, ghost review fixes), 5, 8, 6, 4 + 17, 3 (with 2) + 10, 11, 12, 13, 14, 15.
One pull request from that branch brings all of it to `main` in one step.

Not in it yet: PR 16 (our hand finder inside the tracker, patch 0007). It was written on an older state of the ghost
hand branch and conflicts with the newer one in ten files; its owner has to bring it up to date first.

**Merge it as a squash.** The branches' history still holds two things the final files do not: a guest's first name
in old example data, and a 47 MB folder of pictures written by mistake. A squash merge puts only the final files on
`main`, so neither reaches it. The price: `main` starts with one commit instead of about 300; the old branches keep the
full notes until they are deleted. Deleting those branches (which removes the name from the public repository) needs
Trolli's go.

After the merge: close PRs 1-15 and 17 as "contained in the integration pull request".

## 4. Next steps, in order

1. Trolli: merge the integration pull request (squash), then the frame-cord and Babble pull requests. Decide the open
   points in [DECISIONS](DECISIONS.md).
2. Read the full sha256 of the UmeFrame 1.1.4 driver off the headset into `known-drivers.txt` (one read-only command).
3. Fresh-install rehearsal on the owner's headset with a clean `TT_HOME`: run the public link, install each tool,
   uninstall each, compare file lists. Announced and time-boxed, per the device rule.
4. Public tab kit: the `build-tab-kit` workflow builds one on every recorder change (stand-in pictures, offline
   voice). To make it installable: publish one build as a release, put its address and sha256 into
   `components/trolli-tab/component.conf`. Before that, shrink the voice files (the kit is about 105 MB, most of it
   uncompressed speech) and decide which voice a public kit ships.
5. Eye calibration, in the Babble fork (review in its `FORK-STATUS.md`): Reset must not delete a calibration; sizes,
   colours and wording to the style sheet; then a validation pass and German.
6. Measure the dashboard panel's real width on the headset, then check the style sheet's text sizes against 1.5
   degrees and gaze targets against 3 degrees.
7. One settings app. Today the dashboard has the Trolli Tools tab (modes, recording), UmeFrame's settings and
   Babble's tab. Target: Home / Hand tracking / Gaze / Touch / Record / About, drawn with the shared theme module
   (`recorder/handrec/theme.py`), which `gaze/trolli-tools/make_ui.py` should import instead of its own sizes.
8. A guided "set up eye tracking" step so Gaze select is installable by a friend.
9. German for the installer menu: strings in one file per language, as the recording app did.
