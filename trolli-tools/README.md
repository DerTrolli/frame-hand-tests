# Trolli Tools

One command to install, update and remove Trolli's Steam Frame tools. It opens a menu listing every tool
with its status. After the first run, type `trolli-tools` to open it again.

Paste this into Konsole on the Frame (or run it over SSH):

```sh
curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/main/trolli-tools/get.sh | bash
```

If the repository is ever private again, set `TT_TOKEN` to a read-only fine-grained GitHub token
(Contents: read on this repository); without one, get.sh asks for it. A token is saved in
`~/.local/share/trolli-tools/token` (mode 600) so updates keep working.

| Tool | What it does | Status |
|---|---|---|
| Frame Cord | Discord on the Frame, with Go Live of your game | ready |
| Gaze select | Look and pinch to click; double blink toggles it; Trolli Tools dashboard tab | beta (try mode) |
| Touch | Tap and scroll SteamVR panels with your finger | beta (installs switched off) |
| Hand driver | Shared driver that Gaze select and Touch need (installed for you) | beta |
| Trolli Tools tab | Dashboard tab: hand tracking, touch and gaze switches, settings, "Record training data" | kit built on the PC: `trolli-tools install trolli-tab --from FILE.tar.gz`) |
| 3D hands fix | Touching or folded hands drawn as one 3D picture in the SteamVR menu (UmeFrame patch 0005) | beta |
| Hand tracking | Improved hand tracking | in development |

New features never switch themselves on at install. `trolli-tools try gaze` turns Gaze select on for
10 minutes, then everything stops and goes back to the hand laser by itself.

## Without the menu

```sh
trolli-tools list
trolli-tools install frame-cord touch --yes
trolli-tools update            # every installed tool
trolli-tools uninstall touch
trolli-tools try gaze 10       # switch on for 10 minutes, then off
trolli-tools stop gaze
trolli-tools try touch 30      # touch beta: 30 s live test (5..120 s, or "observe"), then off by itself
trolli-tools stop touch
trolli-tools mode              # show the input mode
trolli-tools mode gaze+touch   # hand, gaze, touch or gaze+touch (same as --set; needs Gaze select)
```

Trolli Tools checks for a newer version of itself each time it starts (one small request; it downloads only when something changed). It never needs sudo. Over a plain `ssh frame '...'` command, `~/.local/bin` may not be on PATH: use `~/.local/bin/trolli-tools`.

## How it works

Each tool is a folder in `components/` with a `component.conf` (name, description, dependencies, and the
file in `payloads/` or download URL, and its SHA-256) and small `install.sh` / `uninstall.sh` / `status.sh` (and optional `try.sh` / `stop.sh`) scripts that call
the tool's own installer. Downloads are checked against the SHA-256 before anything changes. The hub keeps
its state and a log in `~/.local/share/trolli-tools`.

Gaze select and Touch share one hand driver (UmeFrame plus the gaze and touch patches). The hub installs it
once, backs up your UmeFrame driver, and puts it back when nothing needs it any more.

## Development

```sh
bash tests/run.sh      # offline tests: fake home, fake network, fake systemctl
shellcheck -x -P SCRIPTDIR trolli-tools get.sh components/*/*.sh tests/run.sh
```
