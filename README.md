# Trolli Tools

Homebrew tools for the Valve Steam Frame: Discord in the headset, hand tracking add-ons, and eye-gaze selection,
behind one installer that lets you pick what you want.

> **Beta, personal project.** Made for my own Steam Frame and shared with friends. Frame Cord is the most finished
> part; the hand and gaze tools are beta and say so in the menu. Not affiliated with Valve, Discord, Meta or the
> authors of the projects it builds on.
>
> **Built with Claude.** The code and docs were written by [Claude](https://claude.ai) (Anthropic's AI) under my
> direction and tested on my headset as noted in each change.

## Install

On the Frame, open Konsole (desktop mode) and paste:

```sh
curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/main/trolli-tools/get.sh | bash
```

A menu opens. Pick a tool by number, install it, done. Type `trolli-tools` later to update or remove things.
No sudo, nothing outside your home folder, and nothing new is switched on until you try it.
It is a short script; [read it first](trolli-tools/get.sh) if you like.

## What you can install

| Tool | State | What it does |
|---|---|---|
| **Frame Cord** | stable | Discord on the Frame: voice, chat, and Go Live of the game you are playing. Its own repository: [frame-cord](https://github.com/DerTrolli/frame-cord). |
| **3D hands fix** | beta | Folded or touching hands show as real 3D hands in the SteamVR menu. |
| **Touch** | beta | Tap and scroll SteamVR panels with your index finger. |
| **Gaze select** | beta | Look at something and pinch to click. Needs eye tracking to be set up first. |
| **Trolli Tools tab** | beta | One tab in the SteamVR dashboard with the switches for all of the above, and the hand recording app. |
| **Hand tracking** | soon | Our own hand finder for steadier tracking, trained on our own recordings. |

The hand tools are add-ons to [UmeFrame](https://github.com/Minty245/UmeFrame), the open-source hand tracking for the
Frame by Minty and Lumince. Install UmeFrame first; the menu tells you if it is missing and changes nothing until then.
Details, undo steps and troubleshooting: [trolli-tools/README.md](trolli-tools/README.md).

## What is in this repository

| Folder | What |
|---|---|
| [`trolli-tools/`](trolli-tools/README.md) | The installer menu, one folder per tool, and the files it installs. |
| [trolli-hand-tracking](https://github.com/DerTrolli/trolli-hand-tracking) (own repository) | Our changes to UmeFrame (3D hands, guide hands, menu gesture guard, hand finder, gaze select, touch, NPU) as fork branches with tests; see [PROMOTION-RULES](docs/PROMOTION-RULES.md). |
| [`gaze/`](gaze/README.md) | Gaze select: eye tracker reader, calibration, aim, the dashboard tab. |
| [`touch/`](touch/README.md) | Finger touch for SteamVR panels. |
| [`recorder/`](recorder/handrec/README.md) | The in-headset Hand Recording app and the recorders behind it. |
| `train/`, `bench/` | Training of our hand finder, and the replay bench that scores tracking ([test kit](docs/TEST-KIT.md)). |
| [`docs/`](docs) | [STATUS](docs/STATUS.md) (what works today), [state per area](docs/state/README.md), [DECISIONS](docs/DECISIONS.md), the [guidebook](docs/GUIDEBOOK.md) for how work is planned and checked, the [style sheet](docs/STYLE.md), the [package plan](docs/PACKAGE-PLAN.md), the [one-program plan](docs/ONE-PROGRAM-PLAN.md). |

## Privacy

Recordings of hands and rooms, eye calibration files, headset serial numbers and models built on your machine never
belong in this repository; `.gitignore` keeps the usual places out. The recording app stores everything on your own
headset and PC.

## Credits and licences

Trolli Tools would not exist without:

- **[UmeFrame](https://github.com/Minty245/UmeFrame)** by Minty and Lumince (MIT): the hand tracking our add-ons patch.
- **[Vesktop](https://github.com/Vencord/Vesktop)** by Vendicated and contributors (GPL-3.0-or-later): the Discord client Frame Cord is built from.
- **[Babble Frame Runtime](https://github.com/Project-Babble/Babble-Frame-Runtime)** by Project Babble (GPL-3.0): the eye tracking runtime our [calibration fork](https://github.com/DerTrolli/Babble-Frame-Runtime) extends.
- **[Frametop](https://github.com/DeeJanuz/frametop)** by DeeJanuz (MIT): how to read the Frame's eye tracker.
- **[UmeTrack](https://github.com/facebookresearch/UmeTrack)** by Meta (CC BY-NC 4.0): the hand pose models UmeFrame uses. Never redistributed by us.

This repository's own code is MIT ([LICENSE](LICENSE)). Frame Cord and the Babble fork are GPL-3.0 in their own
repositories. Every library, model and voice with its licence: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
