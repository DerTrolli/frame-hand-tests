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
SURE = 0.8              # finder side score this sure, or 1 - this: the box's side is used
MISSES_TO_CLEAR = 2
LOWER = ("slam_left", "slam_right")
UPPER = ("upper_left", "upper_right")
EDGE_SLACK = 0.5        # an inset target this far past the picture (of its size) still shows, on the edge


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
    def __init__(self, sdir, posture="sitting", calib=None, log=None):
        self.sdir, self.posture, self.calib = sdir, posture or "sitting", calib
        self.log = log or (lambda s: None)
        self.ok = {}            # side -> True (in place) / False (not yet); missing = no judgement now
        self.misses = {}
        self.round = None
        self.take, self.tally = None, {}       # per take: side -> [in place, judged]
        self.calib_failed = False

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
        judged = self.judge(st, seen, said)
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
                uv = ghost.project(side, st, calib, cam, posture=self.posture, said=said)
                if uv is not None:
                    goals.setdefault(side, []).append((cam, uv, c))
        for side, places in goals.items():
            hit = False
            for cam, (u, v), c in places:
                tol = TOL * (c.get("w") or calib[cam]["width"])
                for b in c.get("boxes") or ():
                    if b[6] != 1 or not (crossed or side_ok(b, side)):
                        continue
                    bx, by = box_point(b)
                    if (bx - u) ** 2 + (by - v) ** 2 <= tol * tol:
                        hit = True
                        break
                if hit:
                    break
            out[side] = hit
        return out

    def loose_point(self, side, st, calib, cam, said=None):
        """ghost.project's point (the hand's joint mean), also when it falls off the picture."""
        goal = ghost.goal_for(st, side, self.posture, said)
        if goal is None:
            return None
        j = ghost.world_joints(goal, side)
        mean = tuple(sum(p[i] for p in j) / len(j) for i in range(3))
        return ghost.project_point(ghost.head_point(mean, goal.frame), calib, cam, inside=False)

    def inset(self, st, said=None, read=None):
        """For a hands-above-the-head step: (camera, (w, h, grey bytes), {side: (u, v) in that picture}) of the upper
        camera where the raised hand's place shows, or None."""
        tg = st.get("targets") or {}
        above = [s for s, t in tg.items() if len(t) > 1 and t[1] < 0.0]
        calib = self.calibration()
        if not above or not calib:
            return None
        read = read or (findcheck.read_pgm if findcheck else (lambda p: None))
        best = None
        for cam in UPPER:
            if cam not in calib:
                continue
            pts, off = {}, 0.0
            W, H = calib[cam]["width"], calib[cam]["height"]
            for side in above:
                uv = self.loose_point(side, st, calib, cam, said)
                if uv is None:
                    continue
                cu, cv_ = min(max(uv[0], 0.0), W - 1.0), min(max(uv[1], 0.0), H - 1.0)
                d = max(abs(uv[0] - cu) / W, abs(uv[1] - cv_) / H)
                if d <= EDGE_SLACK:         # just past the edge (above the picture): the dot sits on the edge
                    pts[side], off = (cu, cv_), off + d
            if pts and (best is None or (len(pts), -off) > (len(best[1]), -best[2])):
                best = (cam, pts, off)
        if best is None:
            return None
        pic = read(os.path.join(self.sdir, f"inset_{best[0]}.pgm"))
        if pic is None:
            return None
        cw, chh = calib[best[0]]["width"], calib[best[0]]["height"]
        w, h = pic[0], pic[1]
        return best[0], pic, {s: (u * w / cw, v * h / chh) for s, (u, v) in best[1].items()}
