"""Can a real arm match a ghost hand? A two-bone arm (shoulder, elbow, wrist) and the wrist's and forearm's ranges of
motion, used by the tests to check every ghost pose and every move between poses (Trolli, Dec 19: fingers pointing
outwards at half an arm, a right hand rolling the impossible way in the lap, crossings at impossible depths).

Frame: the ghost's anchor frame (eyes at the origin, -Z forward, +Y up, +X right; level since Dec 18). Everything is
worked out for a RIGHT arm; a left hand is mirrored first.

Numbers (sources in docs/GHOST-HAND.md, "Anatomy pass"):
- Forearm rotation from thumb-up: pronation and supination 80-90 deg each (AAOS-type normal values, Physio-pedia
  normative table); we allow 85 as the hard limit and 70 as comfortable.
- Wrist flexion / extension 60-80 / 60-70 normal; 40 covers most daily use (Gates et al. 2016, PMC4690598; Ryu et al.
  1991). Hard 60, comfortable 40.
- Radial / ulnar deviation 20 / 30 normal (Physio-pedia; Ryu max used 17 / 40). Hard 20 / 35.
- Segment lengths (estimates near the ANSUR II medians, NATICK/TR-15/007): upper arm 0.31 m, elbow to wrist 0.25 m;
  the palm joint 0.052 m beyond the wrist (the shapes' PALM).
- Elbow swivel (how far the elbow may swing about the shoulder-wrist line): from slightly in front of the body to out
  to the side. -20..+90 deg from "elbow straight down" is an estimate, not a sourced number.
"""
import math

import ghost as gh

UPPER_M, FORE_M = 0.31, 0.25
_BASE = (UPPER_M, FORE_M)


def scale_arm(k):
    """ghost.set_arm_scale(): a longer or shorter arm (segment lengths times k)."""
    global UPPER_M, FORE_M
    UPPER_M, FORE_M = _BASE[0] * k, _BASE[1] * k
SHOULDER = gh.SHOULDER
SWIVEL_DEG = (-20.0, 90.0)
LIMITS = dict(flex=(40.0, 60.0), ext=(40.0, 60.0), radial=(12.0, 20.0), ulnar=(25.0, 35.0), sup=(70.0, 85.0),
              pro=(70.0, 85.0))
DOWN = (0.0, -1.0, 0.0)
ROLL_EXTRA_MAX = 25.0


def _right(goal, side):
    """(wrist, rotation) of the right arm that would hold this goal (a left hand mirrored)."""
    if side in ("left", 0):
        return gh.mirror_pos(goal.pos), gh.mirror_rot(goal.rot)
    return goal.pos, goal.rot


def elbow_at(wrist, swivel_deg, shoulder=SHOULDER):
    """The elbow for a wrist, swung `swivel_deg` about the shoulder-wrist line (0: as low as it goes, + = outwards).
    None if the wrist is out of reach (the arm would be longer than straight)."""
    sw = gh.sub(wrist, shoulder)
    d = gh.norm(sw)
    if d >= UPPER_M + FORE_M or d <= abs(UPPER_M - FORE_M):
        return None
    n = gh.unit(sw)
    a = (UPPER_M * UPPER_M - FORE_M * FORE_M + d * d) / (2 * d)
    r = math.sqrt(max(0.0, UPPER_M * UPPER_M - a * a))
    c = gh.add(shoulder, gh.mul(n, a))
    u = gh.perp(DOWN, n, (1.0, 0.0, 0.0))                       # "down" across the line
    v = gh.cross(n, u)
    if v[0] < 0 or (abs(v[0]) < 1e-9 and v[2] > 0):              # + swivel goes out to the right
        v = gh.mul(v, -1.0)
    s = math.radians(swivel_deg)
    return gh.add(c, gh.add(gh.mul(u, r * math.cos(s)), gh.mul(v, r * math.sin(s))))


def angles(wrist, rot, elbow, shoulder=SHOULDER):
    """Forearm supination (+) / pronation (-) from thumb-up, wrist flexion (+) / extension (-) and radial (+) / ulnar (-)
    deviation, and the elbow's bend, in degrees, for a right arm. The hand is taken apart in the order a real arm
    builds it: the forearm rolls, the wrist bends palmwards or back about the thumb axis, then sideways about the palm
    normal (the same order natural() uses, so the two agree to the degree)."""
    a = gh.unit(gh.sub(wrist, elbow))                             # the forearm, elbow to wrist
    t0 = gh.perp(gh.sub(shoulder, elbow), a, (0.0, 1.0, 0.0))     # thumb-up neutral: towards the upper arm, across a
    lat = gh.cross(a, t0)
    p2 = gh.palm_normal(rot)                                      # the deviation turns about it: it is the flexed palm
    pp = gh.perp(p2, a, gh.mul(lat, -1.0))                        # the rolled palm, before the flexion
    roll = math.degrees(math.atan2(gh.dot(pp, t0), -gh.dot(pp, lat)))
    flex = math.degrees(math.asin(max(-1.0, min(1.0, -gh.dot(p2, a)))))
    rr, tr = math.radians(roll), math.radians(flex)
    t = gh.add(gh.mul(t0, math.cos(rr)), gh.mul(lat, math.sin(rr)))
    f1 = gh.add(gh.mul(a, math.cos(tr)), gh.mul(pp, math.sin(tr)))
    f2 = gh.fingers_dir(rot)
    dev = math.degrees(math.atan2(gh.dot(f2, t), gh.dot(f2, f1)))
    bend = 180.0 - math.degrees(math.acos(max(-1.0, min(1.0, gh.dot(gh.unit(gh.sub(shoulder, elbow)), a)))))
    return dict(flex=flex, dev=dev, roll=roll, bend=bend)


def roll_extra(bend):
    """Degrees of roll the shoulder adds when the elbow is nearly straight (its rotation then turns the hand like the
    forearm does; shoulder internal/external rotation 70/90 normal, Physio-pedia): none from 45 deg of elbow bend,
    up to 25 at a straight arm. An estimate, kept small on purpose (the review of Dec 19 found 50 let locked-elbow
    poses pass)."""
    return ROLL_EXTRA_MAX * max(0.0, min(1.0, (45.0 - bend) / 45.0))


def _excess(ang, which):
    """How far past the limits (comfortable: which=0, hard: 1), in degrees, summed."""
    lim = {k: v[which] for k, v in LIMITS.items()}
    e = 0.0
    e += max(0.0, ang["flex"] - lim["flex"]) + max(0.0, -ang["flex"] - lim["ext"])
    e += max(0.0, ang["dev"] - lim["radial"]) + max(0.0, -ang["dev"] - lim["ulnar"])
    x = roll_extra(ang["bend"])                                   # a nearly straight elbow lets the shoulder roll it
    e += max(0.0, ang["roll"] - lim["sup"] - x) + max(0.0, -ang["roll"] - lim["pro"] - x)
    return e


def check(goal, side, step=5.0, near=None, window=25.0):
    """The best elbow for a goal: dict(ok, comfy, swivel, flex, dev, roll, bend, hard, soft). ok: within the hard
    limits for some elbow; comfy: within the comfortable ones. hard/soft: degrees past them at the best elbow.
    near: only elbows within `window` deg of this swivel (a moving arm can't flip its elbow between two samples)."""
    wrist, rot = _right(goal, side)
    best = None
    lo, hi = SWIVEL_DEG
    if near is not None:
        lo, hi = max(lo, near - window), min(hi, near + window)
    s = lo
    while s <= hi + 1e-9:
        e = elbow_at(wrist, s)
        if e is not None:
            ang = angles(wrist, rot, e)
            key = (_excess(ang, 1), _excess(ang, 0), abs(s - 10.0))
            if best is None or key < best[0]:
                best = (key, s, ang)
        s += step
    if best is None:
        return dict(ok=False, comfy=False, reach=False, swivel=None, hard=999.0, soft=999.0)
    (hard, soft, _), s, ang = best
    return dict(ok=hard == 0.0, comfy=soft == 0.0, reach=True, swivel=s, hard=hard, soft=soft, **ang)


# --------------------------------------------------------------------------------------------------------------
# a reachable hand for a wish: "the palm faces n, the fingers point roughly along f_pref"
# --------------------------------------------------------------------------------------------------------------
# the ghost keeps 2 deg inside the comfortable limits (the solved elbow and the check differ by a little)
ROLL_MAX, FLEX_MAX, RADIAL_MAX, ULNAR_MAX = 68.0, 38.0, 10.0, 23.0
OUTWARD_MAX = math.sin(math.radians(10))   # level fingers may point this far outwards for free
SWIVEL_W = 0.25            # an elbow swung 60 deg away from 15 costs as much as a palm turned ~40 deg off
SWIVELS = tuple(float(s) for s in range(-10, 91, 10))


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _rot_about(v, axis, ang):
    """v turned `ang` radians about the unit `axis` (Rodrigues)."""
    c, s = math.cos(ang), math.sin(ang)
    return gh.add(gh.add(gh.mul(v, c), gh.mul(gh.cross(axis, v), s)), gh.mul(axis, gh.dot(axis, v) * (1 - c)))


def _hand_for(a, t0, n, f_pref, w_f, roll_max=None):
    """Roll, flex, deviation (deg) and the hand's (fingers, palm normal, thumb) for a forearm `a` whose thumb-up is
    `t0`: the roll turns the palm towards `n` (clamped), the wrist bends the rest (clamped), the deviation brings the
    fingers towards `f_pref` (clamped)."""
    lat = gh.cross(a, t0)
    r = math.degrees(math.atan2(gh.dot(n, t0), -gh.dot(n, lat)))   # p(r) = -lat cos r + t0 sin r
    rm = ROLL_MAX if roll_max is None else roll_max
    r = _clamp(r, -rm, rm)
    rr = math.radians(r)
    t = gh.add(gh.mul(t0, math.cos(rr)), gh.mul(lat, math.sin(rr)))
    p = gh.add(gh.mul(lat, -math.cos(rr)), gh.mul(t0, math.sin(rr)))
    f = a
    th = math.degrees(math.atan2(-gh.dot(n, f), gh.dot(n, p)))      # flexion: fingers towards the palm side
    th = _clamp(th, -FLEX_MAX, FLEX_MAX)
    tr = math.radians(th)
    f, p = gh.add(gh.mul(f, math.cos(tr)), gh.mul(p, math.sin(tr))), gh.add(gh.mul(p, math.cos(tr)), gh.mul(f, -math.sin(tr)))
    dv = 0.0
    if f_pref is not None and w_f > 0:
        dv = math.degrees(math.atan2(gh.dot(t, f_pref), gh.dot(f, f_pref)))   # towards the thumb = radial (+)
        dv = _clamp(dv, -ULNAR_MAX, RADIAL_MAX)
    dr = math.radians(dv)
    f, t = gh.add(gh.mul(f, math.cos(dr)), gh.mul(t, math.sin(dr))), gh.add(gh.mul(t, math.cos(dr)), gh.mul(f, -math.sin(dr)))
    return r, th, dv, f, p, t


def _quat(f, b):
    return gh.quat_from_mat(gh.mat_from_cols(gh.cross(f, b), b, gh.mul(f, -1.0)))


def natural(palm, n, f_pref=None, w_f=0.0, shoulder=SHOULDER):
    """(fingers, back) of a right hand at `palm` (anchor frame) that a real arm holds comfortably, as close as it gets
    to "the palm faces n" (and, weighted w_f, "the fingers point along f_pref"). None if the palm is out of reach.
    For each elbow swivel the wrist (palm minus the hand's PALM offset) and the elbow are solved together, until the
    wrist moves less than 0.2 mm."""
    n = gh.unit(n)
    fp = gh.unit(f_pref) if f_pref is not None else None
    best = None
    for sw in SWIVELS:
        wrist = gh.sub(palm, gh.mul(gh.unit(gh.sub(palm, shoulder)), -PALM_Z))
        got = None
        for _ in range(8):
            e = elbow_at(wrist, sw, shoulder)
            if e is None:
                got = None
                break
            a = gh.unit(gh.sub(wrist, e))
            t0 = gh.perp(gh.sub(shoulder, e), a, (0.0, 1.0, 0.0))
            bend = 180.0 - math.degrees(math.acos(max(-1.0, min(1.0, gh.dot(gh.unit(gh.sub(shoulder, e)), a)))))
            rm = ROLL_MAX + roll_extra(bend)
            r, th, dv, f, p, t = _hand_for(a, t0, n, fp, w_f, rm)
            got = (r / rm * ROLL_MAX, th, f, p)                    # the cost sees the roll as a share of what's allowed
            nxt = gh.sub(palm, gh.rotate(_quat(f, gh.mul(p, -1.0)), gh.PALM))
            moved, wrist = gh.dist(nxt, wrist), nxt
            if moved < 2e-4:
                break
        else:
            got = None              # never settled: not a pose to show
        if got is None:
            continue
        r, th, f, p = got
        cost = (1.0 - gh.dot(n, p)) + (w_f * (1.0 - gh.dot(f, fp)) if fp is not None else 0.0)
        cost += 0.05 * ((r / ROLL_MAX) ** 2 + (th / FLEX_MAX) ** 2) + SWIVEL_W * ((sw - 15.0) / 60.0) ** 2
        fl = gh.unit((f[0], 0.0, f[2]), (0.0, 0.0, -1.0))
        cost += 3.0 * max(0.0, fl[0] * math.hypot(f[0], f[2]) - OUTWARD_MAX)   # fingers outwards (+x): Trolli, Dec 19
        if best is None or cost < best[0]:
            best = (cost, f, p)
    if best is None:
        return None
    _, f, p = best
    return f, gh.mul(p, -1.0)


PALM_Z = gh.PALM[2]          # -0.052: the palm joint lies this far along the fingers from the wrist


def slerp(a, b, s):
    """The panel's slerp (ghost_core.h): the shorter way round."""
    d = sum(x * y for x, y in zip(a, b))
    if d < 0:
        b, d = tuple(-x for x in b), -d
    if d > 0.9995:
        q = tuple(x + (y - x) * s for x, y in zip(a, b))
        n = math.sqrt(sum(x * x for x in q))
        return tuple(x / n for x in q)
    th = math.acos(min(1.0, d))
    sn = math.sin(th)
    ka, kb = math.sin((1 - s) * th) / sn, math.sin(s * th) / sn
    return tuple(x * ka + y * kb for x, y in zip(a, b))


def path_goal(g1, g2, via, s):
    """The panel's hand at blend `s` of a glide (ghost_core.h Hand::advance): a straight line and one slerp, or with a
    via the quadratic Bezier through it and two slerps."""
    if via is None:
        return gh.Goal(g2.shape, g2.frame, tuple(x + (y - x) * s for x, y in zip(g1.pos, g2.pos)), slerp(g1.rot, g2.rot, s))
    c = tuple(2 * v - (a + b) / 2 for v, a, b in zip(via.pos, g1.pos, g2.pos))
    pos = tuple((1 - s) ** 2 * a + 2 * s * (1 - s) * k + s * s * b for a, k, b in zip(g1.pos, c, g2.pos))
    rot = slerp(g1.rot, via.rot, 2 * s) if s < 0.5 else slerp(via.rot, g2.rot, 2 * s - 1)
    return gh.Goal(g2.shape, g2.frame, pos, rot)


GLIDE_OUTWARD_MAX = math.sin(math.radians(25))   # fingers may lean outwards this far for a moment in a glide


def outward(goal, side):
    """How far the fingers point outwards (away from the body's middle), as the sine of the lean: + = outwards."""
    return gh.fingers_dir(_right(goal, side)[1])[0]


def move_check(g1, g2, side, via=None, steps=16):
    """The worst point of the panel's glide from g1 to g2: dict(check) of the worst sample, with 's' its place along
    the glide (0..1) and 'outward' the most the fingers point outwards on the way. The elbow follows the hand: each
    sample may only swing it 25 deg from the last (Dec 19 review: a free elbow per sample hid hands turning over the
    impossible way). Fingers leaning outwards past GLIDE_OUTWARD_MAX count as degrees past the hard limits."""
    worst, sw, most = None, check(g1, side).get("swivel"), outward(g1, side)
    for i in range(1, steps + 1):
        s = i / steps
        g = path_goal(g1, g2, via, s)
        c = check(g, side, near=sw)
        if not c["reach"]:
            c = check(g, side)
        sw = c["swivel"]
        o = outward(g, side)
        most = max(most, o)
        if o > GLIDE_OUTWARD_MAX:
            c["hard"] += math.degrees(math.asin(min(1.0, o)) - math.asin(GLIDE_OUTWARD_MAX))
            c["ok"] = False
        c["s"] = s
        if worst is None or (c["hard"], c["soft"]) > (worst["hard"], worst["soft"]):
            worst = c
    worst["outward"] = most
    return worst
