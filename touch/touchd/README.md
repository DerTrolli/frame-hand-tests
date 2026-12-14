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
