#!/usr/bin/env python3
"""Read-only check of the Steam Frame's eye tracking feed (/dev/shm/eye-server.mmap).

Run on the headset while someone wears it. Nothing is written anywhere except stdout.

  python3 -I gazeprobe.py                 # 10 s summary: layout, rate, latency, jitter, eyes tracked
  python3 -I gazeprobe.py --seconds 30 --lines   # also one line per sample
  python3 -I gazeprobe.py --hexdump       # raw bytes 0x000-0x220, for a changed layout

Look straight ahead for the first part, then around, then blink a few times: the summary
reports how steady a fixation is (jitter), how often an eye is lost, and the sample rate.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from eyemmap import EYE_SERVER, EyeFile  # noqa: E402


def angle_between(a, b) -> float:
    """Degrees between two (yaw, pitch) directions (small-angle accurate enough here)."""
    dy = (a[0] - b[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot(dy, a[1] - b[1])


def run(seconds: float, lines: bool, path: str) -> dict:
    ef = EyeFile(path)
    if not ef.open():
        return {"ok": False, "why": f"cannot open {path}"}
    shift = ef.detect(timeout=1.5)
    if shift is None:
        return {
            "ok": False,
            "why": "no known layout fits, or the tracker isn't updating (headset off your head?)",
            "counter": ef.counter(),
            "hexdump": ef.hexdump(),
        }
    samples = []
    last = None
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        c = ef.counter()
        if c != last:
            last = c
            s = ef.read()
            if s is not None:
                samples.append(s)
                if lines:
                    print(json.dumps({
                        "n": s.counter, "age_ms": round(s.age_ms, 1),
                        "comb": [round(x, 2) for x in s.combined],
                        "L": [round(x, 2) for x in s.eye("left")], "R": [round(x, 2) for x in s.eye("right")],
                        "var": [round(v, 4) for v in s.var2], "open": [round(v, 2) for v in s.openness],
                        "dist": round(s.vergence_m, 2),
                    }), flush=True)
        time.sleep(0.002)
    if len(samples) < 2:
        return {"ok": False, "why": "no new samples (headset off your head, or the tracker is idle)",
                "shift": shift}
    dur = samples[-1].t - samples[0].t
    rate = (len(samples) - 1) / dur if dur > 0 else 0.0
    ages = [s.age_ms for s in samples]
    # Jitter: sample-to-sample angle change, median (fixations dominate; saccades are the tail).
    steps = [angle_between(a.combined, b.combined) for a, b in zip(samples, samples[1:])]
    lost = {e: sum(not s.tracked(e) for s in samples) / len(samples) for e in ("left", "right")}
    yaws = [s.combined[0] for s in samples]
    pitches = [s.combined[1] for s in samples]
    return {
        "ok": True,
        "layout_shift": shift,
        "samples": len(samples),
        "rate_hz": round(rate, 1),
        "age_ms_median": round(statistics.median(ages), 1),
        "step_deg_median": round(statistics.median(steps), 3),
        "step_deg_p90": round(sorted(steps)[int(0.9 * (len(steps) - 1))], 3),
        "yaw_range_deg": [round(min(yaws), 1), round(max(yaws), 1)],
        "pitch_range_deg": [round(min(pitches), 1), round(max(pitches), 1)],
        "eye_lost_fraction": {k: round(v, 3) for k, v in lost.items()},
        "openness_median": [round(statistics.median(s.openness[i] for s in samples), 2) for i in (0, 1)],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--lines", action="store_true", help="print every sample as a JSON line")
    ap.add_argument("--hexdump", action="store_true")
    ap.add_argument("--path", default=EYE_SERVER, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.hexdump:
        ef = EyeFile(a.path)
        print(ef.hexdump())
        return 0
    res = run(a.seconds, a.lines, a.path)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
