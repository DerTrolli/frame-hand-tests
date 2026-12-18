"""Per-user gaze correction from a dot calibration.

Each calibration dot gives (raw gaze yaw/pitch, true dot yaw/pitch), in degrees relative
to the head. We fit an affine map  true = A @ raw + b  (offset, gain and tilt; 6
parameters) by least squares, which needs at least 3 well-spread dots; 5-9 are used in
practice. With fewer than 3 dots only an offset is fitted.

Frametop's measurements (github.com/DeeJanuz/frametop, gaze/README.md) put SteamVR's raw
gaze at ~2.7 deg median error and ~1.7 deg after a fit like this one, so the fit is worth
about a degree; the rest needs target snapping or a nudge-to-correct gesture.

Pure Python, no numpy, so it runs on the headset's stock python3.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field


def _solve3(m, v):
    """Solve a 3x3 linear system by Cramer's rule. Raises ValueError if singular."""
    def det(a):
        return (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
                - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
                + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
    d = det(m)
    if abs(d) < 1e-9:
        raise ValueError("degenerate calibration (dots in a line?)")
    out = []
    for i in range(3):
        mi = [row[:] for row in m]
        for r in range(3):
            mi[r][i] = v[r]
        out.append(det(mi) / d)
    return out


@dataclass
class Correction:
    a: list = field(default_factory=lambda: [[1.0, 0.0], [0.0, 1.0]])
    b: list = field(default_factory=lambda: [0.0, 0.0])

    def apply(self, yaw: float, pitch: float) -> tuple[float, float]:
        return (self.a[0][0] * yaw + self.a[0][1] * pitch + self.b[0],
                self.a[1][0] * yaw + self.a[1][1] * pitch + self.b[1])

    def to_json(self) -> str:
        return json.dumps({"a": self.a, "b": self.b})

    @classmethod
    def from_json(cls, s: str) -> "Correction":
        d = json.loads(s)
        return cls(a=d["a"], b=d["b"])


def fit(pairs: list[tuple[tuple[float, float], tuple[float, float]]]) -> Correction:
    """pairs: [((raw_yaw, raw_pitch), (true_yaw, true_pitch)), ...]"""
    if not pairs:
        return Correction()
    if len(pairs) < 3:
        n = len(pairs)
        return Correction(b=[sum(t[0] - r[0] for r, t in pairs) / n, sum(t[1] - r[1] for r, t in pairs) / n])
    # Normal equations for [x, y, 1] -> target, one output at a time.
    m = [[0.0] * 3 for _ in range(3)]
    for (x, y), _ in pairs:
        row = (x, y, 1.0)
        for i in range(3):
            for j in range(3):
                m[i][j] += row[i] * row[j]
    rows = []
    for k in range(2):
        v = [0.0, 0.0, 0.0]
        for (x, y), t in pairs:
            for i, r in enumerate((x, y, 1.0)):
                v[i] += r * t[k]
        rows.append(_solve3(m, v))
    return Correction(a=[[rows[0][0], rows[0][1]], [rows[1][0], rows[1][1]]], b=[rows[0][2], rows[1][2]])


def errors_deg(corr: Correction, pairs) -> list[float]:
    out = []
    for (ry, rp), (ty, tp) in pairs:
        cy, cp = corr.apply(ry, rp)
        out.append(math.hypot((cy - ty) * math.cos(math.radians(tp)), cp - tp))
    return out


def leave_one_out(pairs) -> list[float]:
    """Honest error estimate: each dot predicted by a fit on the others."""
    out = []
    for i in range(len(pairs)):
        rest = pairs[:i] + pairs[i + 1:]
        out += errors_deg(fit(rest), [pairs[i]])
    return out


# Dot layouts (yaw +left, pitch +up, degrees). The user's eyes ranged about +-40 deg (2026-12-14
# probe) and the first 12 deg layout felt far too narrow, so the outer dots sit at 24-30 deg.
DOTS_13 = [(0, 0),
           (12, 0), (-12, 0), (0, 9), (0, -9),            # inner ring
           (30, 0), (-30, 0), (0, 20), (0, -24),          # outer axis
           (24, 18), (-24, 18), (24, -18), (-24, -18)]    # outer corners
DOTS_9 = [DOTS_13[0]] + DOTS_13[5:]
DOTS_5 = DOTS_13[:1] + DOTS_13[5:9]


def fit_offset(pairs) -> Correction:
    n = len(pairs)
    return Correction(b=[sum(t[0] - r[0] for r, t in pairs) / n, sum(t[1] - r[1] for r, t in pairs) / n])


def _loo(pairs, fitter) -> list[float]:
    out = []
    for i in range(len(pairs)):
        rest = pairs[:i] + pairs[i + 1:]
        try:
            out += errors_deg(fitter(rest), [pairs[i]])
        except ValueError:
            out.append(float("inf"))
    return out


def _median(x):
    s = sorted(x)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


GROSS_DEG = 8.0  # a dot read this far off raw was almost certainly not looked at (hidden, missed, blink)


def choose(pairs):
    """Pick the correction that predicts unseen dots best, after dropping dots that weren't looked at.

    Returns (name, Correction, report). name is "none", "offset" or "affine". A model is only used
    if its leave-one-out median beats the raw gaze: the first live run (2026-12-14) had dots hidden
    behind the Steam menu, and a plain affine fit through them made the gaze worse (2.0 -> 4.4 deg).
    """
    raw_err = errors_deg(Correction(), pairs)
    # Gross outliers: far off raw AND far from what the other dots' offset predicts.
    keep, dropped = [], []
    for i, p in enumerate(pairs):
        others = pairs[:i] + pairs[i + 1:]
        pred = errors_deg(fit_offset(others), [p])[0] if others else raw_err[i]
        (dropped if raw_err[i] > GROSS_DEG and pred > GROSS_DEG else keep).append(p)
    report = {"dots": len(pairs), "dropped": len(dropped),
              "raw_median_deg": round(_median(raw_err), 2), "raw_max_deg": round(max(raw_err), 2)}
    cands = [("none", lambda ps: Correction())]
    if len(keep) >= 3:
        cands.append(("offset", fit_offset))
    if len(keep) >= 6:  # affine has 6 parameters: fewer dots just fit noise
        cands.append(("affine", fit))
    best = None
    for name, f in cands:
        loo = _loo(keep, f) if keep else [float("inf")]
        med = _median(loo)
        report[f"{name}_loo_median_deg"] = round(med, 2)
        if best is None or med < best[1] - 0.05:  # prefer the simpler model unless clearly better
            best = (name, med, f)
    name, med, f = best
    corr = f(keep) if keep else Correction()
    report["model"] = name
    report["expected_median_deg"] = round(med, 2)
    return name, corr, report
