#!/usr/bin/env python3
"""Gaze calibration for the Steam Frame: look at each dot, pinch to confirm.

Run on the headset while wearing it (SteamVR running):

  python3 -I gazecal.py                    # 13 dots out to ~30 deg; saves ~/.config/trolli-tools/gaze-calibration.json
  python3 -I gazecal.py --dots 5 --dwell   # 5 dots; holding your gaze still also confirms

Close the Steam menu first: SteamVR may draw it over the dots.
  python3 -I gazecal.py --check            # only measure the error with the saved calibration
  python3 -I gazecal.py --clear-babble     # remove offsets an older gazecal wrote into Babble's settings

The dot is shown by the gazedot helper (an OpenVR overlay; gaze/gazedot/build/gazedot or next to
this file). Index pinch with UmeFrame is the trigger, so it confirms a dot. If a background overlay
can't read the trigger, the dwell confirm (gaze held still 0.8 s) is used automatically.

The gaze is read read-only from SteamVR's eye-server.mmap (eyemmap.py). This calibrates Gaze select only.
Babble Frame Runtime has its own Eye calibration page (our Babble fork), which owns Babble's settings, so
this tool no longer writes them (Trolli, Dec 19: the two corrections stacked). Older versions wrote
pipelines.gaze.yaw_offset / pitch_offset / max_deg there; --clear-babble removes them (backup kept).
Babble only reads its settings at start: restart SteamVR afterwards, then redo Babble's Eye calibration.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import statistics
import subprocess
import sys
import struct
import tempfile
import threading
import time
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eyemmap  # noqa: E402
import gazefit  # noqa: E402
import trollimode  # noqa: E402

# Settings: ~/.config/trolli-tools/gaze-calibration.json (TT_CONFIG); the old ~/.config/gazepinch/calibration.json
# (GAZEPINCH_CONFIG) is still read, never written. See docs/SETTINGS.md.
CONFIG_DIR = trollimode.config_dir("GAZEPINCH_CONFIG")
CALIB_PATH = os.path.join(CONFIG_DIR, "gaze-calibration.json")  # where it is saved
CALIB_READ = trollimode.find_setting("gaze-calibration.json", "calibration.json", "~/.config/gazepinch", "GAZEPINCH_CONFIG")
BABBLE_SETTINGS = os.path.expanduser("~/.config/babble-frame-runtime/settings.json")

SETTLE_S = 0.45  # after a dot appears, eyes need this long to land on it
WINDOW_S = 0.6  # gaze taken from this long before the confirm ...
LEAD_S = 0.075  # ... up to this long before it (the eyes move on as the fingers close)
DWELL_S = 1.0  # 0.8 took 9 dots in 12 s on the first run: too quick to be sure the eyes had landed
GATE_DEG = 10.0  # dwell only takes a look within this of the dot (raw error is ~2-3 deg, a missed dot 20+)
STEADY_DEG = 2.5  # samples in a window must lie within this of their median
MIN_SAMPLES = 3  # at 15 Hz a 0.525 s window holds ~8


def clock() -> float:
    return time.clock_gettime(time.CLOCK_MONOTONIC_RAW)


def _ang(a, b) -> float:
    return math.hypot((a[0] - b[0]) * math.cos(math.radians((a[1] + b[1]) / 2)), a[1] - b[1])


def robust_point(samples: list[tuple[float, float]]):
    """Median direction of a window, or None if too few or too spread out (a saccade or blink)."""
    if len(samples) < MIN_SAMPLES:
        return None, "too few samples"
    med = (statistics.median(s[0] for s in samples), statistics.median(s[1] for s in samples))
    keep = [s for s in samples if _ang(s, med) <= STEADY_DEG]
    if len(keep) < max(MIN_SAMPLES, len(samples) * 0.6):
        return None, "gaze not steady"
    return (statistics.median(s[0] for s in keep), statistics.median(s[1] for s in keep)), None


# --- Model of Babble's offset settings, to find the values to write ---
# Babble's settings take a yaw, pitch and roll offset in degrees and report the gaze as two angles.
# We model that from the outside: turn the gaze vector by the three offsets (roll about the view axis,
# then yaw about the up axis, then pitch about the right axis) and read off the angle of the result in
# the horizontal and vertical planes. The fit below only needs this to agree with what Babble sends,
# which the corner-dot tests check.

def _turn(a: float, b: float, deg: float) -> tuple[float, float]:
    """Turn the 2-D point (a, b) by deg degrees (positive takes +a toward -b)."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return c * a + s * b, c * b - s * a


def babble_angles(v, yaw_off: float, pitch_off: float, roll_off: float = 0.0):
    """Head-space unit vector -> (yaw, pitch) in degrees as Babble reports it: yaw + right, pitch + up."""
    right, up, ahead = v[0], v[1], abs(v[2])  # the forward sign doesn't matter: only the look's spread does
    right, up = _turn(right, up, roll_off)
    right, ahead = _turn(right, ahead, yaw_off)
    up, ahead = _turn(up, ahead, pitch_off)
    return math.degrees(math.atan2(right, ahead)), math.degrees(math.atan2(up, ahead))


def babble_fit(pairs, with_scale: bool = True) -> tuple[float, float, float]:
    """Babble yaw_offset, pitch_offset and a gain that best map raw gaze to the dots (Gauss-Newton).

    Babble has no gain setting, but it sends angle / max_deg and every receiver (VRCFT's module and
    VRChat's native OSC) treats 1.0 as a fixed angle, so a gain g is max_deg / g. Run 2 (2026-12-14)
    showed why it matters: looking 20 deg up read 4.3 deg too high and 24 deg down 2.8 deg too low,
    the "looks further up or down" seen in VRChat. Offsets alone: 2.96 -> 2.62 deg; with the gain 1.53.
    """
    if not pairs:
        return 0.0, 0.0, 1.0
    # Compare in Babble's own angles (atan2 of x and y over z), so corner dots aren't biased.
    obs = [(eyemmap.from_yaw_pitch(*raw), babble_angles(eyemmap.from_yaw_pitch(*t), 0, 0)) for raw, t in pairs]

    def resid(p):
        yo, po, g = p
        r = []
        for v, (ty, tp) in obs:
            by, bp = babble_angles(v, yo, po)
            r += [g * by - ty, g * bp - tp]
        return r

    p = [0.0, 0.0, 1.0]
    n = 3 if with_scale and len(pairs) >= 5 else 2
    for _ in range(12):
        r0 = resid(p)
        cols = []
        for i in range(n):
            q = p[:]
            q[i] += 1e-4
            cols.append([(a - b) / 1e-4 for a, b in zip(resid(q), r0)])
        m = [[sum(x * y for x, y in zip(cols[i], cols[j])) for j in range(n)] for i in range(n)]
        g = [sum(x * y for x, y in zip(cols[i], r0)) for i in range(n)]
        if n == 2:
            m = [m[0] + [0.0], m[1] + [0.0], [0.0, 0.0, 1.0]]
            g = g + [0.0]
        try:
            step = gazefit._solve3(m, g)
        except ValueError:
            break
        p = [p[i] - step[i] for i in range(3)]
        if sum(abs(x) for x in step) < 1e-7:
            break
    return round(p[0], 2), round(p[1], 2), round(p[2], 3)


def babble_offsets(pairs) -> tuple[float, float]:
    """Offsets only (the gain left at 1)."""
    yo, po, _ = babble_fit(pairs, with_scale=False)
    return yo, po


def clear_babble(path: str = BABBLE_SETTINGS) -> str | None:
    """Remove the offsets older gazecal versions wrote into Babble's settings (pipelines.gaze.yaw_offset,
    pitch_offset, and max_deg when a gazecal backup shows we set it), keeping every other setting.
    Returns the backup path, or None when there was nothing to remove."""
    with open(path) as f:
        cfg = json.load(f)
    gaze = cfg.get("pipelines", {}).get("gaze", {})
    ours = ["yaw_offset", "pitch_offset"]
    d, base = os.path.split(path)
    if any(n.startswith(base + ".bak-gazepinch-") for n in os.listdir(d or ".")):
        ours.append("max_deg")
    if not any(k in gaze for k in ours):
        return None
    backup = f"{path}.bak-gazecal-clear-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, backup)
    for k in ours:
        gaze.pop(k, None)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return backup


# --- the dot helper ---

def dot_png(path: str, size: int = 128) -> str:
    """An orange dot with a white ring and a black centre to fixate on, as a PNG (stdlib only)."""
    c, r = (size - 1) / 2, size / 2 - 1
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            d = math.hypot(x - c, y - c)
            a = max(0.0, min(1.0, r - d))
            rgb = (0, 0, 0) if d < r * 0.18 else (255, 255, 255) if d < r * 0.7 else (255, 170, 30)
            row += bytes(rgb) + bytes([int(a * 255)])
        rows.append(bytes(row))

    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return path

class Dot:
    def __init__(self, exe: str):
        self.png = dot_png(os.path.join(tempfile.mkdtemp(prefix="gazepinch-"), "dot.png"))
        self.dashboard = False
        self.p = subprocess.Popen([exe, self.png], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.presses: list[float] = []
        self.state_ok = False
        self.ready = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()
        if not self.ready.wait(5):
            raise RuntimeError("gazedot didn't start (is SteamVR running?)")

    def _read(self):
        for line in self.p.stdout:
            w = line.split()
            if not w:
                continue
            if w[0] == "ready":
                self.state_ok = w[1] == "1"
                self.dashboard = len(w) > 2 and w[2] == "1"
                self.ready.set()
            elif w[0] == "press":
                self.presses.append(clock())

    def send(self, cmd: str):
        try:
            self.p.stdin.write(cmd + "\n")
            self.p.stdin.flush()
        except BrokenPipeError:
            pass

    def close(self):
        self.send("quit")
        try:
            self.p.wait(3)
        except subprocess.TimeoutExpired:
            self.p.terminate()


def find_gazedot() -> str:
    if trollimode.env("TT_GAZEDOT", "GAZEPINCH_GAZEDOT"):
        return trollimode.env("TT_GAZEDOT", "GAZEPINCH_GAZEDOT")
    here = os.path.dirname(os.path.abspath(__file__))
    for c in (os.path.join(here, "gazedot", "build", "gazedot"), os.path.join(here, "gazedot"),
              os.path.join(here, "..", "bin", "gazedot")):  # installed payload: lib/ + bin/
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    raise SystemExit("gazedot not found: build it with gaze/gazedot/build.sh, or copy it next to gazecal.py")


def collect(ef: eyemmap.EyeFile, dot: Dot, target, dwell: bool, timeout: float = 12.0):
    """Show one dot and return ({'comb','left','right'} medians, None) or (None, why)."""
    dot.send(f"show {target[0]:.3f} {target[1]:.3f}")
    t_show = clock()
    hist: list = []
    last_n = None
    dot.presses.clear()
    while clock() - t_show < timeout:
        n = ef.counter()
        if n != last_n:
            last_n = n
            s = ef.read()
            if s and (s.tracked("left") or s.tracked("right")):
                hist.append((s.t, s.combined, s.eye("left"), s.eye("right")))
        if dot.presses:
            tc = dot.presses[-1]
            dot.presses.clear()
            if tc - t_show < SETTLE_S:
                continue
            got, why = _window(hist, tc - LEAD_S - WINDOW_S, tc - LEAD_S)
            if got:
                dot.send("pulse")
                return got, None
            print(f"  ...{why}, look at the dot and pinch again", flush=True)
        elif dwell and clock() - t_show > SETTLE_S + DWELL_S:
            now = clock()
            got, _ = _window(hist, now - DWELL_S, now)
            if got and _ang(got["comb"], target) <= GATE_DEG:
                dot.send("pulse")
                return got, None
        time.sleep(0.005)
    return None, "timed out"


def _window(hist, t0, t1):
    w = [h for h in hist if t0 <= h[0] <= t1]
    out = {}
    for k, idx in (("comb", 1), ("left", 2), ("right", 3)):
        p, why = robust_point([h[idx] for h in w])
        if k == "comb" and p is None:
            return None, why
        out[k] = p
    return out, None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dots", type=int, choices=(5, 9, 13), default=13)
    ap.add_argument("--dwell", action="store_true", help="holding the gaze still also confirms a dot")
    ap.add_argument("--check", action="store_true", help="measure only; keep the saved calibration")
    ap.add_argument("--start-delay", type=float, default=5.0,
                    help="seconds the first dot waits before anything is taken (get comfortable)")
    ap.add_argument("--clear-babble", action="store_true",
                    help="remove offsets an older gazecal wrote into Babble's settings, then exit")
    ap.add_argument("--apply-babble", action="store_true", help=argparse.SUPPRESS)  # retired Dec 19
    a = ap.parse_args()
    if a.clear_babble:
        if not os.path.exists(BABBLE_SETTINGS):
            print(f"No Babble settings at {BABBLE_SETTINGS}; nothing to remove.")
            return 0
        backup = clear_babble()
        print("Nothing to remove: Babble's settings have no gazecal offsets." if backup is None else
              f"Removed the gazecal offsets from Babble's settings (backup {backup}). Restart SteamVR, then redo "
              "Babble's Eye calibration.")
        return 0
    if a.apply_babble:
        print("Note: --apply-babble is retired. Babble's own Eye calibration page sets Babble; this run calibrates "
              "Gaze select only.")

    ef = eyemmap.EyeFile(trollimode.env("TT_EYE_FILE", "GAZEPINCH_EYE_FILE", default=eyemmap.EYE_SERVER))
    if ef.detect(timeout=1.5) is None:
        print("The eye tracker isn't sending (headset not on your head?), or its layout changed.")
        return 1
    dot = Dot(find_gazedot())
    dwell = a.dwell or not dot.state_ok
    print("Look at the centre of each dot and pinch (index + thumb)."
          + (" Holding your gaze still on it also works." if dwell else ""), flush=True)
    if not dot.state_ok:
        print("  (pinch can't be read from here, so dwell confirm is on)", flush=True)

    if dot.dashboard:
        print("  The Steam menu is open: close it, or it may cover the dots.", flush=True)
    targets = {5: gazefit.DOTS_5, 9: gazefit.DOTS_9, 13: gazefit.DOTS_13}[a.dots]
    order = [targets[0]] + random.sample(targets[1:], len(targets) - 1)
    # The first dot shows at once but nothing is taken until the start delay is over, so you can
    # find it and settle. Each dot then stays until a steady look at it has been taken (it flashes
    # green), however long that takes, up to 12 s.
    if a.start_delay > 0:
        print(f"Starting in {a.start_delay:.0f} s: find the dot in the middle.", flush=True)
        dot.send(f"show {order[0][0]:.3f} {order[0][1]:.3f}")
        time.sleep(a.start_delay)
    samples = []
    try:
        for i, t in enumerate(order, 1):
            for attempt in range(2):
                got, why = collect(ef, dot, t, dwell)
                if got:
                    time.sleep(0.4)  # let the green flash be seen before the dot moves
                dot.send("hide")
                time.sleep(0.35)  # a gap between dots, so the next one is noticed as new
                if got:
                    samples.append((t, got))
                    print(f"  dot {i}/{len(order)} ok", flush=True)
                    break
                print(f"  dot {i}/{len(order)}: {why}" + (", trying again" if attempt == 0 else ", skipped"), flush=True)
    finally:
        dot.send("hide")
        dot.close()

    if len(samples) < max(3, len(order) * 2 // 3):
        print(f"Only {len(samples)} of {len(order)} dots were taken: not enough for a calibration.")
        return 1

    pairs = {k: [(g[k], t) for t, g in samples if g.get(k)] for k in ("comb", "left", "right")}
    result = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "dots": len(samples), "layout_shift": ef.shift}
    if a.check and os.path.exists(CALIB_READ):
        with open(CALIB_READ) as f:
            saved = json.load(f)
        corr = gazefit.Correction(**saved["comb"]["correction"])  # identity when the model was "none"
        errs = gazefit.errors_deg(corr, pairs["comb"])
        raw = gazefit.errors_deg(gazefit.Correction(), pairs["comb"])
        print(json.dumps({"check_raw_median_deg": round(statistics.median(raw), 2),
                          "check_corrected_median_deg": round(statistics.median(errs), 2),
                          "check_corrected_max_deg": round(max(errs), 2)}, indent=2))
        return 0

    for k, pr in pairs.items():
        if len(pr) < 3:
            continue
        name, corr, rep = gazefit.choose(pr)
        result[k] = {"correction": {"a": corr.a, "b": corr.b}, **rep,
                     "points": [{"target": t, "raw": [round(x, 3) for x in r]} for r, t in pr]}
    comb_ok = result.get("comb", {}).get("model", "none") != "none"
    # Babble gets an offset only when a correction actually helped, from the dots that were looked at.
    kept = [p for p in pairs["comb"]
            if gazefit.errors_deg(gazefit.Correction(**result["comb"]["correction"]), [p])[0] <= gazefit.GROSS_DEG] \
        if comb_ok else []
    yo, po, gain = babble_fit(kept) if kept else (0.0, 0.0, 1.0)
    result["babble"] = {"yaw_offset": yo, "pitch_offset": po, "gain": gain,
                        "max_deg": round(45.0 / gain, 2), "useful": comb_ok}
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CALIB_PATH, "w") as f:
        json.dump(result, f, indent=2)
    short = {k: {kk: vv for kk, vv in v.items() if kk not in ("points", "correction")}
             for k, v in result.items() if isinstance(v, dict)}
    print(json.dumps(short, indent=2))
    print(f"Saved {CALIB_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
