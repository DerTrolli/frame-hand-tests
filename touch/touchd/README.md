## touchd (hand touch overlay helper)

Build: `OPENVR=/path/to/openvr touch/touchd/build.sh` (arm64, `build/touchd`); `build.sh native` compiles an x86 check.
Install: copy `build/touchd` to `~/.local/bin/`, `touchd.service` to `~/.config/systemd/user/`.

1. Probe first, with SteamVR running: `touchd --list --watch 20` (open the dashboard / a browser window meanwhile).
   Grep the output: `grep ^overlay` lists every overlay found (handle, key, visible, transform, size) and
   `hit=1` shows ComputeOverlayIntersection works on it. Put keys that are missing from the list into
   `~/.config/fht-touch/touchd.conf`:
       overlays = key1,key2      # extra overlay keys to track
       exclude  = key3           # never touch these
       v_sign   = 1              # -1 if panel "up" comes out flipped
2. Run: `touchd` (add `--verbose` to see every panel change). As a service:
   `systemctl --user daemon-reload && systemctl --user enable --now touchd.service`.
   Touch itself is switched on in the driver (`touch = right` in `~/.config/frame-hand-tracking/driver.txt`).
   Status on stderr every 10 s: `journalctl --user -u touchd -f`.

Lifecycle: touchd keeps running when SteamVR isn't up. It retries `VR_Init` every 3 s (log line per new error and every 30 s),
publishes "no panel" meanwhile, and reconnects after SteamVR quits or crashes (own overlay stops answering). Exit 0 on SIGTERM,
2 for `--list` without SteamVR. Maths (hit depth, panel up, dot, config, PNG) is in `touch/touch_geom.h`, tested by
`g++ -std=c++20 -Wall -Wextra -Werror -I touch touch/test_touch_geom.cpp -o /tmp/t && /tmp/t` (from the repo root).
Config also accepts `dot = on/off/true/false`; unparsable values are ignored.
