#!/usr/bin/env python3
"""Gaze calibration for the Steam Frame: look at each dot, pinch to confirm.

Run on the headset while wearing it (SteamVR running):

  python3 -I gazecal.py                    # 9 dots; saves ~/.config/gazepinch/calibration.json
  python3 -I gazecal.py --dots 5 --dwell   # 5 dots; holding your gaze still also confirms
  python3 -I gazecal.py --check            # only measure the error with the saved calibration
  python3 -I gazecal.py --apply-babble     # also write the offsets into Babble's settings (backup kept)

The dot is shown by the gazedot helper (an OpenVR overlay; gaze/gazedot/build/gazedot or next to
this file). Index pinch with UmeFrame is the trigger, so it confirms a dot. If a background overlay
can't read the trigger, the dwell confirm (gaze held still 0.8 s) is used automatically.

The gaze is read read-only from SteamVR's eye-server.mmap (eyemmap.py). Babble Frame Runtime
reads the same tracker, so the same correction, as a yaw/pitch offset, improves what it sends
to VRChat. Babble only reads its settings at start: restart SteamVR after --apply-babble.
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
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eyemmap  # noqa: E402
import gazefit  # noqa: E402

CONFIG_DIR = os.path.expanduser("~/.config/gazepinch")
CALIB_PATH = os.path.join(CONFIG_DIR, "calibration.json")
BABBLE_SETTINGS = os.path.expanduser("~/.config/babble-frame-runtime/settings.json")

SETTLE_S = 0.45  # after a dot appears, eyes need this long to land on it
WINDOW_S = 0.6  # gaze taken from this long before the confirm ...
LEAD_S = 0.075  # ... up to this long before it (the eyes move on as the fingers close)
DWELL_S = 0.8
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


# --- Babble's gaze maths (runtime/src/model/steamvr_gaze.cpp, GPL-3.0), ported to find its offsets ---

def babble_angles(v, yaw_off: float, pitch_off: float, roll_off: float = 0.0):
    """Babble's from_direction: head-space unit vector -> (yaw right+, pitch up+) degrees."""
    x, y, z = v[0], v[1], abs(v[2])
    ro, yo, po = (math.radians(a) for a in (roll_off, yaw_off, pitch_off))
    x, y = x * math.cos(ro) + y * math.sin(ro), y * math.cos(ro) - x * math.sin(ro)
    x, z = x * math.cos(yo) + z * math.sin(yo), z * math.cos(yo) - x * math.sin(yo)
    y, z = y * math.cos(po) + z * math.sin(po), z * math.cos(po) - y * math.sin(po)
    return math.degrees(math.atan2(x, z)), math.degrees(math.atan2(y, z))


def babble_offsets(pairs) -> tuple[float, float]:
    """Babble yaw_offset/pitch_offset that best map raw gaze to the dots (least squares, Gauss-Newton)."""
    if not pairs:
        return 0.0, 0.0
    obs = [(eyemmap.from_yaw_pitch(*raw), (-t[0], t[1])) for raw, t in pairs]  # Babble: yaw right+

    def resid(yo, po):
        r = []
        for v, (ty, tp) in obs:
            by, bp = babble_angles(v, yo, po)
            r += [by - ty, bp - tp]
        return r

    yo = po = 0.0
    for _ in range(8):
        r0 = resid(yo, po)
        h = 1e-3
        jy = [(a - b) / h for a, b in zip(resid(yo + h, po), r0)]
        jp = [(a - b) / h for a, b in zip(resid(yo, po + h), r0)]
        a11, a12, a22 = sum(x * x for x in jy), sum(x * y for x, y in zip(jy, jp)), sum(x * x for x in jp)
        g1, g2 = sum(x * y for x, y in zip(jy, r0)), sum(x * y for x, y in zip(jp, r0))
        det = a11 * a22 - a12 * a12
        if abs(det) < 1e-12:
            break
        dy, dp = (a22 * g1 - a12 * g2) / det, (a11 * g2 - a12 * g1) / det
        yo, po = yo - dy, po - dp
        if abs(dy) + abs(dp) < 1e-6:
            break
    return round(yo, 2), round(po, 2)


def apply_babble(yaw_off: float, pitch_off: float, path: str = BABBLE_SETTINGS) -> str:
    """Write pipelines.gaze.yaw_offset / pitch_offset, keeping every other setting. Returns the backup path."""
    with open(path) as f:
        cfg = json.load(f)
    backup = f"{path}.bak-gazepinch-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, backup)
    gaze = cfg.setdefault("pipelines", {}).setdefault("gaze", {})
    gaze["yaw_offset"] = yaw_off
    gaze["pitch_offset"] = pitch_off
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return backup


# --- the dot helper ---

class Dot:
    def __init__(self, exe: str):
        self.p = subprocess.Popen([exe], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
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
            self.p.kill()


def find_gazedot() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    for c in (os.path.join(here, "gazedot", "build", "gazedot"), os.path.join(here, "gazedot")):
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
            if got:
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


def summarize(pairs, corr) -> dict:
    raw = gazefit.errors_deg(gazefit.Correction(), pairs)
    loo = gazefit.leave_one_out(pairs) if len(pairs) >= 4 else gazefit.errors_deg(corr, pairs)
    return {"raw_median_deg": round(statistics.median(raw), 2), "raw_max_deg": round(max(raw), 2),
            "fitted_median_deg": round(statistics.median(loo), 2), "fitted_max_deg": round(max(loo), 2)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dots", type=int, choices=(5, 9), default=9)
    ap.add_argument("--dwell", action="store_true", help="holding the gaze still also confirms a dot")
    ap.add_argument("--check", action="store_true", help="measure only; keep the saved calibration")
    ap.add_argument("--apply-babble", action="store_true", help="write the offsets into Babble's settings")
    a = ap.parse_args()

    ef = eyemmap.EyeFile()
    if ef.detect(timeout=1.5) is None:
        print("The eye tracker isn't sending (headset not on your head?), or its layout changed.")
        return 1
    dot = Dot(find_gazedot())
    dwell = a.dwell or not dot.state_ok
    print("Look at the centre of each dot and pinch (index + thumb)."
          + (" Holding your gaze still on it also works." if dwell else ""), flush=True)
    if not dot.state_ok:
        print("  (pinch can't be read from here, so dwell confirm is on)", flush=True)

    targets = gazefit.DOTS_9 if a.dots == 9 else gazefit.DOTS_5
    order = [targets[0]] + random.sample(targets[1:], len(targets) - 1)
    samples = []
    try:
        for i, t in enumerate(order, 1):
            for attempt in range(2):
                got, why = collect(ef, dot, t, dwell)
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
    if a.check and os.path.exists(CALIB_PATH):
        with open(CALIB_PATH) as f:
            saved = json.load(f)
        corr = gazefit.Correction(**saved["comb"]["correction"])
        errs = gazefit.errors_deg(corr, pairs["comb"])
        raw = gazefit.errors_deg(gazefit.Correction(), pairs["comb"])
        print(json.dumps({"check_raw_median_deg": round(statistics.median(raw), 2),
                          "check_corrected_median_deg": round(statistics.median(errs), 2),
                          "check_corrected_max_deg": round(max(errs), 2)}, indent=2))
        return 0

    for k, pr in pairs.items():
        if len(pr) < 3:
            continue
        try:
            corr = gazefit.fit(pr)
        except ValueError as e:
            print(f"{k}: {e}")
            continue
        result[k] = {"correction": {"a": corr.a, "b": corr.b}, **summarize(pr, corr),
                     "points": [{"target": t, "raw": [round(x, 3) for x in r]} for r, t in pr]}
    yo, po = babble_offsets(pairs["comb"])
    result["babble"] = {"yaw_offset": yo, "pitch_offset": po}
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CALIB_PATH, "w") as f:
        json.dump(result, f, indent=2)
    short = {k: {kk: vv for kk, vv in v.items() if kk not in ("points", "correction")}
             for k, v in result.items() if isinstance(v, dict)}
    print(json.dumps(short, indent=2))
    print(f"Saved {CALIB_PATH}")
    if a.apply_babble:
        if not os.path.exists(BABBLE_SETTINGS):
            print(f"No Babble settings at {BABBLE_SETTINGS}; not applied.")
        else:
            backup = apply_babble(yo, po)
            print(f"Babble: yaw_offset={yo} pitch_offset={po} written (backup {backup}). Restart SteamVR to use it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
