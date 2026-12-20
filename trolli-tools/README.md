# Trolli Tools

A menu that installs, updates and removes Trolli's homebrew tools on the Valve Steam Frame, with no sudo and nothing switched on behind your back.

## Install

Paste this into Konsole on the Frame (or run it over SSH):

```sh
curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/main/trolli-tools/get.sh | bash
```

After the first run, type `trolli-tools` to open the menu again.

## Components

| Tool | Status | What it does for you | What it changes |
|---|---|---|---|
| Frame Cord | stable | Discord on your Frame, including Go Live to share the game you are playing. | Adds a Discord app to your Steam library; updates itself on every start. |
| Hand driver | beta | The shared hand-tracking add-on that Gaze select and Touch are built on. Installed for you when they need it. | Replaces one UmeFrame file (`driver_fht.so`); your original is saved. Needs UmeFrame. |
| 3D hands fix | beta | Draws folded or touching hands in the SteamVR menu as one 3D hand instead of two flat ones. | Replaces one UmeFrame program (`fht_handview`); your original is saved. Needs UmeFrame. |
| Gaze select | beta | Look at something and pinch to click; a double blink switches it on and off. | Adds two background services and a SteamVR dashboard tab, switched off until you try it. Needs UmeFrame, Babble eye tracking and a one-time eye calibration. |
| Touch | beta | Tap and scroll SteamVR panels with your right index finger. | Adds a small background program, switched off until you try it. Needs UmeFrame. |
| Trolli Tools tab | beta | A tab in the SteamVR dashboard with switches for hand tracking, touch and gaze, and "Record training data". | Adds files only; not downloadable yet, coming with the first public kit (until then only from a kit file: `--from FILE.tar.gz`). |
| Hand tracking | soon | Trolli's own improved hand tracking. | Not available yet. |

**Replaced (Dec 18):** Hand driver, 3D hands fix, Gaze select and Touch are now part of the integrated hand tracking build (UmeFrame fork [DerTrolli/trolli-hand-tracking](https://github.com/DerTrolli/trolli-hand-tracking), branch `trolli/integrated`). Trolli Tools still lists them and `trolli-tools stop gaze` / `stop touch` still work, but it no longer installs, updates, removes or tries them, so it can never put the old driver or viewer back. Gaze select and Touch return once they are ported to the new build.

**UmeFrame** is the open-source hand tracking for the Frame by Minty and Lumince: <https://github.com/Minty245/UmeFrame>. Install it first; Trolli Tools tells you when it is missing and changes nothing until it is there.

New features never switch themselves on at install. `trolli-tools try gaze` turns Gaze select on for 10 minutes, `trolli-tools try touch` turns touch on for 30 seconds; then everything goes back to the hand laser by itself.

## What it changes on your headset and how to undo it

Everything lives in your home folder; nothing outside it is touched.

| What | Where | Undo |
|---|---|---|
| Trolli Tools itself | `~/.local/share/trolli-tools/` (menu, saved originals, log) and the command `~/.local/bin/trolli-tools` | delete both |
| UmeFrame's `driver_fht.so` | in UmeFrame's own folder; the original is saved in `~/.local/share/trolli-tools/state/hand-driver/backup/` | `trolli-tools uninstall hand-driver` puts it back |
| UmeFrame's `fht_handview` | same idea, backup in `.../state/hand-view/backup/` | `trolli-tools uninstall hand-view` |
| Gaze select | `~/.local/share/trolli-tools/gaze/`, services `gazed` and `gazehit` in `~/.config/systemd/user/`, key `gaze_aim` in `~/.config/frame-hand-tracking/driver.txt` | `trolli-tools uninstall gaze` (your eye calibration in `~/.config/trolli-tools/` stays) |
| Touch | `~/.local/bin/touchd`, its service in `~/.config/systemd/user/`, key `touch` in `driver.txt` | `trolli-tools uninstall touch` |
| Trolli Tools tab | `~/.local/share/trolli-tools/handrec/` | `trolli-tools uninstall trolli-tab` |
| Frame Cord | `~/.local/share/frame-cord/` and a Steam shortcut | `trolli-tools uninstall frame-cord` |

When you remove the last tool that needs the Hand driver, Trolli Tools offers to remove the driver too and put your original UmeFrame file back (with `--yes` it does so without asking). If UmeFrame is updated later, it puts its own files back over ours; the menu then shows the tool as not installed and you can install it again.

Settings of our tools live in `~/.config/trolli-tools/` (`TT_CONFIG` moves it). Old locations and `TROLLI_`/`GAZEPINCH_` variables are still read; see [SETTINGS](../docs/SETTINGS.md).

The Hand driver is built for UmeFrame 1.1.4. If your UmeFrame is a different version, installing it stops and changes nothing; please report it at <https://github.com/DerTrolli/frame-hand-tests/issues> with the fingerprint it prints. To install anyway at your own risk: `TT_FORCE_DRIVER=1 trolli-tools install hand-driver`.

## Troubleshooting and logs

- Log of everything Trolli Tools did: `~/.local/share/trolli-tools/trolli-tools.log`.
- Gaze select services: `journalctl --user -u gazed -u gazehit`. A touch test: `journalctl --user -u tt-try-touch -f`.
- "needs UmeFrame": install UmeFrame, then run `trolli-tools` again.
- Gaze select installed but `try gaze` refuses: it needs the Babble eye tracking data file (`/dev/shm/eye-server.mmap`, appears while Babble runs) and an eye calibration (`python3 -I ~/.local/share/trolli-tools/gaze/lib/gazecal.py`, wearing the headset). The message lists what is missing.
- Menu shows "offline: showing installed versions only": the update check could not reach GitHub; installed tools still work.
- Over a plain `ssh frame '...'` command `~/.local/bin` may not be on PATH: use `~/.local/bin/trolli-tools`.
- Stuck? Run `trolli-tools stop gaze` or `trolli-tools stop touch`, then send the log.

## Safety: curl | bash

Running a script straight from the internet trusts whoever publishes it. Read it first: [`get.sh`](get.sh) is short, downloads this folder from GitHub, checks it, and copies it into `~/.local/share/trolli-tools`. It never uses sudo. Every tool's download is checked against a SHA-256 in its `component.conf` before anything changes. Trolli Tools checks for a newer version of itself each time it starts (one small request).

## Credits

Trolli Tools builds on UmeFrame (Minty and Lumince) and other open-source work; licences and credits are in [`../THIRD-PARTY-NOTICES.md`](../THIRD-PARTY-NOTICES.md).

## Commands

```sh
trolli-tools list              # add --long for full build versions
trolli-tools install frame-cord touch --yes
trolli-tools update            # every installed tool
trolli-tools uninstall touch
trolli-tools try gaze 10       # switch on for 10 minutes, then off
trolli-tools stop gaze
trolli-tools try touch 30      # 30 s live test (5..120 s, or "observe"), then off by itself
trolli-tools mode              # show the input mode
trolli-tools mode gaze+touch   # hand, gaze, touch or gaze+touch (needs the Trolli Tools tab or Gaze select)
```

## How it works

Each tool is a folder in `components/` with a `component.conf` (name, status, description, what it needs, dependencies, and the file in `payloads/` or download URL with its SHA-256) and small `install.sh` / `uninstall.sh` / `status.sh` (and optional `try.sh` / `stop.sh`) scripts. The hub only downloads, checks and keeps track; each tool's own installer does the real work. Terminal output uses the shared style in `lib/style.sh`.

## Development

```sh
bash tests/run.sh      # offline tests: fake home, fake network, fake systemctl
shellcheck -x -P SCRIPTDIR trolli-tools get.sh components/*/*.sh tests/run.sh
```
