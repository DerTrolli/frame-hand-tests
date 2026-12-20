"""Fast movements (Trolli, Dec 19): ghost hands that move fast, at a steady pace, round and round, so a person can
follow them and the recordings hold known fast movements (free play showed the finder losing hands in fast natural
moves). Each move is a loop of keyframes per hand; the panel plays it (`ghost L|R path`, docs/GHOST-HAND.md) at a
steady speed until the step ends.

A move names, per hand, a shape, a facing and the keyframes: dot targets [x, y] (the same places the card's dots use,
the left hand's mirrored) or, for the wall moves, points on a wall. Every keyframe and every segment between two
keyframes goes through the same arm check as every other ghost pose (anatomy.py; test_ghost.FastMoves).

The wall moves have no room sensing: the voice asks the person to face a wall and touch it with their fingertips,
elbows slightly bent, so the wall is where WALL_M says. (SteamVR's 3D Room View mesh could find the real wall, but it
is only reachable through an undocumented interface; a read-only probe on the Frame comes first.)
"""
import math

import ghost as gh

WALL_M = 0.50          # the wall: this far in front of the shoulders (fingertips touching, elbows slightly bent)
INDEX_TIP = 10         # the index fingertip among the 26 joints (OpenXR order)


def _circle(cx, cy, rx, ry, n=8, start=0.0, turn=1):
    """n dot targets round an ellipse, from `start` (radians, 0 = right), turn = 1 clockwise as seen, -1 the other way."""
    return [[cx + rx * math.cos(start + turn * 2 * math.pi * k / n), cy + ry * math.sin(start + turn * 2 * math.pi * k / n)]
            for k in range(n)]


def _eight(cx, cy, rx, ry, n=12):
    """A lying figure eight (lemniscate of Gerono), n points."""
    return [[cx + rx * math.sin(2 * math.pi * k / n), cy + ry * math.sin(4 * math.pi * k / n)] for k in range(n)]


def _square(cx, cy, h):
    return [[cx - h, cy - h], [cx + h, cy - h], [cx + h, cy + h], [cx - h, cy + h]]


# name: dict(period seconds per loop, postures, hands: {side: (shape, facing, keys)}, wall: keys are wall points in
# metres (x right, y up, relative to the eyes) instead of dot targets). Keys are for that hand itself (left hand: its
# own targets, not mirrored). Hands with the same period keep step; reversing one hand's keys sets it half a loop off.
# Waving "up": at the top of the view, not over the head (Trolli, Dec 20: over the head he had to tilt his head up to
# see the ghost waving; the upper cameras see hands raised in front, not above the head).
UP_Y = 0.10
MOVES = {
    # waving: side to side, palm forward (the greeting wave)
    "wave_up_right": dict(period=0.8, hands={"right": ("open", "back", [[0.62, UP_Y], [0.86, UP_Y]])}),
    "wave_up_left": dict(period=0.8, hands={"left": ("open", "back", [[0.38, UP_Y], [0.14, UP_Y]])}),
    "wave_up_both": dict(period=0.8, hands={"right": ("open", "back", [[0.62, UP_Y], [0.86, UP_Y]]),
                                            "left": ("open", "back", [[0.38, UP_Y], [0.14, UP_Y]])}),
    "wave_chest_both": dict(period=0.7, hands={"right": ("open", "back", [[0.60, 0.72], [0.86, 0.72]]),
                                               "left": ("open", "back", [[0.40, 0.72], [0.14, 0.72]])}),
    "wave_low_both": dict(period=0.7, hands={"right": ("open", "back", [[0.60, 0.90], [0.86, 0.90]]),
                                             "left": ("open", "back", [[0.40, 0.90], [0.14, 0.90]])}),
    # up and down in front, like shaking something
    "shake_both": dict(period=0.6, hands={"right": ("fist", "side", [[0.70, 0.45], [0.70, 0.80]]),
                                          "left": ("fist", "side", [[0.30, 0.45], [0.30, 0.80]])}),
    # circles in front of the chest, palms forward (wiping a window); the hands turn opposite ways (mirror images)
    "circles_both": dict(period=1.2, hands={"right": ("open", "back", _circle(0.72, 0.55, 0.12, 0.16)),
                                            "left": ("open", "back", _circle(0.28, 0.55, 0.12, 0.16, turn=-1))}),
    # punches: fists forward and back, the hands taking turns (the left hand's loop starts at the far end)
    "punch_both": dict(period=0.9, hands={"right": ("fist", "down", [[0.62, 0.62, 1.35], [0.62, 0.62, 0.80]]),
                                          "left": ("fist", "down", [[0.38, 0.62, 0.80], [0.38, 0.62, 1.35]])}),
    # on the wall: index finger pointing at it, the fingertip on the wall, drawing
    "wall_circle_right": dict(period=1.6, wall=True, postures=("standing",),
                              hands={"right": ("point", "down", _circle(0.16, -0.18, 0.10, 0.10, n=10))}),
    "wall_circle_left": dict(period=1.6, wall=True, postures=("standing",),
                             hands={"left": ("point", "down", _circle(-0.16, -0.18, 0.10, 0.10, n=10, turn=-1))}),
    "wall_square_both": dict(period=2.0, wall=True, postures=("standing",),
                             hands={"right": ("point", "down", _square(0.16, -0.18, 0.09)),
                                    "left": ("point", "down", [[-x, y] for x, y in _square(0.16, -0.18, 0.09)])}),
    "wall_eight_both": dict(period=2.4, wall=True, postures=("standing",),
                            hands={"right": ("point", "down", _eight(0.17, -0.16, 0.10, 0.07)),
                                   "left": ("point", "down", [[-x, y] for x, y in _eight(0.17, -0.16, 0.10, 0.07)])}),
}


def spots(name):
    """{side: dot target} where each hand of a move mostly is (the mean of its keys), for the camera window: a move
    over the head gets the cameras above (Trolli, Dec 20: no camera feed while waving over the head). {} for wall
    moves (the wall is in front, in view) and unknown names."""
    m = MOVES.get(name)
    if not m or m.get("wall"):
        return {}
    return {side: [round(sum(k[i] for k in keys) / len(keys), 3) for i in range(min(len(k) for k in keys))]
            for side, (_, _, keys) in m["hands"].items()}


def available(name, posture):
    return posture in MOVES[name].get("postures", ("sitting", "standing"))


def _wall_goal(side, shape, facing, xy, posture):
    """A goal whose index fingertip touches the wall at (x, y) (metres, relative to the eyes)."""
    z = gh.SHOULDER[2] - WALL_M
    palm = (xy[0], xy[1], z + 0.10)
    for _ in range(6):          # place, see where the fingertip is, move the hand so the tip is on the wall spot
        g = gh.goal_side(side, shape, facing, "v", gh._reach(palm, side), tilt=1e-6, posture=posture)
        tip = gh.world_joints(g, side)[INDEX_TIP]
        miss = gh.sub((xy[0], xy[1], z), tip)
        if gh.norm(miss) < 5e-4:
            break
        palm = gh.add(palm, miss)
    return g


TEMPO = (0.5, 1.5)     # a step may play a move slower (a first, slow loop to learn it) or faster, within these


def paths(name, posture="sitting", tempo=1.0):
    """{side: (period, shape, frame, [Goal])} for a move; {} where the move doesn't exist for this posture. tempo > 1
    plays it faster (period / tempo)."""
    tempo = max(TEMPO[0], min(TEMPO[1], float(tempo)))
    m = MOVES.get(name)
    if not m or not available(name, posture):
        return {}
    out = {}
    for side, (shape, facing, keys) in m["hands"].items():
        if m.get("wall"):
            goals = [_wall_goal(side, shape, facing, k, posture) for k in keys]
        else:
            goals = [gh.goal_at(side, shape, facing, k, posture) for k in keys]
        frames = {g.frame for g in goals}
        assert len(frames) == 1, (name, side, frames)      # one loop, one frame
        out[side] = (round(m["period"] / tempo, 3), shape, goals[0].frame, goals)
    return out


def path_line(side, period, shape, frame, goals):
    """The panel line for one hand's loop."""
    s = "ghost %s path %g %s %s %d" % ("L" if side == "left" else "R", period, shape, frame, len(goals))
    for g in goals:
        s += " " + " ".join(f"{v:.4f}" for v in g.pos) + " " + " ".join(f"{v:.5f}" for v in g.rot)
    return s
