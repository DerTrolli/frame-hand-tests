"""Game modes for the recording app (design: docs/GAME-MODES.md). Pure logic, no pictures and no sound output: the
app feeds in the recorder's status.json updates and plays the tones this module asks for.

Rules that hold for every mode (Trolli, Dec 17/18, and the research page "Making hand recording fun"):
- Points never depend on a hand finder. They come from what the recorder itself reports: a take was kept, its checks
  passed on the first try, a pose is new for this person, a group was finished.
- Points never go down and a stopped take costs nothing. A broken combo restarts quietly.
- Own score and a local leaderboard on the headset only. The file lives in ~/.config/trolli-tools, never in the
  recordings folder, so pc_pull.sh never copies it. It holds names, numbers and ratings, never motion.
- No timing pressure: nothing counts how fast anything is done.

Modes: "stars" (chimes, streak, weekly goal, badges, and a tip where the most points are) and "score" (the points of
every take shown at once, with the reasons). "off" is the plain app. "rotate" is not a mode: the app picks the mode
this person has played least (rotate_pick). A "beat" mode (a slow metronome with silence for holds) was built and
dropped on Dec 18 after the first headset try: it only sounded like random beeping.
"""
import json
import os
import time
from datetime import datetime

MODES = ("stars", "score")      # Beat was dropped after Trolli's first try (Dec 18: "random beeping")
CHOICES = ("off",) + MODES + ("rotate",)
LABEL = {"off": "Off", "stars": "Stars", "score": "Score", "rotate": "Rotate"}
BLURB = {"off": "No game. The plain recording app.",
         "stars": "Chimes after each take, a growing multiplier, a weekly goal and variety badges.",
         "score": "Points after every take, with the reasons.",
         "rotate": "A different mode each run: the one this person played least."}

SHORT = {"off": "plain app", "stars": "points, grid", "score": "points, reasons",
         "rotate": "rotating"}

INTRO = {"stars": "Earn points for every kept take. Each group you finish makes the next one worth more. Fill the grid: new poses, rooms and lights.",
         "score": "Every kept take shows its points. Finish groups for a bigger multiplier. New poses, rooms and lights fill the grid."}
HOWTO = "Kept take 10, clean +5, spot 7+. New pose +10. New room or light, group done +30."

# Scoring 2 (docs/GAME-SCORING-V2.md, Dec 20): four numbers per take, one multiplier, flat bonuses, a grid.
BASE = 10            # a kept take
SEEN_BASE = 5        # the same take again in the same room and light
CLEAN = 5            # all checks passed on the first try (a retake that ends clean earns it too)
SPOT_FLOOR = 7       # everybody gets this; the live check may add up to SPOT_MAX_EXTRA (never required)
SPOT_MAX_EXTRA = 3
MOVES = 5            # fast-move groups
MOVE_GROUPS = ("17", "18")
NEW_POSE = 10        # first time this person records this take anywhere
NEW_ROOM = 10        # paid when a group is finished in a room this person never recorded in
NEW_LIGHT = 5        # same, per light, at most MAX_NEW_LIGHTS per room
MAX_NEW_LIGHTS = 3
GROUP_DONE = 30      # a group finished without stopping
WEEK_BONUS = 25      # the third group of an ISO week
VISIT_MULT = (1.0, 1.2, 1.4, 1.5)       # by finished groups so far this visit
WEEK_GOAL = 3        # groups a week (Supernatural also goes by weeks, not days)
SCORING = 2          # runs from before are "Before" and never compared
BADGES = ("3 rooms", "2 lights", "10 groups")   # variety, not volume
KEEP_RUNS = 200

# C major pentatonic only, rising or level, nothing above 1568 Hz (docs/GAME-SCORING-V2.md section 7)
CHIME = ((1047, 70), (1319, 110))       # kept
CHIME_CLEAN = ((1047, 70), (1319, 70), (1568, 130))
CHIME_NEW = ((1047, 70), (1319, 70), (1568, 200))
CHIME_GROUP = ((784, 90), (1047, 90), (1319, 90), (1568, 180))
HOLD = (523, 587, 659, 784, 880)         # the pling climbs one note per judged look while the hands are in place
HOLD_MS = 90
SPOT_DONE = ((784, 90), (1047, 160))     # "ka-ling": a spot made
SPOT_MIN_HITS = 2                        # judged looks in place before a step counts (one false box is not enough)
FATIGUE_PLINGS = 40                      # per visit: after this the climb sounds only on steps 1, 3, 5
POPUP_S = 1.2                            # how long a "+1" stays at the hand


def default_path():
    return os.environ.get("HANDREC_GAMES") or os.path.expanduser("~/.config/trolli-tools/handrec-games.json")


class Store:
    """Scores, ratings and favourites, in one small JSON file. Written whole through a temp file."""

    def __init__(self, path=None):
        self.path = path or default_path()
        self.d = dict(version=1, people={}, ratings=[], favourite={})
        try:
            with open(self.path) as f:
                saved = json.load(f)
            if isinstance(saved, dict) and saved.get("version") == 1:
                self.d.update({k: saved[k] for k in self.d if k in saved})
        except (OSError, ValueError):
            pass

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".tmp", "w") as f:
                json.dump(self.d, f, indent=1)
            os.replace(self.path + ".tmp", self.path)
        except OSError:
            pass

    def person(self, key):
        return self.d["people"].setdefault(key, dict(name="", runs=[], seen=[], badges=[]))

    def seen(self, key, take):
        return take in self.person(key)["seen"]

    def import_records(self, key, records):
        """Seed "already recorded" from the coverage records (the PC's list plus this headset's sessions), so a take
        recorded before the game existed is not "new" again. Records: dict(person, place, light, group, takes)."""
        p = self.person(key)
        have = set(p["seen"])
        for r in records:
            if str(r.get("person")) != str(key.lstrip("p")) and str(r.get("person")) != key:
                continue
            for t in r.get("takes") or ():
                e = f"{r.get('group')}:{t}@{r.get('place')}+{r.get('light')}"
                if e not in have:
                    p["seen"].append(e)
                    have.add(e)

    def seen_anywhere(self, key, take_id):
        """Has this person recorded this take in any room and light? (entries are "group:shot@room+light")"""
        return any(x.startswith(take_id + "@") for x in self.person(key)["seen"])

    def mark_seen(self, key, take):
        p = self.person(key)
        if take not in p["seen"]:
            p["seen"].append(take)

    def cells(self, key):
        """The grid: take x room x light cells this person has recorded (entries "group:shot@room+light")."""
        return len(set(self.person(key)["seen"]))

    def rooms_lights(self, key):
        """({room}, {room: {light}}, {group}) from the seen entries."""
        rooms, lights, groups = set(), {}, set()
        for e in self.person(key)["seen"]:
            take, _, ctx = e.partition("@")
            room, _, light = ctx.partition("+")
            if room:
                rooms.add(room)
                lights.setdefault(room, set()).add(light)
            groups.add(take.split(":")[0])
        return rooms, lights, groups

    def total_takes(self, key):
        return sum(r.get("takes", 0) for r in self.person(key)["runs"])

    def add_run(self, key, name, run):
        p = self.person(key)
        p["name"] = name or p["name"]
        old = [i for i, r in enumerate(p["runs"]) if r.get("ts") == run.get("ts") and r.get("mode") == run.get("mode")]
        if old:                        # the same visit saved again (more groups): update, never count twice
            p["runs"][old[0]] = run
        else:
            p["runs"] = (p["runs"] + [run])[-KEEP_RUNS:]
        self.save()

    def forget_name(self, key):
        """ "Delete my recording" takes a given name with it (consent v3): scores stay, under the number."""
        p = self.d["people"].get(key)
        if p and p.get("name"):
            p["name"] = ""
            self.save()

    def played(self, key):
        """{mode: runs} for this person."""
        out = {m: 0 for m in MODES}
        for r in self.person(key)["runs"]:
            if r.get("mode") in out:
                out[r["mode"]] += 1
        return out

    def week_groups(self, key, now=None):
        week = iso_week(now)
        return sum(r.get("groups", 0) for r in self.person(key)["runs"] if r.get("week") == week)

    def add_rating(self, key, mode, stars, now=None):
        if mode in MODES and 1 <= int(stars) <= 5:
            self.d["ratings"].append(dict(person=key, mode=mode, stars=int(stars), ts=stamp(now)))
            self.save()

    def set_favourite(self, key, mode):
        if mode in MODES:
            self.d["favourite"][key] = mode
            self.save()

    def averages(self, key=None):
        """{mode: (average stars or None, count)}, for one person or everyone."""
        out = {}
        for m in MODES:
            s = [r["stars"] for r in self.d["ratings"] if r["mode"] == m and (key is None or r["person"] == key)]
            out[m] = (sum(s) / len(s) if s else None, len(s))
        return out

    def best(self, key, skip_ts=None):
        """Highest run of this person, leaving out the run with this timestamp (the one now in progress)."""
        return max((r.get("points", 0) for r in self.person(key)["runs"]
                    if r.get("ts") != skip_ts and r.get("scoring") == SCORING), default=0)

    def rank(self, key):
        """(place, of) of this person's best run among everyone with a run; (0, 0) without a run."""
        """Place by grid cells (variety), points break a tie; people without a scoring-2 run are left out."""
        best = {k: (len(set(p["seen"])), max((r.get("points", 0) for r in p["runs"] if r.get("scoring") == SCORING),
                                             default=0)) for k, p in self.d["people"].items()}
        best = {k: v for k, v in best.items() if v[1] > 0}
        if key not in best:
            return 0, 0
        return 1 + sum(1 for v in best.values() if v > best[key]), len(best)

    def board(self, limit=5):
        """Everyone with a scoring-2 run, most grid cells first, points second: [(name, cells, best points)]."""
        rows = []
        for key, p in self.d["people"].items():
            best = max((r.get("points", 0) for r in p["runs"] if r.get("scoring") == SCORING), default=0)
            if best > 0:
                rows.append((p.get("name") or "Person " + key.lstrip("p"), len(set(p["seen"])), best))
        rows.sort(key=lambda r: (-r[1], -r[2]))
        return rows[:limit]


def best_setting(records, person, places, lights, position="sitting"):
    """Where the next run earns the most points: the (room, light) with the fewest group runs by this person, the
    first of the lists on a tie, so a room or light never recorded comes first. Returns (place, light, runs)."""
    runs = {}
    for r in records:
        if str(r.get("person")) in (str(person), str(person).lstrip("p")) and r.get("position", "sitting") == position:
            k = (r.get("place"), r.get("light"))
            runs[k] = runs.get(k, 0) + 1
    best = None
    for pl in places:
        for li in lights:
            n = runs.get((pl, li), 0)
            if best is None or n < best[2]:
                best = (pl, li, n)
    return best


def stamp(now=None):
    return datetime.fromtimestamp(now or time.time()).strftime("%Y-%m-%d %H:%M:%S")


def iso_week(now=None):
    y, w, _ = datetime.fromtimestamp(now or time.time()).isocalendar()
    return f"{y}-W{w:02d}"


def rotate_pick(store, key):
    """The mode this person has played least; a tie goes to the earlier one in MODES."""
    n = store.played(key)
    return min(MODES, key=lambda m: (n[m], MODES.index(m)))


def resolve(choice, store, key):
    """The setting ("off", a mode or "rotate") to the mode of this run (None = no game)."""
    if choice == "rotate":
        return rotate_pick(store, key)
    return choice if choice in MODES else None


def multiplier(groups_done):
    """The visit multiplier: finished groups so far this visit (0, 1, 2, 3+)."""
    return VISIT_MULT[min(groups_done, len(VISIT_MULT) - 1)]


def take_points(clean, seen_here, groups_done, moves=False, spot_extra=0):
    """(points, parts, mult) for one kept take; the flat bonuses are paid on top and never multiplied.
    parts = what the card lists. Never negative. The spot is always at least SPOT_FLOOR."""
    spot = SPOT_FLOOR + max(0, min(SPOT_MAX_EXTRA, int(spot_extra)))
    mult = multiplier(groups_done)
    raw = (SEEN_BASE if seen_here else BASE) + (CLEAN if clean else 0) + spot + (MOVES if moves else 0)
    parts = ["seen before" if seen_here else "kept"] + (["clean"] if clean else []) + ["spot %d" % spot] \
        + (["moves"] if moves else [])
    return int(round(raw * mult)), parts, mult


class Spot:
    """The live check turned into the pling and the pop-ups (docs/GAME-SCORING-V2.md section 6). Pure logic: the app
    feeds it the hand check's state every look (2 Hz) and plays the tones asked for. Never decides a take: it only
    adds up to SPOT_MAX_EXTRA points and a sound. Blind poses give no judgement and so no pling, no pop-up."""

    def __init__(self, sounds=True):
        self.sounds = sounds
        self.key = None                # (group, shot, since): one staged step of a take
        self.hits, self.rounds = {}, {}
        self.climb = 0
        self.plings = 0
        self.popups = []               # dict(side, text, t0)
        self.per_take = {}             # (group, shot) -> {side: steps made}
        self.judged = {}               # (group, shot) -> {sides ever judged}
        self.take = None
        self.last_pts = {}             # side -> steps made in the take just closed (the card line)

    def _tone(self, seq):
        return [("tone", tuple(seq))] if self.sounds and seq else []

    def tick(self, st, ok, new_round, now):
        """One look of the live check. `ok` = side -> in place now (empty = nothing judged). Events out."""
        key = (st.get("group"), st.get("shot"), st.get("since"))
        ev = []
        if key != self.key:
            ev += self.close(now)
            self.key, self.take = key, (key[0], key[1])
            self.hits, self.rounds, self.climb = {}, {}, 0
        if not ok or not new_round or st.get("shot") in (None, "ref", "practice"):
            return ev
        for side, v in ok.items():
            self.rounds[side] = self.rounds.get(side, 0) + 1
            self.hits[side] = self.hits.get(side, 0) + bool(v)
            self.judged.setdefault(self.take, set()).add(side)
        if all(ok.values()):
            self.climb = min(len(HOLD), self.climb + 1)
            self.plings += 1
            if self.plings <= FATIGUE_PLINGS or self.climb in (1, 3, 5):
                ev += self._tone(((HOLD[self.climb - 1], HOLD_MS),))
        else:
            self.climb = max(0, self.climb - 1)          # one step down, silently
        return ev

    def close(self, now):
        """The step ends (the next cue, or the take is kept): hands that held their spot score +1 each."""
        ev, made = [], []
        for side, n in self.rounds.items():
            if n and self.hits.get(side, 0) >= SPOT_MIN_HITS:
                made.append(side)
                pts = self.per_take.setdefault(self.take, {})
                pts[side] = pts.get(side, 0) + 1
                self.popups.append(dict(side=side, text="+1", t0=now))
        if made and len(made) == len(self.rounds):
            ev += self._tone(SPOT_DONE)
        self.hits, self.rounds, self.climb = {}, {}, 0
        return ev

    def take_extra(self, take):
        """0..SPOT_MAX_EXTRA for a take: the mean over the hands that were judged of the steps they held, capped.
        Nothing judged (blind pose, check off) = 0: the floor is already paid."""
        sides = self.judged.get(take)
        if not sides:
            return 0
        pts = self.per_take.get(take, {})
        extra = min(SPOT_MAX_EXTRA, int(round(sum(pts.get(s, 0) for s in sides) / len(sides))))
        self.last_pts = {s: pts.get(s, 0) for s in sides}
        return extra

    def live(self, now):
        """Pop-ups still showing: [(side, text, age)]."""
        self.popups = [p for p in self.popups if now - p["t0"] <= POPUP_S]
        return [(p["side"], p["text"], now - p["t0"]) for p in self.popups]


class Game:
    """One run in one mode. observe() takes every new status.json; tick() is called about ten times a second."""

    def __init__(self, mode, store, key, name="", now=None, sounds=True, ctx=""):
        assert mode in MODES
        self.mode, self.store, self.key, self.name, self.sounds = mode, store, key, name, sounds
        self.ctx = ctx                 # "room+light": a take in a new room or light is new again (coverage we need)
        self.t0 = now or time.time()
        self.points = 0
        self.takes = 0
        self.clean = 0
        self.groups = 0
        self.streak = 0                # clean takes in a row
        self.best_streak = 0
        self.last = None               # (points, reasons, mult) of the take just kept
        self.counted = set()
        self.awarded = set()           # groups whose bonus is paid
        self.last_group = None         # group just paid (the card says "+20")
        self.intro_shown = False
        self.ts = stamp(now)
        self.new_badges = []
        self.total_before = store.total_takes(key)
        self.week_before = store.week_groups(key, self.t0)
        self.place, _, self.light = ctx.partition("+")
        self.rooms0, self.lights0, _ = store.rooms_lights(key)     # before this run: "new" means new to the grid
        self.cells0 = store.cells(key)
        self.paid = set()              # room / light bonuses paid this run
        self.group_bonus = []          # [(text, points)] of the group just paid, for the card
        self.bonus_total = 0
        self.mult_before = 1.0
        self.spot = Spot(sounds)

    # ---- events: lists of ("tone", ((freq, ms), ...)); the app plays them on its own thread
    def _tones(self, *seq):
        return [("tone", tuple(seq))] if self.sounds and seq else []

    def observe(self, st, now=None):
        """A new status.json. Returns events. Counts a take once, when its last part is kept."""
        now = now or time.time()
        ev = []
        phase = st.get("phase")
        if phase in ("finished", "ended") and st.get("kept"):
            ev += self.group_done("finished", st.get("kept"), st.get("group"))
        if phase == "kept" and st.get("shot") not in (None, "ref", "practice") and not st.get("more"):
            key = (st.get("group"), st.get("shot"))
            if key not in self.counted:
                self.counted.add(key)
                ev += self._take(st, now)
        return ev

    def _take(self, st, now=None):
        clean = bool(st.get("ok")) and not st.get("failed")      # a retake that ends clean earns it too
        take = f"{st.get('group')}:{st.get('shot')}"
        here = f"{take}@{self.ctx}"
        seen_here = self.store.seen(self.key, here)
        new_pose = not self.store.seen_anywhere(self.key, take)
        self.store.mark_seen(self.key, here)
        moves = str(st.get("group")) in MOVE_GROUPS
        self.spot.close(now or time.time())
        self.spot.last_pts = {}
        extra = st.get("spot_extra", self.spot.take_extra((st.get("group"), st.get("shot"))))
        pts, reasons, mult = take_points(clean, seen_here, self.groups, moves, extra)
        if new_pose:
            pts += NEW_POSE
            reasons.append("new pose")
        elif not seen_here:
            reasons.append("new room or light")
        self.points += pts
        self.takes += 1
        if clean:
            self.clean += 1
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
        else:
            self.streak = 0            # restarts quietly: no message, no sound, no loss
        self.last = (pts, reasons, mult)
        self.mult_before = mult
        if self.mode == "stars":       # one sound per take: the highest of new > clean > kept
            return self._tones(*(CHIME_NEW if new_pose else CHIME_CLEAN if clean else CHIME))
        return self._tones(*CHIME)

    def spot_tick(self, st, ok, new_round, now=None):
        """The live check's state for the pling and pop-ups (stars mode only; score mode stays quiet)."""
        if self.mode != "stars":
            return []
        return self.spot.tick(st, ok, new_round, now or time.time())

    def _pay_group_bonuses(self):
        """The flat bonuses of a finished group: room, light, week. Returns [(text, points)]."""
        out = []
        if self.place and self.place not in self.rooms0 and ("room", self.place) not in self.paid:
            self.paid.add(("room", self.place))
            out.append(("New room", NEW_ROOM))
        known = self.lights0.get(self.place, set())
        if self.light and self.light not in known and len(known) < MAX_NEW_LIGHTS and ("light", self.place, self.light) not in self.paid:
            self.paid.add(("light", self.place, self.light))
            out.append(("New light", NEW_LIGHT))
        if self.week_before + self.groups == WEEK_GOAL:
            out.append(("Weekly goal", WEEK_BONUS))
        return out

    def badges_now(self):
        rooms, lights, groups = self.store.rooms_lights(self.key)
        have = []
        if len(rooms) >= 3:
            have.append("3 rooms")
        if any(len(v) >= 2 for v in lights.values()):
            have.append("2 lights")
        if len(groups) >= 10:
            have.append("10 groups")
        return have

    def group_done(self, outcome, kept, group=None):
        """A group finished (the recorder's "finished" status shows it at once; the app calls this again when the
        run ends: a group is paid once). Returns events."""
        gkey = group if group is not None else f"n{len(self.awarded)}"
        if outcome == "finished" and kept and gkey not in self.awarded:
            self.awarded.add(gkey)
            self.groups += 1
            self.group_bonus = [("Group done", GROUP_DONE)] + self._pay_group_bonuses()
            self.points += sum(p for _, p in self.group_bonus)
            self.last_group = gkey
            have = set(self.store.person(self.key)["badges"])
            for b in self.badges_now():
                if b not in have:
                    self.new_badges.append(b)
                    self.store.person(self.key)["badges"].append(b)
            return self._tones(*CHIME_GROUP)
        return []

    # ---- what the card and the done screen show
    def chip(self, st=None, now=None):
        """A short right-aligned text on the card's top line (ASCII, 14 characters at most)."""
        m = multiplier(self.groups)
        if self.mode == "stars" and m > 1 and self.points < 1000:
            return f"x{m:.1f} · {self.points} pts"
        return f"{self.points} pts"

    def bar_text(self, st):
        """The wording of the green "Saved" bar in the modes that show points (28 characters at most), or None."""
        if st.get("phase") == "kept" and self.last and not st.get("more"):
            pts = self.last[0]
            m = self.last[2]
            return f"Saved ✓ · +{pts}" + (f" · x{m:.1f}" if m > 1 else "")
        if st.get("phase") in ("finished", "ended") and self.last_group is not None:
            return f"Group done · +{sum(p for _, p in self.group_bonus)}"
        return None

    def group_text(self):
        """Extra sentences for the "group done" card."""
        if self.last_group is None:
            return ""
        extra = " ".join(f"{t}." for t, _ in self.group_bonus[1:])
        n = sum(p for _, p in self.group_bonus)
        return f"Group bonus: {n} points. " + (extra + " " if extra else "") + f"{self.points} points in all."

    def intro_text(self):
        return INTRO[self.mode]

    def intro_bar(self):
        best = self.store.best(self.key)
        return f"Best to beat · {best}" if best else "First run · set a score"

    def breakdown(self):
        """The take just kept as short sentences for the card (score mode), or ""."""
        if not self.last:
            return ""
        pts, reasons, mult = self.last
        out = [f"+{pts} points."]
        if "seen before" in reasons:
            out.append("Seen before.")
        if "clean" in reasons:
            out.append("Clean take.")
        if "new pose" in reasons:
            out.append("New pose.")
        if "new room or light" in reasons:
            out.append("New room or light.")
        for r in reasons:
            if r.startswith("spot "):
                out.append(f"Spot {r[5:]}.")
        if self.spot.last_pts:
            out.append(f"Left {self.spot.last_pts.get('left', 0)}, right {self.spot.last_pts.get('right', 0)}.")
        if mult > 1:
            out.append(f"Visit x{mult:.1f}.")
        return " ".join(out)

    def seconds(self, now=None):
        return max(0.0, (now or time.time()) - self.t0)

    def summary(self, now=None, tip=None):
        """Lines for the done screen: what you got, against your best and the board, then a badge, the tip for the
        next run ("Most points next time · Living room · Natural light only") or the mode's own line."""
        n = self.takes
        lines = [f"{LABEL[self.mode]} mode · {self.points} points · {n} take{'s' if n != 1 else ''}"]
        before = self.store.best(self.key, skip_ts=self.ts)
        if not before:
            lines.append("First run. This is your best so far.")
        elif self.points > before:
            lines.append(f"New best! The one before was {before} points.")
        else:
            lines.append(f"Your best is {before} points. {before - self.points + 1} more to beat it.")
        cells = self.store.cells(self.key)
        gained = cells - self.cells0
        lines.append(f"Grid cells · {cells}" + (f" · {gained} new" if gained else ""))
        place, of = self.store.rank(self.key)
        if of > 1:
            lines.append(f"Place {place} of {of} on the board.")
        for b in self.new_badges:
            lines.append(f"New badge · {b}")
        if tip and not self.new_badges:
            lines.append(tip)
        if self.mode == "stars":
            goal = self.week_before + self.groups
            lines.append(f"Weekly goal · {min(goal, WEEK_GOAL)} of {WEEK_GOAL} groups" + (" ✓" if goal >= WEEK_GOAL else ""))
            if self.best_streak > 1:
                lines.append(f"Best streak · {self.best_streak} clean takes")      # shown for fun, scores nothing
        else:
            lines.append(f"{self.clean} of {n} clean on the first try" if n else "No takes kept")
        return lines

    def finish(self, now=None):
        """Saves the run (only when something was kept). Returns True if saved."""
        if not self.takes:
            return False
        run = dict(ts=self.ts, week=iso_week(now), mode=self.mode, scoring=SCORING, points=self.points, takes=self.takes, cells=self.store.cells(self.key),
                   clean=self.clean, groups=self.groups, seconds=int(self.seconds(now)))
        self.store.add_run(self.key, self.name, run)
        return True

    def personal_best(self):
        return self.store.best(self.key, skip_ts=self.ts)
