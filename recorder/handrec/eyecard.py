"""The eye card (Dec 25, EYE-CARD-SPEC + EYE-RUN-V2-SPEC section 5): a drawing of two eyes inside the hand recording's
own card (same size, colours, fonts, regions, status bar and take bar; docs/STYLE.md "Eye drawing"), so the wearer
copies a picture instead of following words. Drawn in code from a few numbers, never from photos.

The drawing is a mirror: the wearer's left eye is on the left of the card. "Inner" is the side next to the nose.
Every shape is a set of numbers (SHAPES); a step goes from RELAXED to its shape at the asked strength during the ramp,
stays there for the hold and goes back during the rest (shape_at). Pictures are cached per rounded shape, so a ramp
costs a few drawings once and nothing after.
"""
import hashlib
import math
import os
import threading
import time

import eyesound
import theme
from canvas import Canvas

# up: upper lid opening (1 relaxed, 1.35 wide, 0 shut); low: lower lid depth (1 relaxed, 0 raised to the middle);
# curve: lower lid pushed up in a curve (laugh); tilt: upper lid's inner end lower (+, angry) or outer end lower (-,
# sad); flat: upper lid straight; brow: brow height (1 relaxed); brow_in: brow's inner end down (+) or up (-);
# pull: brows pulled together; cheek: the cheek line under the eye (laugh); shut_l / shut_r: one eye shut (winks).
# Trolli (Dec 25 22:35): relaxed (watching TV) is more closed than normal open (looking at someone while talking),
# and wide is more than that. The base of every ramp and rest is the relaxed drawing.
RELAXED = dict(up=0.7, low=1.0, curve=0.0, tilt=0.0, flat=0.0, brow=1.0, brow_in=0.0, pull=0.0, cheek=0.0,
               shut_l=0.0, shut_r=0.0)
SHAPES = {
    "relaxed": {},
    "normal_open": dict(up=1.0),
    "wide": dict(up=1.3, brow=1.3),
    "half_closed": dict(up=0.42, low=0.85),
    "shut": dict(up=0.0, low=0.0),
    "laugh": dict(up=0.85, low=0.6, curve=1.0, cheek=1.0, brow=1.05),
    "laugh_strong": dict(up=0.6, low=0.3, curve=0.85, cheek=1.0, brow=1.0),
    "evil_squint_light": dict(up=0.7, flat=1.0, tilt=0.55, low=0.85, brow=0.82, brow_in=0.85),
    "evil_squint_strong": dict(up=0.4, flat=1.0, tilt=0.6, low=0.6, brow=0.72, brow_in=1.0),
    "frown": dict(up=0.95, brow=0.8, brow_in=0.9, pull=1.0),
    "sad": dict(up=0.8, tilt=-0.6, brow=1.05, brow_in=-1.0),
    "sun_squint": dict(up=0.3, low=0.5, flat=0.5, brow=0.68),
    "wink_left": dict(shut_l=1.0),
    "wink_right": dict(shut_r=1.0),
    # V3 (Dec 26, EYE-RUN-V3-SPEC section 4): the faces run's new labels and the eyebrows on normal open eyes
    "smile": dict(up=0.85, low=0.8, curve=0.5, cheek=0.6),
    "puppy": dict(up=1.15, tilt=-0.5, brow=1.2, brow_in=-1.2),
    "shock": dict(up=1.35, low=1.1, brow=1.45),
    "brows_up": dict(up=1.0, brow=1.4),
    "brows_neutral": dict(up=1.0),
    "brows_down": dict(up=0.95, brow=0.78, brow_in=0.3),
}


def shape(name, strength=1.0):
    """The numbers of `name` at strength 0 (relaxed) .. 1 (as drawn in SHAPES)."""
    out = dict(RELAXED)
    for k, v in SHAPES.get(name, {}).items():
        out[k] = RELAXED[k] + (v - RELAXED[k]) * strength
    return out


def ease(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def shape_at(name, phase, t, seconds):
    """The drawing's strength at t seconds into a part: ramp eases up to 1, hold stays at 1, rest goes back to 0."""
    f = t / seconds if seconds > 0 else 1.0
    s = {"ramp": ease(f), "hold": 1.0, "rest": 1.0 - ease(f * 2)}.get(phase, 0.0)
    return shape(name, s), s


# ---- drawing (column spans, anti-aliased at the lid edges: the edges are near horizontal)
def _blend(px, o, col, a):
    if a >= 0.999:
        px[o:o + 3] = col
    elif a > 0.004:
        px[o] = int(px[o] + (col[0] - px[o]) * a)
        px[o + 1] = int(px[o + 1] + (col[1] - px[o + 1]) * a)
        px[o + 2] = int(px[o + 2] + (col[2] - px[o + 2]) * a)


def fill_col(cv, x, y0, y1, color, alpha=1.0):
    """Column x from y0 to y1 (floats), the end pixels by coverage."""
    if y1 <= y0 or not 0 <= x < cv.w:
        return
    col = bytes(color)
    a0, a1 = max(0, int(math.floor(y0))), min(cv.h - 1, int(math.ceil(y1)) - 1)
    for y in range(a0, a1 + 1):
        cov = min(y + 1.0, y1) - max(float(y), y0)
        if cov > 0:
            _blend(cv.px, (y * cv.w + x) * 3, col, cov * alpha)


def stroke(cv, xs, ys, width, color, alpha=1.0, taper=False):
    """A thick, nearly horizontal curve through (xs[i], ys[i]) (one point per column), round at both ends, or thinning
    to a point at both ends (taper: the lid lines, which meet in the eye corners without hooks)."""
    h = width / 2.0
    n = len(xs)
    for i, (x, y) in enumerate(zip(xs, ys)):
        hh = h * min(1.0, 0.25 + 3.0 * min(i, n - 1 - i) / max(n, 1)) if taper else h
        fill_col(cv, x, y - hh, y + hh, color, alpha)
    if taper or not xs:
        return
    for (x, y) in ((xs[0], ys[0]), (xs[-1], ys[-1])):     # round caps
        for dx in range(1, int(h) + 1):
            hh = math.sqrt(max(h * h - dx * dx, 0.0))
            fill_col(cv, x - dx if x == xs[0] else x + dx, y - hh, y + hh, color, alpha)


EYE_WHITE = (226, 228, 234)
IRIS = (88, 132, 196)
SHUT_LINE = (200, 204, 214)
LID = theme.FRAME          # the upper lid edge: darker than the eye white, so the opening reads


def draw_eye(cv, cx, cy, a, s, inner_sign, shut=0.0):
    """One eye centred at (cx, cy), half width a. inner_sign: +1 if the nose is to the right of this eye."""
    hu0, hl0 = a * 0.52, a * 0.34
    up = s["up"] * (1.0 - shut)
    low = s["low"] * (1.0 - shut)          # shut: both lids meet in the middle
    xs, top, bot = [], [], []
    for x in range(int(cx - a), int(cx + a) + 1):
        t = (x - cx) / a * inner_sign             # -1 outer corner .. +1 inner corner
        c = max(0.0, 1 - t * t) ** 0.75
        cflat = max(0.0, 1 - t ** 8) ** 0.75 * 0.62
        u = cy - hu0 * up * ((1 - s["flat"]) * c + s["flat"] * cflat)
        tl = s["tilt"]      # + : the inner end comes down (angry); - : the outer end comes down (sad)
        u += (tl * (t + 1) / 2 if tl > 0 else -tl * (1 - t) / 2) * hu0 * 0.75 * c ** 0.3
        lo = cy + hl0 * low * c - s["curve"] * (1 - low) * hu0 * 0.55 * c   # laugh: the lower lid bulges up
        xs.append(x)
        top.append(u)
        bot.append(max(lo, u))
    open_ = any(b - u > 0.6 for u, b in zip(top, bot))
    iy = cy - hu0 * 0.08
    r = hu0 * 0.92
    for x, u, b in zip(xs, top, bot):
        if b - u <= 0:
            continue
        fill_col(cv, x, u, b, EYE_WHITE)
        dx = x - cx
        if abs(dx) < r:                            # the iris and pupil, inside the opening only
            hh = math.sqrt(r * r - dx * dx)
            fill_col(cv, x, max(u, iy - hh), min(b, iy + hh), IRIS)
            pr = r * 0.46
            if abs(dx) < pr:
                ph = math.sqrt(pr * pr - dx * dx)
                fill_col(cv, x, max(u, iy - ph), min(b, iy + ph), theme.INK)
    if open_:
        stroke(cv, xs, top, max(4.0, a * 0.07), LID, taper=True)
        stroke(cv, xs, bot, max(2.5, a * 0.04), theme.DIM, taper=True)
    else:                                          # shut: one lid line, curved down like a closed eye
        mid = [(u + b) / 2 + a * 0.10 * max(0.0, 1 - ((x - cx) / a) ** 2) for x, u, b in zip(xs, top, bot)]
        stroke(cv, xs, mid, max(5.0, a * 0.09), SHUT_LINE, taper=True)     # light, so a shut eye reads at once
    # the brow
    bxs, bys = [], []
    pull = s["pull"] * a * 0.18
    for x in range(int(cx - a * 1.0), int(cx + a * 1.0) + 1):
        t = (x - cx) / a * inner_sign
        if t > 0.85:
            continue
        y = cy - hu0 * 1.9 * s["brow"] - a * 0.14 * max(0.0, 1 - t * t) + s["brow_in"] * hu0 * 1.1 * (t + 1) / 2
        bxs.append(int(x + pull * inner_sign))
        bys.append(y)
    stroke(cv, bxs, bys, max(6.0, a * 0.12), theme.TEXT)
    if s["cheek"] > 0.05:                          # the laugh's cheek line, under the lower lid
        cxs = list(range(int(cx - a * 0.7), int(cx + a * 0.7) + 1))
        cys = [cy + hl0 * 1.25 + a * 0.10 * ((x - cx) / a) ** 2 for x in cxs]
        stroke(cv, cxs, cys, max(2.5, a * 0.045), theme.DIM, alpha=min(1.0, s["cheek"]))


_CACHE = {}


def eyes_picture(s, size):
    """Both eyes on the view box colour, size x size; cached per rounded shape."""
    key = (size,) + tuple(round(s[k], 2) for k in sorted(s))
    if key in _CACHE:
        return _CACHE[key]
    cv = Canvas(size, size, theme.PANEL)
    a = size * 0.195
    cy = size * 0.57
    draw_eye(cv, size * 0.255, cy, a, s, +1, shut=s["shut_l"])    # wearer's left eye on the left (a mirror)
    draw_eye(cv, size * 0.745, cy, a, s, -1, shut=s["shut_r"])
    if len(_CACHE) > 400:
        _CACHE.clear()
    _CACHE[key] = cv
    return cv


class _Img:
    def __init__(self, cv):
        self.w, self.h, self.data = cv.w, cv.h, cv.px


# ---- the card (the hand recording's regions: docs/STYLE.md section 3)
BAR = {   # phase -> (font, colour, words); red only while recording
    "ramp": ("bar_rec", theme.RED, "Recording · {name}"),
    "hold": ("bar_rec", theme.RED, "Recording · Hold"),
    "rest": ("bar_wait", theme.CARD, "Relax"),
    "intro": ("bar_wait", theme.CARD, "Watch the drawing"),
    "preview": ("bar_wait", theme.CARD, "Watch the drawing"),
    "break": ("bar_wait", theme.CARD, "Short break · blink"),
    "wait": ("bar_wait", theme.CARD, "Look at the drawing"),
    "settle": ("bar_wait", theme.CARD, "Get ready"),
    "done": ("bar_ok", theme.GREEN, "Saved ✓"),
}
VIEW_X, VIEW_Y, VIEW = 40, 46, 420      # the hand card's picture box (handrec.App.draw_card, PICTURE)
TEXT_X = 500                            # the hand card's text column
# Where the drawing's middle is on the card, in metres from the card's centre (x right, y up; the card is 1.0 m wide,
# 1120 px): the panel places that point, not the card's centre, at the asked look direction.
PX_M = 1.0 / theme.CARD_W
DRAW_DX_M = round((VIEW_X + VIEW / 2 - theme.CARD_W / 2) * PX_M, 4)
DRAW_DY_M = round((theme.CARD_H / 2 - (VIEW_Y + VIEW / 2)) * PX_M, 4)
# Look directions (EYE-RUN-V2-SPEC section 1): yaw, pitch degrees of the drawing's middle; the card stays put within
# a block. The card's distance is the hand card's near distance.
DIRECTIONS = {"ahead": (0.0, -5.0), "up": (0.0, 15.0), "down": (0.0, -25.0),
              "left": (-20.0, -5.0), "right": (20.0, -5.0)}      # left / right: V3's half closed (section 6)
CARD_DIST_M = 1.3
# Phases in which the wearer copies the drawing: no text to read then, only the title and the bar (eye thread, Dec 25).
QUIET = ("ramp", "hold", "rest", "wait", "settle", "break")


def shape_name(label, strength=None):
    """The drawing for a step label and its strength word (light | normal | strong)."""
    if label == "laugh":
        return "laugh_strong" if strength == "strong" else "laugh"
    if label == "evil_squint":
        return "evil_squint_light" if strength == "light" else "evil_squint_strong"
    return label if label in SHAPES else "relaxed"


def card_state(name, phase, t, seconds, motion=None):
    """(shape numbers, strength 0..1) at t seconds into a part. motion "cycle": shut and open once over the part
    (slow close); "still": the step's own drawing the whole part; "hum:<curve>": the eyes follow the hum's curve
    (eyesound.openness; V3); "range:a:b": strength a to b, eased over the part (levels run). Before a step (intro):
    relaxed."""
    if motion and motion.startswith("range:"):            # levels run: from one strength to another over the part
        a, b = (float(x) for x in motion[6:].split(":"))
        f = t / seconds if seconds > 0 else 1.0
        k = a + (b - a) * ease(f)
        return shape(name, k), k
    if motion and motion.startswith("hum:"):
        k = 1.0 - eyesound.openness(motion[4:], t)        # 0 normal open .. 1 shut
        a, b = shape("normal_open"), shape("shut")
        return {kk: a[kk] + (b[kk] - a[kk]) * k for kk in a}, k
    if phase == "ready":            # redesign: open eyes only, the face is never shown before its name
        return shape(name or "normal_open", 1.0), 1.0
    if phase == "go":               # the face's drawing plays in over 1 s with its name, then held
        k = ease(t / 1.0)
        return shape(name, k), k
    if phase in ("count", "broken", "half", "follow"):    # V3: the target drawing, held (half: the asked half)
        return shape(name, 1.0), 1.0
    if motion == "still":           # the step's own drawing the whole part (relaxed, normal open, break)
        return shape(name, 1.0), 1.0
    if motion == "cycle":
        f = min(1.0, max(0.0, t / seconds)) if seconds > 0 else 1.0
        k = math.sin(math.pi * f)
        return shape(name, k), k
    if phase == "preview":          # plays the movement once: up over 1 s, held, while the voice names it
        k = ease(t / 1.0)
        return shape(name, k), k
    if phase in ("ramp", "hold", "rest"):
        return shape_at(name, phase, t, seconds)
    if phase == "break":
        return shape("relaxed"), 0.0
    if phase in ("wait", "settle"):  # waiting for the fit, a hint up, settling: the target shape, held
        return shape(name, 1.0), 1.0
    return shape("relaxed"), 0.0          # intro, break words


def draw_card(fonts, st):
    """st: name (shape), title, text, meta, phase, strength (0..1), run_p (0..1), part_p (0..1 or None),
    hint (words or None), shape (numbers, optional: wins over name + strength). fonts: Assets (a.font)."""
    W, H = theme.CARD_W, theme.CARD_H
    cv = Canvas(W, H, theme.BG)
    cv.rect(0, 0, W, 16, theme.CARD)
    cv.rect(0, 0, int(W * min(1.0, max(0.0, st.get("run_p") or 0.0))), 16, theme.ACCENT)
    s = st.get("shape") or shape(st.get("name") or "relaxed", st.get("strength", 0.0))
    cv.rect(VIEW_X, VIEW_Y, VIEW, VIEW, theme.PANEL, radius=12)
    cv.image(_Img(eyes_picture(s, VIEW - 24)), VIEW_X + 12, VIEW_Y + 12)
    x, mw = TEXT_X, W - TEXT_X - 40
    mf = fonts.font("card_meta")
    cv.text(mf, x, 34, st.get("meta") or "Eyes", max_w=mw)
    hy = 34 + (mf.h + 4) + 20
    cv.text(fonts.font("card_head"), x, hy, st.get("title") or "", max_w=mw)
    ty = hy + fonts.font("card_head").h + 20
    phase = st.get("phase") or "intro"
    if phase not in QUIET:
        font = fonts.font("card_text")
        for k, ln in enumerate(font.wrap(st.get("text") or "", mw)[:3]):
            cv.text(font, x, ty + int(k * font.h * 1.25), ln, max_w=mw)
    bx, by, bw, bh = 40, H - 120, W - 80, 80
    bar = BAR.get(phase, BAR["intro"])
    words = bar[2].format(name=st.get("title") or "")
    if st.get("hint"):          # the live check's hint: the warn bar (orange outline on grey, never red)
        cv.rect(bx, by, bw, bh, theme.ACCENT, radius=16)
        cv.rect(bx + 4, by + 4, bw - 8, bh - 8, theme.CARD, radius=12)
        bar, words = ("bar_warn", theme.CARD, ""), st["hint"]
    else:
        cv.rect(bx, by, bw, bh, bar[1], radius=16)
    f = fonts.font(bar[0])
    cv.text(f, bx + bw // 2, by + (bh - f.h) // 2, words, anchor="c", max_w=bw - 60)
    pp = st.get("part_p")
    if pp is not None and not st.get("hint"):   # how far this part is: the take bar, red only while a hold counts
        cv.rect(bx, by + bh + 12, bw, 10, theme.CARD, radius=5)
        cv.rect(bx, by + bh + 12, max(10, int(bw * min(1.0, pp))), 10,
                theme.RED if phase == "hold" else theme.DIM, radius=5)
    return cv


# ---- the V3 layout (Dec 26, EYE-RUN-V3-SPEC section 2, Trolli: "the eye was in the center of vision but the text was
# right of it"): the drawing in the middle of the card, the title and one line under it, the status bar below. From the
# count on (count, ramp, hold, rest, half) the card is in "focus": the dot (its own overlay, at the card's distance)
# sits where the drawing's middle was, with the count ring around it, and the drawing is small above it or gone
# (hold_view). Same card size, colours, fonts, opacity and distance as before (docs/STYLE.md section 16).
V3_BIG = 600                     # the eyes are drawn in a V3_BIG square; rows V3_CROP are used (Trolli, Dec 26: the
V3_CROP = (108, 412)             # eyes were very small from the count on: now this size in every phase, the red dot
#                                  (Dec 27 redesign: rows 108-412, was 162-427, which cut the brows of sad, brows up,
#                                  shock and puppy; the dot and the card's placement move with V3_MID)
V3_BOX = (260, 40)               # between them); where that strip sits on the card (x, y)
V3_META_W = V3_BOX[0] - 12 - 40 - 12     # the header left of the drawing's box (Dec 27: it was drawn over it)
V3_MID = (560, V3_BOX[1] + int(round(V3_BIG * 0.57)) - V3_CROP[0])     # the middle between the eyes, at eye height
V3_SMALL, V3_SMALL_CROP = 220, (52, 150)
V3_RING_R = 58
V3_BAR = (V3_BOX[0] + V3_BIG + 70, V3_MID[1], 180)     # the half-closed bar, right of the drawing: x, middle y, height
V3_DRAW_DX_M = round((V3_MID[0] - theme.CARD_W / 2) * PX_M, 4)
V3_DRAW_DY_M = round((theme.CARD_H / 2 - V3_MID[1]) * PX_M, 4)
FOCUS = ("count", "ramp", "hold", "rest", "broken", "half", "follow", "ready", "go", "stair", "guide")
HOLD_VIEWS = ("small", "none")
BAR.update({
    "count": ("bar_wait", theme.CARD, "Get ready"),
    "broken": ("bar_wait", theme.CARD, "Once more"),
    "half": ("bar_wait", theme.CARD, "Into the green"),
    "follow": ("bar_rec", theme.RED, "Recording · Follow the dot"),
    # the redesign's four phases (Dec 27): Ready (open eyes, the face not shown), Go (the face and its name), Hold
    # (red, the only red), Relax
    "ready": ("bar_wait", theme.CARD, "Eyes normally open"),
    "go": ("bar_count", theme.ACCENT, "Go"),
})
# Bar C (redesign section 6, eye thread change 6): level with the dot, BARC_DX px beside it (about 3 degrees at 1.3 m),
# BARC_H tall; the drawn eyes are hidden while it is up. A position p runs from BARC_P[0] (top) to BARC_P[1] (bottom):
# for the strength steps 0 = own normal open, 1 = own full face; the green zone sits where its level is. "edge": the
# slow-close guide at the drawing's right edge (as worn), the eyes drawn beside it.
BARC_DX, BARC_H, BARC_P = 62, 250, (-0.1, 1.1)
BAR.update({
    "stair": ("bar_count", theme.ACCENT, "{name}"),        # getting into the green: amber; inside: green (st barc)
    "guide": ("bar_ok", theme.GREEN, "Follow the green with the sound"),
})
HALF_TARGET = (0.4, 0.7)         # the half-closed target, as lid / this wear's normal open lid (section 6; first guess)
HALF_SPAN = 1.1                  # the bar shows 0 (shut) .. 1.1 over its height, the target's middle at its middle


def eyes_strip(s, size, crop):
    """Rows crop[0]..crop[1] of eyes_picture(s, size): the eyes without the empty top and bottom."""
    key = ("strip", size, crop) + tuple(round(s[k], 2) for k in sorted(s))
    if key in _CACHE:
        return _CACHE[key]
    pic = eyes_picture(s, size)
    y0, y1 = crop
    cv = Canvas(size, y1 - y0, theme.PANEL)
    cv.px[:] = pic.px[y0 * size * 3:y1 * size * 3]
    _CACHE[key] = cv
    return cv


def ring(cv, cx, cy, r, width, color, frac=1.0):
    """A ring around (cx, cy), the part from 12 o'clock clockwise over `frac` of the turn, anti-aliased at its edges."""
    col = bytes(color)
    for y in range(int(cy - r - width), int(cy + r + width) + 1):
        if not 0 <= y < cv.h:
            continue
        for x in range(int(cx - r - width), int(cx + r + width) + 1):
            if not 0 <= x < cv.w:
                continue
            d = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
            a = min(1.0, max(0.0, width / 2 + 0.5 - abs(d - r)))
            if a <= 0:
                continue
            ang = (math.atan2(x + 0.5 - cx, cy - (y + 0.5)) / (2 * math.pi)) % 1.0
            if ang <= frac:
                _blend(cv.px, (y * cv.w + x) * 3, col, a)


def draw_half_bar(cv, value, target=HALF_TARGET):
    """The half-closed target (section 6): a vertical bar beside the dot, a mark at the target's middle, the target
    band, and the live value moving on it (green inside the band). value None: the bar without a pointer."""
    x, my, h = V3_BAR
    lo, hi = target
    mid = (lo + hi) / 2
    yv = lambda v: my - (v - mid) / HALF_SPAN * h
    cv.rect(x - 10, int(my - h / 2), 20, h, theme.CARD, radius=10)
    cv.rect(x - 14, int(yv(hi)), 28, int(yv(lo) - yv(hi)), theme.GREEN, radius=6)
    cv.rect(x - 22, my - 2, 44, 4, theme.TEXT)
    if value is not None:       # the pointer beside the bar, so the band stays readable under it
        inside = lo <= value <= hi
        y = int(min(my + h / 2, max(my - h / 2, yv(value))))
        col = theme.GREEN if inside else theme.ACCENT
        cv.rect(x + 22, y - 6, 40, 12, col, radius=6)
        cv.rect(x - 62, y - 6, 40, 12, col, radius=6)


def barc_x(at):
    return V3_BAR[0] if at == "edge" else V3_MID[0] + BARC_DX


def barc_y(p):
    lo, hi = BARC_P
    return V3_MID[1] - BARC_H / 2 + (min(hi, max(lo, p)) - lo) / (hi - lo) * BARC_H


def draw_bar_c(cv, fonts, b):
    """Bar C. b: zone (p_low, p_high) or None, marker p or None ("zone": the marks sit on the zone), state wait |
    in | frozen, top / bottom words, at dot | edge. The marks are the eyes; the zone is where to go."""
    x = barc_x(b.get("at"))
    my = V3_MID[1]
    cv.rect(x - 10, int(my - BARC_H / 2), 20, BARC_H, theme.CARD, radius=10)
    frozen = b.get("state") == "frozen"
    zone, marker = b.get("zone"), b.get("marker")
    open_end = zone is not None and zone[1] is None     # the staircase's full zone: stronger counts too
    if open_end:                                        # drawn to the bar's end
        zone = (zone[0], BARC_P[1])
    inside = False
    if zone is not None:
        y0, y1 = barc_y(min(zone)), barc_y(max(zone))
        cv.rect(x - 14, int(y0), 28, max(8, int(y1 - y0)), theme.DIM if frozen else theme.GREEN, radius=6)
        if marker == "zone":
            marker = (zone[0] + zone[1]) / 2
        inside = marker is not None and min(zone) <= marker and (open_end or marker <= max(zone))
    if marker is not None:
        y = int(barc_y(marker))
        col = theme.DIM if frozen else theme.GREEN if inside else theme.ACCENT
        cv.rect(x + 18, y - 6, 30, 12, col, radius=6)
        cv.rect(x - 48, y - 6, 30, 12, col, radius=6)
    if b.get("fill") is not None and not frozen:     # the dwell in the green (half closed): a line fills under the bar
        y = int(barc_y(BARC_P[1])) + 14
        cv.rect(x - 40, y, 80, 6, theme.CARD, radius=3)
        if b["fill"] > 0:
            cv.rect(x - 40, y, max(6, int(80 * min(1.0, b["fill"]))), 6, theme.GREEN, radius=3)
    f = fonts.font("card_meta")
    if b.get("top"):
        cv.text(f, x + 60, int(barc_y(BARC_P[0])) - 4, b["top"])
    if b.get("bottom"):
        cv.text(f, x + 60, int(barc_y(BARC_P[1])) - f.h + 4, b["bottom"])


def draw_card_v3(fonts, st):
    """The V3 card. st as draw_card, plus count (3 / 2 / 1 or None), count_frac (0..1 of that second), half (dict
    value, low, high: the half-closed bar) and hold_view (small | none)."""
    W, H = theme.CARD_W, theme.CARD_H
    cv = Canvas(W, H, theme.BG)
    cv.rect(0, 0, W, 16, theme.CARD)
    cv.rect(0, 0, int(W * min(1.0, max(0.0, st.get("run_p") or 0.0))), 16, theme.ACCENT)
    cv.text(fonts.font("card_meta"), 40, 26, st.get("meta") or "Eyes", max_w=V3_META_W)   # never under the drawing
    phase = st.get("phase") or "intro"
    s = st.get("shape") or shape(st.get("name") or "relaxed", st.get("strength", 0.0))
    mx, my = V3_MID
    focus = phase in FOCUS
    bare = focus and phase in ("hold", "follow") and st.get("hold_view", "none") == "none"
    barc = st.get("barc")
    hide = bool(barc) and barc.get("at") != "edge"   # bar C beside the dot: the drawing, its box and the title go
    if hide:
        pass
    elif not bare:                # the big drawing; the red dot (its own overlay) sits between the eyes (V3_MID)
        strip = eyes_strip(s, V3_BIG, V3_CROP)
        cv.rect(V3_BOX[0] - 12, V3_BOX[1] - 8, strip.w + 24, strip.h + 16, theme.PANEL, radius=12)
        cv.image(_Img(strip), V3_BOX[0], V3_BOX[1])
    else:                       # a hold without the drawing: the dot alone, with the red ring around it
        ring(cv, mx, my, V3_RING_R, 4, theme.RED)
    if barc:
        draw_bar_c(cv, fonts, barc)
    if focus:
        if phase == "half" and st.get("half") is not None:
            hv = st["half"]
            draw_half_bar(cv, hv.get("value"), (hv.get("low", HALF_TARGET[0]), hv.get("high", HALF_TARGET[1])))
    # text below the drawing: the title, and one line (two at most) while nothing is copied
    ty, rows = v3_rows(fonts)
    hf = fonts.font("card_head")
    if not hide:
        cv.text(hf, W // 2, ty, st.get("title") or "", anchor="c", max_w=W - 80)
    if focus and phase == "count" and st.get("count"):      # the count under the title, big (no ring on the eyes)
        cf = fonts.font("card_head")
        cv.text(cf, W // 2, rows[0], str(st["count"]), anchor="c")
    # no cue text under the title since the Dec 27 redesign: the voice says it, the title names the step (st "text"
    # is kept for the manifest's card log only)
    bx, by, bw, bh = 40, V3_BAR_Y, W - 80, 80
    bar = BAR.get(phase, BAR["intro"])
    if phase == "stair" and barc and barc.get("state") == "in":
        bar = ("bar_ok", theme.GREEN, bar[2])
    words = st.get("words") or bar[2].format(name=st.get("title") or "")
    if st.get("hint"):
        cv.rect(bx, by, bw, bh, theme.ACCENT, radius=16)
        cv.rect(bx + 4, by + 4, bw - 8, bh - 8, theme.CARD, radius=12)
        bar, words = ("bar_warn", theme.CARD, ""), st["hint"]
    else:
        cv.rect(bx, by, bw, bh, bar[1], radius=16)
    f = fonts.font(bar[0])
    cv.text(f, bx + bw // 2, by + (bh - f.h) // 2, words, anchor="c", max_w=bw - 60)
    pp = st.get("part_p")
    if pp is not None and not st.get("hint"):
        cv.rect(bx, by + bh + 12, bw, 10, theme.CARD, radius=5)
        cv.rect(bx, by + bh + 12, max(10, int(bw * min(1.0, pp))), 10,
                theme.RED if phase in ("hold", "follow") else theme.DIM, radius=5)
    return cv


V3_BAR_Y = theme.CARD_H - 110    # the bottom bar's top (its progress line ends 8 px above the card's edge)


def v3_rows(fonts):
    """y of the title and of the two text lines under it. Eye thread, Dec 26: German two-line cues ran under the
    bottom bar (the second line was cut), so the gaps are tighter and the bar 10 px lower; a test checks every
    line, English and German, ends above the bar."""
    hf, tf = fonts.font("card_head"), fonts.font("card_text")
    ty = V3_BOX[1] + (V3_CROP[1] - V3_CROP[0]) + 12
    first = ty + hf.h + 8
    return ty, (first, first + int(round(tf.h * 1.15)))


def v3_text_bottom(fonts, text):
    """Where the last line of this text ends on the V3 card (two lines at most are drawn)."""
    tf = fonts.font("card_text")
    n = min(2, max(1, text_lines(fonts, text)))
    return v3_rows(fonts)[1][n - 1] + tf.h


def text_lines(fonts, text):
    """How many lines the V3 card needs for this text (tests: two at most)."""
    return len(fonts.font("card_text").wrap(text or "", theme.CARD_W - 120))


LOG_KEYS = ("phase", "name", "title", "hint", "count", "hold_view", "seconds", "bar", "text", "words", "barc")


class EyeCard:
    """The eye card on the panel (handrec-panel `eyecard`, `eyecard-hide`; "alive" twice a second while shown).
    set() gives the state of a part with its start time; a thread redraws it while the drawing moves (10 a second)
    and sends a picture only when it changed. Pictures are raw RGBA files in `folder` (two, used in turn)."""

    TICK_S, ALIVE_S = 0.1, 0.5

    def __init__(self, send, fonts, folder, clock=time.monotonic, draw=None, layout="v2"):
        self.send, self.fonts, self.folder, self.clock = send, fonts, folder, clock
        self.layout = layout
        self.draw = draw or (draw_card_v3 if layout == "v3" else draw_card)
        self.offset = (V3_DRAW_DX_M, V3_DRAW_DY_M) if layout == "v3" else (DRAW_DX_M, DRAW_DY_M)
        self.direction = "ahead"
        self.st = None
        self.lock = threading.Lock()
        self.cv = threading.Condition()
        self.errors, self.reports, self.offs = [], [], []
        self.sent = 0
        self.log = []               # every set(): what the card was asked to show, and the first picture's mean
        self._digest = self._placed = self._key = None
        self._stop = threading.Event()
        self._thread = None
        self._n = 0

    def place(self, direction):
        with self.lock:
            self.direction = direction

    def set(self, **st):
        """name, phase, seconds, motion, title, text, meta, run_p, hint; the part starts now."""
        st.setdefault("t0", self.clock())
        entry = dict(ns=time.monotonic_ns(), **{k: st.get(k) for k in LOG_KEYS if st.get(k) is not None})
        with self.lock:
            self.st = st
            self.log.append(entry)
            self._log_open = entry
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        self.tick()

    def state_now(self):
        with self.lock:
            st = dict(self.st) if self.st else None
            direction = self.direction
        if st is None:
            return None, direction
        t = self.clock() - st["t0"]
        sec = st.get("seconds") or 0
        shp, k = card_state(st.get("name") or "relaxed", st.get("phase"), t, sec, st.get("motion"))
        # the take bar in 1/20 steps and the drawing in 1/50 steps: a hold costs 20 pictures, not 10 a second
        st.update(shape={kk: round(v * 50) / 50 for kk, v in shp.items()}, strength=round(k, 2),
                  part_p=(round(min(1.0, t / sec) * 20) / 20 if sec else None))
        b = st.get("barc")
        if b and b.get("follow"):       # the slow-close guide: the green glides on the hum's curve (one curve)
            q = round((1.0 - eyesound.openness(b["follow"], t)) * 50) / 50
            st["barc"] = dict(b, zone=(q - 0.1, q + 0.1), marker="zone")
        if st.get("phase") == "count" and st.get("count"):    # the ring empties over each second of the count
            st["count_frac"] = round(min(1.0, max(0.0, t - int(t))) * 10) / 10
            st["count"] = max(1, int(st["count"]) - int(t))
        return st, direction

    def tick(self):
        st, direction = self.state_now()
        if st is None:
            return
        key = repr(sorted((k, v) for k, v in st.items() if k != "t0"))
        if key == self._key and self._placed == direction:
            return                      # nothing on it changed: not even drawn
        self._key = key
        cv = self.draw(self.fonts, st)
        digest = hashlib.sha1(cv.px).digest()
        if digest == self._digest and self._placed == direction:
            return
        self._digest, self._placed = digest, direction
        with self.lock:
            entry, self._log_open = getattr(self, "_log_open", None), None
        if entry is not None:           # the card's own light (redesign section 7): sRGB mean 0..255, not light
            entry["mean"] = round(sum(cv.px[::97]) / max(1, len(cv.px[::97])), 1)
            entry["picture_ns"] = time.monotonic_ns()
        self._n += 1
        path = os.path.join(self.folder, f"eyecard-{self._n % 2}.rgba")
        cv.rgba(path, radius=36)
        yaw, pitch = DIRECTIONS[direction]
        self.send(f"eyecard {path} {yaw:.2f} {pitch:.2f} {CARD_DIST_M:.2f} {self.offset[0]:.4f} {self.offset[1]:.4f}")
        self.sent += 1

    def _run(self):
        last_alive = 0.0
        while not self._stop.wait(self.TICK_S):
            try:
                self.tick()
            except Exception as e:      # a card is never worth the recording
                with self.cv:
                    self.errors.append(f"draw {type(e).__name__}: {e}")
            now = time.monotonic()
            if now - last_alive >= self.ALIVE_S:
                self.send("alive")
                last_alive = now

    def hide(self):
        self._stop.set()
        t, self._thread = self._thread, None
        if t is not None and t is not threading.current_thread():
            t.join(1.0)
        with self.lock:
            shown, self.st = self.st is not None, None
        self._digest = self._placed = self._key = None
        if shown:
            self.send("eyecard-hide")

    def on_event(self, ev):
        if ev[:2] == ["error", "eyecard"]:
            with self.cv:
                self.errors.append(" ".join(ev[2:]))
                self.cv.notify_all()
            return True
        if not ev or ev[0] != "eyecard":
            return False
        with self.cv:
            if ev[1:2] == ["off"] and len(ev) >= 4:
                self.offs.append(dict(why=ev[2], ns=int(ev[3])))
            elif len(ev) >= 4:
                try:
                    self.reports.append((float(ev[1]), float(ev[2]), int(ev[3])))
                except ValueError:
                    pass
            self.cv.notify_all()
        return True
