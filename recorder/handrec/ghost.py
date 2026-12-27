#!/usr/bin/env python3
"""Ghost hands for the recording app (docs/GHOST-HAND.md): where the two see-through pose-guide hands go, in which shape
and facing, and what the app tells the panel. Stdlib only: it runs on the headset with plain Python 3.

    python3 ghost.py shapes OUT        write the shape library ("shape <name> <78 floats>")
    python3 ghost.py storyboard OUT    every step of every take in GROUPS as JSON, for umeframe/tests/ghost_storyboard

Conventions: joints in OpenXR order (0 palm, 1 wrist, 2-5 thumb, 6-10 index, 11-15 middle, 16-20 ring, 21-25 little).
Hand frame of a shape: a RIGHT hand, wrist at the origin, fingers -Z, back of the hand +Y, thumb -X. Anchor frame of a
goal: origin between the eyes, -Z forward, +Y up, +X right. A goal's joints are pos + rot * joint (the left hand's
shape mirrored in x); for the left hand `pos` and `rot` come out already mirrored (M p, M R M, M = diag(-1, 1, 1))."""
import collections, functools, threading
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

SIDES = ("left", "right")
SHAPE_NAMES = ("open", "relaxed", "fist", "pinch", "point", "thumb_up", "middle")
FACINGS = ("palm", "back", "down", "up", "side", "side_up", "hang")
GLIDE_S = 1.2              # a change of target glides this long: the dots' time (App.ANIM_S)
EYES = [[-0.032, 0.0, 0.0], [0.032, 0.0, 0.0]]
SHOULDER = (0.18, -0.22, 0.08)    # a shoulder's place from the eye midpoint (x: right shoulder +), for the reach test
# How far from the shoulder a palm may be. Shoulder-grip length (ANSUR II 2012, NCSU Ergonomics Center summary tables):
# women 5th/50th 0.60/0.65 m, men 50th 0.71 m. "Almost straight" is about 88 % of a 0.65 m arm: 0.57 m, so most adults
# can put their hands inside a stretched-out ghost (Trolli, Dec 18: at 0.75 m it was out of reach, no full points).
REACH_M = 0.57

# --------------------------------------------------------------------------------------------------------------
# vectors and quaternions
# --------------------------------------------------------------------------------------------------------------
def add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def mul(a, k): return (a[0] * k, a[1] * k, a[2] * k)
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def norm(a): return math.sqrt(dot(a, a))
def dist(a, b): return norm(sub(a, b))


def unit(a, fallback=(0.0, 0.0, -1.0)):
    n = norm(a)
    return fallback if n < 1e-9 else (a[0] / n, a[1] / n, a[2] / n)


def perp(a, n, fallback=(0.0, 0.0, -1.0)):
    """The part of `a` at right angles to the unit vector `n`, as a unit vector."""
    return unit(sub(a, mul(n, dot(a, n))), fallback)


def mat_from_cols(c0, c1, c2):
    return ((c0[0], c1[0], c2[0]), (c0[1], c1[1], c2[1]), (c0[2], c1[2], c2[2]))


def quat_from_mat(m):
    t = m[0][0] + m[1][1] + m[2][2]
    if t > 0:
        s = math.sqrt(t + 1.0) * 2
        q = (0.25 * s, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2
        q = ((m[2][1] - m[1][2]) / s, 0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s)
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2
        q = ((m[0][2] - m[2][0]) / s, (m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s)
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2
        q = ((m[1][0] - m[0][1]) / s, (m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s)
    n = math.sqrt(sum(x * x for x in q))
    q = tuple(x / n for x in q)
    return q if q[0] >= 0 else tuple(-x for x in q)


def mat_from_quat(q):
    w, x, y, z = q
    return ((1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
            (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
            (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)))


def rotate(q, p):
    m = mat_from_quat(q)
    return tuple(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] for i in range(3))


def mirror_pos(p):
    return (-p[0], p[1], p[2])


def mirror_rot(q):
    """M R M with M = diag(-1, 1, 1): the same rotation seen in the mirror."""
    m = mat_from_quat(q)
    s = (-1.0, 1.0, 1.0)
    return quat_from_mat(tuple(tuple(m[i][j] * s[i] * s[j] for j in range(3)) for i in range(3)))


# --------------------------------------------------------------------------------------------------------------
# the shapes: a right hand, adult proportions (wrist to middle fingertip 0.186 m)
# --------------------------------------------------------------------------------------------------------------
PALM = (-0.004, 0.0, -0.052)        # the palm joint: the same in every shape, so a goal's wrist never depends on it
# name: knuckle (x, z), metacarpal base (x, z), phalanges (proximal, middle, distal), fan angle (deg, + = towards +X)
FINGERS = (("index", (-0.028, -0.094), (-0.016, -0.012), (0.040, 0.023, 0.018), -5.0),
           ("middle", (-0.008, -0.098), (-0.006, -0.010), (0.044, 0.026, 0.018), 0.0),
           ("ring", (0.011, -0.093), (0.006, -0.010), (0.042, 0.025, 0.018), 4.0),
           ("little", (0.028, -0.085), (0.020, -0.010), (0.032, 0.018, 0.016), 9.0))
THUMB_BASE = (-0.022, -0.008, -0.018)
THUMB_BONES = (0.047, 0.034, 0.028)
THUMB_OVER_FIST = (-0.010, -0.058, -0.090)    # a tucked thumb lies across the curled fingers' middle bones


def finger_joints(spec, curl, fan_scale=1.0):
    """[metacarpal base, knuckle, proximal-intermediate joint, distal joint, tip]. `curl` = three bending angles in
    degrees, each bone relative to the one before, towards the palm (-Y)."""
    _, (kx, kz), (bx, bz), bones, fan = spec
    pts = [(bx, 0.0, bz), (kx, 0.0, kz)]
    theta, spread = 0.0, math.radians(fan * fan_scale * max(0.0, 1.0 - curl[0] / 90.0))
    for ang, ln in zip(curl, bones):
        theta += math.radians(ang)
        d = (math.cos(theta) * math.sin(spread), -math.sin(theta), -math.cos(theta) * math.cos(spread))
        pts.append(add(pts[-1], mul(d, ln)))
    return pts


def thumb_joints(dirs):
    """From the thumb's base along three bones: dirs = (azimuth from -Z towards -X in degrees, dy) per bone."""
    pts = [THUMB_BASE]
    for (az, dy), ln in zip(dirs, THUMB_BONES):
        a = math.radians(az)
        d = unit((-math.sin(a), dy, -math.cos(a)))
        pts.append(add(pts[-1], mul(d, ln)))
    return pts


def fabrik(base, guess, target, iters=60):
    """The thumb chain (4 points, base fixed) bent so its tip reaches `target`, bone lengths kept (as far as it can)."""
    lens = [dist(guess[i], guess[i + 1]) for i in range(3)]
    p = list(guess)
    if dist(base, target) > sum(lens):
        d = unit(sub(target, base))
        for i in range(3):
            p[i + 1] = add(p[i], mul(d, lens[i]))
        return p
    for _ in range(iters):
        p[3] = target
        for i in (2, 1, 0):
            p[i] = add(p[i + 1], mul(unit(sub(p[i], p[i + 1])), lens[i]))
        p[0] = base
        for i in (0, 1, 2):
            p[i + 1] = add(p[i], mul(unit(sub(p[i + 1], p[i])), lens[i]))
        if dist(p[3], target) < 1e-5:
            break
    return p


def hand(curls, thumb, fan_scale=1.0):
    """26 joints from per-finger bending angles (index, middle, ring, little) and the thumb's 4 points."""
    pts = [PALM, (0.0, 0.0, 0.0)] + list(thumb)
    for spec, c in zip(FINGERS, curls):
        pts += finger_joints(spec, c, fan_scale)
    return pts


OPEN = [(0, 0, 0)] * 4
FIST = [(80, 100, 50), (82, 100, 50), (84, 100, 50), (86, 98, 48)]
FIST_THUMB = None     # filled below (over the fingers)


def _tucked(curls):
    """A thumb across the curled fingers: bent from a start that bows towards the palm."""
    start = thumb_joints(((20, -0.5), (5, -0.5), (-10, -0.4)))
    return fabrik(THUMB_BASE, start, THUMB_OVER_FIST)


def _pinch():
    """Index and thumb tips together (like an OK sign): the index bends until the thumb can reach its tip."""
    idx = (50, 55, 25)
    tip = add(finger_joints(FINGERS[0], idx)[4], (0.004, 0.0, 0.0))     # the pads meet: the tip joints stay 4 mm apart
    return idx, fabrik(THUMB_BASE, thumb_joints(((42, -0.20), (30, -0.15), (20, -0.10))), tip)


def build_shapes():
    """name -> 26 (x, y, z) in the right hand's frame."""
    s = {}
    s["open"] = hand(OPEN, thumb_joints(((42, -0.20), (30, -0.15), (20, -0.10))))
    s["relaxed"] = hand([(18, 22, 10), (22, 26, 12), (27, 30, 14), (32, 32, 16)],
                        thumb_joints(((34, -0.30), (22, -0.30), (10, -0.20))), 0.6)
    s["fist"] = hand(FIST, _tucked(FIST), 0.0)
    idx, thumb = _pinch()
    s["pinch"] = hand([idx, (0, 0, 0), (0, 0, 0), (0, 0, 0)], thumb)
    s["point"] = hand([(0, 0, 0)] + FIST[1:], _tucked(FIST), 0.5)
    s["thumb_up"] = hand(FIST, thumb_joints(((86, -0.10), (84, -0.05), (82, 0.0))), 0.0)
    s["middle"] = hand([FIST[0], (0, 0, 0), FIST[2], FIST[3]], _tucked(FIST), 0.0)
    return s


SHAPES = build_shapes()


def write_shapes(path):
    """The shape library for the panel: "shape <name> <78 floats>" per line."""
    with open(path, "w") as f:
        f.write("# ghost hand shapes (right hand, wrist at the origin, fingers -Z, back +Y, thumb -X), OpenXR order\n")
        for name in SHAPE_NAMES:
            f.write("shape " + name + " " + " ".join(f"{v:.5f}" for p in SHAPES[name] for v in p) + "\n")
    return path


def read_shapes(path):
    out = {}
    for line in open(path):
        t = line.split()
        if t and t[0] == "shape":
            v = [float(x) for x in t[2:]]
            out[t[1]] = [tuple(v[i:i + 3]) for i in range(0, len(v), 3)]
    return out


# --------------------------------------------------------------------------------------------------------------
# placement: dot target -> 3D (all numbers here, so a headset check can tune them)
# --------------------------------------------------------------------------------------------------------------
MAP = dict(
    dist_m=0.38,                      # distance of size 1 from the eyes; the dot's size divides it
    az_per_x=100.0,                   # degrees of azimuth per view-box width
    # Elevation of the view box's middle, and degrees per view-box height (down): top edge (0.08) +32, bottom edge
    # (0.92) -48, chest height (0.72) -29. The words say "top edge" / "bottom edge", so the hands must sit near the
    # display's edges (+-50); -18 put the top edge a third of the way down (picture review, Dec 17).
    el_mid=-8.0, el_per_y=95.0,
    flat_tilt=35.0,                   # palms down/up in the view: turned this far towards the eyes, so they read as hands
    min_gap=0.17,                     # two uncrossed hands in the view: palms at least this far apart (m)
    view_y=(-0.05, 0.95),             # inside this y range a target is in the view (frame v)
    above_y=-0.05,                    # above this: over the head (frame b)
    hang_y=1.07,                      # from this y: arms hanging
    lap_y=1.00,                       # from this y: the lap / in front of the hips; between view and lap: the belly
    lap=dict(down=0.55, fwd=0.32, xs=0.70),
    hips=dict(down=0.65, fwd=0.22, xs=0.70),
    # "belly height, half an arm in front of you", like typing on a keyboard (Trolli, Dec 17: "in front of the belly"
    # was too close; a keyboard is half an arm out, a little below chest height)
    belly=dict(down=0.40, fwd=0.38, xs=0.70),
    lap_depth=dict(forward=0.10, close=-0.08),   # "slide forward on your thighs" / "close to your body" (m)
    hang=dict(down=0.75, fwd=0.03, xs=1.30),
    above=dict(up=0.22, fwd=0.12, xs=0.80),
    # Standing (Trolli's live check, Dec 18): the view's middle at -8 deg and 0.38 m put the hands at eye level, 0.48 m
    # from the shoulder (~74 % of a 0.65 m arm): too far, and the stretched step (0.57 m) added only 9 cm. A standing
    # head looks level, so "elbow bent, a forearm away" is a hand in front of the chest: the middle goes down to -30 deg
    # (0.18 m below the eyes) and in to 0.34 m (0.38 m from the shoulder, ~58 %). The edges stay at the display's
    # edges (the words say "top edge" / "bottom edge"); between them the elevation is piecewise linear.
    # Standing depth (Trolli, Dec 19: "sometimes a bit too close or too far, especially standing, and inconsistent"):
    # 0.34 m from the eyes put a hand 0.27-0.42 m in front of the shoulders depending on the dot (bottom corners
    # cramped, top edge stretched). Now every hand in the view is front_m in front of the shoulders (the agreed middle
    # of Dec 18 was 0.37), along its dot's eye ray; reach still caps it. A dot's size > 1 brings it in (front_m / size).
    standing=dict(dist_m=0.34, front_m=0.36, el_mid=-30.0, edges=(0.08, 0.92)),
)


def elevation(y, posture="sitting"):
    """Degrees above the anchor's forward for a view-box y (0 top, 1 bottom)."""
    sit = MAP["el_mid"] - (y - 0.5) * MAP["el_per_y"]
    if posture != "standing":
        return sit
    st = MAP["standing"]
    top, bot = st["edges"]
    if y <= top or y >= bot:
        return sit
    a, b = elevation(top), elevation(bot)
    if y < 0.5:
        return a + (y - top) / (0.5 - top) * (st["el_mid"] - a)
    return st["el_mid"] + (y - 0.5) / (bot - 0.5) * (b - st["el_mid"])


def place(target, posture="sitting"):
    """(frame, pos): where the PALM joint of a right hand goes for a dot target [x, y] or [x, y, size]."""
    x, y = float(target[0]), float(target[1])
    size = float(target[2]) if len(target) > 2 else 1.0
    lo, hi = MAP["view_y"]
    if lo <= y < hi:
        az = math.radians((x - 0.5) * MAP["az_per_x"])
        el = math.radians(elevation(y, posture))
        u = (math.sin(az) * math.cos(el), math.sin(el), -math.cos(az) * math.cos(el))
        if posture == "standing":       # the same depth in front of the body wherever the dot is
            return "v", mul(u, (MAP["standing"]["front_m"] / size - SHOULDER[2]) / -u[2])
        return "v", mul(u, MAP["dist_m"] / size)
    if y < lo:
        m = MAP["above"]
        return "b", ((x - 0.5) * m["xs"], m["up"], -m["fwd"])
    if y >= MAP["hang_y"]:
        m = MAP["hang"]
    elif y >= MAP["lap_y"]:
        m = MAP["hips"] if posture == "standing" else MAP["lap"]
    else:
        m = MAP["belly"]
    return "b", ((x - 0.5) * m["xs"], -m["down"], -m["fwd"])


def level(d):
    """d made level, as a unit vector (straight ahead if d is up or down)."""
    return unit((d[0], 0.0, d[2]), (0.0, 0.0, -1.0))


UP = (0.0, 1.0, 0.0)


def fingers_up_at(pos, posture="sitting"):
    """"Fingers up" for a hand below the view's middle leans towards the middle: at the bottom corners straight up left
    the fingertips pointing outwards, which a seated arm (armrests) can't do (Trolli, Dec 18). Up at and above the
    middle; at the bottom corners about 30 deg in from up, towards the view's middle."""
    c = place((0.5, 0.5), posture)[1]                      # the view box's middle at arm's length
    low = max(0.0, min(1.0, (c[1] - pos[1]) / 0.30))       # 0 at the middle's height, 1 about 30 cm below it
    low *= max(0.0, min(1.0, (pos[1] - (c[1] - 0.45)) / 0.15))   # none for the lap, hips or hanging arms; the belly gets ~30 %, but its hands are palms down, so unused
    to_mid = unit(sub(c, pos), UP)
    return unit(add(UP, mul(to_mid, 2.4 * low)), UP)


def orient(facing, pos, tilt=0.0, posture="sitting"):
    """The right hand's rotation (w, x, y, z) for a facing at `pos` (anchor frame). d = eye-to-palm direction.
    `tilt` (degrees) leans the fingers forward from where the facing has them (up), for hands held like praying."""
    d = unit(pos)
    if facing == "palm":                        # palm to you: back along d, fingers up
        b, f = d, perp(fingers_up_at(pos, posture), d)
    elif facing == "back":                      # back to you: back against d, fingers up
        b, f = mul(d, -1.0), perp(fingers_up_at(pos, posture), d)
    elif facing in ("down", "up"):              # palm down / up, fingers forward
        # Seen from the eyes a level flat hand is edge-on: an unreadable sliver (picture review, Dec 17). In the view
        # it is turned `tilt` degrees about its finger axis's side line, back (down) or palm (up) towards the eyes.
        fw, t = level(d), math.radians(tilt)
        n = add(mul(UP, math.cos(t)), mul(fw, -math.sin(t)))      # up, leaning back towards the eyes
        b = n if facing == "down" else mul(n, -1.0)              # palm up: the palm is the side that leans in
        f = perp(fw, b)
    elif facing == "side":                      # palm in, fingers forward, thumb up
        f, b = (0.0, 0.0, -1.0), (1.0, 0.0, 0.0)        # straight ahead, not along d: fists forward, as in a punch
    elif facing == "side_up":                   # palms face each other, fingers up
        f = UP
        if tilt:
            t = math.radians(tilt)
            f = add(mul(UP, math.cos(t)), mul(level(d), math.sin(t)))
        b = perp((1.0, 0.0, 0.0), f, (1.0, 0.0, 0.0))
    elif facing == "hang":                      # palm to the leg, fingers down
        f = (0.0, -1.0, 0.0)
        b = (1.0, 0.0, 0.0)
    else:
        raise ValueError("unknown facing " + repr(facing))
    if facing in ARM_FACINGS:
        # The wish above (palm normal -b, fingers f) as a real arm holds it (Trolli, Dec 19: fingers pointing outwards
        # at half an arm, a right hand rolled past what a forearm turns): anatomy.natural keeps forearm roll, wrist bend
        # and deviation inside comfortable limits and gets the palm as close to the wish as that allows.
        pref = f if facing in ("palm", "back", "hang") else (0.0, 0.0, -1.0)
        got = _natural(facing, tuple(round(v, 4) for v in pos), tuple(round(v, 6) for v in mul(b, -1.0)),
                       tuple(round(v, 6) for v in pref))
        if got:
            f, b = got
    # columns: x_h = f x b (the thumb is -x_h), y_h = b (the back), z_h = -f
    return quat_from_mat(mat_from_cols(cross(f, b), b, mul(f, -1.0)))


ARM_FACINGS = ("palm", "back", "down", "up", "side", "hang")
FINGER_PREF_W = dict(palm=0.3, back=0.3, down=0.15, up=0.15, side=0.3, hang=0.5)


@functools.lru_cache(maxsize=4096)
def _natural(facing, pos, palm_n, pref):
    import anatomy
    return anatomy.natural(pos, palm_n, pref, FINGER_PREF_W[facing])


def palm_normal(q):
    """Where the palm faces (-Y of the hand frame), in the anchor frame."""
    return rotate(q, (0.0, -1.0, 0.0))


def fingers_dir(q):
    return rotate(q, (0.0, 0.0, -1.0))


def thumb_dir(q):
    return rotate(q, (-1.0, 0.0, 0.0))


# --------------------------------------------------------------------------------------------------------------
# words -> (shape, facing) per hand
# --------------------------------------------------------------------------------------------------------------
FALLBACK_FACING = {"cameras": "palm", "away": "back", "sideways": "side", "down": "down", "in": "hang"}
SENT = re.compile(r"(?<=[.!?])\s+")
SCOPE = re.compile(r"(right|left|both) hands?\.?$")
LEAD = re.compile(r"(right|left|both) hands?,\s*")        # "Right hand, tap ...": that sentence only
TAP = re.compile(r"\btap|\btapping")
# a tap is a movement, not a held shape: the pinch lasts while the steps say tap, then the hand is open again unless a
# shape is named ("Palms down. Raise both hands" after the taps: flat hands, Trolli's lap feedback Dec 17)
# the last hit in a sentence wins; (pattern, value)
SHAPE_WORDS = ((r"\bfists?\b", "fist"), (r"pinch|tap thumb|thumb and index|tap your fingers|keep tapping", "pinch"),
               (r"\bpoint\b", "point"),
               (r"thumbs? up", "thumb_up"), (r"middle fingers?", "middle"), (r"open your hands?|open hands?|let go", "open"),
               (r"relaxed|fingers loose", "relaxed"))
FACING_WORDS = ((r"palms? (?:still )?(?:facing|towards?|to) you\b", "palm"), (r"palms? forward", "back"),
                (r"backs?(?: of your hands?)? (?:still )?(?:facing|towards?|to) you\b", "back"),
                (r"palms? down|backs? up", "down"), (r"palms? up", "up"), (r"palms? (?:facing|to|towards?) your legs|\bhang\b|\bhanging\b", "hang"),
                (r"fists? forward", "side"), (r"palms? (?:pressed )?together|palms? facing each other", "side_up"))
# after the lap or hips the hands go back to where the take had them (the take's own facing); "Palms up" on the
# thighs is said for the lap only
RESET_WORDS = re.compile(r"back to the cent(?:er|re)|straight up|up into the middle", re.I)
RESET_AFTER_LAP = True


def _last(table, low):
    hit = [(m.start(), v) for rx, v in table for m in re.finditer(rx, low)]
    return max(hit)[1] if hit else None


LET_GO = re.compile(r"^(and )?let go\b")


def words_to_hands(said, hands=None):
    """{"left": (shape, facing), "right": (...)} from the words said so far: the take's text, then each spoken step.
    The last named shape and the last named facing win; a sentence "Right hand." / "Left hand." scopes the rest of that
    text to that hand ("Both hands." back to both). Without a facing word, the take's `hands` value decides."""
    hands = hands or {}
    shape = {s: "open" for s in SIDES}
    facing = {s: FALLBACK_FACING.get(hands.get(s), "palm") for s in SIDES}
    base = dict(facing)
    tapping = {s: False for s in SIDES}
    for k, text in enumerate(said or ()):
        scope, named = SIDES, False
        shaped = set()
        for sent in SENT.split((text or "").strip()):
            low = sent.lower().strip()
            m = SCOPE.match(low)
            if m:
                scope = SIDES if m.group(1) == "both" else (m.group(1),)
                continue
            here = scope
            m = LEAD.match(low)
            if m:
                here = SIDES if m.group(1) == "both" else (m.group(1),)
            sh, fc = _last(SHAPE_WORDS, low), _last(FACING_WORDS, low)
            if sh == "open" and LET_GO.match(low):
                # "Pinch thumb and index finger. Let go." in one step: the ghost shows the pinch (the thing to do), and
                # the next step starts open, like a tap (Trolli, Dec 20: group 14 never showed the pinch)
                for s in here:
                    if s in shaped and shape[s] == "pinch":
                        tapping[s] = True
                here = tuple(s for s in here if not (s in shaped and shape[s] == "pinch"))
                if not here:
                    continue
            for s in here:
                if sh:
                    shaped.add(s)
                    tapping[s] = sh == "pinch" and bool(TAP.search(low))
            for s in here:
                if sh:
                    shape[s] = sh
                if fc:
                    facing[s] = fc
                if sh == "thumb_up" and not fc:
                    facing[s] = "side"          # a thumb up has to point up
                if fc is None and RESET_AFTER_LAP and RESET_WORDS.search(low):
                    facing[s] = base[s]
            named = named or bool(fc)
        for s in SIDES:
            if tapping[s] and s not in shaped:
                shape[s], tapping[s] = "open", False
        if k == 0:
            base = dict(facing)
    return {s: (shape[s], facing[s]) for s in SIDES}


def earlier_words(shot):
    """Everything said in the take's earlier pieces (their instructions and spoken steps), oldest first: a piece that
    continues a take starts with only "Next part", and the brief's rule is "keep each hand shape until I name a new
    one", so fists stay fists into the next piece (review, Dec 17)."""
    import record_shots as rs
    for parts in rs.PARTS.values():
        if shot in parts:
            out = []
            for pid in parts[:parts.index(shot)]:
                sh = next((x for x in rs.SHOTS if x["id"] == pid), None)
                if sh:
                    out += [sh.get("text") or ""] + [x[1] for x in (sh.get("script") or ()) if x[0] == "say"]
            return out
    return []


def said_of(st):
    """What was said in this take so far (the same as App.said)."""
    out = earlier_words(st.get("shot")) + [st.get("instruction") or ""]
    cues, cue = st.get("cues") or [], st.get("cue")
    if st.get("phase") == "recording" and cue is not None:
        out += cues[:cue + 1]
    elif st.get("phase") in ("saving", "recorded", "kept"):
        out += cues
    return out


# --------------------------------------------------------------------------------------------------------------
# goals
# --------------------------------------------------------------------------------------------------------------
class Goal(collections.namedtuple("Goal", "shape frame pos rot")):
    """shape name, anchor frame 'v' | 'b', the WRIST's position and the rotation (w, x, y, z), left already mirrored."""
    def line(self, side, glide, via=None):
        """The panel line; `via` (a Goal in the same frame): the glide curves through it at its middle."""
        out = ("ghost %s %g %s %s " % ("L" if side == "left" else "R", glide, self.shape, self.frame)
               + " ".join(f"{v:.4f}" for v in self.pos) + " " + " ".join(f"{v:.5f}" for v in self.rot))
        if via is not None and glide > 0:
            out += " via " + " ".join(f"{v:.4f}" for v in via.pos) + " " + " ".join(f"{v:.5f}" for v in via.rot)
        return out

    def key(self):
        return (self.shape, self.frame, tuple(round(v, 4) for v in self.pos), tuple(round(v, 4) for v in self.rot))


def goal_right(shape, facing, frame, palm_pos, tilt=0.0, posture="sitting"):
    """A right hand with its palm joint on `palm_pos`: the goal (wrist = palm_pos - R * PALM)."""
    if facing in ("down", "up") and not tilt:
        tilt = MAP["flat_tilt"] if frame == "v" else 0.0          # on the thighs the hands lie flat
    q = orient(facing, palm_pos, tilt, posture)
    return Goal(shape, frame, sub(palm_pos, rotate(q, PALM)), q)


def mirrored(g):
    return Goal(g.shape, g.frame, mirror_pos(g.pos), mirror_rot(g.rot))


def within_reach(pos, shoulder=SHOULDER, reach=None):
    """A right hand's palm position pulled in along the line of sight until the right arm can reach it (the table's
    stretched arms at the top edge are 0.79 m from the shoulder: more than an arm). Azimuth and elevation stay."""
    reach = REACH_M if reach is None else reach
    if dist(pos, shoulder) <= reach:
        return pos
    u = unit(pos)
    b = dot(u, shoulder)
    return mul(u, b + math.sqrt(b * b - dot(shoulder, shoulder) + reach * reach))


def palm_place(side, target, posture="sitting"):
    """(frame, palm position) of a hand for its dot target, in the anchor frame (the left hand: the right hand's rule
    at the mirrored target, mirrored back), pulled in to arm's reach."""
    t = list(target)
    if side == "left":
        t[0] = 1.0 - t[0]
    frame, pos = place(t, posture)
    pos = within_reach(pos)
    return frame, (mirror_pos(pos) if side == "left" else pos)


def palm_places(targets, posture="sitting"):
    """{side: (frame, palm)} for all dot targets. Two uncrossed hands in the view are kept at least MAP min_gap apart
    (close to the face the angles put them 11 cm apart: the ghosts overlapped, picture review Dec 17), like the
    card pushes its dots apart. Crossed hands (left hand right of the right) are left as they are."""
    out = {s: palm_place(s, t, posture) for s, t in targets.items()}
    if len(out) == 2 and out["left"][0] == out["right"][0] == "v":
        (_, l), (_, r) = out["left"], out["right"]
        gap = r[0] - l[0]
        if 0.0 <= gap < MAP["min_gap"]:
            push = (MAP["min_gap"] - gap) / 2
            out = {"left": ("v", (l[0] - push, l[1], l[2])), "right": ("v", (r[0] + push, r[1], r[2]))}
    return out


def goal_at(side, shape, facing, target, posture="sitting", palm=None):
    """The goal for a dot target (`palm`: its (frame, palm) from palm_places, if already worked out)."""
    frame, pos = palm or palm_place(side, target, posture)
    if facing == "hang" and float(target[1]) < MAP["hang_y"]:
        facing = "side"           # lifted from hanging (belly height): palm in, fingers forward, not fingers down
    return goal_side(side, shape, facing, frame, pos, posture=posture)


# Holds without dots (group 11): only where the picture is simple. Palms are 3 cm apart in a palm-to-palm contact
# (the palm joint sits mid-thickness), a clap is shown open, 12 cm apart.
HOLD_PHASES = ("ready", "asking", "waiting", "countdown", "recording", "again")
COVER_M = 0.03                            # palm joint to palm joint when one hand lies on the other
HOLD_CENTER = place((0.5, 0.5))[1]        # the view box's centre at size 1 (sitting; standing: hold_center())


def hold_center(posture="sitting"):
    return place((0.5, 0.5), posture)[1]


def goal_world(side, shape, frame, palm_pos, fingers, back):
    """A hand's goal from its palm place and its fingers' and back's directions, all in the anchor frame."""
    if side == "left":
        return mirrored(goal_world("right", shape, frame, mirror_pos(palm_pos), mirror_pos(fingers), mirror_pos(back)))
    b = unit(back)
    f = perp(fingers, b)
    q = quat_from_mat(mat_from_cols(cross(f, b), b, mul(f, -1.0)))
    return Goal(shape, frame, sub(palm_pos, rotate(q, PALM)), q)


def goal_side(side, shape, facing, frame, palm_pos, tilt=0.0, posture="sitting"):
    """A hand's goal with its palm joint on `palm_pos` (the hand's own place): the left hand is the right hand at the
    mirrored place, mirrored back."""
    if side == "left":
        return mirrored(goal_right(shape, facing, frame, mirror_pos(palm_pos), tilt, posture))
    return goal_right(shape, facing, frame, palm_pos, tilt, posture)


def hold_goals(shot, posture="sitting"):
    """{side: Goal} for a take with no dots, or {} (the card keeps the picture)."""
    c = hold_center(posture)
    if shot in ("both_pray", "both_clap"):
        half, tilt = (0.0155, 20.0) if shot == "both_pray" else (0.06, 30.0)
        return {"right": goal_side("right", "open", "side_up", "v", add(c, (half, 0.0, 0.0)), tilt, posture),
                "left": goal_side("left", "open", "side_up", "v", add(c, (-half, 0.0, 0.0)), tilt, posture)}
    if shot in ("both_cover_left", "both_cover_right"):
        # the under hand's palm faces you as far as its arm allows; the over hand lies on it, COVER_M nearer you, its
        # palm turned onto the under palm as far as ITS arm allows (fingers wherever that puts them: with both sets of
        # fingers up the over forearm would have to roll ~110 deg, anatomy pass Dec 19)
        under, over = ("left", "right") if shot == "both_cover_left" else ("right", "left")
        gu = goal_side(under, "open", "palm", "v", c, posture=posture)
        n = palm_normal(gu.rot)                      # the under palm faces this way (anchor frame)
        pos = add(c, mul(n, COVER_M))
        want_n, pref = mul(n, -1.0), fingers_dir(gu.rot)
        if over == "left":
            pos_r, want_r, pref_r = mirror_pos(pos), mirror_pos(want_n), mirror_pos(pref)
        else:
            pos_r, want_r, pref_r = pos, want_n, pref
        import anatomy
        got = anatomy.natural(pos_r, want_r, pref_r, 0.1)
        f, b = got if got else (pref_r, mul(want_r, -1.0))
        g = goal_world("right", "open", "v", pos_r, f, b)
        return {under: gu, over: mirrored(g) if over == "left" else g}   # towards you, palm on palm
    return {}


DEPTH_WORDS = ((re.compile(r"forward on your thighs|away from your body"), "forward"),
               (re.compile(r"close to your body|back towards your hips"), "close"))
# steps that leave the hands where they are on the thighs (a slide forward or back stays until a new place is named)
STAY = re.compile(r"(?:hold still|hands stay on your thighs|turn both palms (?:up|down)|palms? (?:up|down)|keep tapping|"
                  r"make fists|(?:(?:right|left|both) hands?,? )?tap .*)\.?$")


def lap_depth(said):
    """Forward (+) or back (-) on the thighs in m, from the last step that slid the hands and every step since that
    left them in place."""
    for text in reversed(list(said or ())):
        low = (text or "").lower().strip()
        for rx, what in DEPTH_WORDS:
            if rx.search(low):
                return MAP["lap_depth"][what]
        if not all(STAY.match(x.strip()) for x in SENT.split(low) if x.strip()):
            return 0.0
    return 0.0


def slide_room(palm, side, d):
    """How far (m) a palm on the thighs slides forward for a wish of `d` (+ forward): back slides as wished, forward
    ones stop where the elbow would have to lock (LAP_REACH_M from the shoulder; Dec 19 anatomy review)."""
    if d <= 0:
        return d
    sh = SHOULDER if side == "right" else mirror_pos(SHOULDER)
    rel = sub(palm, sh)
    lat2 = rel[0] * rel[0] + rel[1] * rel[1]
    if lat2 >= LAP_REACH_M * LAP_REACH_M:
        return 0.0
    zmax = math.sqrt(LAP_REACH_M * LAP_REACH_M - lat2)    # the furthest forward (-z) the palm may be
    return max(0.0, min(d, zmax + rel[2]))


def crossed(targets):
    """'left' or 'right': the hand that is higher (and so further out) when the two cross in the view; else None."""
    if not targets or "left" not in targets or "right" not in targets:
        return None
    (lx, ly), (rx, ry) = [(float(targets[s][0]), float(targets[s][1])) for s in SIDES]
    lo, hi = MAP["view_y"]
    if not (lo <= ly < hi and lo <= ry < hi) or lx <= rx:
        return None
    return "left" if ly < ry else "right"


# Crossed hands can't share a depth: the forearms are in the way. The higher hand is further out, the lower one closer
# to the body (Trolli, Dec 19: "if I have my right hand higher, the right hand has to be further outwards"; forearm
# thickness ~8-10 cm, an estimate).
CROSS_DEPTH_M = 0.08


# Where a stretch is a choice (a crossing's top hand, a slide on the thighs) the arm keeps its elbow bent: the palm stays
# within this of the shoulder (the Dec 19 anatomy review found crossing wrists 0.54 m out, elbow locked, on an arm of
# 0.56 m).
EASY_REACH_M = 0.52
LAP_REACH_M = 0.56   # sliding forward on the thighs: the arm may straighten more (hands towards the knees), not lock

# The arm above is a generic one (ANSUR II women's medians, stature ~1.63 m). A longer arm reaches further: Trolli,
# Dec 20, kept his arms stretched further out than the ghost when crossing them. set_arm_scale() scales every reach
# cap and the anatomy arm together (stature / 1.63 is a fair guess: segment lengths scale with stature, an estimate).
ARM_SCALE_RANGE = (0.85, 1.20)
ARM_REF_STATURE_M = 1.63
_ARM_BASE = dict(REACH_M=REACH_M, EASY_REACH_M=EASY_REACH_M, LAP_REACH_M=LAP_REACH_M)
arm_scale = 1.0


def set_arm_scale(k):
    """Scale the arm (reach caps here, segment lengths in anatomy.py) by k (clamped to ARM_SCALE_RANGE); returns the
    scale used. 1.0 = the generic arm."""
    global REACH_M, EASY_REACH_M, LAP_REACH_M, arm_scale
    import anatomy
    k = max(ARM_SCALE_RANGE[0], min(ARM_SCALE_RANGE[1], float(k)))
    if k == arm_scale:
        return k
    arm_scale = k
    REACH_M, EASY_REACH_M, LAP_REACH_M = (_ARM_BASE[n] * k for n in ("REACH_M", "EASY_REACH_M", "LAP_REACH_M"))
    anatomy.scale_arm(k)
    _natural.cache_clear()
    return k


def arm_scale_for_height(height_m):
    """The arm scale for a person's height in metres (None or nonsense: the generic arm)."""
    try:
        h = float(height_m)
    except (TypeError, ValueError):
        return 1.0
    return 1.0 if not 1.2 <= h <= 2.2 else max(ARM_SCALE_RANGE[0], min(ARM_SCALE_RANGE[1], h / ARM_REF_STATURE_M))


def _reach(palm, side, reach=None):
    reach = REACH_M if reach is None else reach
    if side == "right":
        return within_reach(palm, reach=reach)
    return mirror_pos(within_reach(mirror_pos(palm), reach=reach))


CROSS_STRETCH_DEPTH_M = 0.06   # stretched arms cross near the wrists: the forearms are thinner there
CROSS_STRETCH_X = 0.03         # stretched and crossed, each hand at most this far (view widths) past the middle


def stretched(targets):
    return any(len(t) > 2 and float(t[2]) < 1.0 for t in targets.values())


def cross_targets(targets):
    """Crossed with the arms stretched, the wrists cross just past the middle: a hand reaching far across the body
    can't also reach far forward (Trolli, Dec 20: the stretched crossed ghost hands sat too close to the face). The
    same targets otherwise."""
    if not stretched(targets):
        return targets
    out = {}
    for s, t in targets.items():
        t = list(t)
        d = float(t[0]) - 0.5
        t[0] = 0.5 + math.copysign(min(abs(d), CROSS_STRETCH_X), d)
        out[s] = t
    return out


def cross_push(targets, posture, top):
    """{side: metres along the line of sight}.
    Bent arms (crossed at the forearms, about at eye height): the top (higher) hand is CROSS_DEPTH_M further out than
    the other (Trolli, Dec 19), the top hand kept within EASY_REACH_M.
    Stretched arms (dots smaller than 1): the wrists cross below the eyes and the higher hand lies ON the lower one, so
    from the eyes the higher hand is in FRONT: CROSS_STRETCH_DEPTH_M nearer than the other, which stays as far out as
    its arm reaches (Trolli, Dec 20: with the right hand higher, the ghost's right hand was behind the left one)."""
    places = palm_places(targets, posture)
    other = "left" if top == "right" else "right"
    if stretched(targets):
        p = places[other][1]
        out = norm(_reach(add(p, mul(unit(p), CROSS_STRETCH_DEPTH_M / 2)), other, REACH_M)) - norm(p)
        return {other: out, top: (norm(p) + out - CROSS_STRETCH_DEPTH_M) - norm(places[top][1])}
    palm = places[top][1]
    out = norm(_reach(add(palm, mul(unit(palm), CROSS_DEPTH_M / 2)), top, EASY_REACH_M)) - norm(palm)   # may be < 0
    # the other hand: CROSS_DEPTH_M nearer than where the top hand ends up (both may start at different depths: a
    # reach cap pulls a far-across hand in more)
    return {top: out, other: (norm(palm) + out - CROSS_DEPTH_M) - norm(places[other][1])}


def _goal_one(state, side, posture, said, shift=(0.0, 0.0, 0.0)):
    targets = state["targets"]
    shape, facing = words_to_hands(said, state.get("hands"))[side]
    frame, palm = palm_places(targets, posture)[side]
    y = float(targets[side][1])
    if frame == "b" and posture != "standing" and MAP["lap_y"] <= y < MAP["hang_y"]:
        palm = add(palm, (0.0, 0.0, -slide_room(palm, side, lap_depth(said))))   # the dots can't show it
    top = crossed(targets)
    if top:
        tc = cross_targets(targets)
        if tc is not targets:
            frame, palm = palm_places(tc, posture)[side]
        palm = add(palm, mul(unit(palm), cross_push(tc, posture, top)[side]))
    palm = _reach(add(palm, shift), side, max(REACH_M, dist(palm, SHOULDER if side == "right" else mirror_pos(SHOULDER))))
    return goal_at(side, shape, facing, targets[side], posture, (frame, palm))


# Two ghost hands never pass through each other (Trolli, Dec 20: with the backs facing him the thumbs clipped into
# each other; standing, hands brought "in" to the middle touched at the thumb tips; in front of the hips they lay on
# top of each other). Joints closer than this are moved apart: sideways when uncrossed, in depth when crossed.
HAND_CLEAR_M = 0.035
CLEAR_STEP_M = 0.01


def hands_gap(goals):
    """The smallest distance between a joint of the left ghost and a joint of the right one (m)."""
    a, b = world_joints(goals["left"], "left"), world_joints(goals["right"], "right")
    return min(dist(p, q) for p in a for q in b)


def goal_pair(state, posture="sitting", said=None, separate=True):
    """{side: Goal} for every hand with a dot target, moved apart until they don't touch (HAND_CLEAR_M)."""
    targets = state.get("targets") or {}
    said = said if said is not None else state.get("said") or said_of(state)
    out = {s: _goal_one(state, s, posture, said) for s in SIDES if s in targets}
    if not separate or len(out) < 2 or out["left"].frame != out["right"].frame:
        return out
    top = crossed(targets)
    shift = {s: (0.0, 0.0, 0.0) for s in SIDES}
    for _ in range(12):
        if hands_gap(out) >= HAND_CLEAR_M:
            break
        if top:     # crossed: the nearer hand nearer, the farther one farther
            pl, pr = palm_of(out["left"], "left"), palm_of(out["right"], "right")
            near = "left" if norm(pl) < norm(pr) else "right"
            for s, p in (("left", pl), ("right", pr)):
                shift[s] = add(shift[s], mul(unit(p), -CLEAR_STEP_M / 2 if s == near else CLEAR_STEP_M / 2))
        else:       # side by side: each hand out to its own side
            shift["left"] = add(shift["left"], (-CLEAR_STEP_M / 2, 0.0, 0.0))
            shift["right"] = add(shift["right"], (CLEAR_STEP_M / 2, 0.0, 0.0))
        out = {s: _goal_one(state, s, posture, said, shift[s]) for s in SIDES}
    return out


def goal_for(state, side, posture="sitting", said=None):
    """The goal of one hand for the effective card state (what the dots are drawn from), or None = hidden."""
    targets = state.get("targets") or {}
    if side in targets:
        return goal_pair(state, posture, said).get(side)
    if (not targets and state.get("hands") and state.get("shot") in HOLD_SHOTS and state.get("phase") in HOLD_PHASES
            and not state.get("alert")):
        return hold_goals(state["shot"], posture).get(side)
    return None


HOLD_SHOTS = ("both_pray", "both_clap", "both_cover_left", "both_cover_right")


def palm_of(goal, side):
    """Where a goal's palm joint is (anchor frame)."""
    if side in ("left", 0):
        return mirror_pos(palm_of(mirrored(goal), "right"))
    return add(goal.pos, rotate(goal.rot, PALM))


def _via_at(palm, rot, g, side):
    """A via Goal with its palm at `palm` and rotation `rot` (side's own, as goals carry it)."""
    if side in ("left", 0):
        return mirrored(_via_at(mirror_pos(palm), mirror_rot(rot), mirrored(g), "right"))
    return Goal(g.shape, g.frame, sub(palm, rotate(rot, PALM)), rot)


CROSS_SWEEP_M = (0.10, 0.07)   # crossing or uncrossing: the top hand bows this far out, the other this far in


def far_side(goals):
    """Of two crossed hands, the one further from the eyes (None unless both are there)."""
    if not goals or not goals.get("left") or not goals.get("right"):
        return None
    return "left" if norm(palm_of(goals["left"], "left")) > norm(palm_of(goals["right"], "right")) else "right"


def move_via(prev, g, side, top_before, top_now, far=None):
    """The via pose for a glide from `prev` to `g`, or None for a straight one.
    - The hands cross or uncross: the hand that is further out when crossed (`far`; bent arms: the top hand, stretched
      arms: the lower one) sweeps out and across in one arc, the other in and across, so they pass each other instead
      of through each other (Trolli, Dec 19 and 20).
    - Otherwise, when the straight glide would turn the wrist past what it can do halfway: through a reachable pose."""
    import anatomy
    p1, p2 = palm_of(prev, side), palm_of(g, side)
    mid = mul(add(p1, p2), 0.5)
    rot = anatomy.slerp(prev.rot, g.rot, 0.5)
    if (top_before or top_now) and top_before != top_now:
        out, inn = CROSS_SWEEP_M
        top = far or top_now or top_before
        sh = SHOULDER if side not in ("left", 0) else mirror_pos(SHOULDER)
        lim = min(REACH_M, max(EASY_REACH_M, dist(p1, sh), dist(p2, sh)))     # never in closer than the ends are
        return _via_at(_reach(add(mid, mul(unit(mid), out if side == top else -inn)), side, lim), rot, g, side)
    if anatomy.move_check(prev, g, side)["ok"]:
        return None
    r = rot if side not in ("left", 0) else mirror_rot(rot)
    m = mid if side not in ("left", 0) else mirror_pos(mid)
    got = anatomy.natural(m, palm_normal(r), fingers_dir(r), 0.5)
    if not got:
        return None
    f, b = got
    q = quat_from_mat(mat_from_cols(cross(f, b), b, mul(f, -1.0)))
    via = _via_at(mid, q if side not in ("left", 0) else mirror_rot(q), g, side)
    return via if anatomy.move_check(prev, g, side, via)["hard"] < anatomy.move_check(prev, g, side)["hard"] else None


def world_joints(goal, side, shapes=None):
    """The 26 joints of a goal in the anchor frame, as the sender computes them (left: the shape mirrored in x)."""
    shapes = shapes or SHAPES
    out = []
    for p in shapes[goal.shape]:
        if side in ("left", 0):
            p = mirror_pos(p)
        out.append(add(goal.pos, rotate(goal.rot, p)))
    return out


# --------------------------------------------------------------------------------------------------------------
# camera projection (live position check, Dec 18): where a ghost hand shows in a camera picture
# --------------------------------------------------------------------------------------------------------------
# The same math as UmeFrame's src/common/frame_calibration.cpp + camera_model.h (KB4 fisheye), checked against it in
# test_ghost.Projection. Head frame = OpenXR (x right, y up, -z forward) = the ghost's anchor frame when the head is
# where the anchor was placed. Camera frame: x right, y down, z forward (OpenCV); pixel centres are integers.
def _mat_mul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def _mat_vec(m, p):
    return tuple(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] for i in range(3))


def _mat_t(m):
    return tuple(tuple(m[j][i] for j in range(3)) for i in range(3))


def _pose_from_axes(e, scale):
    """(R, t) of a child frame in its parent from Valve's plus_x / plus_z / position (frame_calibration.cpp)."""
    x = unit(tuple(float(v) for v in e["plus_x"]), (1.0, 0.0, 0.0))
    pz = tuple(float(v) for v in e["plus_z"])
    z = unit(sub(pz, mul(x, dot(x, pz))), (0.0, 0.0, 1.0))
    y = cross(z, x)
    return mat_from_cols(x, y, z), mul(tuple(float(v) for v in e["position"]), scale)


def _compose(a, b):
    """a * b for (R, t) poses."""
    return _mat_mul(a[0], b[0]), add(_mat_vec(a[0], b[1]), a[1])


def _inverse(a):
    rt = _mat_t(a[0])
    return rt, mul(_mat_vec(rt, a[1]), -1.0)


def load_calibration(xrservice_json, device_config=None):
    """{camera name: dict(width, height, kb=(fx, fy, cx, cy, k1..k4), head_from_camera=(R, t))} from a session's
    xrservice.json copy. Head placement as the tracker does it: the headset's cv config.json (cv.cad_from_cal and head,
    meters) when given or found under ~/.config/openvr/config/cv/<serial>/, else the file's own CAD block (mm)."""
    with open(xrservice_json) as f:
        root = json.load(f)
    cams = root.get("cameras") or []
    if not cams:
        raise ValueError(xrservice_json + ": no cameras")
    cad_from_cal = cad_from_head = None
    serial = ((root.get("metadata") or {}).get("device_serial") or "")
    if device_config is None and serial:
        device_config = os.path.expanduser(f"~/.config/openvr/config/cv/{serial.lower()}/config.json")
    try:
        with open(device_config) as f:
            cfg = json.load(f)
        cad_from_cal = _pose_from_axes(cfg["cv"]["cad_from_cal"], 1.0)
        cad_from_head = _pose_from_axes(cfg["head"], 1.0)
    except (OSError, TypeError, KeyError, ValueError):
        cad_from_cal = cad_from_head = None
    if cad_from_cal is None:
        cad = root["cad"]
        cad_from_cal = _pose_from_axes(cad["cameras"][0], 0.001)
        cad_from_head = _pose_from_axes(cad["__head"], 0.001)
    head_from_cal = _compose(_inverse(cad_from_head), cad_from_cal)
    out = {}
    for i, c in enumerate(cams):
        kb = next((k for k in c.get("intrinsics") or () if k.get("cameraModel") == "kb"), None)
        if not kb:
            raise ValueError(f"{xrservice_json}: camera {c.get('sourceCamera')} has no kb intrinsics")
        out[c.get("sourceCamera") or f"cam{i}"] = dict(
            width=int(c["width"]), height=int(c["height"]),
            kb=tuple(float(kb[k]) for k in ("fx", "fy", "cx", "cy", "k1", "k2", "k3", "k4")),
            head_from_camera=_compose(head_from_cal, _pose_from_axes(c["extrinsics"], 0.001)))
    return out


def kb4_project(kb, p):
    """(u, v) of a camera-frame point, or None (more than ~100 deg off the axis), as camera_model.h KB4::project."""
    fx, fy, cx, cy, k1, k2, k3, k4 = kb
    x, y, z = p
    r = math.sqrt(x * x + y * y)
    th = math.atan2(r, z)
    if th > 1.75:
        return None
    t2 = th * th
    d = th * (1 + t2 * (k1 + t2 * (k2 + t2 * (k3 + t2 * k4))))
    s = d / r if r > 1e-12 else 1.0 / (z if z > 0 else 1e-12)
    return fx * x * s + cx, fy * y * s + cy


def project_point(p_head, calib, cam, inside=True):
    """Pixel (u, v) of a head-frame point in camera `cam`, or None: behind the lens or (inside=True) off the picture."""
    c = calib.get(cam)
    if not c:
        return None
    rt, t = _inverse(c["head_from_camera"])
    uv = kb4_project(c["kb"], add(_mat_vec(rt, p_head), t))
    if uv is None or (inside and not (-0.5 <= uv[0] < c["width"] - 0.5 and -0.5 <= uv[1] < c["height"] - 0.5)):
        return None
    return uv


def head_point(p, frame, head=None):
    """A point of the ghost's anchor frame `frame` ('v' = yaw + pitch, 'b' = yaw only) in the head frame now.
    `head`: dict(level_from_head=quat, level_from_v=quat, head_pos=(x, y, z) in the level frame); all identity by
    default = the head is where the anchor was placed and looks level. The panel holds the real ones."""
    head = head or {}
    p_level = rotate(head["level_from_v"], p) if frame == "v" and head.get("level_from_v") else p
    p_level = sub(p_level, head.get("head_pos") or (0.0, 0.0, 0.0))
    q = head.get("level_from_head")
    return rotate((q[0], -q[1], -q[2], -q[3]), p_level) if q else p_level


def project(goal_or_side, st, calib, cam, posture="sitting", head=None, said=None):
    """Where a ghost hand shows in camera `cam` (a name in the session's xrservice.json, e.g. slam_left, upper_right):
    (u, v) in pixels or None (no ghost for that hand now, behind the camera or off its picture). The hand's point is
    the mean of its 26 joints (a finder box's centre is the whole hand, not the palm). `goal_or_side`: a Goal with
    side=... given as (goal, side), or "left" / "right" to take the goal the card state `st` gives."""
    if isinstance(goal_or_side, str):
        side, goal = goal_or_side, goal_for(st, goal_or_side, posture, said)
    else:
        goal, side = goal_or_side
    if goal is None:
        return None
    j = world_joints(goal, side)
    mean = tuple(sum(p[i] for p in j) / len(j) for i in range(3))
    return project_point(head_point(mean, goal.frame, head), calib, cam)


# --------------------------------------------------------------------------------------------------------------
# the sender's side in the app
# --------------------------------------------------------------------------------------------------------------
class Ghost:
    """Tells the panel where the hands go. update() is called with the same effective card state the dots use and
    sends a line only when a hand's goal changed (appearing: glide 0, hiding: at once)."""

    def __init__(self, send, posture_fn=lambda: "sitting"):
        self.send, self.posture = send, posture_fn
        self.active = False
        self.last = {}
        self.lines = 0          # hand lines sent since on(): the app logs it (Dec 18: the journal said nothing)
        self.goals, self.top = {}, None   # the last goal per hand and which hand was on top: for curved moves
        # on/off/recenter come from the run thread, update() from the card (run thread and dashboard events): one lock,
        # so no hand line can follow "ghost off" (review, Dec 17)
        self.lock = threading.Lock()

    def on(self):
        with self.lock:
            self.last, self.goals, self.top = {}, {}, None
            self.active = True
            self.lines = 0
            self.send("ghost on")

    def off(self):
        with self.lock:
            if self.active:
                self.send("ghost off")
            self.active, self.last, self.goals = False, {}, {}

    def recenter(self):
        with self.lock:
            if self.active:
                self.send("ghost-recenter")

    def update(self, st, now=None, said=None):
        with self.lock:
            if not self.active:
                return
            try:
                self._update(st, said)
            except Exception as e:      # a guide is never worth a recording: hide it, say why, go on without it
                print(f"ghost: {type(e).__name__}: {e}; guide hands off for this run", file=sys.stderr, flush=True)
                self.send("ghost off")
                self.active, self.last, self.goals = False, {}, {}

    def _update(self, st, said):
        if st.get("move"):          # a fast-movement step: both hands loop (moves.py), the panel keeps them going
            import moves
            posture, tempo = self.posture(), st.get("move_tempo", 1.0)
            loops = moves.paths(st["move"], posture, tempo)
            for side in SIDES:
                key = ("move", st["move"], posture, tempo) if side in loops else None
                if key == self.last.get(side):
                    continue
                self.last[side] = key
                self.goals[side] = None     # where a loop is when it ends isn't known here: the next goal glides straight
                if side in loops:
                    self.send(moves.path_line(side, *loops[side]))
                    self.lines += 1
                else:
                    self.send("ghost %s hide" % ("L" if side == "left" else "R"))
            self.top = None
            return
        top = crossed(st.get("targets"))
        now = {s: goal_for(st, s, self.posture(), said) for s in SIDES}
        far = far_side(now if top else self.goals if self.top else None)
        for side in SIDES:
            g = now[side]
            key = g.key() if g else None
            if key == self.last.get(side):
                continue
            had = self.last.get(side) is not None
            self.last[side] = key
            prev = self.goals.get(side)
            self.goals[side] = g
            if g is None:
                self.send("ghost %s hide" % ("L" if side == "left" else "R"))
            else:
                via = move_via(prev, g, side, self.top, top, far) if had and prev is not None else None
                self.send(g.line(side, GLIDE_S if had else 0, via))
                self.lines += 1
        self.top = top


# --------------------------------------------------------------------------------------------------------------
# is the viewer able to show it?
# --------------------------------------------------------------------------------------------------------------
def viewer_path():
    return os.environ.get("FHT_HANDVIEW") or os.path.expanduser("~/.local/share/frame-hand-tracking/bin/fht_handview")


def driver_path():
    return os.environ.get("FHT_DRIVER_TXT") or os.path.expanduser("~/.config/frame-hand-tracking/driver.txt")


def viewer_ok():
    """The patched viewer (patch 0006) draws guide hands whatever the look is; the stock one only when the user's look
    is ghost, solid or capsules (or unset): with `glove` it would draw the guide wrong (zero bones). With `off` the
    driver doesn't run the viewer at all, patched or not (review G6, Dec 18)."""
    model = None
    try:
        with open(driver_path(), encoding="utf-8", errors="replace") as f:     # an odd byte must not stop the app
            for line in f:
                m = re.match(r"\s*hand_model\s*=\s*([A-Za-z_]+)", line)
                if m:
                    model = m.group(1).lower()
    except OSError:
        pass
    if model == "off":
        return False
    try:
        with open(viewer_path(), "rb") as f:
            if b"hand_guide_color" in f.read():
                return True
    except OSError:
        pass
    return model in (None, "ghost", "solid", "capsules")


# --------------------------------------------------------------------------------------------------------------
# the demo (handrec.py ghost-demo -> handrec-panel --ghost-demo) and the storyboard
# --------------------------------------------------------------------------------------------------------------
def demo_script(posture="sitting"):
    """[(t_seconds, panel ghost line)], about 25 s: palms at the centre, the edges, the lap, back, fists, pinch, point."""
    steps = [(0.5, "palm", "open", [0.5, 0.5], 0), (3.5, "palm", "open", [0.5, 0.08], GLIDE_S),
             (6.5, "palm", "open", [0.06, 0.08], GLIDE_S), (8.0, "palm", "open", [0.06, 0.5], GLIDE_S),
             (9.5, "palm", "open", [0.06, 0.92], GLIDE_S), (11.0, "palm", "open", [0.5, 0.92], GLIDE_S),
             (13.0, "palm", "open", [0.5, 1.06], GLIDE_S), (16.0, "palm", "open", [0.5, 0.5], GLIDE_S),
             (18.0, "side", "fist", [0.5, 0.5], GLIDE_S), (20.0, "palm", "pinch", [0.5, 0.5], GLIDE_S),
             (22.0, "palm", "point", [0.5, 0.5], GLIDE_S)]
    out = [(0.0, "ghost on")]
    for t, facing, shape, tg, glide in steps:
        for side in SIDES:
            x = tg[0] if side == "right" else 1.0 - tg[0]
            if tg[0] == 0.5:                          # the centre: each hand to its own half
                x = 0.67 if side == "right" else 0.33
            if tg[0] == 0.06:                         # the edges: each to its own side
                x = 0.94 if side == "right" else 0.06
            g = goal_at(side, shape, facing, [x, tg[1]], posture)
            out.append((t, g.line(side, glide if t > 0.5 else 0)))
    out += [(24.0, "ghost L hide"), (24.0, "ghost R hide"), (25.0, "ghost off")]
    return out


def write_demo(path, posture="sitting"):
    with open(path, "w") as f:
        for t, line in demo_script(posture):
            f.write(f"{t:g} {line}\n")
    return path


def storyboard(path):
    """JSON for umeframe/tests/ghost_storyboard: every take of every group, sitting and standing, a frame per spoken
    step with the dots, the words and the hands' joints in the anchor frame (head level, so frames v and b agree)."""
    import record_shots as rs
    takes = []
    for key, _, _ in rs.GROUPS:
        for posture in ("sitting", "standing"):
            if not rs.group_available(key, posture):
                continue
            for tid in rs.group_takes(key, posture):
                parts = [next(s for s in rs.SHOTS if s["id"] == p) for p in rs.PARTS.get(tid, [tid])]
                frames = []
                for sh in parts:
                    frames += _frames_of(sh, posture)
                takes.append(dict(id=f"g{key}_{tid}_{posture[:3]}", take=tid, group=key, posture=posture, frames=frames))
    with open(path, "w") as f:
        json.dump({"eyes": EYES, "takes": takes}, f)
    return takes


def _frames_of(sh, posture):
    says = [x[1] for x in (sh.get("script") or ()) if x[0] == "say"]
    cues = says
    out = []
    if not says:      # a hold or a no-hands take: one frame
        st = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"], cues=[], targets=None,
                  staged=False)
        out.append(_frame(st, sh["text"], {}, posture))
        return out
    for k, text in enumerate(says):
        tg = sh["targets"][k] if k < len(sh.get("targets") or ()) else {}
        st = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"], cues=cues, cue=k,
                  targets=tg, staged=True)
        out.append(_frame(st, text, tg, posture))
    return out


def _frame(st, text, dots, posture):
    hands = []
    for side in SIDES:
        g = goal_for(st, side, posture)
        if g:
            hands.append(dict(side=0 if side == "left" else 1,
                              joints=[[round(v, 5) for v in p] for p in world_joints(g, side)]))
    # the dots where the card puts them, as 3D points for the renderer's crosses (place() is the ghost's own rule)
    fr = dict(text=text, hands=hands,
              dots=[dict(side="L" if side == "left" else "R", p=[round(v, 5) for v in place(t, posture)[1]])
                    for side, t in (dots or {}).items()])
    for h in hands:       # the same joints under "left"/"right" too, as umeframe/tests/ghost_storyboard.cpp reads them
        fr["left" if h["side"] == 0 else "right"] = h["joints"]
    return fr


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) == 2 and a[0] == "shapes":
        write_shapes(a[1])
        print(f"wrote {len(SHAPE_NAMES)} shapes to {a[1]}")
        return 0
    if len(a) == 2 and a[0] == "storyboard":
        n = len(storyboard(a[1]))
        print(f"wrote {n} takes to {a[1]}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
