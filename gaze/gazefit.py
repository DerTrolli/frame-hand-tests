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


# Dot layout for the calibration: centre, a ring at 12 deg, corners at ~9 deg.
DOTS_9 = [(0, 0), (12, 0), (-12, 0), (0, 9), (0, -9), (9, 7), (-9, 7), (9, -7), (-9, -7)]
DOTS_5 = DOTS_9[:5]
