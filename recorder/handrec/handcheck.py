"""Is each hand where its dot (and ghost hand) says? The app's half of the live check (Trolli, Dec 18).

The recorder writes <session>/seen.json twice a second: the finder's boxes in each lower camera (findcheck.py). Here
each hand's goal is projected into those cameras (ghost.project, the same goal the ghost hand shows) and compared
with the boxes, in 2D only (no depth). A hand counts as in place when a box that was also seen in the camera's
previous frame (gate 1) has its centre within TOL of the goal in any lower camera. The side of a box is trusted only
when the finder is sure (p_right >= 0.8 or <= 0.2), otherwise it may be either hand.

Gentle by design: "not yet" is the normal colour, never red, and nothing waits on it. Green shows after one check in
place (gate 1 already means two frames in a row) and goes after two misses in a row, so it doesn't flicker.
Judged only once the dots have stopped gliding (GLIDE_S after the step changed) and only while the run shows dots.
"""
import json
import math
import os
import time

import ghost

try:
    import findcheck
except ImportError:      # the recorder folder not on the path (render tools)
    findcheck = None

TOL = 0.12              # of the picture's width: start value, tune on recorded takes (design doc)
GLIDE_S = 1.2           # the ghost's glide; before it ends the hands are still on their way
FRESH_S = 1.5           # an older seen.json is not about now
FIRST_SURE = 0.8        # finder hand score this sure: a box seen for the first time counts too
SURE = 0.8              # finder side score this sure, or 1 - this: the box's side is used
MISSES_TO_CLEAR = 2
LOWER = ("slam_left", "slam_right")
UPPER = ("upper_left", "upper_right")
EDGE_SLACK = 0.5        # an inset target this far past the picture (of its size) still shows, on the edge


RIM = 0.85              # judged only this far out from the picture's centre (of half its height): at the fish-eye's
                        # rim the finder sees little (Dec 18 replay: hands hanging at the hips were never found there)


def in_circle(uv, cam):
    kb = cam["kb"]
    return ((uv[0] - kb[2]) ** 2 + (uv[1] - kb[3]) ** 2) ** 0.5 <= RIM * cam["height"] / 2


def box_point(b):
    """The box's centre: the ghost's point is the mean of the hand's joints (fingers included)."""
    return (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0


def side_ok(b, side):
    pr = b[5]
    if pr >= SURE:
        return side == "right"
    if pr <= 1.0 - SURE:
        return side == "left"
    return True


class HandCheck:
    def __init__(self, sdir, posture="sitting", calib=None, log=None, trace=False):
        self.sdir, self.posture, self.calib = sdir, posture or "sitting", calib
        self.log = log or (lambda s: None)
        self.ok = {}            # side -> True (in place) / False (not yet); missing = no judgement now
        self.misses = {}
        self.round = None
        self.take, self.tally = None, {}       # per take: side -> [in place, judged]
        self.calib_failed = False
        self.trace_path = os.path.join(sdir, "handcheck.jsonl") if trace else None
        self.last_trace = []
        self.rot_cache = {}
        self.head = None        # ghost.head_point's head (head_pose()): the panel's head relative to the ghost anchor

    def calibration(self):
        if self.calib is None and not self.calib_failed:
            p = os.path.join(self.sdir, "xrservice.json")
            if not os.path.exists(p):
                return None         # the recorder copies it at its start
            try:
                self.calib = ghost.load_calibration(p)
                self.log("hand check: cameras " + " ".join(sorted(self.calib)))
            except (OSError, ValueError, KeyError, TypeError) as e:
                self.calib_failed = True
                self.log(f"hand check: no camera calibration ({e}); check off")
        return self.calib

    def read_seen(self):
        try:
            with open(os.path.join(self.sdir, "seen.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def feed(self, st, seen, said=None, now=None):
        """Updates ok from one seen.json round and the card state the dots are drawn from. True when ok changed."""
        now = time.time() if now is None else now
        if not seen or now - (seen.get("time") or 0) > FRESH_S:     # none or old news (check paused): no judgement
            changed = bool(self.ok)
            self.ok, self.misses = {}, {}
            return changed
        if seen.get("round") == self.round:
            return False
        self.round = seen.get("round")
        before = dict(self.ok)
        self._take(st)
        self.last_trace = []
        judged = self.judge(st, seen, said)
        if self.trace_path and self.last_trace:      # per check: goal, nearest box (distance / tolerance, gate, side)
            try:
                with open(self.trace_path, "a") as f:
                    f.write(json.dumps(dict(t=round(seen.get("time") or 0, 2), shot=st.get("shot"), cue=st.get("cue"),
                                            ok={k: bool(v) for k, v in judged.items()}, checks=self.last_trace,
                                            head=self.head and dict(q=[round(v, 4) for v in self.head["level_from_head"]],
                                                                    pos=[round(v, 3) for v in self.head["head_pos"]]))
                                       ) + "\n")     # head: to replay the dots later (Dec 19)
            except OSError:
                self.trace_path = None
        for side in ("left", "right"):
            j = judged.get(side)
            if j is None:
                self.ok.pop(side, None)
                self.misses.pop(side, None)
                continue
            t = self.tally.setdefault(side, [0, 0])
            t[0] += bool(j)
            t[1] += 1
            if j:
                self.ok[side], self.misses[side] = True, 0
            else:
                self.misses[side] = self.misses.get(side, 0) + 1
                if not self.ok.get(side) or self.misses[side] >= MISSES_TO_CLEAR:
                    self.ok[side] = False
        return self.ok != before

    def _take(self, st):
        take = st.get("shot")
        if take != self.take:
            self.summary()
            self.take, self.tally = take, {}

    def summary(self):
        """One journal line per take: how often each hand was in place when judged (a free quality label)."""
        if self.take and self.tally:
            self.log(f"hand check: {self.take} " + " ".join(
                f"{s} {a}/{n}" for s, (a, n) in sorted(self.tally.items())))
        self.tally = {}

    def judge(self, st, seen, said=None):
        """side -> True / False, or nothing for a hand that can't be judged now (no dot, gliding, no camera sees its
        place, stale data)."""
        out = {}
        calib = self.calibration()
        tg = st.get("targets") or {}
        if not calib or not tg or (seen.get("time") or 0) < (st.get("since") or 0) + GLIDE_S:
            return out
        cams = seen.get("cams") or {}
        crossed = "left" in tg and "right" in tg and tg["left"][0] > tg["right"][0]     # sides swap: trust no side
        goals = {}
        for side in tg:
            for cam, c in cams.items():
                if cam not in calib:
                    continue
                uv = ghost.project(side, st, calib, cam, posture=self.posture, head=self.head, said=said)
                if uv is not None and in_circle(uv, calib[cam]):
                    goals.setdefault(side, []).append((cam, uv, c))
        trace = []
        for side, places in goals.items():
            hit = False
            for cam, (u, v), c in places:
                tol = TOL * (c.get("w") or calib[cam]["width"])
                near = None
                for b in c.get("boxes") or ():
                    bx, by = box_point(b)
                    r = ((bx - u) ** 2 + (by - v) ** 2) ** 0.5 / tol
                    # gate 1 = seen in the previous frame too; 2 (still spot) is fine: a hand in the ghost holds still.
                    # A first sighting counts when the finder is sure (Dec 18 trace: 67 of 490 checks near the goal
                    # failed only on gate 1, at 2 frames a second a hand that just arrived; most scored 0.8-0.97).
                    usable = (bool(int(b[6]) & 1) or b[4] >= FIRST_SURE) and (crossed or side_ok(b, side))
                    if near is None or r < near[0]:
                        near = (r, int(b[6]), b[5], usable, [round(x) for x in b[:4]])
                    if usable and r <= 1.0:
                        hit = True
                # near[4]: the box itself (Dec 19: to tune the ghost's depth and offsets from where hands really were)
                trace.append(dict(side=side, cam=cam, goal=[round(u), round(v)], near=near and [round(near[0], 2),
                                  near[1], near[2], near[3], near[4]]))
                if hit:
                    break
            out[side] = hit
        self.last_trace = trace
        return out

    def loose_point(self, side, st, calib, cam, said=None):
        """ghost.project's point (the hand's joint mean), also when it falls off the picture."""
        goal = ghost.goal_for(st, side, self.posture, said)
        if goal is None:
            return None
        j = ghost.world_joints(goal, side)
        mean = tuple(sum(p[i] for p in j) / len(j) for i in range(3))
        return ghost.project_point(ghost.head_point(mean, goal.frame, self.head), calib, cam, inside=False)

    def move_track(self, side, move, calib, cam):
        """A fast move's loop for one hand as camera pixels (loose, may fall off the picture): the ghost's own goals
        (moves.paths), so the window shows where the hand swings, not one spot (Trolli, Dec 20: the overhead dot
        "didn't update fast enough" for a 0.8 s wave). [] for an unknown move or hand."""
        import moves
        key = (move, self.posture)
        cache = self.__dict__.setdefault("_paths", {})
        if key not in cache:
            cache[key] = moves.paths(move, self.posture or "sitting")
        p = cache[key].get(side)
        if not p:
            return []
        out = []
        for g in p[3]:
            j = ghost.world_joints(g, side)
            mean = tuple(sum(q[i] for q in j) / len(j) for i in range(3))
            uv = ghost.project_point(ghost.head_point(mean, g.frame, self.head), calib, cam, inside=False)
            if uv is not None:
                out.append(uv)
        return out

    def goal_angles(self, side, st, said=None):
        """(azimuth, elevation) in degrees of the hand's goal seen from the head now (left and up positive), or
        None. Moves with the head (Trolli, Dec 19: "if I move my head, the dots have to move too")."""
        goal = ghost.goal_for(st, side, self.posture, said)
        if goal is None:
            return None
        j = ghost.world_joints(goal, side)
        mean = tuple(sum(p[i] for p in j) / len(j) for i in range(3))
        x, y, z = ghost.head_point(mean, goal.frame, self.head)
        return math.degrees(math.atan2(-x, -z)), math.degrees(math.atan2(y, math.hypot(x, z)))

    def views(self, st, said=None, read=None):
        """The camera window for a step whose dots are outside the view (Trolli, Dec 18; Dec 19: also left and right,
        and from where the head looks now): two cameras on that side, each turned so the wearer's up is up. None when
        no dot is outside the view.
        Dec 20: hands out on both sides -> where="sides", the left side's camera first (drawn left), the right's second.
        -> dict(where="above"|"below"|"left"|"right"|"sides", tiles=[dict(cam, w, h, grey, angle, part, dots={side:
        (x, y)}, boxes=[(x0, y0, x1, y1, usable)])]) with dots and boxes in the small picture's pixels (before turning);
        part = the way out that tile's crop shows."""
        tg = st.get("targets") or {}
        calib = self.calibration()
        if not tg or not calib:
            return None
        angles = {sd: self.goal_angles(sd, st, said) for sd in tg}
        out = {w: [sd for sd, a in angles.items() if a and out_of_view(a, w)] for w in ("above", "below", "left", "right")}
        where = next((w for w in ("above", "below", "left", "right") if out[w]), None)
        if where is None:
            return None
        if where in ("left", "right") and out["left"] and out["right"]:
            # Trolli, Dec 20: left hand out left, right hand out right -> both left pictures showed, on the left.
            # Now one picture per side: the left side's camera on the left, the right side's on the right.
            where, plan = "sides", []
            for part in ("left", "right"):
                el = sum(angles[sd][1] for sd in out[part]) / len(out[part])
                plan.append(((("upper_" if el > 0 else "slam_") + part), part, out[part]))
        else:
            cams = {"above": UPPER, "below": LOWER, "left": ("upper_left", "slam_left"),
                    "right": ("upper_right", "slam_right")}[where]
            plan = [(cam, where, out[where]) for cam in cams]
        read = read or (findcheck.read_pgm if findcheck else (lambda p: None))
        seen = (self.read_seen() or {}).get("cams") or {}
        tiles, edge = [], {}       # edge: side -> (overflow, tile index, point) for dots just past a picture's edge
        for cam, part, sides in plan:
            if cam not in calib:
                continue
            pic = read(os.path.join(self.sdir, f"inset_{cam}.pgm"))
            if pic is None:
                continue
            w, h, g = pic
            W, H = calib[cam]["width"], calib[cam]["height"]
            kx, ky = w / W, h / H
            dots = {}
            for side in sides:
                uv = self.loose_point(side, st, calib, cam, said)
                if uv is None:
                    continue
                cu, cv_ = min(max(uv[0], 0.0), W - 1.0), min(max(uv[1], 0.0), H - 1.0)
                over = max(abs(uv[0] - cu) / W, abs(uv[1] - cv_) / H)
                if over == 0.0:
                    dots[side] = (cu * kx, cv_ * ky)
                elif over <= EDGE_SLACK and over < edge.get(side, (9.0,))[0]:
                    edge[side] = (over, len(tiles), (cu * kx, cv_ * ky))
            tracks = {}
            if st.get("move"):          # the move's loop, in this picture's pixels (Dec 20)
                for side in sides:
                    pts = [(min(max(u, 0.0), W - 1.0) * kx, min(max(v, 0.0), H - 1.0) * ky)
                           for u, v in self.move_track(side, st["move"], calib, cam)]
                    if pts:
                        tracks[side] = pts
            boxes = []
            for b in (seen.get(cam) or {}).get("boxes") or ():
                boxes.append((b[0] * kx, b[1] * ky, b[2] * kx, b[3] * ky, bool(int(b[6]) & 1) or b[4] >= FIRST_SURE))
            tiles.append(dict(cam=cam, w=w, h=h, grey=g, angle=self.up_angle(cam), dots=dots, boxes=boxes, calib=calib[cam],
                              part=part, tracks=tracks))
        for side, (_, i, pt) in edge.items():   # a hand no camera sees inside: on the nearest picture's edge (Dec 18
            if not any(side in t["dots"] for t in tiles):   # preview: the other hand's dot pinned to the edge read as
                tiles[i]["dots"][side] = pt                  # "the left camera wants both hands")
        return dict(where=where, tiles=tiles) if tiles else None

    def up_angle(self, cam):
        """Radians to turn this camera's picture by (x right, y down; positive turns x towards y) so that the
        wearer's up points up in it. For a camera looking down, up in the picture is then away from the wearer."""
        if cam in self.rot_cache:
            return self.rot_cache[cam]
        R = self.calib[cam]["head_from_camera"][0]
        ang = 0.0
        for d in ((0.0, 1.0, 0.0), (0.0, 0.0, -1.0)):             # head up, else head forward
            ux = sum(R[i][0] * d[i] for i in range(3))             # the direction in the camera's frame
            uy = sum(R[i][1] * d[i] for i in range(3))
            if ux * ux + uy * uy > 0.05:
                ang = -math.pi / 2 - math.atan2(uy, ux)
                break
        ang = math.atan2(math.sin(ang), math.cos(ang))
        self.rot_cache[cam] = ang
        return ang


# The display's view, half-angles in degrees from straight ahead (Valve: "110 x 110", Nov 2025 reveal; stated, not
# measured). The camera window shows only what lies past the view's bottom (or top) edge (Trolli, Dec 18: "cut out
# the areas that are seen completely and only display the areas that are unseen").
VIEW_HALF_DEG = (55.0, 55.0)
# Dec 19 (Trolli): what he sees depends on the face spacer and how he looks, and the 55 deg cut hid lap hands and most
# of the view over the head. The window keeps everything past CUT_DEG and opens once a goal is past OUT_DEG.
CUT_DEG = (30.0, 25.0)      # (sideways, up/down): the window shows what lies past this
OUT_DEG = (48.0, 42.0)      # a goal this far out (from where the head looks now) opens the window


def out_of_view(angles, where):
    az, el = angles
    return {"above": el > OUT_DEG[1], "below": el < -OUT_DEG[1], "left": az > OUT_DEG[0],
            "right": az < -OUT_DEG[0]}[where]


def kb4_unproject(kb, u, v):
    """Unit ray (camera frame) of pixel (u, v): the inverse of ghost.kb4_project (Newton on the KB4 polynomial)."""
    fx, fy, cx, cy, k1, k2, k3, k4 = kb
    mx, my = (u - cx) / fx, (v - cy) / fy
    d = math.hypot(mx, my)
    if d < 1e-9:
        return 0.0, 0.0, 1.0
    th = d
    for _ in range(12):
        t2 = th * th
        f = th * (1 + t2 * (k1 + t2 * (k2 + t2 * (k3 + t2 * k4)))) - d
        df = 1 + t2 * (3 * k1 + t2 * (5 * k2 + t2 * (7 * k3 + t2 * 9 * k4)))
        th -= f / df
        th = min(max(th, 0.0), 1.75)
    s = math.sin(th)
    return s * mx / d, s * my / d, math.cos(th)


def seen_part(cam, w, h, where, cut=None, step=4):
    """bytes, 1 per pixel of a w x h copy of camera `cam` (calibration dict): 1 = leave it out of the camera window,
    because it does not lie past `cut` degrees (sideways, up/down; CUT_DEG) towards `where` (above, below, left,
    right) from straight ahead. Worked out every `step` pixels (the border is a smooth curve: ~15 ms on a PC);
    built once per camera, size and side."""
    cut = cut or CUT_DEG
    R = cam["head_from_camera"][0]
    W, H = cam["width"], cam["height"]
    out = bytearray(b"\x01" * (w * h))
    for y0 in range(0, h, step):
        for x0 in range(0, w, step):
            x, y = min(x0 + step / 2.0, w), min(y0 + step / 2.0, h)
            p = kb4_unproject(cam["kb"], x * W / w - 0.5, y * H / h - 0.5)
            hx, hy, hz = (R[i][0] * p[0] + R[i][1] * p[1] + R[i][2] * p[2] for i in range(3))
            az, el = math.degrees(math.atan2(-hx, -hz)), math.degrees(math.atan2(hy, math.hypot(hx, hz)))
            keep = {"below": el < -cut[1], "above": el > cut[1], "left": az > cut[0], "right": az < -cut[0]}[where]
            if keep:
                x1 = min(x0 + step, w)
                for yy in range(y0, min(y0 + step, h)):
                    out[yy * w + x0:yy * w + x1] = bytes(x1 - x0)
    return bytes(out)


def head_pose(yaw, pitch, pos):
    """ghost.head_point's head from the panel's "head <yaw> <pitch> <x> <y> <z>" (radians, metres; relative to the
    ghost's anchor, whose frame is level: PR 33)."""
    cy, sy, cp, sp = math.cos(yaw / 2), math.sin(yaw / 2), math.cos(pitch / 2), math.sin(pitch / 2)
    q = (cy * cp, cy * sp, sy * cp, -sy * sp)          # yaw about +y, then pitch about the turned +x
    return dict(level_from_head=q, head_pos=tuple(pos))


class Turn:
    """A w x h picture turned by `angle` (radians, x towards y) about its centre and scaled to fit a tw x th tile
    whole: nothing the camera sees is cut (Dec 18: fingers over the head were cut off when the turned picture was
    scaled like the unturned one). With `drop` (1 per pixel), those pixels are left out and the rest is fitted:
    the cropped window shows only what the display does not.
    .table: tile pixel -> source index, w * h = outside (black); .point(x, y) -> tile position."""

    def __init__(self, w, h, angle, tw, th, drop=None):
        self.w, self.h, self.tw, self.th = w, h, tw, th
        self.c, self.s = math.cos(angle), math.sin(angle)
        self.cx, self.cy = (w - 1) / 2.0, (h - 1) / 2.0
        if drop is None:
            pts = ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))
        else:
            pts = [(i % w, i // w) for i in range(w * h) if not drop[i]] or [(self.cx, self.cy)]
        rx = [self._rot(x, y)[0] for x, y in pts]
        ry = [self._rot(x, y)[1] for x, y in pts]
        bw, bh = max(rx) - min(rx) + 1.0, max(ry) - min(ry) + 1.0
        self.k = min(tw / bw, th / bh)
        self.mx, self.my = (max(rx) + min(rx)) / 2.0, (max(ry) + min(ry)) / 2.0
        ox, oy, n, c, s_ = (tw - 1) / 2.0, (th - 1) / 2.0, w * h, self.c, self.s
        t = []
        for y in range(th):
            dy = (y - oy) / self.k + self.my
            for x in range(tw):
                dx = (x - ox) / self.k + self.mx
                sx = int(round(self.cx + c * dx + s_ * dy))       # inverse turn
                sy = int(round(self.cy - s_ * dx + c * dy))
                i = sy * w + sx if 0 <= sx < w and 0 <= sy < h else n
                t.append(n if i < n and drop is not None and drop[i] else i)
        self.table = t

    def _rot(self, x, y):
        dx, dy = x - self.cx, y - self.cy
        return self.c * dx - self.s * dy, self.s * dx + self.c * dy

    def point(self, x, y):
        rx, ry = self._rot(x, y)
        return (self.tw - 1) / 2.0 + self.k * (rx - self.mx), (self.th - 1) / 2.0 + self.k * (ry - self.my)
