## touchd (hand touch overlay helper)

Build: `OPENVR=/path/to/openvr touch/touchd/build.sh` (arm64, `build/touchd`); `build.sh native` compiles an x86 check.
Install: copy `build/touchd` to `~/.local/bin/`, `touchd.service` to `~/.config/systemd/user/`.

1. Probe first, with SteamVR running: `touchd --list --watch 20` (open the dashboard / a browser window meanwhile).
   Overlays are found by KEY only (`FindOverlay` on the key list: `system.systemui`, the Steam menu overlay on the Frame,
   first, then the other built-in guesses, then `overlays=` from the config). There is no handle scanning: a scan of
   ~30k handles (7,000 IPC calls/s) starved head tracking on the device in beta 2.
   Grep the output: `grep ^overlay` lists every overlay found (handle, key, visible, transform, size) and
   `hit=1` shows ComputeOverlayIntersection works on it. Put keys that are missing from the list into
   `~/.config/trolli-tools/touch.conf` (the old `~/.config/fht-touch/touchd.conf` is still read when the new file is missing):
       overlays = key1,key2      # extra overlay keys to track
       exclude  = key3           # never touch these
       v_sign   = 1              # -1 if panel "up" comes out flipped
2. Run: `touchd` (add `--verbose` to see every panel change). As a service:
   `systemctl --user daemon-reload && systemctl --user enable --now touchd.service`.
   Touch itself is switched on in the driver (`touch = right` in `~/.config/frame-hand-tracking/driver.txt`).
   Status on stderr every 10 s (rate, overlays, hits, IPC calls/s, mode): `journalctl --user -u touchd -f`.

Lifecycle: touchd keeps running when SteamVR isn't up. It retries `VR_Init` every 3 s (log line per new error and every 30 s),
publishes "no panel" meanwhile, and reconnects after SteamVR quits or crashes (own overlay stops answering). Exit 0 on SIGTERM,
2 for `--list` without SteamVR. Maths (hit depth, panel up, dot, config, PNG) is in `touch/touch_geom.h`, tested by
`g++ -std=c++20 -Wall -Wextra -Werror -I touch touch/test_touch_geom.cpp -o /tmp/t && /tmp/t` (from the repo root).
Config also accepts `dot = on/off/true/false`; unparsable values are ignored.

Safety budget: every IVROverlay/IVRSystem call is counted. `ipc_budget` in the config (calls per second, default 300):
when it is used up within a second, touchd skips intersections and dot updates (planes invalid) until the next second,
and logs it once a minute. Default `hz = 60`. Only visible overlays are intersected; visibility is refreshed at 2 Hz;
discovery (FindOverlay per key) runs every 2 s; the dot is updated at 30 Hz at most; quit events are polled at 10 Hz.
Steady state with one hand over two visible overlays is about 3 calls per tick (2 intersections, ~1 dot update when the
finger moves) plus about 25 calls/s of housekeeping: roughly 160-220 calls/s.

Trolli Tools mode (`/dev/shm/trolli-mode`, via `gaze/umeframe/trolli_mode.h`): in Hand or Gaze mode touchd idles (no
intersections, dots hidden, invalid planes at 10 Hz, loop at 10 Hz); Touch, or no mode file, means run.

Options: `--duration S` exits cleanly after S seconds (dots hidden and destroyed, planes zeroed; also while waiting for
SteamVR). `--record FILE` writes a CSV with one line per tick, a header row, flushed every second: `t, mode,
ipc_calls_last_s`, then for L and R: tip flags, state, tip xyz, dir xyz, driver depth, hit (0/1), overlay index, hit point
xyz, normal xyz, touchd depth, uv (empty where there is no value). The formatting is `record_line` in `touch_geom.h`.
