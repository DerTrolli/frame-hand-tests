"""The eye run "pupils" (Dec 26, /mnt/project-files/eye-tracking/EYE-RUN-V3-PUPILS.md; replaces section 9 of the V3
spec): `eyes --run pupils`, routine pupils-v3, its own three runs. Babble's pupil model reads about 6 mm in the dark
and 3 mm in the bright, and too small as soon as a lid covers the pupil; this run brackets every squint with open eyes
at the same brightness, at dark, mid and bright, so the true size can be taken from both sides.

Rules for the whole run:
- The full-view screen (the screen test's overlay) is on from the first step to the end; the brightness changes only
  where the script says so. Levels are settings (dark 0, mid 0.5, bright 1), never measured brightness.
- No card and no drawing (a bright card changes the light): only the gaze dot at 2 m. Cues by voice, starts and ends
  by the quiet tones.
- Live values are saved, never judged: no hints, no restarts, no waiting for a fit.
- The voice speaks only in open parts, never in the last BEFORE_SQUINT_S before a squint, never during one; "laugh" and
  "angry squint" are followed by one tick and a second.
- Quick changes go through the panel's own command (eyes.Screen.quick), which refuses one within 4 s of the last and
  more than 6 while the screen is shown; the app checks the same limits before it asks (eyes.QuickLimit).
"""
import os
import time

import eyes
import eyes3
import eyesound
from eyes import Refused

DARK, MID, BRIGHT = 0.0, 0.5, 1.0
LEVEL_NAMES = {DARK: "dark", MID: "mid", BRIGHT: "bright"}
LEVEL_ORDERS = [(DARK, MID, BRIGHT), (MID, BRIGHT, DARK), (BRIGHT, DARK, MID)]   # each level first once in 3 wears
GLIDE_S = 3.0             # between levels (the panel's slow glide: 3 s per full step at the most)
FADE_IN_S = 3.0
ADAPT_S = 8.0             # getting used to a new level before its first open part
BEFORE_SQUINT_S = 2.0     # no voice this long before a squint
ONSET_S = 1.0             # squint and laugh holds start at the tone: their first second still shows the face moving
SQUINT_LABELS = ("laugh", "evil_squint")
LIMIT_S = 360             # at most 6 minutes with the real voices, waits not counted
AHEAD = (0.0, eyes.DOT_LAYOUT_PITCH)       # the dot straight ahead for parts 0-3: the layout centre
DOT_M = eyes.DOT_DIST_M

LINES = {
    "intro": "Pupil run. Sit down and look at the dot. The screen goes dark and bright, so you will not see the room. "
             "Squint only when I say, and open your eyes normally at the low tone.",
    "reference": "Look at the dot, eyes normally open.",
    "shut": eyes3.LINES3["shut"],           # Trolli, Dec 26: no tick or tone while shut, the voice says when to open
    # redesign (Dec 27): read as an instruction before; now it says it is allowed
    "flash": "Now it gets dark and bright quickly. If it bothers you, you can close your eyes or take the headset off.",
    "light": "Keep your eyes normally open on the dot.",
    "level": "The light changes. Keep your eyes normally open.",
    "laugh": "Now laugh with a wide grin.",
    "squint": "Now squint angrily.",
    "hum": eyes3.LINES3["hum_intro"],
    "slow": eyes3.SLOW_CUE,                 # the end of "in 3, 2, 1" is the go: the hum starts there
    "again": eyes3.LINES3["again"],
    "down": "Follow the dot down with your eyes. Keep your head still.",
    "down_laugh": "When the dot moves down, follow it and laugh.",
    "side": "Follow the dot to the side with your eyes. Keep your head still.",
    "done": "Pupil run done. Thank you.",
}


def step(kind, label=None, seconds=0.0, part=None, **kw):
    """kind: screen (level, how quick | glide | fade), open (an open part; say: spoken at its start; squint_next:
    no voice in its last BEFORE_SQUINT_S, then one tick a second before the end), hold (a squint, shut or laugh: start
    and done tones), hum, dot (a gaze dot hold), say (a line between parts, waited for)."""
    return dict(kind=kind, label=label, seconds=seconds, part=part, **kw)


def script(wear, flash=True, cut=0):
    """The run's steps. cut 1: part 5 out; cut 2: also the second squint pair of every level in part 2."""
    S = [step("screen", level=MID, how="fade", seconds=FADE_IN_S, part=0)]
    # 0. reference, at mid
    S += [step("open", "normal_open", 5, 0, say=LINES["reference"], ref=True),
          step("open", "normal_open", 0, 0, say=LINES["shut"], min_s=0),
          step("hold", "shut", 3, 0, settle_s=eyes3.SHUT_SETTLE_S, after_say=eyes3.LINES3["open_eyes"]),
          step("open", "normal_open", 3, 0)]
    # 1. quick light changes (never with --no-flash)
    if flash:
        S += [step("say", text=LINES["flash"], part=1)]
        for k, (lv, sec) in enumerate([(DARK, 8), (BRIGHT, 5), (DARK, 8), (BRIGHT, 5), (DARK, 8)]):
            S += [step("screen", level=lv, how="quick", part=1),
                  step("open", "normal_open", sec, 1, say=LINES["light"] if k == 0 else None, repeat=k + 1)]
    # 2. squints bracketed at three levels
    order = LEVEL_ORDERS[(wear - 1) % 3]
    for lv in order:
        S += [step("screen", level=lv, how="glide", seconds=GLIDE_S, part=2),
              step("open", "normal_open", ADAPT_S, 2, phase="adapt", say=LINES["level"])]
        pairs = 1 if cut >= 2 else 2
        S += [step("open", "normal_open", 5, 2, say=LINES["laugh"], squint_next=True)]
        for r in range(1, pairs + 1):
            S += [step("hold", "laugh", 4, 2, repeat=r),
                  step("open", "normal_open", 4, 2, say=LINES["squint"], squint_next=True, repeat=r),
                  step("hold", "evil_squint", 4, 2, repeat=r, strength="strong")]
            if r < pairs:
                S += [step("open", "normal_open", 4, 2, say=LINES["laugh"], squint_next=True, repeat=r)]
        S += [step("open", "normal_open", 5, 2, repeat=pairs)]
    # 3. slow close at mid, with the hum
    S += [step("screen", level=MID, how="glide", seconds=GLIDE_S, part=3),
          step("say", text=LINES["hum"], part=3)]
    for r in (1, 2, 3):
        # the end of "in 3, 2, 1" is the go (eye thread, review of fac2044): start_neutral first, then the cue, and
        # the hum starts as the cue ends (no tick, no wait)
        S += [step("open", "normal_open", 0, 3, say=LINES["slow"] if r == 1 else LINES["again"], count_go=True,
                   min_s=0),
              step("hum", "slow_close", eyesound.curve_seconds("slow"), 3, curve="slow", repeat=r),
              step("open", "normal_open", 3, 3, repeat=r)]
    # 4. looking down, at mid (degrees from straight ahead, without the layout's -5)
    S += [step("say", text=LINES["down"], part=4)]
    S += [step("dot", "gaze_dot", 2.5, 4, at=(0.0, float(p))) for p in (0, -10, -15, -20, -25, -30)]
    S += [step("dot", "gaze_dot", 3, 4, at=(0.0, 0.0), say=LINES["down_laugh"], squint_next=True),
          step("hold", "laugh", 4, 4, at=(0.0, -15.0), repeat=1),
          step("dot", "gaze_dot", 3, 4, at=(0.0, 0.0), squint_next=True),
          step("hold", "laugh", 4, 4, at=(0.0, -25.0), repeat=2),
          step("dot", "gaze_dot", 3, 4, at=(0.0, 0.0))]
    # 5. outward, once
    if cut < 1:
        S += [step("say", text=LINES["side"], part=5)]
        for side in (1, -1):
            S += [step("dot", "gaze_dot", 1.5, 5, at=(side * float(y), 0.0)) for y in (12, 14, 16, 18, 20, 24)]
            S += [step("dot", "gaze_dot", 2, 5, at=(0.0, 0.0))]
    return S


def quick_changes(steps):
    return sum(1 for s in steps if s["kind"] == "screen" and s.get("how") == "quick")


def run_seconds(steps, speech=lambda t: 0.0):
    """The run's time as the runner spends it: a line said in an open part counts inside that part (the part grows
    only where the line and the quiet 2 s before a squint don't fit); lines between parts add their own time.
    speech(text) -> seconds; the intro and the closing line are not in here."""
    t = 0.0
    for s in steps:
        if s["kind"] in ("open", "dot"):
            sp = speech(s["say"]) if s.get("say") else 0.0
            t += max(s["seconds"], sp + BEFORE_SQUINT_S) if s.get("squint_next") else max(s["seconds"], sp)
            t += eyes3.COUNT_S if s.get("count_go") else 0.0
        elif s["kind"] in ("hold", "hum"):
            t += s["seconds"] + (s.get("settle_s") or 0.0) + (speech(s["after_say"]) if s.get("after_say") else 0.0)
        elif s["kind"] == "say":
            t += speech(s["text"])
        elif s["kind"] == "screen" and s.get("how") in ("glide", "fade"):
            t += s["seconds"]
    return round(t, 3)


def fixed_seconds(steps):
    """Speech not counted."""
    return run_seconds(steps)


def spoken(steps):
    out = [LINES["intro"]]
    for s in steps:
        if s.get("say") or s.get("text"):
            out.append(s.get("say") or s.get("text"))
        if s.get("after_say"):
            out.append(s["after_say"])
    return out + [LINES["done"]]


def spoken_lines():
    out = set(LINES.values())
    for w in (1, 2, 3):
        out |= {t for t in spoken(script(w)) if t}
    return sorted(out)


def length(wear=1, flash=True, cut=0, speech=eyes3.voice_seconds):
    st = script(wear, flash, cut)
    lines = spoken(st)
    secs = {t: speech(t) for t in set(lines)}
    missing = sorted(t for t, v in secs.items() if v is None)
    sp = sum(secs[t] or 0.0 for t in lines)
    fixed = fixed_seconds(st)
    total = run_seconds(st, lambda t: secs.get(t) or 0.0) + (secs[LINES["intro"]] or 0.0) + (secs[LINES["done"]] or 0.0)
    return dict(run="pupils", wear=wear, cut=cut, fixed_s=fixed, spoken_s=round(sp, 2), total_s=round(total, 2),
                limit_s=LIMIT_S, not_measured=missing, complete=not missing, quick_changes=quick_changes(st))


def auto_cut(wear=1, flash=True, speech=eyes3.voice_seconds):
    for cut in (0, 1, 2):
        r = length(wear, flash, cut, speech)
        if not r["complete"]:
            return dict(r, cut=0, why="voice files missing: nothing cut")
        if r["total_s"] <= LIMIT_S:
            return dict(r, why="inside the limit")
    return dict(r, why="over the limit even with every cut")


class EyeRunPupils(eyes3.EyeRunV3):
    """The pupils run: eyes3.EyeRunV3's plumbing (sounds, segments, dot), its own script; screen = eyes.Screen."""

    def __init__(self, *a, flash=True, cut="auto", speech=None, **kw):
        kw.pop("card", None)                      # never a card while the screen is on
        kw.pop("winks", None)
        kw.pop("hold_view", None)
        kw.pop("run", None)
        sounds = kw.pop("sounds", None)
        resume = kw.pop("resume", None)
        eyes.EyeRun.__init__(self, *a, **kw)
        self.pausable = True            # a pause starts the pupils run again from its beginning (its light levels
        self.item_map, self.resume = [], resume     # and the screen belong together)
        if resume:
            self.meta["resume"] = dict(part=resume.get("part"), continues=resume.get("from"), first_section=0,
                                       repeated_references=[], off_in_pause=bool(resume.get("off_in_pause")),
                                       note="the pupils run starts again from its beginning after a pause")
        self.run_name = "pupils"
        self.length = None
        self.order_wear = (resume or {}).get("order_wear") or self.wear    # as eyes3: the first part's order
        if cut == "auto":
            self.length = auto_cut(self.order_wear, flash, speech or eyes3.voice_seconds)
            cut = self.length["cut"]
        self.flash, self.cut = flash, cut
        self.plan = script(self.order_wear, flash, cut)
        self.items = []
        self.steps = [("pupils", None, [], {"v3": True})]
        self.meta["routine"] = "pupils-v3"
        self.meta.update(order_wear=self.order_wear, cut=cut, flash=flash,
                         level_order=[LEVEL_NAMES[x] for x in LEVEL_ORDERS[(self.order_wear - 1) % 3]],
                         levels="settings: dark 0, mid 0.5, bright 1 (never measured brightness)")
        self.sounds, self.hold_view, self.short_repeats = sounds, None, True
        self.ref_down, self._ref_down_samples, self.dot_at, self.follow_log = None, [], None, []
        self._four, self._plan, self._done, self._ready_verdict = False, None, 0.0, None
        self.level_scale, self.full_holds, self.rehearsal = {}, {}, []
        self.quick = eyes.QuickLimit(min(1.0, self.scale))
        self.level, self.t_level = None, None
        self.card = None
        if self.screen is None:
            raise ValueError("the pupils run needs the screen overlay")

    def _planned(self):
        return fixed_seconds(self.plan)

    def _intro_line(self):
        return LINES["intro"]

    def _done_line(self):
        return LINES["done"]

    def _needs_dots(self):
        return True

    def _put_dot(self, at):
        yaw, pitch = at
        want = (yaw, pitch, DOT_M)
        if self.dot_at != want:
            self.dots.show(yaw, pitch, DOT_M, 0.0 if self.dot_at else eyes.DOT_GROW_S)
            self.dot_at = want

    def _seg3(self, s, k, phase, t0, t1, **extra):
        seg = self._seg(dict(s, cue=s.get("say"), dir=None, brows="neutral" if s["label"] != "laugh" else "free",
                             repeat=s.get("repeat")), k, s["label"], phase, t0, t1,
                        level=self.level, level_name=LEVEL_NAMES.get(self.level),
                        since_change_s=round((time.monotonic() - self.t_level), 2) if self.t_level else None,
                        part=s["part"], **extra)
        seg.pop("card", None)
        return seg

    def _screen(self, s):
        if s["how"] == "quick":
            why = self.quick.ask(time.monotonic(), True)
            if why:                         # never asked past the limits (the panel would refuse it too)
                raise Refused("screen", f"quick change refused by the app: {why}")
            self.screen.quick(s["level"])
        else:
            self.screen.set(s["level"], s["seconds"] * self.scale)
        self.level, self.t_level = s["level"], time.monotonic()

    def _open(self, s, k):
        """An open part: its line at the start (never in its last BEFORE_SQUINT_S if a squint follows: the part
        grows instead), then, before a squint, one tick a second before its end."""
        t0 = self.clock()
        if s.get("count_go"):           # start_neutral before the cue; the hum (next step) starts as the cue ends
            extra = self._neutral_second()
            self._neutral_next = extra
            if s.get("say"):
                self.say(s["say"])
                self.voice_wait()
            return self._seg3(s, k, s.get("phase") or "open", t0, self.clock(), said=s.get("say"), go="cue_end",
                              **extra)
        tm = time.monotonic()
        if s.get("say"):
            self.say(s["say"])
            self.voice_wait()
        need = s["seconds"] * self.scale
        if s.get("squint_next"):
            spoken_end = time.monotonic() - tm
            tail = max(BEFORE_SQUINT_S * self.scale, eyes3.COUNT_S * self.scale)
            need = max(need, spoken_end + tail)
        left = need - (time.monotonic() - tm)
        extra = {}
        if s.get("squint_next"):
            before_tick = left - eyes3.COUNT_S * self.scale
            if before_tick > 0:
                self._hold_scaled(before_tick, each=self._take_ref if s.get("ref") else None)
            self._sound("tick")
            extra = self._neutral_second()
            self._neutral_next = extra
        elif left > 0:
            self._hold_scaled(left, each=self._take_ref if s.get("ref") else None)
        if s.get("ref"):
            self._set_ref()
        phase = s.get("phase") or "open"
        return self._seg3(s, k, phase, t0, self.clock(), said=s.get("say"),
                          **({"tick_before_squint": True} if s.get("squint_next") else {}), **extra)

    def _neutral_second(self):
        """start_neutral (eye thread, Dec 27): the median lid over one second (COUNT_S) against normal open."""
        vals = []
        since = time.monotonic()
        ref = self.live_ref
        live = self.live is not None and not self.live.off and ref is not None

        def sample():
            v = self._live_now() if live else None
            if v is not None and (self.live.last_t or 0) >= since:
                x = self._mean_rel(v, ref)
                if x is not None:
                    vals.append(x)
        self._hold_scaled(eyes3.COUNT_S * self.scale, each=sample)
        med = sorted(vals)[len(vals) // 2] if vals else None
        return dict(start_neutral="no_data" if med is None else ("yes" if med >= eyes3.READY_MIN else "no"),
                    neutral_lid=round(med, 3) if med is not None else None, neutral_min=eyes3.READY_MIN)

    def _hold_scaled(self, secs, each=None):
        end = time.monotonic() + secs
        while True:
            self._check()
            if each:
                each()
            left = end - time.monotonic()
            if left <= 0:
                return
            self.sleep(min(0.05, left))

    def _steps(self):
        self._plan, self._done = self._planned(), 0.0
        self._put_dot(AHEAD)
        for k, s in enumerate(self.plan):
            kind = s["kind"]
            if kind == "screen":
                t0 = self.clock()
                self._screen(s)
                if s.get("seconds"):
                    self._hold(s["seconds"])
                    self._seg3(dict(s, label="normal_open"), k, "glide" if s["how"] != "fade" else "fade_in", t0,
                               self.clock(), to_level=s["level"], how=s["how"])
                continue
            if kind == "say":
                self.say(s["text"])
                self.voice_wait()
                continue
            if kind == "open":
                self._open(s, k)
                continue
            if kind == "dot":
                self._put_dot(s["at"])
                self._open(dict(s, label="gaze_dot"), k)       # segment "dot": shown degrees, no layout offset added
                continue
            if kind == "hold" and s["label"] == "shut":     # silent: closed until the voice says to open
                tries = eyes.CHECK["shut_tries"]            # the check as in the other runs (Dec 26 evening)
                for attempt in range(1, tries + 1):
                    if attempt > 1:
                        self.say(eyes3.LINES3["shut_again"])
                        self.say(LINES["shut"])
                        self.voice_wait()
                    t0 = self.clock()
                    self._hold(s.get("settle_s") or 0.0)
                    self._seg3(dict(s, label="normal_open"), k, "settle", t0, self.clock(), check_try=attempt)
                    t0 = self.clock()
                    res = self.shut_watch(s["seconds"])
                    t1 = self.clock()
                    if res["check"] == "open" and attempt < tries:
                        self._seg3(s, k, "broken", t0, t1, rule="shut", attempt=attempt, check="open",
                                   **self._shut_stats(res))
                        continue
                    check = "failed" if res["check"] == "open" else res["check"]
                    self._seg3(s, k, "hold", t0, t1, signal="voice", rule="shut", attempt=attempt, check=check,
                               **self._shut_stats(res))
                    if check == "failed":
                        self._flag(s, k, "eyes open in the shut hold", tries=tries,
                                   more_open_p50=res["more_open_p50"])
                    break
                if s.get("after_say"):
                    self.say(s["after_say"])
                    self.voice_wait()
                continue
            if kind == "hold":
                if s.get("at"):
                    self._put_dot(s["at"])
                snd = self._sound("start")
                t0 = self.clock()
                self._hold(s["seconds"])
                t1 = self.clock()
                done = self._sound("done")
                nn, self._neutral_next = getattr(self, "_neutral_next", None), None
                self._seg3(s, k, "hold", t0, t1, strength=s.get("strength"),
                           sounds=[x for x in (snd, done) if x], **({"start_neutral": nn["start_neutral"]} if nn else {}),
                           **({"onset_s": ONSET_S} if s["label"] in SQUINT_LABELS else {}))
                if s.get("at"):
                    self._put_dot((0.0, 0.0))
                continue
            if kind == "hum":
                t0 = self.clock()
                snd = self._sound("hum_" + s["curve"])
                self._hold(s["seconds"])
                nn, self._neutral_next = getattr(self, "_neutral_next", None), None
                self._seg3(s, k, "move", t0, self.clock(), curve=s["curve"], hum=snd,
                           **({"start_neutral": nn["start_neutral"]} if nn else {}))
                continue

    def write_manifest(self, outcome, result=None):
        super().write_manifest(outcome, result)
        import json
        p = os.path.join(self.manifest_dir(), "manifest.json")
        m = json.load(open(p))
        m["script"] = self.plan
        m["timing"] = dict(glide_s=GLIDE_S, adapt_s=ADAPT_S, before_squint_s=BEFORE_SQUINT_S, dot_m=DOT_M,
                           quick=eyes.QUICK)
        if self.live is not None:
            m["live"]["judged"] = "shut holds only"
            m["live_check"] = "saved; only the shut hold is judged (eyes.CHECK)"
        m.pop("card", None)
        tmp = p + ".tmp"
        with open(tmp, "w") as f:
            json.dump(m, f, indent=1)
        os.replace(tmp, p)
