# Trolli Tools

One command to install, update and remove Trolli's Steam Frame tools. It opens a menu listing every tool
with its status. After the first run, type `trolli-tools` to open it again.

Paste this into Konsole on the Frame (or run it over SSH):

```sh
curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/main/trolli-tools/get.sh | bash
```

**While this repository is private** the Frame needs a read-only GitHub token instead:

1. On github.com: Settings → Developer settings → Fine-grained tokens → Generate new token.
   Repository access: only `DerTrolli/frame-hand-tests`. Permissions: Contents → Read-only. Pick an expiry.
2. Paste this with your token in place of `TOKEN` (both places):

```sh
curl -fsSL -H "Authorization: Bearer TOKEN" -H "Accept: application/vnd.github.raw" https://api.github.com/repos/DerTrolli/frame-hand-tests/contents/trolli-tools/get.sh | TT_TOKEN=TOKEN bash
```

The token is saved in `~/.local/share/trolli-tools/token` (only you can read it) so updates keep working.
Once the repository is public, no token is needed and the first command just works.

| Tool | What it does | Status |
|---|---|---|
| Frame Cord | Discord on the Frame, with Go Live of your game | ready |
| Gaze select | Look and pinch to click; double blink toggles it; Trolli Tools dashboard tab | beta (try mode) |
| Touch | Tap and scroll SteamVR panels with your finger | coming soon |
| Hand driver | Shared driver that Gaze select and Touch need (installed for you) | coming soon |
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
```

Trolli Tools checks for a newer version of itself each time it starts (one small request; it downloads only when something changed). It never needs sudo.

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
