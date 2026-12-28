"""Eyes test run (draft, Dec 25; spec /mnt/project-files/eye-tracking/EYES-RECORDING-SPEC.md).

One spoken run of eye expressions (laugh squint, evil squint and others) for Trolli's three test wears, to learn
whether the Frame's eye cameras tell them apart. No camera code here: Babble Frame Runtime records the eye cameras;
this is a client of its local capture socket (protocol 2, runtime/src/capture/capture_protocol.cpp):
  one JSON object per line; hello first; start {"routine": "eye", "meta"} -> started {session, dir};
  segment {label, start_ns, end_ns (CLOCK_MONOTONIC ns), step, phase}; stop -> later a "stopped" event with frames
  and dropped per source; status events every second while it records; if our connection drops, Babble stops.

Privacy, fixed: we never send the "upload" op and never put "consent" in Babble's start (Babble refuses to upload a
session without it). Our own eye consent (its own text and version, not the hand consent) goes in our manifest,
~/eye-shots/<session>/manifest.json, next to Babble's session folder. Hand and eye recording never run at once.
"""
import collections
import json
import os
import random
import struct
import shutil
import socket
import subprocess
import threading
import time

import eyecard

PROTOCOL = 2
try:
    from headwatch import MESSAGES as HEAD_MESSAGES
except ImportError:         # tests that run eyes.py alone
    HEAD_MESSAGES = {}
CONSENT_VERSION = "eyes-1"
CONSENT_APPROVED = True         # Trolli approved this wording on Dec 25 (English; German in lang_de.json)
CONSENT_TEXT = ("This records close-up pictures of your eyes and the skin around them. Eye pictures can identify you. "
                "They are used only to train and test eye tracking for this headset. They stay on this headset and "
                "on Trolli's own computers. They are never uploaded or shared. You can delete them at any time.")
WEARS = 3                       # Trolli's three test runs, headset off and on between them

POINTS = ("Middle.", "Left.", "Right.", "Up.", "Down.")


def _rep(n, ramp, hold, rest, cue, strength="normal", again=True, first=1):
    """n repeats of ramp / hold / rest; each part carries the asked strength (light | normal | strong) and its repeat
    number (from `first`)."""
    out = []
    for k in range(n):
        out += [("ramp", ramp, cue if k == 0 or not again else "Again.", strength, first + k),
                ("hold", hold, "Hold.", strength, first + k), ("rest", rest, "Relax.", strength, first + k)]
    return out


# The gaze dots (Dec 25, GAZE-DOTS-SPEC): where the wearer really looks, to compare SteamVR's gaze between wears.
# 13 positions (yaw, pitch degrees; yaw + right, pitch + up) as kDots13 in the Babble fork (gaze_fit.h), around a
# layout centre 5 degrees below straight ahead; shown twice, the second time in another order (seeded by the wear);
# per dot 0.25 s grow, 0.6 s settle, 1.0 s hold (the hold is the segment). No click or pinch anywhere in it.
DOTS13 = [(0, 0), (-12, 0), (12, 0), (0, 9), (0, -9), (-30, 0), (30, 0), (0, 20), (0, -24), (-24, 18), (24, 18),
          (-24, -18), (24, -18)]
DOT_LAYOUT_PITCH, DOT_DIST_M, DOT_GROW_S, DOT_SETTLE_S, DOT_HOLD_S = -5.0, 2.0, 0.25, 0.6, 1.0


def dot_orders(wear):
    """Two different orders of the 13 dots, the same every time for this wear number."""
    rng = random.Random(f"eyes-dots-{wear}")
    a = list(range(len(DOTS13)))
    rng.shuffle(a)
    b = list(a)
    while b == a:
        rng.shuffle(b)
    return a, b


def write_dot_rgba(path, n=64):
    """The dot picture for the panel's GL path (8-byte header w, h; then RGBA rows): one red dot with a thin dark edge,
    transparent around it (Trolli, Dec 26: "a single red dot ... look at the red dot"; STYLE.md s16 exception)."""
    px = bytearray(n * n * 4)
    c = (n - 1) / 2.0
    for y in range(n):
        for x in range(n):
            r = ((x - c) ** 2 + (y - c) ** 2) ** 0.5 / c
            col = None
            if r <= 0.38:
                col = DOT_RED + (255,)
            elif r <= 0.46:
                col = (20, 20, 20, 255)
            if col:
                k = (y * n + x) * 4
                px[k:k + 4] = bytes(col)
    with open(path, "wb") as f:
        f.write(struct.pack("<II", n, n) + bytes(px))
    return path


DOT_RED = (230, 40, 40)


# (label, spoken before the step, [(phase, seconds, short cue or None, strength, repeat)], extra): extra is "dots" for
# the gaze dots, (level, glide s) for a screen change, or a dict for the eye card: dir (ahead | up | down: where the
# card and its drawing are), card False (hidden: every step about looking), motion ("cycle": the drawing shuts and
# opens once per part; "still": relaxed), part (1..3) and preview (the drawing plays the movement once while the
# step's line is spoken; not a segment).
# Version 2 (Dec 25, EYE-RUN-V2-SPEC, after Trolli's first check): three parts with a short break between them;
# expressions at three look directions; settle=True: a hold with no ramp before it starts only once its cue has
# been spoken, plus SETTLE_S (a "settle" segment; eye thread review, Dec 25: the first second was still the step
# before); one repeat = ramp 2 s, hold 3 s, rest 1 s; short words (the drawing shows it).
# 269 s of parts + the dots (26 x 1.85 s = 48.1 s) = 317.1 s; without the two 15 s breaks 287.1 s. The rests after an
# expression or a wide hold are sent as label "rest" (with the drawing back at relaxed): never relaxed samples.
HALF_POINTS = ("Up.", "Middle.", "Down.", "Left.", "Right.")
SETTLE_S = 0.7
R, H_, S_ = 2, 3, 1         # one repeat: ramp, hold, rest


def _block(direction, part=2):
    return lambda **kw: dict(dir=direction, part=part, **kw)


_A, _UP, _DOWN = _block("ahead"), _block("up"), _block("down")
STEPS = [
    # Part 1 of 3: looking. Normal open and relaxed are two labels (Trolli, Dec 25 22:35, V2 spec section 6).
    ("normal_open", "Look at me, as if we're talking.", [("hold", 5, None)], dict(dir="ahead", part=1, motion="still", settle=True)),
    ("relaxed", "Relax, as if you're watching TV.", [("hold", 5, None)],
     dict(dir="ahead", part=1, motion="still", settle=True)),
    ("normal_open", "Now look up at the drawing.", [("hold", 3, "As if we're talking.")],
     dict(dir="up", part=1, motion="still", settle=True)),
    ("relaxed", None, [("hold", 3, "As if you're watching TV.")], dict(dir="up", part=1, motion="still", settle=True)),
    ("normal_open", "Now look down at the drawing.", [("hold", 3, "As if we're talking.")],
     dict(dir="down", part=1, motion="still", settle=True)),
    ("relaxed", None, [("hold", 3, "As if you're watching TV.")],
     dict(dir="down", part=1, motion="still", settle=True)),
    ("gaze_dots", "Follow the dot with your eyes, normally open. Keep your head still.", [], "dots"),
    ("slow_close", "Close your eyes slowly, then open them slowly. Three times.",
     [("hold", 6, "Close slowly, then open."), ("hold", 7, "Again."), ("hold", 7, "Once more.")],
     dict(dir="ahead", part=1, motion="cycle", shape="shut")),
    ("half_closed", "Close your eyes halfway. Look where I say.", [("hold", 4, p) for p in HALF_POINTS],
     dict(part=1, card=False, settle=True)),
    ("wide", "Eyes wide open. Three times.", [x for k in range(3) for x in (("hold", 4, "Wide." if k == 0 else "Again.",
                                                                          "normal", k + 1),
                                                                         ("rest", 1, "Relax.", "normal", k + 1))],
     dict(dir="ahead", part=1, settle=True)),
    ("break", "Short break. Blink and relax.", [("hold", 15, None)], dict(dir="ahead", part=1, motion="still")),
    # Part 2 of 3: expressions, straight ahead (each twice), then up and down (each once)
    ("laugh", "Laugh, like the drawing.", _rep(2, R, H_, S_, "Laugh.", "normal") +
     _rep(2, R, H_, S_, "Harder.", "strong", first=3), _A(preview=True)),
    ("evil_squint", "An evil squint, like the drawing.", _rep(2, R, H_, S_, "Evil squint.", "light") +
     _rep(2, R, H_, S_, "Stronger.", "strong", first=3), _A(preview=True)),
    ("frown", "Frown. Pull your brows together.", _rep(2, R, H_, S_, "Frown."), _A(preview=True)),
    ("sad", "A sad face, like the drawing.", _rep(2, R, H_, S_, "Sad."), _A(preview=True)),
    ("laugh", "Now look up at the drawing.", _rep(1, R, H_, S_, "Laugh."), _UP()),
    ("evil_squint", None, _rep(1, R, H_, S_, "Evil squint.", "light"), _UP()),
    ("frown", None, _rep(1, R, H_, S_, "Frown."), _UP()),
    ("sad", None, _rep(1, R, H_, S_, "Sad."), _UP()),
    ("laugh", "Now look down at the drawing.", _rep(1, R, H_, S_, "Laugh."), _DOWN()),
    ("evil_squint", None, _rep(1, R, H_, S_, "Evil squint.", "light"), _DOWN()),
    ("frown", None, _rep(1, R, H_, S_, "Frown."), _DOWN()),
    ("sad", None, _rep(1, R, H_, S_, "Sad."), _DOWN()),
    ("break", "Short break. Blink and relax.", [("hold", 15, None)], dict(dir="ahead", part=2, motion="still")),
    # Part 3 of 3
    ("sun_squint", "Squint as if the sun is in your eyes.", _rep(2, R, H_, S_, "Sun."), dict(dir="ahead", part=3,
                                                                                           preview=True)),
    ("shut", None, [("hold", 5, "Both eyes shut.")], dict(dir="ahead", part=3, settle=True)),
    ("wink_left", None, [("hold", 5, "Wink left.")], dict(dir="ahead", part=3, settle=True)),
    ("wink_right", None, [("hold", 5, "Wink right.")], dict(dir="ahead", part=3, settle=True)),
    ("talk", "Talk normally. Tell me about your day.", [("hold", 10, None)], dict(part=3, card=False)),
    ("relaxed", "Relaxed again. Look at the drawing.", [("hold", 5, None)], dict(dir="ahead", part=3, motion="still")),
]
PARTS = 3
TITLES = {   # the card's title per step (16 characters at most, STYLE.md)
    "relaxed": "Relaxed", "normal_open": "Normal open", "slow_close": "Slow close", "wide": "Wide open", "break": "Short break", "laugh": "Laugh",
    "evil_squint": "Evil squint", "frown": "Frown", "sad": "Sad", "sun_squint": "Sun squint", "shut": "Both shut",
    "wink_left": "Wink left", "wink_right": "Wink right", "talk": "Talk",
}


# The short first check (Dec 25): stops by itself once CHECK_LIMIT_S of recording are reached (checked between spoken
# lines, so a sentence being spoken can add a few seconds); never one of the runs.
CHECK_LIMIT_S = 55         # Dec 25: measured with the real English voice the check records 32.15 s, + up to 19 s live
_CHK = dict(dir="ahead", part=None)
CHECK_STEPS = [     # the same card as the runs (eye thread, Dec 25: it is the first thing Trolli sees)
    ("relaxed", "Relax, as if you're watching TV.", [("hold", 3, None)], dict(_CHK, motion="still", settle=True)),
    # Trolli, Dec 26: "Open your eyes wide. Open wide." said it twice: the step's line once, then only "Now."
    ("laugh", "Laugh, like the drawing.", [("ramp", 2, "Now."), ("hold", 3, None), ("rest", 1, "Relax.")],
     dict(_CHK, preview=True)),
    ("evil_squint", "An evil squint, like the drawing.", [("ramp", 2, "Now.", "strong"), ("hold", 3, None, "strong"),
                                                         ("rest", 1, "Relax.", "strong")], dict(_CHK, preview=True)),
    ("wide", "Eyes wide open.", [("hold", 3, "Now."), ("rest", 1, "Relax.")], dict(_CHK, settle=True)),
]

# The screen test (Dec 25, Trolli: do the Frame's screens change pupils or lids at all? Pupils glitch to tiny when
# they squint): one worn recording, relaxed eyes straight ahead; black 15 s, a squint (4 s) and 3 s relaxed; glide to
# white over 5 s; white 15 s, the same squint; glide back over 5 s; black 10 s. The 4th item of a step is the screen
# change at its start: (level 0..1, glide seconds); the panel never glides faster than 3 s per full step. 67 s of
# recording; the hard limit leaves room for the short cues.
SCREEN_LIMIT_S = 85
_SQUINT = [("hold", 4, "Squint."), ("rest", 3, "Relax.")]
SCREEN_STEPS = [
    ("screen_fade_in", None, [("hold", 3, None)], (0.0, 3.0)),
    ("black", None, [("hold", 15, None)], None),
    ("black_squint", None, list(_SQUINT), None),
    ("glide_up", None, [("hold", 5, None)], (1.0, 5.0)),
    ("white", None, [("hold", 15, None)], None),
    ("white_squint", None, list(_SQUINT), None),
    ("glide_down", None, [("hold", 5, None)], (0.0, 5.0)),
    ("black_end", None, [("hold", 10, None)], None),
]
SCREEN_OFF_S = 3.0          # the scene comes back over 3 s at every end
SCREEN_PAUSE_S = 5.0        # --then-screen-test: the short pause after the third run (headset off in it: no test)

LINES = {   # every line a person hears (texts in English; German in lang_de.json; voice files from the PC)
    "intro": "Eye test. Do what the drawing does.",
    "flagged_end": "Some parts did not work and will not be used.",
    "done": "Eye run done. Thank you.",
    "off_on": "Take the headset off, then put it on again for the next run.",
    "all_done": "All three eye runs are done. Thank you.",
    "set_done": "All done. Thank you.",
    "set_break": "Short break. Blink and relax.",
    "paused": "Pause. Say next when you want to go on.",     # Trolli, Dec 26: pause and go on later
    "resumed": "Okay, next.",
    "paused_quiet": "Pause.",           # no spoken "next": it goes on with the headset off and on, or eyes --continue
    "taken_off": "The headset came off. This run is not kept.",
    "ipd_changed": "The lens distance is not at your usual setting.",
    "ipd_paused": "The lens distance changed.",
    "check_intro": "Eye check. Look at the red dot, and do what the drawing does.",
    "check_done": "Eye check done. Thank you.",
    "screen_intro": "Screen test. About one minute. Sit down and look straight ahead with relaxed eyes. The screen goes "
                    "dark, then bright, then dark again. When I say squint, squint until I say relax. You will not see "
                    "the room.",
    "screen_done": "Screen test done. Thank you.",
    "fit_usual": "Wear the headset as you always do.",
    "fit_higher": "Take the headset off. Put it back on a little higher than usual, but still comfortable and sharp.",
    "fit_lower": "Take the headset off. Put it back on a little lower than usual, but still comfortable and sharp.",
    "screen_next": "Next, a short screen test of about one minute. Keep the headset on.",
}

# Trolli (Dec 25): the headset sits a bit differently each wear, for variety: run n (counted from the kept runs, so a
# repeat asks for the same position again) uses FITS[n].
FITS = ("usual", "higher", "lower")

MESSAGES = {   # outcome -> a plain message (log / command line)
    "no_babble": "Babble is not running: no capture socket. Start Babble Frame Runtime, then try again.",
    "busy": "Another app is connected to Babble's capture socket. Close it, then try again.",
    "protocol": "This Babble speaks another capture protocol. Update Babble Frame Runtime or this app.",
    "unavailable": "This Babble cannot record (no encoder).",
    "no_source": "The eye cameras are not streaming. Put the headset on and wait until eye tracking works.",
    "disk": "Not enough space on the headset for an eye recording.",
    "io": "Babble could not write the recording.",
    "lost": "The connection to Babble was lost. Babble stopped the recording.",
    "taken_off": "The headset came off during the run: the run was discarded.",
    "failed": "Babble did not finish the recording (no eye frames, or it reported a failure). The run does not count.",
    "babble_stopped": "Babble stopped the recording by itself. The run does not count.",
    "cancelled": "The eye run was stopped. The run does not count.",
    "check": "Eye check recorded. It is not one of the three runs.",
    "screen_test": "Screen test recorded. It is not one of the three runs.",
    "screen": "The screen overlay failed: the recording was stopped.",
    "dots": "The gaze dot could not be shown: the run was stopped and does not count.",
    "card": "The eye card could not be shown: the run was stopped and does not count.",
    "head_tracking": "Head tracking failed during the eye run: the recording was stopped and does not count.",
    "panel_gone": "The headset panel (handrec-panel) ended: no card, screen, dot or headset-off check any more. The "
                  "recording was stopped and does not count. Start the eye command again.",
    "hand_busy": "A hand recording is running. Eye and hand recording never run at the same time.",
    "stopped": "Stopped.",
    "paused": "Paused: this part is kept but does not count; the run goes on from the interrupted section.",
    "off_limit": "The headset was off for more than 3 minutes in a pause: the run ended there. Its finished parts "
                 "are kept; start the eye command again to go on.",
    "finished": "Finished.",
}


# Babble's eye.mkv (Dec 25, Trolli's pictures + babble_eye.cpp): 800x400, two raw 400x400 halves side by side, the right
# half upside down. To look at it turn the right half by 180 degrees; to compare like Babble (BabbleEye::canonical) flip
# it vertically (the turn plus a mirror). The video is left as Babble writes it.
EYE_LAYOUT = dict(size="800x400", halves="400x400 side by side", right_half_rotated=180,
                  canonical="flip the right half vertically (BabbleEye::canonical)",
                  left_half_eye="right (from Babble's code, not verified)",
                  right_half_eye="left (from Babble's code, not verified)")


def spoken_lines():
    """Every line an eye run or check can say (make_voice.py renders these; lang_de.json has each in German)."""
    out = set(LINES.values()) | set(HALF_POINTS) | set(HINTS.values())
    for steps in (STEPS, CHECK_STEPS, SCREEN_STEPS):
        for st in steps:
            if st[1]:
                out.add(st[1])
            out |= {cue for _, _, cue, *_ in st[2] if cue}
    return sorted(out)


# The live check (EYE-RUN-V2-SPEC section 2 + 6): Babble's `live` request (our fork, f001e5e; hello lists
# features ["live"]) gives each eye's lid, widen, squint and gaze about 10 times a second. It only decides WHEN a
# hold starts (roughly the asked eyes, held 0.3 s), never whether a part is kept: Babble reads Trolli's lids as too
# closed, and it is what we want to improve. Never blocks for long, stops, repeats or deletes anything. All numbers
# are first guesses, all here.
# poll_s (eye thread, Dec 26): 0.04 s, so every camera picture (15 a second) gets its values; answers whose picture time
# (t_ns - age_ms) is one already saved are dropped (same_pic_ms). The check's rules are in seconds: unchanged by it.
LIVE = dict(poll_s=0.04, same_pic_ms=10.0, fresh_s=0.5, fit_hold_s=0.3, hint_after_s=1.5, give_up_s=4.0, no_data_s=0.5,
            gaze_near_deg=12.0, gaze_wait_s=3.0, dot_far_deg=20.0)
LIVE_RULES = {      # label -> rule (rel = lid / the normal open lid of the same eye, from the first normal open step)
    "normal_open": "not_shut", "relaxed": "not_shut", "frown": "not_shut", "sad": "not_shut", "gaze_dot": "not_shut",
    "evil_squint:light": "not_shut",
    "wide": "wide", "half_closed": "half", "shut": "shut", "wink_left": "wink_left", "wink_right": "wink_right",
    "laugh": "squint", "evil_squint": "squint", "sun_squint": "squint",
}
LIVE_LIMITS = dict(not_shut=0.3, wide=1.0, half_low=0.1, half_high=0.9, shut=0.4, squint=0.95, wink_gap=0.3)
HINTS = {   # rule -> what to say and show when it has not fitted for hint_after_s (once per step at most)
    "wide": "Open your eyes.", "half_open": "Open your eyes.", "half_closed": "Close them a little more.",
    "squint": "Close them a little more.", "shut": "Close your eyes.",
}   # not_shut (relaxed, normal open, ...) and the winks get no hint (section 6: relaxed never "too closed")


def live_max_wait_s(steps):
    """The longest the live check can add to a run: give_up_s before every hold with a rule, gaze_wait_s at every
    block start (the card moves). Nothing waits without the live request."""
    holds = sum(1 for st in steps for p, _, _, *r in st[2] if p == "hold" and live_rule(st[0], r[0] if r else None))
    blocks, was = 0, None
    for st in steps:
        info = st[3] if len(st) > 3 and isinstance(st[3], dict) else None
        if info and info.get("card", True) and info.get("dir") != was:
            blocks += 1
            was = info.get("dir")
    return round(holds * LIVE["give_up_s"] + blocks * LIVE["gaze_wait_s"], 2)


def live_rule(label, strength=None):
    return LIVE_RULES.get(f"{label}:{strength}") or LIVE_RULES.get(label)


def live_fits(rule, eyes_now, ref, down=False, half_upper=True):
    """True / False / None (no values). eyes_now: {"left": {...}, "right": {...}} with lid, widen, squint (or None);
    ref: the same per eye from the normal open step. Looking down lowers the lids by itself: then only "not shut",
    except half closed, which keeps its lower limit only."""
    L = LIVE_LIMITS
    rel, widen, squint = {}, {}, {}
    for e in ("left", "right"):
        v, r = (eyes_now or {}).get(e) or {}, (ref or {}).get(e) or {}
        lid, rl = v.get("lid"), r.get("lid")
        if isinstance(lid, (int, float)) and isinstance(rl, (int, float)) and rl > 0:
            rel[e] = lid / rl
        if isinstance(v.get("widen"), (int, float)) and isinstance(r.get("widen"), (int, float)):
            widen[e] = v["widen"] > r["widen"]
        if isinstance(v.get("squint"), (int, float)) and isinstance(r.get("squint"), (int, float)):
            squint[e] = v["squint"] > r["squint"]
    if not rel:
        return None
    vals = list(rel.values())
    if rule in ("wink_left", "wink_right"):
        if len(rel) < 2:
            return None
        shut, other = ("left", "right") if rule == "wink_left" else ("right", "left")
        return rel[shut] < rel[other] - L["wink_gap"]
    if down and rule != "half":
        rule = "not_shut"
    if rule == "not_shut":
        return all(x > L["not_shut"] for x in vals)
    if rule == "wide":
        return all(x > L["wide"] for x in vals) or (bool(widen) and all(widen.values()))
    if rule == "half":
        return all(x > L["half_low"] and (not half_upper or x < L["half_high"]) for x in vals)
    if rule == "shut":
        return all(x < L["shut"] for x in vals)
    if rule == "squint":
        return all(x < L["squint"] for x in vals) or (bool(squint) and all(squint.values()))
    return None


# The section check (Dec 26 evening): Trolli kept the eyes open in "close both eyes" and the run went on. Agreed with
# the eye thread on the three full recordings (Babble's raw lid / the run's own normal open, "more open eye" = the
# higher of the two eyes): shut 0.11-0.17 (highest picture 0.23), normal open 0.98-1.08, relaxed 0.91-1.01, half
# closed 0.33-1.02, full laugh 0.38-0.88, evil squint 0.30-0.65. Only clearly wrong states are caught; a low lid is
# never demanded (Babble read only 53% of shut pictures as shut in night5, so real shut eyes can look partly open).
CHECK = dict(
    shut_open=0.5,          # shut fails: the more open eye at this or above, 1 s in a row, or as the hold's median
    shut_break_s=1.0,
    shut_tries=3,           # then the section is flagged failed
    shut_steady_open=0.30,  # eye thread, Dec 27 (levels shut hold p10-p90 spread 0.42): an accepted shut hold with
    shut_steady_share=0.10,  # more than this share of its pictures at shut_steady_open or above is done once more;
    shut_steady_skip_s=0.3,  # pictures in the first 0.3 s and the last 0.1 s don't count
    shut_steady_tail_s=0.1,
    open_shut=0.5,          # normal open / relaxed / dots fail: the more open eye's median below this
    first_open_raw=0.5,     # the first normal open hold has nothing to compare with: raw lid (was 1.07-1.13)
    unmoved=0.93,           # full laugh / evil squint: the less open eye's median above this = nothing moved
    half_low=0.25, half_high=0.95,      # half closed: recorded only, flagged outside
)


def _lid_rel(v, r, e):
    """lid / the reference lid of eye e: Babble's raw lid where both have it (the calibrated lid stops near 1:
    eye thread, Dec 26), else the calibrated one."""
    v, r = (v or {}).get(e) or {}, (r or {}).get(e) or {}
    for key in ("lid_raw", "lid"):
        a, b = v.get(key), r.get(key)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and b > 0:
            return a / b
    return None


def more_open(eyes_now, ref):
    """The more open eye's lid / its reference (None without values)."""
    xs = [x for x in (_lid_rel(eyes_now, ref, e) for e in ("left", "right")) if x is not None]
    return max(xs) if xs else None


def less_open(eyes_now, ref):
    xs = [x for x in (_lid_rel(eyes_now, ref, e) for e in ("left", "right")) if x is not None]
    return min(xs) if xs else None


def raw_open(eyes_now):
    """The more open eye's own lid (raw where there is one), for the first hold without a reference."""
    xs = []
    for e in ("left", "right"):
        v = (eyes_now or {}).get(e) or {}
        x = v.get("lid_raw") if isinstance(v.get("lid_raw"), (int, float)) else v.get("lid")
        if isinstance(x, (int, float)):
            xs.append(x)
    return max(xs) if xs else None


def median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else None


def percentile(xs, q):
    """Nearest-rank percentile (q 0-100), None without values."""
    xs = sorted(xs)
    if not xs:
        return None
    return xs[min(len(xs) - 1, max(0, int(round(q / 100 * (len(xs) - 1)))))]


def live_hint(rule, eyes_now, ref):
    if rule == "half":
        rel = [v.get("lid") / r.get("lid") for e in ("left", "right")
               for v, r in [((eyes_now or {}).get(e) or {}, (ref or {}).get(e) or {})]
               if isinstance(v.get("lid"), (int, float)) and isinstance(r.get("lid"), (int, float)) and r["lid"] > 0]
        return HINTS["half_open"] if rel and min(rel) <= LIVE_LIMITS["half_low"] else HINTS["half_closed"]
    return HINTS.get(rule)


def gaze_angle(eyes_now, yaw, pitch):
    """Degrees between the mean gaze of the eyes that have one and (yaw, pitch); None without gaze."""
    g = [(v["gaze_yaw_deg"], v["gaze_pitch_deg"]) for v in ((eyes_now or {}).get(e) or {} for e in ("left", "right"))
         if isinstance(v.get("gaze_yaw_deg"), (int, float)) and isinstance(v.get("gaze_pitch_deg"), (int, float))]
    if not g:
        return None
    gy, gp = sum(a for a, _ in g) / len(g), sum(b for _, b in g) / len(g)
    return ((gy - yaw) ** 2 + (gp - pitch) ** 2) ** 0.5


# Before every run (eye thread, Dec 25): the eye cameras pause while the headset is off and need a moment, and the
# headset is still being moved. Wait until it has been on READY_WORN_S without a break, then until Babble says the eye
# cameras stream, READY_CAMERA_S at most (Babble's status request; nothing is recorded). Off in between: from the start.
# Babble says streaming: true while it still searches for the pictures ("state": "Searching"); real eye pictures only
# come at "state": "Streaming", and on the headset it fell back to Searching after 0.1 s; a failed search took about
# 15 s, then a pause of about 25 s (eye thread, Dec 25). So: Streaming held READY_HOLD_S, READY_CAMERA_S at most.
PANEL_GONE = lambda: False      # handrec.cmd_eyes sets it to its panel's "bye"
IPD_NOW = lambda: None          # handrec.cmd_eyes: the panel's "ipd" (SteamVR Prop_UserIpdMeters_Float, at its start and
IPD_LOG = lambda: []            # on every VREvent_IpdChanged): the latest value, and every (monotonic ns, metres)
IPD_DIFF_M = 0.0003             # Trolli, Dec 26: a lens distance this much off the person's last recording is said
IPD_SOURCE = ("SteamVR Prop_UserIpdMeters_Float: read by handrec-panel when the eye command starts and on every "
              "VREvent_IpdChanged (the wheel); full float")


def ipd_record(start, end, since_ns=None):
    """The manifest's top-level "ipd" (Trolli, Dec 26: every recording keeps it; unknown is never a default):
    at the start, at the end, and every change in between with its time (CLOCK_MONOTONIC ns, as the segments)."""
    f = lambda v: v if isinstance(v, (int, float)) else "unknown"
    changes = [dict(t_ns=t, m=v) for t, v in IPD_LOG() if since_ns is not None and t >= since_ns]
    return dict(start_m=f(start), end_m=f(end), changes=changes,
                changed=bool(changes) or (isinstance(start, (int, float)) and isinstance(end, (int, float)) and
                                          abs(end - start) > 1e-7), source=IPD_SOURCE)


def ipd_should_pause(run, now, voice_pause):
    """A lens distance change pauses a V3 run only when it is IPD_DIFF_M or more from that part's start and the
    wearer can say "weiter" (the listener runs); every change is saved either way (eye thread review, Dec 26)."""
    start = getattr(run, "ipd_start", None)
    return (run is not None and voice_pause and isinstance(start, (int, float)) and isinstance(now, (int, float))
            and abs(now - start) >= IPD_DIFF_M - 1e-9)


def ipd_target(person):
    v = (load_state(state_path()).get("_ipd_target") or {}).get(person)
    return v if isinstance(v, (int, float)) else None


def set_ipd_target(person, metres):
    st = load_state(state_path())
    st.setdefault("_ipd_target", {})[person] = metres
    save_state(state_path(), st)


def last_ipd(person):
    """The lens distance of this person's newest recording that has one, or None."""
    best = None
    root = eye_root()
    if not os.path.isdir(root):
        return None
    for n in sorted(os.listdir(root)):
        try:
            m = json.load(open(os.path.join(root, n, "manifest.json")))
        except (OSError, ValueError):
            continue
        v = (m.get("ipd") or {}).get("end_m")
        if (m.get("meta") or {}).get("person") == person and isinstance(v, (int, float)):
            best = v
    return best


def ipd_note(person, now):
    """(line to print, True if it is IPD_DIFF_M or more off) before a run; never blocks. Against the person's target
    (eyes --ipd-target MM) if set, else against their last recording."""
    if not isinstance(now, (int, float)):
        return "lens distance (IPD): unknown (SteamVR gave no value)", False
    want, what = ipd_target(person), "target"
    if want is None:
        want, what = last_ipd(person), "last recording"
    if want is None:
        return f"lens distance (IPD): {now * 1000:.2f} mm (no target or earlier recording for {person})", False
    off = abs(now - want) >= IPD_DIFF_M - 1e-9
    return (f"lens distance (IPD): {now * 1000:.2f} mm, {what} {want * 1000:.2f} mm" +
            (" - DIFFERENT: turn the wheel back if that was not meant" if off else "")), off

READY_WORN_S, READY_CAMERA_S, READY_POLL_S, READY_HOLD_S = 5.0, 90.0, 0.5, 1.0


def eye_streaming(eye):
    """Real eye pictures: streaming true and state "Streaming" (not Searching, Backoff, ...)."""
    return isinstance(eye, dict) and bool(eye.get("streaming")) and eye.get("state") == "Streaming"


class Live:
    """Asks Babble `live` every LIVE poll_s from its own thread; keeps the newest values and appends every answer to
    live.jsonl next to our manifest. off: why there is no check ("Babble has no live request", "unavailable", ...)."""

    def __init__(self, client, path=None, poll_s=None, clock=time.monotonic):
        self.c, self.path, self.clock = client, path, clock
        self.poll_s = poll_s if poll_s is not None else LIVE["poll_s"]
        self.last, self.last_t, self.off, self.samples = None, None, None, 0
        self.pictures, self.repeats, self.asked = 0, 0, 0     # saved (one per picture), dropped as seen, requests
        self._pic_ns = None
        self.hist = collections.deque(maxlen=30000)    # (monotonic_ns, values): the section check after a hold
        self._stop = threading.Event()
        self._thread = None
        self.lock = threading.Lock()

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)

    def _run(self):
        f = open(self.path, "a") if self.path else None
        try:
            while not self._stop.is_set():
                try:
                    r = self.c.request(dict(op="live"), timeout=1.0)
                except Refused as e:
                    with self.lock:
                        self.off = self.off or f"no answer ({e.code})"
                    if self.c.closed:
                        return
                    self._stop.wait(self.poll_s)
                    continue
                if r.get("op") == "error":
                    with self.lock:
                        self.off = f"Babble said {r.get('code')}"
                    return
                if r.get("op") == "live":
                    self.asked += 1
                    pic = (r["t_ns"] - r["age_ms"] * 1e6) if isinstance(r.get("t_ns"), (int, float)) and \
                        isinstance(r.get("age_ms"), (int, float)) else None
                    if pic is not None and self._pic_ns is not None and \
                            abs(pic - self._pic_ns) < LIVE["same_pic_ms"] * 1e6:
                        self.repeats += 1       # the same camera picture again: already saved
                        self._stop.wait(self.poll_s)
                        continue
                    if pic is not None:
                        self._pic_ns = pic
                    now = self.clock()
                    eyes_now = {e: r.get(e) for e in ("left", "right")}
                    fresh = any(isinstance(v, dict) and v.get("lid") is not None for v in eyes_now.values())
                    with self.lock:
                        if fresh:
                            self.last, self.last_t = eyes_now, now
                            self.hist.append((time.monotonic_ns(), eyes_now))
                        self.samples += 1
                        self.pictures += 1
                    if f:
                        f.write(json.dumps(dict(t_ns=time.monotonic_ns(), babble_t_ns=r.get("t_ns"),
                                                age_ms=r.get("age_ms"), left=r.get("left"), right=r.get("right"))) + "\n")
                        f.flush()
                self._stop.wait(self.poll_s)
        finally:
            if f:
                f.close()

    def between(self, t0_ns, t1_ns):
        """The values seen from t0_ns to t1_ns (time.monotonic_ns, the segments' clock)."""
        with self.lock:
            return [v for t, v in self.hist if t0_ns <= t <= t1_ns]

    def now(self):
        """The newest values if they are fresh (LIVE fresh_s), else None."""
        with self.lock:
            if self.last is None or self.clock() - self.last_t > LIVE["fresh_s"]:
                return None
            return self.last


QUICK = dict(seconds=0.3, gap_s=4.0, most=6)     # the panel's own limits (panel_core.h ScreenGlide::quick)


class QuickLimit:
    """The panel's quick-change limits, mirrored: the app checks them before it asks, and the fake panels answer
    with them. now: monotonic seconds."""

    def __init__(self, scale=1.0):
        self.n, self.last, self.scale = 0, -1e9, scale     # scale: tests only (shortened runs, fake panels)

    def ask(self, now, shown=True):
        if not shown:
            return "not-shown"
        if self.n >= QUICK["most"]:
            return "count"
        if now - self.last < QUICK["gap_s"] * self.scale:
            return "gap"
        self.n, self.last = self.n + 1, now
        return None

    def reset(self):
        self.n, self.last = 0, -1e9


# The grey surround (EYE-INSTRUCTIONS-REDESIGN section 7, Trolli Dec 26 23:30: fade from whatever is showing to a grey
# screen with the card in front, the same light in every run). The panel's screen overlay at SURROUND_LEVEL (a
# setting 0..1 of SetOverlayColor, not a measured brightness), from before the first run to after the last, through
# breaks and pauses; the pupils run changes the light on purpose and goes back to it at its end. The card (sort 35)
# and the dot (36) are in front of it (30): not verified on the headset yet.
SURROUND_LEVEL, SURROUND_FADE_S, SURROUND_SETTLE_S = 0.5, 3.0, 10.0
# The panel hides any screen 30 min after it was shown (its own safety). The surround stays up through a set of runs,
# repeats and pauses, so it renews that time every SURROUND_RENEW_S, for SURROUND_MAX_S at most; the alive line still
# clears it within 2 s + a 3 s fade if the recorder dies.
SURROUND_RENEW_S, SURROUND_MAX_S = 600.0, 4 * 3600.0
SURROUND = None             # the Surround while it is up (eyes command)


class Surround:
    def __init__(self, screen, level=SURROUND_LEVEL, renew_s=SURROUND_RENEW_S, max_s=SURROUND_MAX_S):
        self.screen, self.level = screen, level
        self.shown_at_ns = self.down_at_ns = None
        self.backs, self.renews = [], []
        self.renew_s, self.max_s = renew_s, max_s
        self._stop = threading.Event()
        self._thread = None

    def _renew_loop(self):
        t0 = time.monotonic()
        while not self._stop.wait(self.renew_s):
            if time.monotonic() - t0 > self.max_s:
                return
            if self.screen.shown and not self.screen.off_sent:
                self.renews.append(time.monotonic_ns())
                self.screen.send("screen-renew")

    def up(self, scale=1.0, cancelled=lambda: False, sleep=time.sleep):
        """Fade in over SURROUND_FADE_S, then SURROUND_SETTLE_S for the eyes to settle (both scaled in tests)."""
        self.screen.set(self.level, SURROUND_FADE_S)
        self.shown_at_ns = time.monotonic_ns()
        if self._thread is None:
            self._thread = threading.Thread(target=self._renew_loop, daemon=True)
            self._thread.start()
        end = time.monotonic() + (SURROUND_FADE_S + SURROUND_SETTLE_S) * scale
        while time.monotonic() < end and not cancelled():
            sleep(min(0.1, max(0.0, end - time.monotonic())))

    def back(self):
        """Back to the surround's level (after the pupils run or the screen test changed it)."""
        self.backs.append(time.monotonic_ns())
        self.screen.set(self.level, SURROUND_FADE_S)

    def down(self):
        self._stop.set()
        self.down_at_ns = time.monotonic_ns()
        self.screen.off(SURROUND_FADE_S)
        self.screen.wait_off(SURROUND_FADE_S + 2.0)

    def record(self):
        rep = [list(r) for r in getattr(self.screen, "reported", [])          # (level, alpha, ns) from the panel
               if self.shown_at_ns is None or r[2] >= self.shown_at_ns]
        return dict(level=self.level, alpha=1.0, fade_in_s=SURROUND_FADE_S, fade_out_s=SURROUND_FADE_S,
                    settle_s=SURROUND_SETTLE_S, shown_at_ns=self.shown_at_ns, back_at_ns=list(self.backs),
                    renew_s=self.renew_s, renewed_at_ns=list(self.renews),
                    panel_reports=len(rep), last_report=rep[-1] if rep else None,
                    note="level is a setting of the panel's grey overlay (0..1), not measured light")


def screen_end(screen):
    """At a run's end: back to the surround if it is up, else the scene comes back."""
    if SURROUND is not None and screen is SURROUND.screen:
        SURROUND.back()
    else:
        screen.off(SCREEN_OFF_S)


class Screen:
    """The panel's screen overlay (handrec-panel `screen`, `screen-off`, `screen-alive`). Sends "screen-alive" twice a
    second while shown (the panel hides it after 2 s without); keeps what was asked and what the panel reported, both
    with CLOCK_MONOTONIC ns, for the manifest. on_event() gets the panel's lines (the event pump hands them over)."""

    ALIVE_S = 0.5

    def __init__(self, send):
        self.send = send
        self.asked, self.reported, self.offs, self.errors, self.fadings = [], [], [], [], []
        self.level = self.alpha = None
        self.shown = self.off_sent = False
        self.cv = threading.Condition()
        self._stop = threading.Event()
        self._alive = None

    def _keep_alive(self):
        while not self._stop.wait(self.ALIVE_S):
            self.send("screen-alive")

    def set(self, level, glide_s):
        level = min(1.0, max(0.0, float(level)))
        self.asked.append(dict(level=level, glide_s=glide_s, ns=time.monotonic_ns()))
        self.send(f"screen {level:.3f} {glide_s:.2f}")
        self.shown, self.off_sent = True, False
        if self._alive is None:
            self._stop.clear()
            self._alive = threading.Thread(target=self._keep_alive, daemon=True)
            self._alive.start()

    def quick(self, level):
        """A quick change (the pupils run): the panel's own command, 0.3 s; the panel refuses one within 4 s of the
        last and more than 6 while shown (an "error screen-quick refused ..." line, kept in errors)."""
        level = min(1.0, max(0.0, float(level)))
        self.asked.append(dict(level=level, quick=True, ns=time.monotonic_ns()))
        self.send(f"screen-quick {level:.3f}")

    def off(self, glide_s=SCREEN_OFF_S):
        """Glide back to the scene; the panel hides it at the end. Keeps the alive line going until then."""
        if not self.shown or self.off_sent:
            return
        self.off_sent = True
        self.asked.append(dict(level=None, glide_s=glide_s, ns=time.monotonic_ns(), off=True))
        self.send(f"screen-off {glide_s:.2f}")

    def wait_off(self, timeout):
        with self.cv:
            ok = self.cv.wait_for(lambda: not self.shown, timeout)
        self._stop.set()
        self._alive = None
        return ok

    def close(self):
        self._stop.set()
        self._alive = None

    def on_event(self, ev):
        """True if the event was the screen's."""
        if ev[:2] in (["error", "screen"], ["error", "screen-quick"]):
            with self.cv:
                self.errors.append(" ".join(ev[2:]))
                self.cv.notify_all()
            return True
        if not ev or ev[0] != "screen":
            return False
        with self.cv:
            if len(ev) >= 4 and ev[1] == "off":
                self.offs.append(dict(why=ev[2], ns=int(ev[3])))
                self.shown, self.alpha = False, 0.0
            elif len(ev) >= 4 and ev[1] == "fading":         # the panel fades it out by itself (recorder gone, end)
                self.fadings.append(dict(why=ev[2], ns=int(ev[3])))
            elif len(ev) >= 4:
                self.level, self.alpha = float(ev[1]), float(ev[2])
                self.reported.append((self.level, self.alpha, int(ev[3])))
            self.cv.notify_all()
        return True

    def summary(self):
        lv = [r[0] for r in self.reported]
        steps = [abs(b - a) for a, b in zip(lv, lv[1:])]
        return dict(asked=self.asked, reported=len(self.reported), offs=self.offs, errors=self.errors,
                    max_step=round(max(steps), 4) if steps else None,
                    levels=[list(r) for r in self.reported[::10]])      # every 10th report (~3 a second)


class Dots:
    """The panel's gaze dot (handrec-panel `dot-file`, `dot`, `dot-hide`; "alive" twice a second while shown)."""

    ALIVE_S = 0.5

    def __init__(self, send):
        self.send = send
        self.ipd_log, self.on_ipd_change = [], None     # every "ipd" the panel sent (start, wheel turned)
        self.loaded = self.shown = False
        self.errors, self.reports, self.offs = [], [], []
        self.ipd = None
        self.cv = threading.Condition()
        self._stop = threading.Event()
        self._alive = None

    def load(self, path, timeout=3.0):
        self.send(f"dot-file {path}")
        with self.cv:
            return self.cv.wait_for(lambda: self.loaded or self.errors, timeout) and self.loaded

    def _keep_alive(self):
        while not self._stop.wait(self.ALIVE_S):
            self.send("alive")

    def show(self, yaw, pitch, dist, grow_s):
        self.send(f"dot {yaw:.2f} {pitch:.2f} {dist:.2f} {grow_s:.2f}")
        self.shown = True
        if self._alive is None:
            self._stop.clear()
            self._alive = threading.Thread(target=self._keep_alive, daemon=True)
            self._alive.start()

    def hide(self):
        if self.shown:
            self.send("dot-hide")
            self.shown = False
        self._stop.set()
        self._alive = None

    def shown_ns(self):
        with self.cv:
            return self.reports[-1][2] if self.reports else None

    def on_event(self, ev):
        if ev[:1] == ["ipd"] and len(ev) >= 2:
            try:
                v = float(ev[1])
            except ValueError:
                return True
            was, self.ipd = self.ipd, v
            self.ipd_log.append((time.monotonic_ns(), v))
            if was is not None and abs(v - was) > 1e-7 and self.on_ipd_change:
                self.on_ipd_change(was, v)
            return True
        if ev[:2] == ["error", "dot"]:
            with self.cv:
                self.errors.append(" ".join(ev[2:]))
                self.cv.notify_all()
            return True
        if not ev or ev[0] != "dot":
            return False
        with self.cv:
            if ev[1:2] == ["loaded"]:
                self.loaded = True
            elif ev[1:2] == ["off"] and len(ev) >= 4:
                self.offs.append(dict(why=ev[2], ns=int(ev[3])))
                self.shown = False
            elif len(ev) >= 4:
                self.reports.append((float(ev[1]), float(ev[2]), int(ev[3])))
            self.cv.notify_all()
        return True


def steamvr_started():
    """When vrserver started (Unix seconds), from /proc, or None."""
    try:
        btime = next(int(l.split()[1]) for l in open("/proc/stat") if l.startswith("btime"))
        hz = os.sysconf("SC_CLK_TCK")
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    if open(f"/proc/{pid}/comm").read().strip() == "vrserver":
                        st = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
                        return btime + int(st[19]) / hz
                except OSError:
                    continue
    except (OSError, StopIteration, ValueError):
        pass
    return None


def screen_check(screen, sleep=time.sleep, log=print):
    """`eyes --screen-check`: records nothing. Black, grey, white, off, each glide at least 3 s, in about 17 s; for
    the unworn safety test (it must glide, never jump, and clear itself)."""
    for level, hold in ((0.0, 4.0), (0.5, 4.0), (1.0, 4.0)):
        screen.set(level, 3.0)
        sleep(hold)
        if screen.errors:
            break
    screen.off(SCREEN_OFF_S)
    cleared = screen.wait_off(SCREEN_OFF_S + 3.0)
    out = screen.summary()
    out["cleared"] = cleared
    return out


CARD_CHECK_DOTS = [(0, 0), (-12, 0), (12, 0)]
CARD_DIST_FOR_DOT = 1.3     # the red dot at the card's distance, between its eyes (eyecard.CARD_DIST_M; no import here)


def card_check(card, dots, sleep=time.sleep, log=print):
    """`eyes --card-check`: records nothing, no Babble, no consent; about 15 s. The eye card ahead, up and down (3 s
    each), then three gaze dots (1.5 s each), then both hidden. For the unworn check before a person puts it on."""
    for d in ("ahead", "up", "down"):
        card.place(d)
        card.set(name="laugh", phase="hold", seconds=3.0, title=TITLES["laugh"], meta="Card check")
        sleep(3.0)
        if card.errors:
            break
    card.hide()
    if not card.errors and not dots.errors:
        for yaw, pitch in CARD_CHECK_DOTS:
            dots.show(yaw, pitch + DOT_LAYOUT_PITCH, DOT_DIST_M, DOT_GROW_S)
            sleep(1.5)
            if dots.errors:
                break
    dots.hide()
    sleep(0.5)                  # the panel's answers to the hides
    card_off = bool(card.offs) or not card.reports
    dot_off = bool(dots.offs) or not dots.reports
    out = dict(card_reports=list(card.reports), card_offs=list(card.offs), card_errors=list(card.errors),
               dot_reports=list(dots.reports), dot_offs=list(dots.offs), dot_errors=list(dots.errors),
               card_hidden=card_off, dot_hidden=dot_off)
    out["ok"] = (len(card.reports) >= 3 and len(dots.reports) >= len(CARD_CHECK_DOTS) and card_off and dot_off
                 and not card.errors and not dots.errors)
    return out


LOOK_CHECK_S = 15.0
LOOK_READBACK_AT_S = 6.0    # the grey has faded in (SURROUND_FADE_S) and the dot has grown


class Readback:
    """The panel's "readback" answer (Dec 27): SteamVR's own view of the eye overlays, one dict per overlay (None:
    the panel has no such overlay). on_event() gets the panel's lines (the event pump hands them over)."""

    def __init__(self, send):
        self.send = send
        self.cv = threading.Condition()
        self.got, self.ended = {}, False

    def request(self, timeout=2.0):
        with self.cv:
            self.got, self.ended = {}, False
        self.send("readback")
        with self.cv:
            self.cv.wait_for(lambda: self.ended, timeout)
            return dict(self.got) if self.ended else None

    def on_event(self, ev):
        if not ev or ev[0] != "readback" or len(ev) < 2:
            return False
        with self.cv:
            if ev[1] == "end":
                self.ended = True
            elif len(ev) == 3 and ev[2] == "none":
                self.got[ev[1]] = None
            else:
                d = {}
                for kv in ev[2:]:
                    k, _, v = kv.partition("=")
                    try:
                        d[k] = int(v) if k in ("visible", "sort", "device") else (None if v == "None" else
                                                                                   v if k == "err" else float(v))
                    except ValueError:
                        d[k] = v
                self.got[ev[1]] = d
            self.cv.notify_all()
        return True


# What the look check wants SteamVR to hold (handrec-panel panel_core.h: kScreenDistM 6, kScreenWidthM 48, sort
# orders screen 30 / eye card 35 / dot 36, nothing shown at kFarthestShownM 5 m or more).
READBACK_WANT = dict(screen_dist_m=6.0, screen_width_m=48.0, sort=dict(screen=30, eyecard=35, dot=36),
                     alpha=dict(screen=1.0, eyecard=0.85, dot=1.0), alpha_tol=0.01,   # the card: kCardAlpha (STYLE.md)
                     farthest_shown_m=5.0, card_dist_m=CARD_DIST_FOR_DOT, dist_tol_m=0.15)


def readback_problems(rb):
    """What is wrong in a readback taken while the grey, the eye card and the dot all show ([] = all as wanted)."""
    W = READBACK_WANT
    if rb is None:
        return ["the panel did not answer the readback"]
    out = []
    for name in ("screen", "eyecard", "dot"):
        d = rb.get(name)
        if d is None:
            out.append(f"{name}: no overlay")
            continue
        if d.get("err") is not None:
            out.append(f"{name}: SteamVR error {d['err']}")
        if d.get("visible") != 1:
            out.append(f"{name}: not visible")
        if d.get("alpha") is None or abs(d["alpha"] - W["alpha"][name]) > W["alpha_tol"]:
            out.append(f"{name}: opacity {d.get('alpha')}, want {W['alpha'][name]}")
        if d.get("sort") != W["sort"][name]:
            out.append(f"{name}: sort order {d.get('sort')}, want {W['sort'][name]}")
        if d.get("device") != 0:
            out.append(f"{name}: not fixed to the headset (device {d.get('device')})")
    sc, ec, dt = rb.get("screen"), rb.get("eyecard"), rb.get("dot")
    if sc:
        if abs((sc.get("dist") or 0) - W["screen_dist_m"]) > W["dist_tol_m"]:
            out.append(f"screen: {sc.get('dist')} m away, want {W['screen_dist_m']}")
        if abs((sc.get("width") or 0) - W["screen_width_m"]) > 0.5:
            out.append(f"screen: {sc.get('width')} m wide, want {W['screen_width_m']}")
    for name, d in (("eyecard", ec), ("dot", dt)):
        if not d:
            continue
        if not 0.3 < (d.get("dist") or 0) < W["farthest_shown_m"]:
            out.append(f"{name}: {d.get('dist')} m away, must be nearer than {W['farthest_shown_m']}")
        if abs((d.get("dist") or 0) - W["card_dist_m"]) > 0.3:
            out.append(f"{name}: {d.get('dist')} m away, want about {W['card_dist_m']}")
        if sc and (d.get("dist") or 0) >= (sc.get("dist") or 0):
            out.append(f"{name}: not in front of the grey ({d.get('dist')} vs {sc.get('dist')} m)")
    return out


def look_check(screen, card, dots, sleep=time.sleep, log=print, readback=None):
    """`eyes --look-check` (Dec 27, after a worn run showed only the grey): the grey surround as in a run, the eye card
    ahead and the red dot between its eyes for LOOK_CHECK_S, then all three gone. Records nothing, no Babble. The
    wearer says what they see; the panel's reports and errors are printed. readback (a Readback): after
    LOOK_READBACK_AT_S SteamVR's own view of the three overlays is read and judged (readback_problems)."""
    sur = Surround(screen)
    sur.up(scale=0.0)
    card.place("ahead")
    card.set(name="normal_open", phase="ready", seconds=0, title="Eyes normally open", meta="Look check")
    dots.show(0.0, DOT_LAYOUT_PITCH, CARD_DIST_FOR_DOT, DOT_GROW_S)
    rb = problems = None
    if readback is not None:
        sleep(LOOK_READBACK_AT_S)
        rb = readback.request()
        problems = readback_problems(rb)
        sleep(LOOK_CHECK_S - LOOK_READBACK_AT_S)
    else:
        sleep(LOOK_CHECK_S)
    card.hide()
    dots.hide()
    sur.down()
    sleep(0.5)
    out = dict(card_reports=list(card.reports), card_errors=list(card.errors), dot_reports=list(dots.reports),
               dot_errors=list(dots.errors), screen_reports=len(screen.reported), screen_errors=list(screen.errors),
               screen_offs=list(screen.offs), readback=rb, readback_problems=problems)
    out["ok"] = bool(card.reports and dots.reports and screen.reported and not card.errors and not dots.errors
                     and not screen.errors and not problems)
    return out


def socket_path():
    p = os.environ.get("BABBLE_CAPTURE_SOCKET")
    if p:
        return p
    rt = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(rt, "babble-frame-runtime", "capture.sock")


def captures_root():
    d = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(d, "babble-frame-runtime", "captures")


def eye_root():
    return os.environ.get("HANDREC_EYE_ROOT") or os.path.expanduser("~/eye-shots")


def lock_path():
    rt = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(rt, "handrec-eyes.lock")


def eye_run_active():
    """True while an eye run holds its lock (the pid in it is alive): the hand app does not start a run then."""
    try:
        pid = int(open(lock_path()).read().strip() or 0)
    except (OSError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def hand_run_active():
    """A hand recording (record_shots.py) is running. One whose XDG_RUNTIME_DIR is another than ours is left out
    (another login's, or a test's elsewhere: run_tests.py runs test files at once, Dec 27); one we can't read counts."""
    try:
        r = subprocess.run(["pgrep", "-f", "[r]ecord_shots.py"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    if r.returncode != 0:
        return False
    mine = os.environ.get("XDG_RUNTIME_DIR")
    for pid in r.stdout.split():
        try:
            env = open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue                    # ended meanwhile
        except OSError:
            return True
        theirs = next((e[len(b"XDG_RUNTIME_DIR="):].decode(errors="replace") for e in env
                       if e.startswith(b"XDG_RUNTIME_DIR=")), None)
        if not mine or theirs is None or theirs == mine:
            return True
    return False


class Refused(Exception):
    def __init__(self, code, message=""):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class Client:
    """Babble's capture socket. One reader thread collects replies by id and events (status, stopped)."""
    FORBIDDEN_OPS = {"upload"}
    CONNECT_WAIT_S = 0.3

    def __init__(self, path=None, timeout=10.0):
        self.path, self.timeout = path or socket_path(), timeout
        self.sock, self.sent, self.replies, self.events = None, [], {}, []
        self.closed, self.next_id = False, 1
        self.cv = threading.Condition()
        self.wlock = threading.Lock()       # the live check asks from its own thread

    def connect(self):
        if not os.path.exists(self.path):
            raise Refused("no_babble", self.path)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.connect(self.path)
        except OSError as e:
            s.close()
            raise Refused("no_babble", str(e))
        self.sock = s
        threading.Thread(target=self._read, daemon=True).start()
        # Babble answers a second app with "busy" at once and closes (capture_server.cpp accept_client). Wait a moment
        # for that before sending: data sent into a socket that is being closed resets it, and the "busy" is lost.
        with self.cv:
            self.cv.wait_for(lambda: self.closed or self.events, self.CONNECT_WAIT_S)
            if self.closed:
                err = next((e for e in self.events if e.get("op") == "error"), None)
                raise Refused(err.get("code", "busy") if err else "busy", (err or {}).get("message", "closed at once"))

    def _read(self):
        buf = b""
        try:
            while True:
                b = self.sock.recv(65536)
                if not b:
                    break
                buf += b
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    try:
                        m = json.loads(line)
                    except ValueError:
                        continue
                    with self.cv:
                        if m.get("id") is not None and m.get("op") != "stopped":
                            self.replies[m["id"]] = m
                        else:
                            self.events.append(m)
                        self.cv.notify_all()
        except OSError:
            pass
        with self.cv:
            self.closed = True
            self.cv.notify_all()

    def send(self, msg):
        """Every message goes through here: the privacy rules are checked on what is really sent."""
        if msg.get("op") in self.FORBIDDEN_OPS or "consent" in msg:
            raise ValueError("never sent to Babble: upload op or consent (Babble then refuses to upload)")
        try:
            with self.wlock:
                self.sent.append(dict(msg))
                self.sock.sendall((json.dumps(msg) + "\n").encode())
        except OSError:
            with self.cv:
                self.closed = True
                self.cv.notify_all()
            raise Refused("lost", "send failed")

    def request(self, msg, timeout=None):
        with self.wlock:
            i = self.next_id
            self.next_id += 1
        msg = dict(msg, id=i)
        try:
            self.send(msg)
        except Refused:
            with self.cv:       # closed on us: Babble may have said why first ("busy" on connect)
                self.cv.wait_for(lambda: self.closed, 1.0)
                err = next((e for e in self.events if e.get("op") == "error" and "id" not in e), None)
            if err:
                return err
            raise
        end = time.monotonic() + (timeout or self.timeout)
        with self.cv:
            while i not in self.replies:
                # an error without an id (busy on connect) also answers
                err = next((e for e in self.events if e.get("op") == "error" and "id" not in e), None)
                if err:
                    self.events.remove(err)
                    return err
                if self.closed:
                    raise Refused("lost", "closed")
                left = end - time.monotonic()
                if left <= 0:
                    raise Refused("lost", f"no answer to {msg['op']}")
                self.cv.wait(left)
            return self.replies.pop(i)

    def wait_event(self, op, timeout):
        end = time.monotonic() + timeout
        with self.cv:
            while True:
                ev = next((e for e in self.events if e.get("op") == op), None)
                if ev:
                    self.events.remove(ev)
                    return ev
                if self.closed:
                    return None
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self.cv.wait(left)

    def errors(self):
        with self.cv:
            out = [e for e in self.events if e.get("op") == "error"]
            self.events = [e for e in self.events if e.get("op") != "error"]
            return out

    def close(self):
        try:                    # shutdown first: a close alone leaves the socket open while the reader waits in recv
            self.sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError):
            pass
        try:
            self.sock.close()
        except (OSError, AttributeError):
            pass


def cpu_times():
    """(busy, total) jiffies of all CPUs from /proc/stat, or None."""
    try:
        f = [int(x) for x in open("/proc/stat").readline().split()[1:]]
    except (OSError, ValueError):
        return None
    idle = f[3] + (f[4] if len(f) > 4 else 0)
    return sum(f) - idle, sum(f)


def cpu_share(a, b):
    if not a or not b or b[1] <= a[1]:
        return None
    return round((b[0] - a[0]) / (b[1] - a[1]), 3)


def cpu_share_now(seconds=1.0):
    a = cpu_times()
    time.sleep(seconds)
    return cpu_share(a, cpu_times())


def folder_bytes(d):
    total = 0
    for dp, _, fs in os.walk(d or ""):
        for f in fs:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return total if d and os.path.isdir(d) else None


def probe(client):
    """Status only: hello and status, never start. Records nothing, needs no panel and no worn headset."""
    out = dict(ok=False)
    try:
        client.connect()
        h = client.request(dict(op="hello", protocol=PROTOCOL))
        out["hello"] = h
        if h.get("op") == "error":
            out["error"] = f"{h.get('code')}: {h.get('message', '')}"
            return out
        out["status"] = client.request(dict(op="status"))
        eye = (h.get("sources") or {}).get("eye")
        out.update(ok=True, protocol=PROTOCOL, recording=bool(h.get("recording")), eye=eye,
                   streaming=eye_streaming(eye), state=eye.get("state") if isinstance(eye, dict) else None)
    except Refused as e:
        out["error"] = f"{e.code}: {MESSAGES.get(e.code, '')} {e.message}".strip()
    finally:
        client.close()
    return out


def enabled():
    return bool(load_state(state_path()).get("_enabled"))


def set_enabled(on):
    st = load_state(state_path())
    st["_enabled"] = bool(on)
    save_state(state_path(), st)


def load_state(path):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return {}


def save_state(path, st):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, path)


def state_path():
    d = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(d, "trolli-tools", "handrec", "eyes.json")


class EyeRun:
    """One run: hello, start, the 12 steps with one segment per repeat and phase, stop, our manifest.
    worn(): True/False/None (proximity); a False during the run discards it. sleep(s) can be shortened in tests."""

    def __init__(self, client, say, voice_wait, worn, person, place, light, version, consent, wear,
                 sleep=time.sleep, clock=time.monotonic_ns, steps=None, step_scale=1.0, log=print,
                 cancelled=lambda: False, kind="run", max_record_s=None, head=None, screen=None, dots=None, fit=None,
                 face_spacer="not given", card=None, live_scale=None, live_poll_s=None, ready_scale=None,
                 panel_gone=lambda: False):
        self.c, self.say, self.voice_wait, self.worn = client, say, voice_wait, worn
        self.cancelled = cancelled
        self.panel_gone = panel_gone        # handrec-panel ended ("bye"): no card, screen, dot or worn any more
        self.kind, self.max_record_s = kind, max_record_s
        self.head, self.t_wall0 = head, None     # headwatch.HeadWatch (or None: not watched); faults from run start
        self.t_started = self.t_stopped = None      # monotonic: Babble's start answer, its stopped event
        self.cpu_start = self.cpu_stop = None
        self.limit_hit = False
        self.off_seen = threading.Event()   # set by the watcher: the headset was off at some moment, also mid-sentence
        self.fin = None                     # Babble's "stopped" event once it came
        self.meta = dict(person=person, room=place, light=light, wear=wear, app_version=version, routine="eyes-v2")
        self.consent, self.sleep, self.clock, self.log = consent, sleep, clock, log
        self.meta["face_spacer"] = face_spacer      # yes | no | not given (never guessed; cameras sit further away)
        if fit:
            self.meta["fit"] = fit
        if kind == "check":
            self.meta["routine"] = "eyes-check-v1"
        elif kind == "screen_test":
            self.meta["routine"] = "eyes-screen-v1"
        self.screen, self.dots, self.dot_log = screen, dots, []
        self.card = card            # eyecard.EyeCard (or None: no card, e.g. tests and the screen test)
        self.live, self.live_off, self.live_ref = None, None, None
        self.live_scale = step_scale if live_scale is None else live_scale
        self.ready_scale = step_scale if ready_scale is None else ready_scale
        self.ready = None
        self.live_poll_s, self._ref_samples, self._hinted, self._dir_was = live_poll_s, [], set(), None
        self.wear = wear
        self.steps, self.scale = steps or STEPS, step_scale
        self.session = self.dir = None
        self.segments = []
        self.pausable = False               # V3 runs only (eyes3.EyeRunV3)
        self.flags = []                     # sections that failed the check (V3): never for training
        self.t_created_ns = time.monotonic_ns()     # the card log from here on is this run's
        self.earlier_flags = []             # the same from earlier parts of this run (a pause; run_parts sets it)
        self.section_check = True           # V3's check after / during holds (tests of other things turn it off)
        self.ipd_start = None
        self.resume_item = 0                # where a paused run goes on (V3: the interrupted section)
        self.ready_worn_s = READY_WORN_S    # a part after a pause: RESUME_WORN_S (it was on through the pause)

    CONNECT_TRIES, BUSY_WAIT_S, STOPPED_WAIT_S = 3, 1.0, 60

    def _watch(self, stop):
        """Polls the proximity sensor every 0.1 s for the whole run, also while a sentence is spoken (voice_wait
        blocks): off and on again during an instruction still ends the run."""
        while not stop.is_set():
            if self.worn() is False:
                self.off_seen.set()
            stop.wait(0.1)

    def _check(self):
        if self.panel_gone():
            raise Refused("panel_gone")
        if self.cancelled():
            raise Refused("cancelled")
        if self.pausable and PAUSE is not None and PAUSE.wanted():
            raise Refused("paused")
        if self.screen is not None and self.screen.errors:
            raise Refused("screen", self.screen.errors[-1])
        if self.dots is not None and self.dots.errors:
            raise Refused("dots", self.dots.errors[-1])
        if self.card is not None and self.card.errors:
            raise Refused("card", self.card.errors[-1])
        if self.head is not None:       # SteamVR's head tracking (Dec 15/17: it died during hand recordings)
            self.head.tick()
            f = self.head.tripped_since(self.t_wall0)
            if f:
                raise Refused("head_tracking", f"{f}: {HEAD_MESSAGES.get(f, f)}")
        if self.max_record_s and self.t_started and time.monotonic() - self.t_started >= self.max_record_s:
            raise Refused("time_limit")     # the hard limit, outside the step script
        if self.off_seen.is_set() or self.worn() is False:
            if self.pausable and PAUSE is not None and self.session:     # V3: a pause, the finished steps stay
                PAUSE.request("headset off", why="off")
                raise Refused("paused")
            raise Refused("taken_off")
        ev = self.c.wait_event("stopped", 0) if self.session else None
        if ev:                              # Babble ended the session on its own (disk low, encoder error...)
            self.fin, self.t_stopped = ev, time.monotonic()
            raise Refused("babble_stopped", f"{ev.get('status')}: {ev.get('error') or ev.get('reason') or ''}".strip())
        if self.c.closed:
            raise Refused("lost")
        for e in self.c.errors():
            self.log(f"eyes: Babble: {e.get('code')} {e.get('message')}")

    def _ready_wait(self, eye):
        """READY_WORN_S on without a break, then the eye cameras streaming (READY_CAMERA_S at most, else no_source).
        Coming off in between starts it again. Only hello / status are asked: nothing is recorded.
        Off in it (eye thread, Dec 27 eve): in a part after a pause it is a pause again (why "off": a new wear, its
        own references, wait_go's limit); in a first part, off OFF_LIMIT_S in a row ends the command (off_limit)."""
        sc = self.ready_scale
        t_all, restarts, t_off = time.monotonic(), 0, None
        while True:
            t_on = None
            while True:                     # 1. on, without a break
                if self.panel_gone():
                    raise Refused("panel_gone")
                if self.cancelled():
                    raise Refused("cancelled")
                if self.c.closed:
                    raise Refused("lost")
                now = time.monotonic()
                if self.worn() is not False:
                    t_on, t_off = t_on or now, None
                    if now - t_on >= self.ready_worn_s * sc:
                        break
                else:
                    t_on, t_off = None, t_off or now
                    if self.pausable and getattr(self, "resume", None) and PAUSE is not None:
                        PAUSE.request("headset off while getting ready", why="off")
                        raise Refused("paused")
                    if now - t_off >= OFF_LIMIT_S * sc:
                        raise Refused("off_limit")
                self.sleep(min(0.05, READY_WORN_S * sc / 4 or 0.01))
            t_cam, again, t_ok = time.monotonic(), False, None
            while True:                     # 2. the eye cameras: "Streaming" for READY_HOLD_S without a break
                if eye_streaming(eye):
                    t_ok = t_ok or time.monotonic()
                    if time.monotonic() - t_ok >= READY_HOLD_S * sc:
                        self.ready = dict(waited_s=round(time.monotonic() - t_all, 2),
                                          camera_wait_s=round(time.monotonic() - t_cam, 2), restarts=restarts,
                                          state=eye.get("state"))
                        if self.off_seen.is_set() and self.pausable and getattr(self, "resume", None) \
                                and PAUSE is not None:  # a short off the polls missed (eye thread): an off
                            PAUSE.request("headset off while getting ready", why="off")
                            raise Refused("paused")
                        self.off_seen.clear()   # an off before the run is not an off in the run
                        return
                else:
                    t_ok = None
                if self.panel_gone():
                    raise Refused("panel_gone")
                if self.cancelled():
                    raise Refused("cancelled")
                if self.worn() is False:
                    again = True
                    break
                if time.monotonic() - t_cam >= READY_CAMERA_S * sc:
                    raise Refused("no_source", f"eye source {eye} after {READY_CAMERA_S:.0f} s")
                self.sleep(max(0.01, min(READY_POLL_S, READY_HOLD_S / 4) * sc))
                r = self.c.request(dict(op="status"))
                eye = (r.get("sources") or {}).get("eye") if r.get("op") == "status" else eye
            if again:
                restarts += 1

    def _before_start(self):
        """Before Babble starts recording (after the intro): nothing here; V3's faces runs rehearse."""

    def _intro_line(self):
        return LINES[dict(check="check_intro", screen_test="screen_intro").get(self.kind, "intro")]

    def _done_line(self):
        return LINES[dict(check="check_done", screen_test="screen_done").get(self.kind, "done")]

    def _needs_dots(self):
        return any(len(st) > 3 and st[3] == "dots" for st in self.steps)

    def _speak(self, text):
        self.say(text)
        self.voice_wait()
        self._check()

    def _hold(self, seconds, each=None):
        """Wait, watching for the headset coming off, a stop, Babble stopping and the connection; 0.1 s polls.
        each(): called on every poll (the live check's reference and the dots' gaze)."""
        end = time.monotonic() + seconds * self.scale
        while True:
            self._check()
            if each:
                each()
            left = end - time.monotonic()
            if left <= 0:
                return
            self.sleep(min(0.1, left))

    # ---- the live check (LIVE, LIVE_RULES): only decides when a hold starts
    def _live_now(self):
        return self.live.now() if self.live is not None and not self.live.off else None

    def _take_ref(self):
        v = self._live_now()
        if v:
            self._ref_samples.append(v)

    def _set_ref(self):
        ref = {}
        for e in ("left", "right"):
            vals = {}
            for k in ("lid", "lid_raw", "widen", "squint"):
                xs = sorted(x[e][k] for x in self._ref_samples
                            if isinstance(x.get(e), dict) and isinstance(x[e].get(k), (int, float)))
                vals[k] = xs[len(xs) // 2] if xs else None
            ref[e] = vals
        if any(ref[e]["lid"] for e in ref):
            self.live_ref = ref

    def _fit_wait(self, k, label, info, cue, strength, run_p, show):
        """Before a hold: wait until the rule has held for fit_hold_s; a hint once per step after hint_after_s; go on
        after give_up_s (fit "no"). Returns the segment's fit: yes | no | no_data | off | reference. The check and the
        screen test only save the values: no judging, hints or waiting (eye thread, Dec 26)."""
        if self.live is None or self.live.off:
            return "off"
        if self.kind != "run":
            return None
        rule = live_rule(label, strength)
        if rule is None:
            return None
        if self.live_ref is None:
            return "reference"
        sc = self.live_scale
        down = info.get("dir") == "down"
        half_upper = not (label == "half_closed" and cue == "Down.")
        t0 = time.monotonic()
        ok_since, seen = None, False
        while True:
            self._check()
            now = time.monotonic()
            v = self._live_now()
            if v is not None and (self.live.last_t or 0) < t0:
                v = None                    # only values that came during this wait count
            fit = live_fits(rule, v, self.live_ref, down=down, half_upper=half_upper) if v else None
            if fit is not None:
                seen = True
            if fit:
                ok_since = ok_since or now
                if now - ok_since >= LIVE["fit_hold_s"] * sc:
                    return "yes"
            else:
                ok_since = None
            if not seen and now - t0 >= LIVE["no_data_s"] * sc:
                return "no_data"
            if now - t0 >= LIVE["give_up_s"] * sc:
                return "no"
            if now - t0 >= LIVE["hint_after_s"] * sc and k not in self._hinted and fit is False:
                hint = live_hint(rule, v, self.live_ref)
                if hint:
                    self._hinted.add(k)
                    self.say(hint)
                    if show:
                        self._card(info, label, "wait", 0, cue, strength, run_p, hint=hint)
            self.sleep(0.02)

    def _gaze_wait(self, direction):
        """Before the first repeat of a block: until the gaze is within gaze_near_deg of the drawing, gaze_wait_s at
        most. Returns dict(near, waited_s) or None (no live check, or the check / screen test: no waiting)."""
        if self.live is None or self.live.off or self.kind != "run":
            return None
        yaw, pitch = eyecard.DIRECTIONS[direction]
        t0 = time.monotonic()
        while True:
            self._check()
            a = gaze_angle(self._live_now(), yaw, pitch)
            if a is not None and a <= LIVE["gaze_near_deg"]:
                return dict(near=True, waited_s=round(time.monotonic() - t0, 2), deg=round(a, 1))
            if time.monotonic() - t0 >= LIVE["gaze_wait_s"] * self.live_scale:
                return dict(near=False, waited_s=round(time.monotonic() - t0, 2),
                            deg=round(a, 1) if a is not None else None)
            self.sleep(0.02)

    def run(self):
        global RECORDING
        stop_watch = threading.Event()
        threading.Thread(target=self._watch, args=(stop_watch,), daemon=True).start()
        RECORDING = self if self.pausable else None
        try:
            return self._run()
        finally:
            RECORDING = None
            stop_watch.set()

    def _run(self):
        out = dict(outcome=None, session=None, dir=None, frames=None, dropped=None, message=None)
        self.t_wall0 = time.time()
        self.ipd_start, self.ipd_since_ns = IPD_NOW(), time.monotonic_ns()
        try:
            for k in range(self.CONNECT_TRIES):     # "busy" right after an earlier run: Babble drops it a moment later
                try:
                    self.c.connect()
                    h = self.c.request(dict(op="hello", protocol=PROTOCOL))
                except Refused as e:
                    if e.code != "busy":
                        raise
                    h = dict(op="error", code="busy", message=e.message)
                if h.get("op") != "error" or h.get("code") != "busy" or k == self.CONNECT_TRIES - 1:
                    break
                self.c.close()
                self.c = type(self.c)(self.c.path, self.c.timeout)
                self.sleep(self.BUSY_WAIT_S)
            if h.get("op") == "error":
                raise Refused(h.get("code", "protocol"), h.get("message", ""))
            if not h.get("recording"):
                raise Refused("unavailable")
            self._ready_wait((h.get("sources") or {}).get("eye"))
            if self._needs_dots() and not (self.dots and self.dots.loaded):
                raise Refused("dots", "the dot picture is not loaded in the panel" if self.dots else "no panel")
            if self.head is not None and self.head.fault():    # broken already: nothing is started
                f = self.head.fault()
                raise Refused("head_tracking", f"{f}: {HEAD_MESSAGES.get(f, f)}")
            line = self._intro_line()
            if PAUSE is not None:           # from here on a heard "pause" counts
                PAUSE.heard_from.set()
            self._speak(line)
            self._before_start()            # the faces runs' rehearsal (nothing recorded yet)
            has_live = "live" in (h.get("features") or [])
            r = self.c.request(dict(op="start", routine="eye", meta=self.meta))
            if r.get("op") != "started":
                raise Refused(r.get("code", "io"), r.get("message", ""))
            self.session, self.dir = r.get("session"), r.get("dir")
            if has_live:                    # also the screen test and the check: saved there, never judged (Dec 26)
                os.makedirs(self.manifest_dir(), exist_ok=True)
                self.live = Live(self.c, os.path.join(self.manifest_dir(), "live.jsonl"), self.live_poll_s)
                self.live.start()
            else:
                self.live_off = "this Babble has no live request"
            self.t_started, self.cpu_start = time.monotonic(), cpu_times()
            out.update(session=self.session, dir=self.dir)
            self.write_manifest("recording")
            try:
                self._steps()
            except Refused as e:
                if e.code != "time_limit":
                    raise
                self.limit_hit = True       # the check's limit: stop as if the script had ended
            self.cpu_stop = cpu_times()
            fin = self._stop()
            out.update(frames=fin.get("frames"), dropped=fin.get("dropped"))
            eye_frames = (fin.get("frames") or {}).get("eye") if isinstance(fin.get("frames"), dict) else None
            if fin.get("status") != "complete" or not isinstance(eye_frames, int) or eye_frames <= 0:
                # Babble's record_sink: "complete" or "failed"; no event at all = we don't know what was written
                why = (fin.get("error") or fin.get("reason") or "") if fin else "no stopped event from Babble"
                raise Refused("failed", f"status {fin.get('status')}, eye frames {eye_frames}" + (f", {why}" if why else ""))
            out["outcome"] = self.kind if self.kind in ("check", "screen_test") else "finished"
            if self.screen is not None:     # the scene (or the grey surround) comes back before the last words
                screen_end(self.screen)
            if self.flags or self.earlier_flags:    # said clearly at the end (coordinator, Dec 26); names in the message
                self.say(LINES["flagged_end"])
            self.say(self._done_line())
        except Refused as e:
            out["outcome"] = e.code if e.code in MESSAGES else "io"
            out["message"] = e.message
            if e.code == "paused":
                out["resume_item"] = self.resume_item
            if self.fin:
                out.update(frames=self.fin.get("frames"), dropped=self.fin.get("dropped"))
            if e.code == "taken_off" and self.session:
                self.say(LINES["taken_off"])
                self._stop()
                self.discard()
            elif self.session and not self.fin:     # stopped, lost...: end Babble's session too (it keeps its files)
                fin = self._stop()
                out.update(frames=fin.get("frames"), dropped=fin.get("dropped"))
        finally:
            if self.live is not None:
                self.live.stop()
            self.c.close()
        out["message"] = MESSAGES.get(out["outcome"], "") + (f" ({out['message']})" if out.get("message") else "")
        if self.flags:
            out["flagged"] = list(self.flags)
        every = self.earlier_flags + self.flags
        if every and out.get("outcome") != "paused":
            out["message"] += " Not used for training: " + "; ".join(
                f"{f['label']} (section {f.get('section', f.get('step'))}: {f['why']})" for f in every) + "."
        if out["outcome"] == "finished":
            dr = sum((out.get("dropped") or {}).values()) if isinstance(out.get("dropped"), dict) else None
            if dr:
                out["message"] += f" {dr} frames were dropped."
        if self.dots is not None:           # every end: the dot and the card go
            self.dots.hide()
        if self.card is not None:
            self.card.hide()
        if out["outcome"] == "finished":    # SteamVR's own gaze, as Babble records it: there and not empty?
            vb = os.path.join(self.dir or "", "valve_eye.bin")
            out["valve_eye_bytes"] = os.path.getsize(vb) if os.path.isfile(vb) else None
            if not out["valve_eye_bytes"]:
                out["message"] += " Warning: Babble's valve_eye.bin (SteamVR's gaze) is missing or empty."
        if self.screen is not None:         # every end: finished, stopped, failed, taken off, head tracking, lost
            screen_end(self.screen)
            out["screen"] = self.screen.summary()
        if self.kind in ("check", "screen_test") and self.session:
            out["check"] = self.check_report(out)
        if self.session and out["outcome"] != "taken_off":
            self.write_manifest(out["outcome"], out)
        return out

    def _planned(self):
        return sum(sec for st in self.steps for _, sec, *_ in st[2]) + sum(
            2 * len(DOTS13) * (DOT_GROW_S + DOT_SETTLE_S + DOT_HOLD_S) for st in self.steps if len(st) > 3 and st[3] == "dots")

    def _card(self, step_info, label, phase, seconds, text, strength=None, run_p=None, hint=None):
        if self.card is None:
            return
        info = step_info
        name = info.get("shape") or eyecard.shape_name(label, strength)
        motion = info.get("motion")
        if phase in ("intro", "preview"):
            motion = None if phase == "preview" else "still"
        self.card.set(name=name, phase=phase, seconds=seconds, motion=motion, title=TITLES.get(label, ""),
                      text=text or "", run_p=run_p, hint=hint,
                      meta=f"Eyes · Part {info['part']} of {PARTS}" if info.get("part") else "Eyes · Check")

    def _settle(self, k, label, info, cue, strength, run_p, show):
        """Until the cue has been spoken, plus SETTLE_S: a "settle" segment, so the hold has the asked eyes only."""
        t0 = self.clock()
        if show:
            self._card(info, label, "settle", 0, cue, strength, run_p)
        cut = None
        try:
            self.voice_wait()
            self._check()
            self._hold(SETTLE_S)
        except Refused as e:
            if e.code != "time_limit":
                raise
            cut = e                         # the check's limit: the settle still gets its segment
        t1 = self.clock()
        self.c.send(dict(op="segment", label="settle", start_ns=t0, end_ns=t1, step=k, phase="settle"))
        card = None
        if show:
            yaw, pitch = eyecard.DIRECTIONS[info.get("dir", "ahead")]
            card = dict(shown=True, shape=info.get("shape") or eyecard.shape_name(label, strength), motion="held",
                        yaw=yaw, pitch=pitch, dist_m=eyecard.CARD_DIST_M)
        elif self.card is not None:
            card = dict(shown=False)
        self.segments.append(dict(label="settle", step=k, phase="settle", cue=cue, start_ns=t0, end_ns=t1, before=label,
                                  part=info.get("part"), direction=info.get("dir") if show else None,
                                  **({"card": card} if card else {})))
        if cut:
            raise cut

    def _steps(self):
        planned, done = self._planned(), 0.0
        for k, step in enumerate(self.steps):
            label, intro, segs = step[:3]
            extra = step[3] if len(step) > 3 else None
            info = extra if isinstance(extra, dict) else {}
            show = self.card is not None and bool(info) and info.get("card", True)
            if self.card is not None and not show:
                self.card.hide()            # every step about looking, the dots and the screen test: no card
            if show:
                self.card.place(info.get("dir", "ahead"))
                if self.kind == "check" and self.dots is not None and self.dots.loaded:   # the red dot (Dec 26)
                    yaw, pitch = eyecard.DIRECTIONS[info.get("dir", "ahead")]
                    if getattr(self, "_check_dot", None) != (yaw, pitch):
                        self.dots.show(yaw, pitch, eyecard.CARD_DIST_M, 0.0 if getattr(self, "_check_dot", None)
                                       else DOT_GROW_S)
                        self._check_dot = (yaw, pitch)
            if isinstance(extra, tuple) and self.screen is not None:
                self.screen.set(*extra)
            if intro:
                if show:
                    first = next((r[0] for _, _, _, *r in segs if r), None)
                    self._card(info, label, "preview" if info.get("preview") else "intro", 0, intro, first,
                               done / planned if planned else None)
                self._speak(intro)
            gaze = None
            if show and info.get("dir") != self._dir_was:     # a new block: the eyes on the drawing first
                gaze = self._gaze_wait(info.get("dir", "ahead"))
            if show:
                self._dir_was = info.get("dir")
            if extra == "dots":
                self._dots(k, label)
                done += 2 * len(DOTS13) * (DOT_GROW_S + DOT_SETTLE_S + DOT_HOLD_S)
            for phase, seconds, cue, *rest in segs:
                strength = rest[0] if rest else None
                if cue:
                    self.say(cue)
                if info.get("settle") and phase == "hold":
                    self._settle(k, label, info, cue, strength, done / planned if planned else None, show)
                fit = None
                if phase == "hold":
                    fit = self._fit_wait(k, label, info, cue, strength, done / planned if planned else None, show)
                is_ref = (label == "normal_open" and info.get("dir") == "ahead" and phase == "hold"
                          and self.live_ref is None and self.live is not None)
                t0 = self.clock()
                if show:            # a break is a hold for Babble, but the card says "Short break", grey (not red)
                    self._card(info, label, "break" if label == "break" else phase, seconds * self.scale, cue, strength,
                               done / planned if planned else None)
                cut = None
                try:
                    self._hold(seconds, each=self._take_ref if is_ref else None)
                except Refused as e:
                    if e.code != "time_limit":
                        raise
                    cut = e                     # a part cut by the check's limit still gets its segment
                if is_ref:
                    self._set_ref()
                t1 = self.clock()
                done += seconds
                sent = "rest" if phase == "rest" and self.kind == "run" else label
                self.c.send(dict(op="segment", label=sent, start_ns=t0, end_ns=t1, step=k, phase=phase))
                seg = dict(label=sent, step=k, phase=phase, cue=cue, start_ns=t0, end_ns=t1)
                if sent != label:
                    seg["after"] = label
                if rest:
                    seg["strength"] = rest[0]
                if len(rest) > 1:
                    seg["repeat"] = rest[1]
                if fit is not None:
                    seg["fit"] = fit
                if gaze is not None:
                    seg["gaze_wait"], gaze = gaze, None     # on the block's first segment
                if info:
                    seg["part"] = info.get("part")
                    seg["direction"] = info.get("dir") if info.get("card", True) else None
                if show:
                    yaw, pitch = eyecard.DIRECTIONS[info.get("dir", "ahead")]
                    # what was asked (the drawing's curve is fixed by phase, seconds and motion), not what was done
                    seg["card"] = dict(shown=True, shape=info.get("shape") or eyecard.shape_name(label, strength),
                                       motion=info.get("motion") or "ease", yaw=yaw, pitch=pitch,
                                       dist_m=eyecard.CARD_DIST_M, panel_reports=len(self.card.reports))
                elif self.card is not None:
                    seg["card"] = dict(shown=False)
                if self.screen is not None:
                    seg["screen"] = dict(asked=extra[0] if isinstance(extra, tuple) else None,
                                         level_end=self.screen.level, alpha_end=self.screen.alpha)
                self.segments.append(seg)
                if cut:
                    raise cut

    def _dots(self, k, label):
        """26 dots: show, grow + settle, then a 1 s hold that is one segment ("gaze_dot"). Records only."""
        for rnd, order in enumerate(dot_orders(getattr(self, "order_wear", None) or self.wear), 1):
            for idx in order:
                yaw, pitch = DOTS13[idx]
                shown_pitch = pitch + DOT_LAYOUT_PITCH
                asked_ns = self.clock()
                self.dots.show(yaw, shown_pitch, DOT_DIST_M, DOT_GROW_S)
                self._hold(DOT_GROW_S + DOT_SETTLE_S)
                t0 = self.clock()
                angles = []

                def far(yaw=yaw, pitch=shown_pitch):
                    a = gaze_angle(self._live_now(), yaw, pitch)
                    if a is not None:
                        angles.append(a)
                self._hold(DOT_HOLD_S, each=far if self.live is not None else None)
                t1 = self.clock()
                far_off = bool(angles) and all(a > LIVE["dot_far_deg"] for a in angles)   # marks only, never waits
                self.c.send(dict(op="segment", label="gaze_dot", start_ns=t0, end_ns=t1, step=k, phase="hold"))
                self.segments.append(dict(label="gaze_dot", step=k, phase="hold", cue=None, start_ns=t0, end_ns=t1,
                                          dot=idx, round=rnd, **({"card": dict(shown=False)} if self.card else {}),
                                          **({"gaze_far_off": True} if far_off else {})))
                self.dot_log.append(dict(index=idx, round=rnd, yaw=yaw, pitch=shown_pitch, layout_pitch=DOT_LAYOUT_PITCH,
                                         dist_m=DOT_DIST_M, asked_ns=asked_ns, shown_ns=self.dots.shown_ns(),
                                         start_ns=t0, end_ns=t1))
        self.dots.hide()

    def check_report(self, out):
        """Numbers for the first check, all measured here: frames and dropped from Babble's stopped event, frames per
        second over our start answer -> stopped event time, the folder's size on disk, CPU busy share while it
        recorded (the 'before' share is measured by the caller)."""
        secs = (self.t_stopped - self.t_started) if (self.t_stopped and self.t_started) else None
        eye = (out.get("frames") or {}).get("eye") if isinstance(out.get("frames"), dict) else None
        return dict(recorded_s=round(secs, 2) if secs else None, eye_frames=eye,
                    dropped=out.get("dropped"), fps=round(eye / secs, 1) if (eye and secs) else None,
                    folder_bytes=folder_bytes(self.dir), cpu_during=cpu_share(self.cpu_start, self.cpu_stop),
                    limit_s=self.max_record_s, stopped_at_limit=self.limit_hit)

    def _stop(self):
        if self.fin is not None:
            return self.fin
        if self.c.closed:
            return {}
        try:
            self.c.send(dict(op="stop", id=9000))
        except Refused:
            return {}
        self.fin = self.c.wait_event("stopped", self.STOPPED_WAIT_S) or {}
        self.t_stopped = time.monotonic()
        return self.fin

    def manifest_dir(self):
        return os.path.join(eye_root(), str(self.session))

    def write_manifest(self, outcome, result=None):
        d = self.manifest_dir()
        os.makedirs(d, exist_ok=True)
        m = dict(kind="eyes", version=1, outcome=outcome, eye_layout=EYE_LAYOUT, babble_session=self.session, babble_dir=self.dir,
                 meta=self.meta, consent=self.consent, segments=self.segments,
                 ipd=ipd_record(self.ipd_start, IPD_NOW(), getattr(self, "ipd_since_ns", None)),
                 steps=[dict(label=l, intro=i, parts=[dict(phase=p, seconds=s, cue=c, strength=(r or [None])[0],
                                                           repeat=(r[1] if len(r) > 1 else None))
                                                      for p, s, c, *r in g],
                             **({"block": x[0]} if x and isinstance(x[0], dict) else {}))
                        for l, i, g, *x in self.steps])
        if result:
            m.update(frames=result.get("frames"), dropped=result.get("dropped"))
            if result.get("check"):
                m["check"] = result["check"]
            if result.get("screen"):
                m["screen"] = result["screen"]
            if "valve_eye_bytes" in result:
                m["valve_eye_bytes"] = result["valve_eye_bytes"]
        if self.dot_log or (self.dots is not None):
            m["dots"] = dict(layout_pitch=DOT_LAYOUT_PITCH, dist_m=DOT_DIST_M, grow_s=DOT_GROW_S, settle_s=DOT_SETTLE_S,
                             hold_s=DOT_HOLD_S, ipd_m=self.dots.ipd if self.dots else None,
                             steamvr_started=steamvr_started(), wear=self.wear, shown=self.dot_log)
        if self.ready is not None:
            m["ready_wait"] = self.ready
        if SURROUND is not None:
            m["surround"] = SURROUND.record()
        if self.pausable:                   # V3: the section check (CHECK); flagged sections never go to training
            m["flagged"] = list(self.flags)
            if self.earlier_flags:          # in the earlier parts' own manifests; listed here for the run's end
                m["flagged_earlier_parts"] = list(self.earlier_flags)
            m["section_check"] = dict(limits=CHECK, measure="Babble's raw lid / the run's normal open; more open "
                                      "eye for shut and open, less open eye for laugh and evil squint",
                                      note="segments carry check: ok | no_data | failed | repeat; "
                                           "training must skip every segment named in flagged")
        m["live_check"] = ("on" if self.kind == "run" else "saved only, not judged") \
            if (self.live is not None and not self.live.off) else \
            f"off ({(self.live.off if self.live is not None else self.live_off) or 'not started'})"
        if self.live is not None:
            m["live"] = dict(file="live.jsonl", samples=self.live.samples, pictures=self.live.pictures,
                             asked=self.live.asked, same_picture_dropped=self.live.repeats,
                             judged=self.kind == "run", reference=self.live_ref,
                             reference_label="normal_open", times=LIVE, rules=LIVE_RULES, limits=LIVE_LIMITS,
                             note="decides only when a hold starts; fit is what Babble read, not a label")
        if self.card is not None:
            m["card"] = dict(directions=eyecard.DIRECTIONS, dist_m=eyecard.CARD_DIST_M, drawing_dx_m=eyecard.DRAW_DX_M,
                             drawing_dy_m=eyecard.DRAW_DY_M, pictures_sent=self.card.sent, errors=list(self.card.errors),
                             log=[e for e in getattr(self.card, "log", []) if e.get("ns", 0) >= self.t_created_ns],
                             offs=list(self.card.offs),
                             note="yaw/pitch are of the drawing's middle; the card's centre is dx/dy away from it")
        tmp = os.path.join(d, "manifest.json.part")
        with open(tmp, "w") as f:
            json.dump(m, f, indent=1)
        os.replace(tmp, os.path.join(d, "manifest.json"))

    def discard(self):
        delete(self.session)


def delete(session):
    """Delete one eye run: Babble's session folder, but only the one our manifest names for this session id, and
    only inside Babble's captures folder; then our manifest folder. Returns what was removed."""
    mdir = os.path.join(eye_root(), str(session))
    try:
        m = json.load(open(os.path.join(mdir, "manifest.json")))
    except (OSError, ValueError):
        return []
    gone = []
    bdir = m.get("babble_dir")
    if m.get("babble_session") == session and bdir:
        root = os.path.realpath(captures_root())
        real = os.path.realpath(bdir)
        inside = real.startswith(root + os.sep) and os.path.dirname(real) == root
        ok_id = True
        sj = os.path.join(real, "session.json")
        if os.path.isfile(sj):          # Babble's own record of the session must agree
            try:
                ok_id = json.load(open(sj)).get("id", session) == session
            except (OSError, ValueError):
                ok_id = False
        if inside and ok_id and os.path.isdir(real):
            shutil.rmtree(real)
            gone.append(real)
    shutil.rmtree(mdir, ignore_errors=True)
    gone.append(mdir)
    return gone


def list_runs():
    out = []
    root = eye_root()
    if os.path.isdir(root):
        for n in sorted(os.listdir(root)):
            try:
                m = json.load(open(os.path.join(root, n, "manifest.json")))
            except (OSError, ValueError):
                continue
            out.append(dict(session=n, outcome=m.get("outcome"), wear=m.get("meta", {}).get("wear"),
                            person=m.get("meta", {}).get("person"), routine=m.get("meta", {}).get("routine"),
                            version=m.get("version")))
    return out


# eyes3.ROUTINES (now) and the routines before the Dec 27 redesign: none of these counts as a V2 / earlier run
V3_ROUTINES = ("eyes-v3", "faces-v3", "pupils-v3", "levels-v3", "faces1-v3", "faces2-v3",
               "eyes-v4", "faces-v4", "levels-v4", "faces1-v4", "faces2-v4", "levels-v5")


def kept_runs(person, routine=None):
    """Finished runs of this person: of one V3 routine (eyes-v3 | faces-v3), or (None) the V2 / earlier runs."""
    return sum(1 for r in list_runs() if r["person"] == person and r["outcome"] == "finished" and
               (r.get("routine") == routine if routine else r.get("routine") not in V3_ROUTINES))


def run_list(run):
    """"levels,faces1" or ["levels", "faces1"] -> ["levels", "faces1"]."""
    if isinstance(run, (list, tuple)):
        return list(run)
    return [x.strip() for x in str(run).split(",") if x.strip()]


def v3_class(run):
    import eyes3
    if run == "pupils":                 # eyes_pupils.py: the screen on, no card
        import eyes_pupils
        return eyes_pupils.EyeRunPupils
    return lambda *a, **k: eyes3.EyeRunV3(*a, run=run, **k)


class Pause:
    """Pause and go on (Trolli, Dec 26): "Pause" / "weiter" (voice, voicecmd.Listener), or `handrec.py eyes --pause` /
    `--continue` (SIGUSR1 / SIGUSR2). A V3 run that is paused stops Babble's session (kept, outcome "paused", never
    counted); on "weiter" the run goes on in a new session: the reference holds again, then the interrupted section
    from its start (run_parts)."""

    def __init__(self, log=print):
        self.log = log
        self.why = None                     # "ipd": the lens distance changed (said before "Pause")
        self.want = threading.Event()       # a pause was asked for and has not been ended yet
        self.go = threading.Event()         # "weiter" after it
        self.asked = 0
        self.heard_from = threading.Event()   # a heard "pause" counts from the first run's intro on (Dec 27: a start
        self.ignored = 0                      # paused itself before its first line on a word heard while getting ready)
        self.ended = None                     # "off_limit": the last wait ended because the headset stayed off

    def request(self, how="asked", why=None):
        if how.startswith("heard") and not self.heard_from.is_set():
            self.ignored += 1
            self.log(f"eyes: pause ({how}) before the first intro: ignored")
            return
        if not self.want.is_set():
            self.why = why
            self.go.clear()
            self.want.set()
            self.asked += 1
            self.log(f"eyes: pause ({how})")

    def resume(self, how="asked"):
        if self.want.is_set():
            self.want.clear()
            self.go.set()
            self.log(f"eyes: go on ({how})")

    def wanted(self):
        return self.want.is_set()


PAUSE = None        # handrec.cmd_eyes sets a Pause for V3 runs; None = no pausing (V2, checks, tests)
PAUSE_POLL_S = 0.1
VOICE_PAUSE = False     # handrec.cmd_eyes: the listener runs, so "next" / "weiter" can end a pause
RECORDING = None    # the pausable (V3) run that is going: a lens wheel turned 0.3 mm from its start pauses it


BACK_ON_S = 2.0         # a pause goes on once the headset is back on this long (it came off in the pause)
OFF_LIMIT_S = 180.0     # off this long in a pause or a break between runs: the run ends there (parts kept)
RESUME_WORN_S = 1.0     # the part after a pause: on this long before its cameras are asked (instead of READY_WORN_S)


def wait_go(worn, cancelled, sleep=time.sleep, clock=time.monotonic, off=False):
    """While paused: (went_on, came_off). Ends on "next" / eyes --continue, or once the headset came off and has been
    back on for BACK_ON_S (Dec 27 eve: going on must not need speech), or when the command is stopped. off: it came
    off already (the pause was the headset off). Off for OFF_LIMIT_S in a row ends it (went_on False, PAUSE.ended
    "off_limit"): someone else putting it on later must never be recorded (eye thread, Dec 27 eve)."""
    on_since, off_since = None, (clock() if off else None)
    if PAUSE is not None:
        PAUSE.ended = None
    while PAUSE is not None and PAUSE.wanted() and not cancelled():
        w = worn()
        if w is False:
            off, on_since = True, None
            off_since = clock() if off_since is None else off_since
            if clock() - off_since >= OFF_LIMIT_S:
                PAUSE.ended = "off_limit"
                return False, True
        else:
            off_since = None
        if w is not False and off:
            on_since = clock() if on_since is None else on_since
            if clock() - on_since >= BACK_ON_S:
                PAUSE.resume("headset back on")
                break
        sleep(PAUSE_POLL_S)
    off = off or worn() is False
    return not cancelled(), off


def run_parts(make, say, voice_wait, worn, wait_worn, cancelled=lambda: False, log=print, sleep=time.sleep,
              clock=time.monotonic):
    """One run, in parts when paused. make(resume) -> a run object; resume None (from the start) or dict(item, from,
    part, off_in_pause, earlier, carry). The result is the last part's; "parts" lists every part's Babble session.
    carry: the earlier part's references (live_ref, ref_down, from_session) when the headset stayed on in the pause;
    the next part then needs no reference holds of its own (eye thread, Dec 27 eve)."""
    parts, resume, offs, earlier = [], None, [], []
    saved, off_since = [], False    # saved parts: (session, off in a pause since the saved part before it)

    def paused_here():
        why = PAUSE.why if PAUSE is not None else None
        if why == "ipd":
            say(LINES["ipd_paused"])
        # Dec 27 eve: no new voice lines (the voice server is busy); the headset off and on is how to go on
        say(LINES["paused"] if VOICE_PAUSE and why != "off" else LINES["paused_quiet"])
        went, off = wait_go(worn, cancelled, sleep, clock, off=why == "off")
        if went and worn() is False:        # gone on by command with the headset off: back on first, as an off
            PAUSE.request("headset still off", why="off")
            went, off = wait_go(worn, cancelled, sleep, clock, off=True)
        offs.append(off)
        return went
    if PAUSE is not None and PAUSE.wanted():     # asked in a break or right after the last run: before this one
        if not paused_here():
            return dict(outcome="cancelled", message=MESSAGES["cancelled"], session=None, parts=parts)
        say(LINES["resumed"])
        voice_wait()
    while True:
        ob = make(resume)
        ob.earlier_flags = list(earlier)    # flagged before a pause: still named at the run's end (eye thread)
        res = ob.run()
        parts.append(res.get("session"))
        if res.get("session"):          # an attempt that ended in its ready wait has no session: its off still counts
            saved.append((res["session"], off_since if saved else None))
            off_since = False
        earlier += [dict(f, part_session=res.get("session")) for f in res.get("flagged") or []]
        res["parts"] = [x for x in parts if x]
        if res.get("outcome") != "paused":
            if offs:
                res["off_in_pause"] = any(offs)
            if len(res["parts"]) > 1:       # every part names the others (eye thread: readable as one run)
                link_parts(saved)
            return res
        log(f"eyes: paused at section {res.get('resume_item')} (session {res.get('session')})")
        went = paused_here()
        off_since = off_since or offs[-1]
        if not went:
            if len(res["parts"]) > 1:
                link_parts(saved)
            if PAUSE is not None and PAUSE.ended == "off_limit":
                res["message"] = MESSAGES["off_limit"]
                log("eyes: " + MESSAGES["off_limit"])
            return res
        prev = (resume or {}).get("carry") or {}
        carry = None
        if not offs[-1] and getattr(ob, "live_ref", None) is not None:      # stayed on: its references still hold
            carry = dict(live_ref=ob.live_ref, ref_down=getattr(ob, "ref_down", None),
                         from_session=prev.get("from_session") if ob.meta.get("resume", {}).get("references_from")
                         else res.get("session"))
        resume = dict(item=res.get("resume_item") or 0, part=len(parts) + 1, off_in_pause=offs[-1],
                      earlier=list(res["parts"]), carry=carry,
                      order_wear=(resume or {}).get("order_wear") or getattr(ob, "order_wear", None),
                      **{"from": res.get("session") or (resume or {}).get("from")})


def link_parts(saved):
    """After a run in parts: each part's manifest gets the whole list (run_parts: part n, its session, and whether the
    headset came off in any pause since the part before it; None for the first), so any one leads to the others.
    saved: [(session, off_before)], only parts that have a session (eye thread, Dec 28: an attempt that ended in its
    ready wait has none, and the lists no longer lined up)."""
    rows = [dict(part=n + 1, session=sx, off_in_pause_before=None if off is None else bool(off))
            for n, (sx, off) in enumerate(saved)]
    for sx, _ in saved:
        path = os.path.join(eye_root(), str(sx), "manifest.json")
        try:
            m = json.load(open(path))
        except (OSError, ValueError):
            continue
        m["run_parts"] = rows
        tmp = path + ".part"
        with open(tmp, "w") as f:
            json.dump(m, f, indent=1)
        os.replace(tmp, path)


def new_wear(p, state, st, log, fit):
    """The headset came off and is back on in a pause or a break: the next part or run is a new wear (eye thread,
    Dec 27 eve: its own references, never compared across the off), the fit stays."""
    p["wear"] += 1
    save_state(state, st)
    log(f"eyes: off and on again: wear {p['wear']} ({fit})")


SET_BREAK_S = 10        # between two runs on one head without a Pause (tests): a short pause; with one, the wearer decides


def run_set(make_client, say, voice_wait, worn, wait_worn, person, place, light, version, consent, runs,
            wears=WEARS, state=None, log=print, sleep=time.sleep, clock=time.monotonic, **kw):
    """Several V3 runs per headset position, in the listed order (eye thread, Dec 26: `--run levels,faces1`).
    - Kept runs stay counted per routine. The position is the lowest one a listed run still misses; at it every
      listed run that misses it runs, in the listed order, with the headset on, SET_BREAK_S and "Short break."
      between two of them (a restart skips the runs that have it already).
    - Headset off in the middle: the position's missing runs again on a new wear with the same fit.
    - A wear number is only shared while the headset stayed on; a restart of the program counts as a new wear.
    - The manifest gets fit, wear and the list (meta run_set, set_index). "All done." only at the very end.
    run_kw: {run: extra keyword arguments for that run only} (pupils: flash, screen)."""
    import eyes3
    run_kw = kw.pop("run_kw", None) or {}
    state = state or state_path()
    st = load_state(state)
    p = st.setdefault(person, dict(wear=0, off_seen=True))
    p.pop("kept", None)
    p["off_seen"] = True                # a restart: can't tell whether it came off, so a new wear
    kept = {r: (lambda r=r: kept_runs(person, eyes3.ROUTINES[r])) for r in runs}
    scale = kw.get("step_scale", 1.0)
    results = []
    first = True
    while True:
        missing = [r for r in runs if kept[r]() < wears]
        if not missing:
            say(LINES["set_done"])
            break
        pos = min(kept[r]() for r in missing)        # the lowest position a listed run still misses
        fit = FITS[min(pos, len(FITS) - 1)]
        todo = [r for r in runs if kept[r]() == pos]  # in the listed order; runs that have it already are skipped
        if first:                           # also after a restart at a later position: which fit now
            say(LINES["fit_" + fit])
        first = False
        if p["off_seen"]:
            p["wear"] += 1
            p["off_seen"] = False
        save_state(state, st)
        stop = False
        for i, r in enumerate(todo):
            if i and PAUSE is not None:     # Dec 27 eve (coordinator: 10 s is short for tired eyes): the wearer
                PAUSE.request("break between runs", why="break")    # decides, without speech: off and on
                say(LINES["set_break"])     # again, or eyes --continue (also while these lines play)
                say(LINES["off_on"])
                voice_wait()
                went, off = wait_go(worn, kw.get("cancelled", lambda: False), sleep, clock)
                if not went:
                    if PAUSE.ended == "off_limit":
                        log("eyes: " + MESSAGES["off_limit"])
                    stop = True
                    break
                if off:                     # a new wear, the same fit (as when it comes off in a run)
                    new_wear(p, state, st, log, fit)
            elif i:
                say(LINES["set_break"])
                voice_wait()
                end = time.monotonic() + SET_BREAK_S * scale
                while time.monotonic() < end and worn() is not False:
                    sleep(min(0.1, max(0.0, end - time.monotonic())))
                if worn() is False:
                    p["off_seen"] = True
                    results.append(dict(outcome="taken_off", run=r, fit=fit, message="taken off in the break"))
                    break
            k = dict(kw, **run_kw.get(r, {}))

            def make(resume, r=r, k=k):
                if resume and resume.get("off_in_pause"):   # off and on in the pause: a new wear, the same fit
                    new_wear(p, state, st, log, fit)
                ob = v3_class(r)(make_client(), say, voice_wait, worn, person, place, light, version, consent,
                                 p["wear"], log=log, fit=fit, resume=resume, **k)
                ob.meta.update(run_set=list(runs), set_index=runs.index(r), set_position=pos + 1)
                return ob
            res = run_parts(make, say, voice_wait, worn, wait_worn, kw.get("cancelled", lambda: False), log)
            res.update(fit=fit, run=r, wear=p["wear"])
            results.append(res)
            log(f"eyes: {r}, wear {p['wear']} ({fit}): {res['outcome']}. {res['message']}")
            if res["outcome"] == "finished":
                continue
            if res["outcome"] == "taken_off":
                p["off_seen"] = True        # the rest of this position again, on a new wear, same fit
                break
            stop = True                     # Babble, cameras, disk...: the message says what to do
            break
        save_state(state, st)
        if stop:
            break
        if not [r for r in runs if kept[r]() < wears]:
            say(LINES["set_done"])
            break
        nxt_pos = min(kept[r]() for r in runs if kept[r]() < wears)
        nxt = FITS[min(nxt_pos, len(FITS) - 1)]
        if p["off_seen"]:                   # it came off in the middle: back on, the same fit
            say(LINES["fit_" + nxt] if nxt != "usual" else LINES["fit_usual"])
        else:
            say(LINES["fit_" + nxt] if nxt != "usual" else LINES["off_on"])
            if not wait_worn(False):
                break
            p["off_seen"] = True
            save_state(state, st)
        if not wait_worn(True):
            break
    save_state(state, st)
    log(f"eyes: set {','.join(runs)}: " + ", ".join(f"{r} {kept[r]()}/{wears}" for r in runs) +
        f" kept for {person} (wears so far: {p['wear']})")
    return results


def run_wears(make_client, say, voice_wait, worn, wait_worn, person, place, light, version, consent, wears=WEARS,
              state=None, log=print, run=None, **kw):
    """Runs until `wears` runs are kept for this person. Before each run it says how to wear the headset (FITS: as
    usual, a little higher, a little lower; a repeat asks for the same position again), and between runs the headset
    comes off and on again. A wear only counts as new if the proximity sensor saw the headset come off
    (wait_worn(False) then wait_worn(True))."""
    state = state or state_path()
    st = load_state(state)
    p = st.setdefault(person, dict(wear=0, off_seen=True))
    p.pop("kept", None)                 # counted from the finished runs on disk: a deleted run frees its place
    p["off_seen"] = True                # a restart can't tell whether it came off: a new wear (as run_set)
    results = []
    routine = None
    if run and len(run_list(run)) > 1:  # several runs per headset position (eye thread, Dec 26)
        return run_set(make_client, say, voice_wait, worn, wait_worn, person, place, light, version, consent,
                       run_list(run), wears=wears, state=state, log=log, **kw)
    run_kw = kw.pop("run_kw", None) or {}
    if run:
        run = run_list(run)[0]
        kw.update(run_kw.get(run, {}))
    if run:                             # V3 (eyes3.py): "eyes" or "faces", each with its own three kept runs
        import eyes3
        routine = eyes3.ROUTINES[run]
        cls = v3_class(run)
    else:
        cls = EyeRun
    kept = lambda person: kept_runs(person, routine)     # this routine's kept runs only
    first = True
    while kept(person) < wears:
        fit = FITS[min(kept(person), len(FITS) - 1)]
        if first and fit == "usual":
            say(LINES["fit_usual"])
        first = False
        if p["off_seen"]:
            p["wear"] += 1
            p["off_seen"] = False
        save_state(state, st)
        def make(resume, fit=fit):
            if resume and resume.get("off_in_pause"):   # off and on in the pause: a new wear, the same fit
                new_wear(p, state, st, log, fit)
            return cls(make_client(), say, voice_wait, worn, person, place, light, version, consent, p["wear"],
                       log=log, fit=fit, **dict(kw, **({"resume": resume} if resume else {})))
        r = run_parts(make, say, voice_wait, worn, wait_worn, kw.get("cancelled", lambda: False), log)
        r["fit"] = fit
        results.append(r)
        log(f"eyes: wear {p['wear']} ({fit}): {r['outcome']}. {r['message']}")
        if r["outcome"] == "finished":
            pass
        elif r["outcome"] == "taken_off":
            p["off_seen"] = True        # it came off: the next run is a new wear once it is back on
        else:
            break                        # Babble, cameras, disk...: the message says what to do
        save_state(state, st)
        if kept(person) >= wears:       # "All three..." only when three were asked (coordinator, Dec 26: --wears 1)
            say(LINES["all_done"] if wears == 3 else LINES["set_done"])
            break
        nxt = FITS[min(kept(person), len(FITS) - 1)]
        say(LINES["fit_" + nxt] if nxt != "usual" else LINES["off_on"] if not p["off_seen"] else LINES["fit_usual"])
        if not p["off_seen"]:
            if not wait_worn(False):
                break
            p["off_seen"] = True
            save_state(state, st)
        if not wait_worn(True):
            break
    save_state(state, st)
    log(f"eyes: {kept(person)} of {wears} runs kept for {person} (wears so far: {p['wear']})")
    return results
