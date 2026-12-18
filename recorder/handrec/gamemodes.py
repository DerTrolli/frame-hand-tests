"""Game modes for the recording app (design: docs/GAME-MODES.md). Pure logic, no pictures and no sound output: the
app feeds in the recorder's status.json updates and plays the tones this module asks for.

Rules that hold for every mode (Trolli, Dec 17/18, and the research page "Making hand recording fun"):
- Points never depend on a hand finder. They come from what the recorder itself reports: a take was kept, its checks
  passed on the first try, a pose is new for this person, a group was finished.
- Points never go down and a stopped take costs nothing. A broken combo restarts quietly.
- Own score and a local leaderboard on the headset only. The file lives in ~/.config/trolli-tools, never in the
  recordings folder, so pc_pull.sh never copies it. It holds names, numbers and ratings, never motion.
- No timing pressure on holds: the beat is slow and every hold is quiet.

Modes: "stars" (chimes, streak, weekly goal, badges), "beat" (a slow metronome while the hands move, silence for
holds: "statues"), "score" (the points of every take shown at once, with the reasons). "off" is the plain app.
"rotate" is not a mode: the app picks the mode this person has played least (rotate_pick).
"""
import json
import os
import time
from datetime import datetime

MODES = ("stars", "beat", "score")
CHOICES = ("off",) + MODES + ("rotate",)
LABEL = {"off": "Off", "stars": "Stars", "beat": "Beat", "score": "Score", "rotate": "Rotate"}
BLURB = {"off": "No game. The plain recording app.",
         "stars": "Chimes after each take, a streak of clean takes, a weekly goal and badges.",
         "beat": "A slow beat while you move. When it stops, hold still.",
         "score": "Points after every take, with the reasons.",
         "rotate": "A different mode each run: the one this person played least."}

SHORT = {"off": "plain app", "stars": "points, streak", "beat": "points, slow beat", "score": "points, reasons",
         "rotate": "rotating"}

INTRO = {"stars": "Earn points for every kept take. Clean takes in a row earn more. A chime plays after each take.",
         "beat": "A slow beat plays while you move. When it stops, hold still. Points come from kept takes.",
         "score": "Every kept take shows its points. Clean first tries earn more. New poses and rooms earn more."}
HOWTO = "Kept take 10. Clean first try +5. New pose, room or light +5. Group done +20."

BASE = 10            # a kept take
CLEAN = 5            # all checks passed on the first try
NEW_POSE = 5         # first time this person records this take
GROUP_DONE = 20      # a group finished without stopping
COMBO_STEP = 0.1     # each clean take in a row adds this to the multiplier ...
COMBO_MAX = 0.5      # ... up to this
WEEK_GOAL = 3        # groups a week (Supernatural also goes by weeks, not days)
BADGES = (10, 25, 50, 100, 250, 500)    # total kept takes
BPM = 60             # slow on purpose: motion blur and rushed poses are worse data
BEAT_ACCENT = 4
HOLD_AFTER_S = 3.0   # a cue that stays the same this long is a hold: the beat stops (statue)
KEEP_RUNS = 200

CHIME = ((988, 70), (1319, 110))        # kept
CHIME_CLEAN = ((988, 70), (1319, 70), (1760, 130))
CHIME_GROUP = ((784, 90), (988, 90), (1319, 90), (1568, 180))
TICK = (660, 40)
TICK_ACCENT = (880, 60)
FREEZE = ((520, 140),)
MOVE = ((740, 60),)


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

    def seen_anywhere(self, key, take_id):
        """Has this person recorded this take in any room and light? (entries are "group:shot@room+light")"""
        return any(x.startswith(take_id + "@") for x in self.person(key)["seen"])

    def mark_seen(self, key, take):
        p = self.person(key)
        if take not in p["seen"]:
            p["seen"].append(take)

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
        return max((r.get("points", 0) for r in self.person(key)["runs"] if r.get("ts") != skip_ts), default=0)

    def rank(self, key):
        """(place, of) of this person's best run among everyone with a run; (0, 0) without a run."""
        best = {k: max((r.get("points", 0) for r in p["runs"]), default=0) for k, p in self.d["people"].items()}
        best = {k: v for k, v in best.items() if v > 0}
        if key not in best:
            return 0, 0
        return 1 + sum(1 for v in best.values() if v > best[key]), len(best)

    def board(self, limit=5):
        """Best single run of every person with a run, best first: [(name, points, mode)]."""
        rows = []
        for key, p in self.d["people"].items():
            best = max(p["runs"], key=lambda r: r.get("points", 0), default=None)
            if best and best.get("points", 0) > 0:
                rows.append((p.get("name") or "Person " + key.lstrip("p"), best["points"], best.get("mode", "")))
        rows.sort(key=lambda r: -r[1])
        return rows[:limit]


def stamp(now=None):
    return datetime.fromtimestamp(now or time.time()).strftime("%Y-%m-%d %H:%M")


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


def multiplier(streak):
    return 1.0 + min(COMBO_MAX, COMBO_STEP * streak)


def take_points(clean, new, streak):
    """(points, reasons) for one kept take. `streak` = clean takes in a row BEFORE this one. Never negative."""
    mult = multiplier(streak if clean else 0)
    raw = BASE + (CLEAN if clean else 0) + (NEW_POSE if new else 0)
    reasons = ["kept"] + (["clean"] if clean else []) + (["new pose"] if new else [])
    return int(round(raw * mult)), reasons, mult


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
        self.beat_t0 = None
        self.beat_n = 0
        self.cue, self.cue_since = None, None
        self.frozen = False

    # ---- events: lists of ("tone", ((freq, ms), ...)); the app plays them on its own thread
    def _tones(self, *seq):
        return [("tone", tuple(seq))] if self.sounds and seq else []

    def observe(self, st, now=None):
        """A new status.json. Returns events. Counts a take once, when its last part is kept."""
        now = now or time.time()
        ev = []
        phase = st.get("phase")
        cue = (st.get("shot"), st.get("cue"))
        if cue != self.cue:
            self.cue, self.cue_since = cue, now
            if self.mode == "beat" and phase == "recording" and st.get("step") != "count":
                ev += self._tones(*MOVE)
        if phase != "recording" or st.get("step") == "count":
            self.beat_t0 = None
            self.frozen = False
        elif self.beat_t0 is None:
            self.beat_t0, self.beat_n = now, 0
        if phase in ("finished", "ended") and st.get("kept"):
            ev += self.group_done("finished", st.get("kept"), st.get("group"))
        if phase == "kept" and st.get("shot") not in (None, "ref", "practice") and not st.get("more"):
            key = (st.get("group"), st.get("shot"))
            if key not in self.counted:
                self.counted.add(key)
                ev += self._take(st)
        return ev

    def _take(self, st):
        clean = bool(st.get("ok")) and not st.get("failed") and not st.get("attempt")
        take = f"{st.get('group')}:{st.get('shot')}"
        here = f"{take}@{self.ctx}"
        new = not self.store.seen(self.key, here)
        elsewhere = new and self.store.seen_anywhere(self.key, take)
        self.store.mark_seen(self.key, here)
        pts, reasons, mult = take_points(clean, new, self.streak)
        if elsewhere:
            reasons = [("new room or light" if r == "new pose" else r) for r in reasons]
        self.points += pts
        self.takes += 1
        if clean:
            self.clean += 1
            self.streak += 1
            self.best_streak = max(self.best_streak, self.streak)
        else:
            self.streak = 0            # restarts quietly: no message, no sound, no loss
        self.last = (pts, reasons, mult)
        total = self.total_before + self.takes
        for b in BADGES:
            if total >= b and b > self.total_before and b not in self.new_badges:
                self.new_badges.append(b)
        if self.mode == "stars":
            return self._tones(*(CHIME_CLEAN if clean else CHIME))
        if self.mode == "score":
            return self._tones(*CHIME)
        return []

    def group_done(self, outcome, kept, group=None):
        """A group finished (the recorder's "finished" status shows it at once; the app calls this again when the
        run ends: a group is paid once). Returns events."""
        gkey = group if group is not None else f"n{len(self.awarded)}"
        if outcome == "finished" and kept and gkey not in self.awarded:
            self.awarded.add(gkey)
            self.groups += 1
            self.points += GROUP_DONE
            self.last_group = gkey
            return self._tones(*CHIME_GROUP)
        return []

    def tick(self, st, now=None):
        """About ten times a second while a run is on. The beat: a tick every beat while the hands move, nothing
        while a cue has stayed the same for HOLD_AFTER_S (a hold: freeze)."""
        if self.mode != "beat" or self.beat_t0 is None:
            return []
        now = now or time.time()
        was = self.frozen
        self.frozen = self.cue_since is not None and now - self.cue_since >= HOLD_AFTER_S
        ev = []
        if self.frozen:
            if not was:
                ev += self._tones(*FREEZE)
            return ev
        due = int((now - self.beat_t0) * BPM / 60.0)
        if due > self.beat_n:
            self.beat_n = due
            ev += self._tones(TICK_ACCENT if due % BEAT_ACCENT == 0 else TICK)
        return ev

    # ---- what the card and the done screen show
    def chip(self, st=None, now=None):
        """A short right-aligned text on the card's top line (ASCII, 14 characters at most)."""
        if self.mode == "beat":
            if st and st.get("phase") == "recording" and st.get("step") != "count":
                if self.frozen:
                    return "Freeze"
                return f"Beat {self.beat_n % BEAT_ACCENT + 1}"
            return f"{self.points} pts"
        if self.mode == "stars":
            return f"Streak {self.streak}" if self.streak > 1 else f"{self.points} pts"
        return f"{self.points} pts"

    def bar_text(self, st):
        """The wording of the green "Saved" bar in the modes that show points (28 characters at most), or None."""
        if st.get("phase") == "kept" and self.last and not st.get("more"):
            pts = self.last[0]
            return f"Saved ✓ · +{pts}" + (f" · streak {self.streak}" if self.streak > 1 else "")
        if st.get("phase") in ("finished", "ended") and self.last_group is not None:
            return f"Group done · +{GROUP_DONE}"
        return None

    def group_text(self):
        """Extra sentences for the "group done" card."""
        return f"Group bonus: {GROUP_DONE} points. {self.points} points in all." if self.last_group is not None else ""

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
        if "clean" in reasons:
            out.append("Clean take.")
        if "new pose" in reasons:
            out.append("New pose.")
        if "new room or light" in reasons:
            out.append("New room or light.")
        if mult > 1:
            out.append(f"Combo x{mult:.1f}.")
        return " ".join(out)

    def seconds(self, now=None):
        return max(0.0, (now or time.time()) - self.t0)

    def summary(self, now=None):
        """Lines for the done screen: what you got, against your best and the board, then the mode's own line."""
        n = self.takes
        lines = [f"{LABEL[self.mode]} mode · {self.points} points · {n} take{'s' if n != 1 else ''}"]
        before = self.store.best(self.key, skip_ts=self.ts)
        if not before:
            lines.append("First run. This is your best so far.")
        elif self.points > before:
            lines.append(f"New best! The one before was {before} points.")
        else:
            lines.append(f"Your best is {before} points. {before - self.points + 1} more to beat it.")
        place, of = self.store.rank(self.key)
        if of > 1:
            lines.append(f"Place {place} of {of} on the board.")
        for b in self.new_badges:
            lines.append(f"New badge · {b} takes")
        if self.mode == "stars":
            goal = self.week_before + self.groups
            lines.append(f"Weekly goal · {min(goal, WEEK_GOAL)} of {WEEK_GOAL} groups" + (" ✓" if goal >= WEEK_GOAL else ""))
            if self.best_streak > 1:
                lines.append(f"Best streak · {self.best_streak} clean takes")
        elif self.mode == "beat":
            lines.append(f"Moved with the beat · {self.clean} clean take{'s' if self.clean != 1 else ''}")
        else:
            lines.append(f"{self.clean} of {n} clean on the first try" if n else "No takes kept")
        return lines

    def finish(self, now=None):
        """Saves the run (only when something was kept). Returns True if saved."""
        if not self.takes:
            return False
        run = dict(ts=self.ts, week=iso_week(now), mode=self.mode, points=self.points, takes=self.takes,
                   clean=self.clean, groups=self.groups, seconds=int(self.seconds(now)))
        self.store.add_run(self.key, self.name, run)
        return True

    def personal_best(self):
        return self.store.best(self.key, skip_ts=self.ts)
