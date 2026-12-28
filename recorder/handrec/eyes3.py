"""Eye runs, version 3 (Dec 26, /mnt/project-files/eye-tracking/EYE-RUN-V3-SPEC.md, after Trolli's three V2 recordings).

Two runs instead of one, each on its own (intro, manifest, the three positions usual / higher / lower):
  eyes --run eyes    lids and pupils, the forehead at rest (section 3), at most EYES_LIMIT_S with the real voices
  eyes --run faces   the whole face, with acting cues (section 4), at most FACES_LIMIT_S (eye thread, Dec 26: 8 min)

Every step (section 2): the cue, slowly (the drawing plays the movement), at least CUE_GAP_S of silence, then
"3, 2, 1" (one soft tick each, a second apart, the card's count ring), the move, the hold, "Relax". Later repeats of
a step in the faces run: "Again", one tick and a second (eye thread, Dec 26, option 1). Ramp 2 s, hold 3 s, rest 2 s.
A dot to look at in every step: at the card's distance whenever the card shows (eye thread, Dec 26: never two
depths), at 2 m for the 13 gaze dots and the moving dot (no card then). The live check also runs during a hold: if
the eyes don't fit for BROKEN_AFTER_S in a row, the part so far is kept as phase "broken", the hint is said once
and the hold starts again once. Never a hint while a hold counts.

Babble's protocol, the consent, the ready wait, the headset-off and panel checks are eyes.EyeRun's; only the script
and how a step goes are new here. V2 (eyes.STEPS, routine eyes-v2) stays as it was.
"""
import math
import os
import random
import time

import eyecard
import eyes
import eyesound
from eyes import Refused

CUE_GAP_S = 1.5           # silence between the end of a cue and the count (Trolli: "It was a little bit fast")
COUNT_S = 1.0             # one tick a second: 3, 2, 1
RAMP_S, HOLD_S, REST_S = 2, 3, 2
BROKEN_AFTER_S = 1.0      # not fitting this long in a row during a hold: the hold starts again (once)
HALF_IN_S = 1.0           # the fill line under the bar ("Good, hold it") once the eyes are still in the green,
#                           before the bar freezes and the hold starts (Trolli, Dec 27: 0.5 s was too quick to trust)
HALF_GIVE_UP_S = 15.0     # never still in the green: the hold starts anyway (target "no"; was 8 s)
# Half closed must be still before it records (Trolli, Dec 27 eve: it locked in while the eyes still moved; levels
# 20261227-215008 swung 0.50-0.69 in the last second before the lock and opened fully twice in the hold; agreed with
# the eye thread). rel = mean lid / own normal open; the green is 1 - eyecard.HALF_TARGET on the bar = 0.40-0.70.
HALF_STILL_S = 1.0        # still: in the green for the whole last second ...
HALF_STILL_SPREAD = 0.08  # ... with max - min of rel at most this (the eye thread's calm-eye limit)
HALF_BLINK_REL = 0.30     # the hold judge leaves pictures under this out (blinks)
HALF_BLINK_S = 0.5        # HalfStill: under the green this long at most only pauses the fill
HALF_HOLD_SPREAD = 0.15   # the hold: p90 - p10 of rel at most this, median in the green (first 0.3 s, last 0.1 s and
HALF_HOLD_SKIP_S, HALF_HOLD_TAIL_S = 0.3, 0.1   # blinks left out); else once more, then flagged
EYES_LIMIT_S, FACES_LIMIT_S = 420, 480        # with the real voices, everything but the live wait
LEVELS_LIMIT_S = 240      # the levels run (EYE-RUN-V3-LEVELS.md): 4 min with the real voices (eye thread, Dec 26)
NEUTRAL_MIN = 0.85        # neutral before the count: lid at least this share of the run's normal open (eye thread)
HINT_LABELS = ("wide",)     # Trolli, Dec 26: no spoken correction during a laugh, squint or other face, nor shut eyes
NEUTRAL_SKIP = ("half_closed", "relaxed")   # no neutral check (relaxed: 0.82-0.97 of normal open, eye thread Dec 26)
# The redesign's four phases (EYE-INSTRUCTIONS-REDESIGN section 3, Dec 27; numbers are the eye thread's choices):
# Ready (open eyes, checked live), Go (the face and its name; the name is the go), Hold (red, 3 s, silent), Relax.
READY_MIN, READY_HOLD_S = 0.85, 1.0       # mean lid / own normal open at least this, held this long
READY_ASK_S, READY_GIVE_UP_S, READY_NO_DATA_S = 5.0, 5.0, 2.0
GO_MIN_S, GO_MOVE, GO_CALM_S, GO_CALM_RANGE, GO_MAX_S, GO_NO_DATA_S = 1.0, 0.07, 0.5, 0.08, 4.0, 2.0
GO_MOVERS = ("laugh", "evil_squint")      # these must move the lid GO_MOVE from Ready before the hold
GO_MOVE_LITTLE = 0.04     # "a little" (eye thread, review of fac2044): a third of a weak full face can be under 0.07
RELAX_S = 2.0
NEUTRAL_HOLDS = ("normal_open", "relaxed")    # the neutral states themselves: no Ready, no Relax
HOLD_WORDS = {"talk": "Recording · Keep talking",          # the red bar where "Hold" would be wrong (eye thread,
              "blink3": "Recording · Blink with the sound"}  # review of d42fecc): talking and the three blinks
DOWN_REF_S, DOWN_REF_MIN = 2.0, 0.5       # looking down gets its own Ready reference (eye thread, change 5)
LITTLE = 0.4              # the drawing's strength for "just a little" (a picture, not a target)
SLOW_S = 4                # the slow move and the way back, one soft tick a second
CARD_DOT_M = eyecard.CARD_DIST_M              # the dot while the card shows: the card's own distance
FREE_DOT_M = eyes.DOT_DIST_M                  # the gaze dots and the moving dot: 2 m, no card
HOLD_VIEW = "small"       # Dec 26 eve (eye thread review): the red dot sits between the drawn eyes now, so the eyes
                          # stay in the hold too ("small" draws the big eyes since then). Before:
                          # during a hold: no drawing, the dot only (eye thread, Dec 26: a drawing above the dot can pull
                          # the eyes up; it was just shown before the count and in the ramp); "small" stays an option
LINE_DOTS = [(0, 20), (0, 9), (0, 0), (0, -9), (0, -24)]     # the faces run's own reference: five of the 13, a line
ROUTINES = {"eyes": "eyes-v4", "faces": "faces-v4", "pupils": "pupils-v3", "levels": "levels-v5",
            "faces1": "faces1-v4", "faces2": "faces2-v4"}
FACE_PARTS = ("faces1", "faces2")     # the faces run in two (eye thread, Dec 26: 9.4-9.8 min was too long for one)
FACES_PART_LIMIT_S = 360              # each part, with the real voices; never cut automatically
CUES_VERSION = "faces-cues-2"     # Trolli: "I think that's very personal to me": the cue wording's version, per run

LINES3 = {
    "intro_eyes": "This one is only about your eyes. Leave your forehead alone if you can.",
    "intro_faces": "Now use your whole face. It's a bit like acting. Overdo it.",
    "done_eyes": "Eye run done. Thank you.",
    "done_faces": "Face run done. Thank you.",
    "intro_faces1": "Now use your whole face. It's a bit like acting. Overdo it.",
    "intro_faces2": "Now use your whole face. It's a bit like acting. Overdo it.",
    "done_faces1": "Face run one done. Thank you.",
    "done_faces2": "Face run two done. Thank you.",
    "hum_intro": "Listen to the sound. Low means closed, high means open.",
    "again": "Again.",
    "half_no_live": "Halfway, like when you're sleepy.",
    "break": "Short break. Blink and relax.",
    "intro_levels": "This one is about different strengths. Before each face, keep your eyes normally open. I'll name "
                    "the face when it's time, and you start right away.",
    "done_levels": "Levels run done. Thank you.",
    # the redesign (Dec 27): Ready, then the name is the go; no ticks (the levels intro says it itself)
    "neutral_intro": "Before each face, keep your eyes normally open. I'll name the face when it's time, and you start "
                     "right away.",
    "neutral_intro_eyes": "Before each step, keep your eyes normally open. I'll name the step when it's time, and you "
                          "start right away.",
    "look_down": "Now look down at the dot.",
    "look_up": "Now look up at the dot.",
    "look_ahead": "Now look straight ahead at the dot.",
    "rehearsal": "I'll say each face once, with its story. Try it with me, nothing is recorded yet.",
    "more": "More.",
    "full_way": "All the way.",
    # Trolli, Dec 26: the ticks and tones while the eyes were shut read as "open now"; the only signal is the voice
    "shut": "You'll keep your eyes closed until I tell you to open them. Close your eyes in 3, 2, 1.",
    "open_eyes": "Open your eyes.",
    "red_dot": "Look at the red dot.",              # Trolli, Dec 26: the dot between the drawn eyes, said once
    # the section check (eyes.CHECK, Dec 26 evening): said only when a section is done once more
    "shut_again": "Your eyes are still open. Once more.",
    "shut_steady_again": "Keep your eyes closed the whole time. Once more.",
    "ready_again": "Open your eyes normally.",
    "relax_now": "Now relax.",
    "open_again": "Keep your eyes open. Once more.",
    "not_shut_again": "Not fully shut. Once more.",
    "full_again": "Once more, all the way.",
}
CHECK_OPEN = ("normal_open", "relaxed")         # flagged if the eyes were shut; one repeat
CHECK_FULL = ("laugh", "evil_squint")           # full / normal strength only: flagged if nothing moved; one repeat
SHUT_SETTLE_S = 1.5       # after the shut cue: time to close, silent (no count, no tone), sent as a "count" segment
TITLES3 = dict(eyes.TITLES, grin="Grin", angry="Angry", very_angry="Really angry", smile="Smile", puppy="Puppy eyes", shock="Shocked", brows="Eyebrows", blink="Blink",
               half_closed="Half closed", follow="Follow the dot", gaze_dots="Follow the dot")
SHAPE3 = {"evil_squint": "evil_squint_strong", "brows": None, "grin": "laugh", "laugh": "laugh_strong",
          "angry": "evil_squint_light", "very_angry": "evil_squint_strong"}
RULES3 = {      # label -> live rule (eyes.live_fits); None: no check. Rules without a hint never restart a hold.
    "normal_open": "not_shut", "relaxed": "not_shut", "wide": "wide", "half_closed": "half", "shut": "shut",
    "wink_left": "wink_left", "wink_right": "wink_right", "laugh": "squint", "smile": "not_shut",
    "frown": "not_shut", "evil_squint": "squint", "sad": "not_shut", "puppy": "not_shut", "shock": "wide",
    "sun_squint": "squint", "brows": "not_shut", "grin": "squint", "angry": "squint", "very_angry": "squint",
}


def item(label, kind, d="ahead", cue=None, hold=HOLD_S, ramp=0, rest=0, strength="normal", repeat=1, again=False,
         cut=None, brows="neutral", **kw):
    """One repeat. kind: hold (a still hold, no ramp), move (ramp, hold, rest), hum (a movement with the hum),
    half (half closed with its target), dots (the 13 gaze dots), follow (the moving dot), break."""
    return dict(label=label, kind=kind, dir=d, cue=cue, hold=hold, ramp=ramp, rest=rest, strength=strength,
                repeat=repeat, again=again, cut=cut, brows=brows, **kw)


def move(label, d, cue, repeat=1, again=False, cut=None, brows="free", **kw):
    return item(label, "move", d, cue, HOLD_S, RAMP_S, REST_S, repeat=repeat, again=again, cut=cut, brows=brows, **kw)


SLOW_CUE = "Close your eyes slowly with the sound, in 3, 2, 1."
BLINK_CUE = "Blink three times with the sound, in 3, 2, 1."


# ---- the eyes run (section 3). cut: the order in which repeats go if the run is too long (1 first)
def eyes_script(winks=True):
    S = []
    talk, tv = "Look at the dot, as if you're talking to someone.", "Relax, as if you're watching TV."
    # a repeat says the same short cue again, never "Again." (redesign section 1: single words sound odd)
    S += [item("normal_open", "hold", "ahead", talk, 5, ref="ahead"),
          item("normal_open", "hold", "ahead", talk, 5, repeat=2, again=True, cut=3),
          item("relaxed", "hold", "ahead", tv, 5),
          item("relaxed", "hold", "ahead", tv, 5, repeat=2, again=True, cut=3)]
    # down first (section 6: the half-closed target looking down is against this normal open)
    S += [item("normal_open", "hold", "down", "Now look down at the dot, as if we're talking.", 3, ref="down"),
          item("relaxed", "hold", "down", "Still down. Relax, as if you're watching TV.", 3),
          item("normal_open", "hold", "up", "Now look up at the dot, as if we're talking.", 3)]
    S += [item("gaze_dots", "dots", None, "Follow the dot with your eyes, normally open. Keep your head still.", 0)]
    S += [item("follow", "follow", None, "Follow the moving dot with your eyes, normally open.", 30, face=None)]
    half_cues = {"ahead": "Close your eyes halfway, like when you're sleepy. Move into the green.",
                 "up": "Now look up. Halfway again.", "down": "Now look down. Halfway again.",
                 "left": "Now look left. Halfway again.", "right": "Now look right. Halfway again."}
    S += [item("half_closed", "half", d, half_cues[d], 4) for d in ("ahead", "up", "down", "left", "right")]
    # redesign (Dec 27): the same whole sentence every time; the end of "in 3, 2, 1" is the go and the hum starts there
    S += [item("slow_close", "hum", "ahead", SLOW_CUE, eyesound.curve_seconds("slow"), repeat=k, curve="slow",
               preview_hum=k == 1) for k in (1, 2, 3)]
    S += [item("blink", "hum", "ahead", BLINK_CUE, eyesound.curve_seconds("blink3"), repeat=k, curve="blink3",
               cut=1 if k == 2 else None) for k in (1, 2)]
    S += [move("wide", "ahead", "Eyes wide, but keep your eyebrows still.", k, brows="neutral") for k in (1, 2, 3)]
    S += [item("shut", "hold", "ahead", LINES3["shut"], 5, rest=REST_S)]
    if winks:
        S += [item("wink_left", "hold", "ahead", "Wink with your left eye.", 3, rest=REST_S, cut=2, loose=True),
              item("wink_right", "hold", "ahead", "Now wink with your right eye.", 3, rest=REST_S, cut=2, loose=True)]
    return S


# ---- the faces run (section 4)
# ---- the faces runs (redesign, Dec 27): short cues, the name is the go; a repeat is the same cue, never "Again."
FACE_CUES = {
    "laugh": "Laugh, a wide grin.",
    "evil_squint": "Very angry. Narrow your eyes.",
    "frown": "Angry, eyes open.",
    "sad": "Look sad.",
    "shock": "Shocked. Eyes wide, eyebrows up.",
    "puppy": "Puppy eyes.",
    "sun_squint": "Squint, as if the sun is in your eyes.",
    "smile": "A small smile.",
    ("brows", "up"): "Raise your eyebrows.",
    ("brows", "neutral"): "Eyebrows normal.",
    ("brows", "down"): "Lower your eyebrows.",
}
REHEARSAL = [         # before Babble starts, nothing recorded (redesign 5B; my wording of the eye thread's stories)
    ("laugh", "Laugh, like at a really good joke."),
    ("frown", "Angry, because someone just broke your phone."),
    ("sad", "Sad, like at the end of a sad film."),
    ("shock", "Shocked."),
    ("puppy", "Puppy eyes. Look up and beg."),
    ("sun_squint", "Squint, as if the sun is in your eyes."),
]
REHEARSAL_EACH_S = 2.0    # after each story: time to try it (a choice)


def face_cue(label, brows="free"):
    return FACE_CUES[(label, brows)] if label == "brows" else FACE_CUES[label]


def _with_dir_lines(S):
    """A face whose direction differs from the step before gets the direction line in its Ready (the dot moved)."""
    prev = "ahead"
    for it in S:
        if it["kind"] in ("dots", "follow"):
            prev = None             # the dot was elsewhere: the next card step says nothing, its dot appears there
            continue
        if it["kind"] == "break":
            prev = it["dir"]
            continue
        d = it["dir"]
        if prev is not None and d != prev and it["label"] not in ("normal_open", "shut"):
            it["dir_line"] = LINES3["look_" + d]
        prev = d
    return S


# (label, direction, repeats, brows, cut per repeat number): cut 1 = the third repeats straight ahead (the levels
# run covers laugh and evil squint ahead), 2 = the second sun squint, 3 = smile (eye thread, Dec 26, after levels)
FACE_TABLE = [
    ("laugh", "ahead", 3, "free", {3: 1}), ("laugh", "up", 1, "free", {}), ("laugh", "down", 1, "free", {}),
    ("smile", "ahead", 2, "free", {1: 3, 2: 3}),
    ("frown", "ahead", 3, "free", {3: 1}), ("frown", "up", 1, "free", {}), ("frown", "down", 1, "free", {}),
    ("evil_squint", "ahead", 3, "free", {3: 1}), ("evil_squint", "up", 1, "free", {}),
    ("evil_squint", "down", 1, "free", {}),
    ("sad", "ahead", 2, "free", {}), ("sad", "down", 1, "free", {}),
    ("puppy", "up", 3, "free", {}),
    ("shock", "ahead", 3, "free", {}),
    ("sun_squint", "ahead", 2, "free", {2: 2}),
    ("brows", "ahead", 2, "up", {}), ("brows", "ahead", 2, "neutral", {}), ("brows", "ahead", 2, "down", {}),
]
CHUNK = 2                 # repeats in a row at most: the rest of a step comes later in the run


def face_chunks():
    """The faces table as chunks of at most CHUNK repeats: (label, direction, brows, [(repeat, cut)])."""
    out = []
    for label, d, n, brows, cuts in FACE_TABLE:
        reps = [(k, cuts.get(k)) for k in range(1, n + 1)]
        for i in range(0, n, CHUNK):
            out.append((label, d, brows, reps[i:i + CHUNK]))
    return out


def face_order(wear, chunks=None):
    """The chunks mixed, the same order for the same wear number; never two chunks of one label one after the other
    (so never the same label three times in a row). Returns the list of chunks."""
    chunks = list(chunks or face_chunks())
    rng = random.Random(f"faces-v3-{wear}")
    for _ in range(2000):
        rng.shuffle(chunks)
        if all(chunks[i][0] != chunks[i + 1][0] for i in range(len(chunks) - 1)):
            return chunks
    raise RuntimeError("no order without the same label twice in a row")


def faces_script(wear):
    """The faces run in one (refused since Dec 26; kept for its length and lines)."""
    S = [item("normal_open", "hold", "ahead", "First, look at the dot, as if you're talking to someone.", 3, ref="ahead")]
    S += [item("gaze_dots", "dots", None, "Follow the dot with your eyes.", 0, points=LINE_DOTS),
          item("shut", "hold", "ahead", LINES3["shut"], 3, rest=REST_S)]
    order = face_order(wear)
    breaks = {len(order) // 3, 2 * len(order) // 3}
    seen = {}
    for i, (label, d, brows, reps) in enumerate(order):
        if i in breaks:
            S.append(item("break", "break", "ahead", LINES3["break"], 15))
        for k, cut in reps:
            seen[(label, d, brows)] = n = seen.get((label, d, brows), 0) + 1
            S.append(move(label, d, face_cue(label, brows), n, False, cut,
                          brows=brows if label == "brows" else "free"))
    S.append(item("talk", "hold", "ahead", "Talk normally. Tell me about your day.", 10, brows="free"))
    S.append(item("follow", "follow", None, "Now smile and follow the dot around.", 15, face="smile", brows="free"))
    S.append(item("follow", "follow", None, "Now look angry and follow the dot around.", 15, face="frown",
                  brows="free"))
    return _with_dir_lines(S)


# ---- the faces run in two parts (eye thread, Dec 26): each useful alone, repeats numbered across both
AHEAD_ONCE = [("laugh", "ahead", "free"), ("smile", "ahead", "free"), ("frown", "ahead", "free"),
              ("evil_squint", "ahead", "free"), ("sad", "ahead", "free"), ("sun_squint", "ahead", "free"),
              ("brows", "ahead", "up"), ("brows", "ahead", "neutral"), ("brows", "ahead", "down")]
FACE_PART_TABLE = {       # (label, direction, brows, repeats in this part)
    "faces1": [x + (1,) for x in AHEAD_ONCE] + [("puppy", "up", "free", 2), ("shock", "ahead", "free", 1)] +
              [(lb, "down", "free", 1) for lb in ("laugh", "frown", "evil_squint", "sad")],
    "faces2": [x + (1,) for x in AHEAD_ONCE] + [("puppy", "up", "free", 1), ("shock", "ahead", "free", 2)] +
              [(lb, "up", "free", 1) for lb in ("laugh", "frown", "evil_squint")],
}
FOLLOW_NOTE = {            # Trolli, Dec 27 faces1: unsure why only the smile followed the dot (said before its cue)
    "faces1": "Only one face follows the moving dot in this part. The angry one comes in part two.",
    "faces2": "In this part the angry face follows the moving dot. The smile was in part one.",
}
FACE_PART_END = {         # my reading (not in the eye thread's list): talk and the two moving dots split between them
    "faces1": [("talk", None), ("follow", "smile")],
    "faces2": [("follow", "frown")],
}


def face_part_order(part, wear):
    """The part's chunks (a repeat pair stays together) mixed by part and wear; never one label twice in a row."""
    chunks = [(lb, d, br, n) for lb, d, br, n in FACE_PART_TABLE[part]]
    rng = random.Random(f"{part}-v3-{wear}")
    for _ in range(5000):
        rng.shuffle(chunks)
        if all(chunks[i][0] != chunks[i + 1][0] for i in range(len(chunks) - 1)):
            return list(chunks)
    raise RuntimeError("no order without the same label twice in a row")


def face_part_script(part, wear):
    """Own reference (normal open, five dots in a line, both eyes shut), the chunks with one 15 s break in the middle,
    then the part's end steps. Repeat numbers go on from faces1 into faces2. Redesign: every repeat says the face's
    short cue (the name is the go), a new direction is said in the Ready."""
    S = [item("normal_open", "hold", "ahead", "First, look at the dot, as if you're talking to someone.", 3, ref="ahead"),
         item("gaze_dots", "dots", None, "Follow the dot with your eyes.", 0, points=LINE_DOTS),
         item("shut", "hold", "ahead", LINES3["shut"], 3, rest=REST_S)]
    before = {}
    if part == "faces2":
        for lb, d, br, n in FACE_PART_TABLE["faces1"]:
            before[(lb, d, br)] = before.get((lb, d, br), 0) + n
    order = face_part_order(part, wear)
    mid = len(order) // 2
    seen = dict(before)
    for i, (label, d, brows, n) in enumerate(order):
        if i == mid:
            S.append(item("break", "break", "ahead", LINES3["break"], 15))
        for j in range(n):
            seen[(label, d, brows)] = r = seen.get((label, d, brows), 0) + 1
            S.append(move(label, d, face_cue(label, brows), r, False, None,
                          brows=brows if label == "brows" else "free"))
    for kind, face in FACE_PART_END[part]:
        if kind == "talk":
            S.append(item("talk", "hold", "ahead", "Talk normally. Tell me about your day.", 10, brows="free"))
        elif face == "smile":
            S.append(item("follow", "follow", None, "Now smile and follow the dot around.", 15, face="smile",
                          brows="free", note=FOLLOW_NOTE[part]))
        else:
            S.append(item("follow", "follow", None, "Now look angry and follow the dot around.", 15, face="frown",
                          brows="free", note=FOLLOW_NOTE[part]))
    return _with_dir_lines(S)


# ---- the levels run (EYE-RUN-V3-LEVELS.md section 1): how much, and the way there
RUN_TITLES = {"eyes": "Eyes", "faces": "Faces", "levels": "Levels", "faces1": "Faces 1", "faces2": "Faces 2"}
FULL_CUE = {"laugh": "Laugh, all the way.", "evil_squint": "Evil squint, all the way."}
STAIR_CUE = {"laugh": "Laugh, a little. Then more with each higher sound.",
             "evil_squint": "Evil squint, a little. Then narrower with each higher sound."}
SINGLE_CUE = {("laugh", "little"): "Laugh, a little.", ("laugh", "half"): "Laugh, halfway.",
              ("evil_squint", "little"): "Evil squint, a little.", ("evil_squint", "half"): "Evil squint, halfway."}
LEVELS_HALF_CUE = "Close your eyes halfway, like when you're sleepy. Move into the green."
# the staircase (redesign 5A, eye thread changes 2 and 3): three zones of the run's own full face, scaled by the two
# full holds that agree; numbers are the eye thread's (choices, not measured)
STAIR_ZONES = (1 / 3, 2 / 3, 1.0)
STAIR_ZONE_NAMES = ("third", "two_thirds", "full")
STAIR_ZONE_WORDS = ("a little", "more", "all the way")     # the voice's words (coordinator, Dec 27)
STAIR_WORDS = {"laugh": "Keep laughing", "evil_squint": "Keep the squint"}
STAIR_HALF_W = 0.12       # a zone is its level +- this (in shares of the own full face): about 50 px on bar C
STAIR_HALF_MAX, STAIR_LID_W = 1 / 6, 0.04     # ... at least STAIR_LID_W of lid (the calm rule allows 0.08 of range)


def stair_half(scale):
    """The zone's half width for a face whose full hold is `scale` of normal open (eye thread, review of fac2044: at
    scale 0.8, +-0.12 of the face was only +-0.024 of lid)."""
    return min(STAIR_HALF_MAX, max(STAIR_HALF_W, STAIR_LID_W / max(1e-6, 1.0 - scale)))


def stair_zone(z, scale):
    """Zone z (0, 1, 2) as (low, high) on bar C; the full zone is open downward on the bar (stronger counts): high
    None. A position p counts if low <= p and (high is None or p <= high)."""
    half = stair_half(scale)
    share = STAIR_ZONES[z]
    return (share - half, None if z == len(STAIR_ZONES) - 1 else share + half)
STAIR_IN_MAX_S, STAIR_IN_S, STAIR_HOLD_S = 4.0, 0.5, 2.0
FULL_PAIR = dict(calm=0.15, low=0.2, high=0.85, agree=0.10, tries=3)
LEVELS_SINGLES = [("laugh", "little", 1), ("laugh", "half", 1), ("laugh", "little", 2),
                  ("evil_squint", "little", 1), ("evil_squint", "half", 1), ("evil_squint", "little", 2)]


def levels_singles(wear):
    """The six single partial faces, mixed by wear; never one label three times in a row, counting the staircases
    before them and with the cut ones left out too. [(label, amount, repeat)]"""
    pool = list(LEVELS_SINGLES)
    rng = random.Random(f"levels-v4-{wear}")

    def ok(labels):
        return all(not (labels[i] == labels[i + 1] == labels[i + 2]) for i in range(len(labels) - 2))
    for _ in range(5000):
        rng.shuffle(pool)
        kept, n_little = [], {}
        for x in pool:              # the later "a little" of each face is the one cut first
            if x[1] == "little":
                n_little[x[0]] = n_little.get(x[0], 0) + 1
                if n_little[x[0]] == 2:
                    continue
            kept.append(x)
        if all(ok(pre + [x[0] for x in sel]) for pre in (["laugh", "evil_squint"], ["laugh"]) for sel in (pool, kept)):
            return list(pool)
    raise RuntimeError("no order without one label three times in a row")


# Levels v5 (rework thread, Dec 27, after Trolli's worn run; label-checked by the eye thread): six named stages
# in two families, each stage twice (round 2 in another order per wear), each the four phases; no bar but half closed.
LEVEL_FAMILIES = (
    ("smiles", "Three smiles", "Now three smiles, from light to big: a light smile for the camera, a grin with teeth, and a real laugh.",
     (("smile", "A light smile for the camera."), ("grin", "A grin."), ("laugh", "A real laugh."))),
    ("angry_looks", "Three angry looks", "Now three angry looks, from light to full: a frown with your eyes open, angry, and really angry with "
              "your whole face.",
     (("frown", "Frown, eyes open."), ("angry", "Angry."), ("very_angry", "Really angry, your whole face."))),
)
LEVEL_OVERVIEW_WORDS = "Listen first"   # the card shows open eyes while the overview is said (drawings side by side: later)
LEVEL_FROWN_MIN = 0.85          # a frown keeps the lids at this share of normal open or more (else repeat once)
LEVEL_NOT_SHUT = ("smile", "grin", "laugh", "angry", "very_angry")   # repeated once if the eyes were fully shut
LEVEL_SHUT_MAX = 0.20           # ... = mean lid share below this (eye thread: real full faces 0.26-0.55, shut 0.11-0.17)
LEVEL_GO_MOVE = {"grin": 0.04, "angry": 0.04, "laugh": 0.07, "very_angry": 0.07}   # the lid move the go waits for
LEVEL_LABELS = tuple(lb for _, _, _, st in LEVEL_FAMILIES for lb, _ in st)


def levels_script(wear):
    """Levels v5: the reference, the shut eyes, per family an overview line and its three stages twice (round 1 light
    to full, round 2 another order seeded per wear), then half closed with the bar."""
    S = [item("normal_open", "hold", "ahead", "Look at the dot, as if you're talking to someone.", 3, ref="ahead"),
         item("shut", "hold", "ahead", LINES3["shut"], 3, rest=REST_S)]
    rng = random.Random(f"levels-v5-{wear}")
    for fam, title, overview, stages in LEVEL_FAMILIES:
        S.append(item(fam, "overview", "ahead", overview, 0, stages=[lb for lb, _ in stages], title=title))
        second = list(stages)
        while second == list(stages):
            rng.shuffle(second)
        for r, rnd in ((1, stages), (2, second)):
            for lb, cue in rnd:
                S.append(move(lb, "ahead", cue, r, strength="named", guided="words", brows="free", family=fam))
    S.append(item("half_closed", "half", "ahead", LEVELS_HALF_CUE, 4))
    return S


def script(run, wear, winks=True, cut=0):
    """The run's repeats, with every repeat whose cut rank is <= cut left out (and an "Again" after a left-out
    first repeat becomes that step's full cue)."""
    full = {"eyes": lambda: eyes_script(winks), "faces": lambda: faces_script(wear),
            "levels": lambda: levels_script(wear), "faces1": lambda: face_part_script("faces1", wear),
            "faces2": lambda: face_part_script("faces2", wear)}[run]()
    out, last_cue = [], {}
    for it in full:
        key = (it["label"], it["dir"], it.get("brows"), it.get("curve"))
        if not it["again"]:
            last_cue[key] = it["cue"]
        if it.get("cut") is not None and it["cut"] <= cut:
            continue
        it = dict(it)
        prev = out[-1] if out else None
        same = prev is not None and (prev["label"], prev["dir"], prev.get("brows"), prev.get("curve")) == key
        if it["again"] and not same:            # its first repeat was cut: say the full cue
            it.update(cue=last_cue[key], again=False)
        out.append(it)
    return out


def spoken_lines():
    out = set(LINES3.values()) | set(FACE_CUES.values()) | {t for _, t in REHEARSAL}
    for run in ("eyes", "faces", "levels") + FACE_PARTS:
        for wear in (1, 2, 3):
            out |= {it["cue"] for it in script(run, wear) if it.get("cue")}
            out |= {it["note"] for it in script(run, wear) if it.get("note")}
    out |= set(eyes.HINTS.values())
    return sorted(out)


# ---- planned length (exact for what the script fixes; speech comes from the voice files: eye_run_length.py)
def step_seconds(it, hum_heard=True):
    """Seconds the script fixes for one step, speech not counted, every wait at its least (Ready held at once, the
    face calm at once, the green reached at once)."""
    k = it["kind"]
    if k == "dots":
        return dot_count(it) * (eyes.DOT_GROW_S + eyes.DOT_SETTLE_S + eyes.DOT_HOLD_S)
    if k == "break":
        return it["hold"]
    if k == "follow":
        return CUE_GAP_S + it["hold"]
    if k == "hum":
        return (0.0 if hum_heard else eyesound.curve_seconds(it["curve"])) + READY_HOLD_S + it["hold"]
    if k == "half":
        return READY_HOLD_S + HALF_IN_S + it["hold"] + RELAX_S
    if k == "overview":
        return 0.0
    if it["label"] == "shut" and k == "hold":
        return SHUT_SETTLE_S + it["hold"] + it["rest"]
    if k == "hold" and it["label"] in NEUTRAL_HOLDS:
        return GO_MIN_S + it["hold"]
    if k == "stair":
        chime = eyesound.CHIME_S
        zones = STAIR_IN_S + 2 * max(STAIR_IN_S, chime) + 3 * it["hold"]
        return READY_HOLD_S + zones + max(t0 + d for t0, _, d in eyesound.RELEASE) + RELAX_S
    return READY_HOLD_S + GO_MIN_S + it["hold"] + RELAX_S


def fixed_seconds(items, short_repeats=False):
    """Seconds the script fixes, speech not counted (step_seconds; the hum preview once)."""
    t, heard = 0.0, False
    for it in items:
        first = it["kind"] == "hum" and it.get("preview_hum") and not heard
        t += step_seconds(it, hum_heard=not first)
        heard = heard or first
    return round(t, 3)


def dot_count(it):
    return len(it["points"]) if it.get("points") else len(eyes.DOTS13) * 2


def short(run):
    """Kept for callers: since the redesign no run has short repeats (a repeat says its whole cue)."""
    return False


def count_seconds(it, short_repeats=False):
    """The time before a hold since the redesign (Ready at its least, then the name and GO_MIN_S)."""
    if it["label"] == "shut" and it["kind"] == "hold":
        return SHUT_SETTLE_S
    if it["kind"] == "hold" and it["label"] in NEUTRAL_HOLDS:
        return GO_MIN_S
    return READY_HOLD_S + GO_MIN_S


# ---- the moving dot (section 5)
FOLLOW_YAW, FOLLOW_UP, FOLLOW_DOWN = 20.0, 15.0, 20.0     # degrees around the layout centre
FOLLOW_VMAX = 15.0        # degrees a second at most (smooth pursuit holds up to about 30: well under it)
FOLLOW_ALAT = 40.0        # degrees a second squared across the path at most: slower in the turns
FOLLOW_STILL_S = 1.0      # still in the middle at the start and the end
FOLLOW_HZ = 30.0          # positions asked (and logged) a second


def _figure(th):
    """A figure eight through the middle: out to the left and right, up and down; pitch + up."""
    y = FOLLOW_YAW * math.sin(th)
    s2 = math.sin(2 * th)        # up to FOLLOW_UP, down to FOLLOW_DOWN, smooth through the middle (no kink)
    p = (FOLLOW_UP + FOLLOW_DOWN) / 2 * s2 + (FOLLOW_UP - FOLLOW_DOWN) / 2 * s2 * s2
    return y, p


FOLLOW_ACCEL = 20.0       # degrees a second squared along the path at most: a smooth start and stop


class FollowPath:
    """The dot's path for `seconds`: FOLLOW_STILL_S in the middle, then as many whole loops of the figure as fit at a
    speed that never passes FOLLOW_VMAX, nor FOLLOW_ALAT across the path in the turns, nor FOLLOW_ACCEL along it
    (from and to standing still), slowed evenly to fill the time, then FOLLOW_STILL_S in the middle."""

    N = 1200          # points per loop

    def __init__(self, seconds):
        self.seconds = seconds
        self.move_s = max(0.0, seconds - 2 * FOLLOW_STILL_S)
        one = [_figure(2 * math.pi * i / self.N) for i in range(self.N)]
        cap1 = []
        for i in range(self.N):
            k = _curvature(one[i - 1], one[i], one[(i + 1) % self.N])
            cap1.append(min(FOLLOW_VMAX, math.sqrt(FOLLOW_ALAT / k) if k > 1e-9 else FOLLOW_VMAX))
        self.loops, self.t, self.pts, self.v = 0, [0.0], [(0.0, 0.0)], [0.0]
        for loops in range(8, 0, -1):
            pts = one * loops + [one[0]]
            cap = cap1 * loops + [0.0]
            v = []
            t = self._timing(pts, cap, v)
            if t[-1] <= self.move_s:
                c = t[-1] / self.move_s           # slowed evenly: every limit still holds
                self.loops, self.pts, self.t, self.v = loops, pts, [x / c for x in t], [x * c for x in v]
                break

    @staticmethod
    def _timing(pts, cap, speeds=None):
        """Seconds at each point when going as fast as the limits allow, from and to standing still."""
        n = len(pts)
        ds = [math.dist(pts[i], pts[i + 1]) for i in range(n - 1)]
        v = list(cap)
        v[0] = v[-1] = 0.0
        for i in range(1, n):                     # speeding up at FOLLOW_ACCEL at most
            v[i] = min(v[i], math.sqrt(v[i - 1] ** 2 + 2 * FOLLOW_ACCEL * ds[i - 1]))
        for i in range(n - 2, -1, -1):            # slowing down the same
            v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * FOLLOW_ACCEL * ds[i]))
        t = [0.0]
        for i in range(n - 1):
            vm = (v[i] + v[i + 1]) / 2
            t.append(t[-1] + (ds[i] / vm if vm > 1e-9 else 0.0))
        if speeds is not None:
            speeds[:] = v
        return t

    def at(self, t):
        """(yaw, pitch) relative to the layout centre at t seconds."""
        if self.loops == 0 or t <= FOLLOW_STILL_S or t >= self.seconds - FOLLOW_STILL_S:
            return 0.0, 0.0
        tt = t - FOLLOW_STILL_S
        lo, hi = 0, len(self.t) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.t[mid] <= tt:
                lo = mid
            else:
                hi = mid
        span = self.t[hi] - self.t[lo]
        tau = tt - self.t[lo]
        d = math.dist(self.pts[lo], self.pts[hi])
        if span > 0 and d > 0:                    # constant acceleration inside the piece: no step in speed
            acc = (self.v[hi] - self.v[lo]) / span
            f = min(1.0, (self.v[lo] * tau + acc * tau * tau / 2) / d)
        else:
            f = 0.0
        (y0, p0), (y1, p1) = self.pts[lo], self.pts[hi]
        return y0 + (y1 - y0) * f, p0 + (p1 - p0) * f

    def samples(self, hz=FOLLOW_HZ):
        n = int(self.seconds * hz)
        return [(k / hz,) + self.at(k / hz) for k in range(n + 1)]


def _curvature(a, b, c):
    ab, bc, ca = math.dist(a, b), math.dist(b, c), math.dist(c, a)
    area2 = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
    return 2 * area2 / (ab * bc * ca) if ab * bc * ca > 1e-12 else 0.0


def path_speeds(path, hz=120.0):
    """Degrees a second between samples (tests, and the manifest's highest speed)."""
    xs = path.samples(hz)
    return [math.hypot(b[1] - a[1], b[2] - a[2]) * hz for a, b in zip(xs, xs[1:])]


# ---- the run
def shut_judge(times, vals, held_s, broke=False):
    """A shut hold's verdict from its pictures (times in s from the hold's start, the more open eye's share of normal
    open) and how long it was held: check shut | open | no_data, p10 / p50 / p90, the share of pictures at
    shut_steady_open or above between shut_steady_skip_s and shut_steady_tail_s before the end, and steady."""
    C = eyes.CHECK
    med = eyes.median(vals)
    check = "no_data" if not vals else "open" if broke or med >= C["shut_open"] else "shut"
    p10, p90 = eyes.percentile(vals, 10), eyes.percentile(vals, 90)
    lo, hi = C["shut_steady_skip_s"], held_s - C["shut_steady_tail_s"]
    mid = [x for t, x in zip(times, vals) if lo <= t <= hi]
    share = sum(1 for x in mid if x >= C["shut_steady_open"]) / len(mid) if mid else None
    return dict(check=check, more_open_p50=round(med, 3) if med is not None else None, pictures=len(vals),
                broke_early=broke, more_open_p10=None if p10 is None else round(p10, 3),
                more_open_p90=None if p90 is None else round(p90, 3),
                open_share=None if share is None else round(share, 3),
                steady=None if share is None else share <= C["shut_steady_share"])


class HalfStill:
    """Half closed until it records (no clock of its own: feed(t, rel) per picture, t in unscaled seconds). Phases:
    out (not in the green), settling (in it, not yet still), still (the fill runs), blink (paused), done.
    A blink (eye thread, Dec 27 eve: real blinks have pictures on the way down and up, 0.42 / 0.35 ...): anything
    under the green pauses the fill for up to HALF_BLINK_S (longer: from the start); each picture is judged one
    picture late, and the pictures right before and right after a dip are left out. Above the green resets at once."""

    def __init__(self, low=None, high=None):
        lo, hi = eyecard.HALF_TARGET          # rel's green (the bar shows 1 - rel)
        self.low, self.high = (lo if low is None else low), (hi if high is None else high)
        self.reset()
        self.still_spread = self.still_s = None
        self.before = self.cand = None          # the last two pictures: cand is judged once the next one is known

    def reset(self):
        self.win, self.start, self.fill_s, self.last_still_t, self.blink_at = [], None, 0.0, None, None
        self.phase = "out"

    def feed(self, t, rel):
        if rel is None or self.phase == "done":
            return self.phase
        before, cand = self.before, self.cand
        self.before, self.cand = cand, (t, rel)
        if cand is not None:
            near_dip = (before is not None and before[1] < self.low) or rel < self.low
            self._judge(*cand, skip=near_dip)
        return self.phase

    def _judge(self, t, rel, skip=False):
        if rel < self.low:                                  # a blink (or the way into one): pause; too long, restart
            if self.blink_at is None:
                self.blink_at = t
            if t - self.blink_at > HALF_BLINK_S:
                self.reset()
                self.blink_at = t
            elif self.phase != "out":
                self.phase, self.last_still_t = "blink", None
            return
        if skip:                                            # right before / after a dip: left out
            return
        blinked = self.blink_at is not None
        self.blink_at = None
        if rel > self.high:                                 # out of the green upward: from the start
            self.reset()
            return
        if self.start is None:
            self.start = t
        self.win.append((t, rel))
        self.win = [(u, x) for u, x in self.win if u >= t - HALF_STILL_S]
        spread = max(x for _, x in self.win) - min(x for _, x in self.win)
        if t - self.start >= HALF_STILL_S and spread <= HALF_STILL_SPREAD:
            if self.last_still_t is not None and not blinked:
                self.fill_s += t - self.last_still_t
            elif self.phase == "settling":
                self.fill_s = 0.0
            self.last_still_t = t
            self.phase = "still"
            if self.fill_s >= HALF_IN_S:
                self.phase = "done"
                self.still_spread, self.still_s = round(spread, 3), round(t - self.start, 2)
        else:
            self.phase, self.fill_s, self.last_still_t = "settling", 0.0, None

    def fill(self):
        return round(min(1.0, self.fill_s / HALF_IN_S) * 10) / 10


def zone_to_rel(zone):
    """Bar C's zone (1 - rel) as rel's (low, high)."""
    return 1.0 - zone[1], 1.0 - zone[0]


def half_hold_judge(times, rels, held_s):
    """The half-closed hold (t in unscaled seconds from its start): ok | not_half (median outside the green) |
    unsteady (p90 - p10 over HALF_HOLD_SPREAD) | no_data; the first 0.3 s, the last 0.1 s and blinks left out."""
    lo, hi = eyecard.HALF_TARGET
    xs = [x for t, x in zip(times, rels) if x is not None and x >= HALF_BLINK_REL
          and HALF_HOLD_SKIP_S <= t <= held_s - HALF_HOLD_TAIL_S]
    if not xs:
        return dict(check="no_data", median=None, hold_spread=None)
    med = eyes.median(xs)
    spread = eyes.percentile(xs, 90) - eyes.percentile(xs, 10)
    check = "not_half" if not (lo <= med <= hi) else "unsteady" if spread > HALF_HOLD_SPREAD else "ok"
    return dict(check=check, median=round(med, 3), hold_spread=round(spread, 3))


class EyeRunV3(eyes.EyeRun):
    """eyes.EyeRun with the V3 script. run: "eyes" | "faces". sounds: eyesound.Sounds (or None: no sounds, tests).
    hold_view: small | none (the drawing during a hold)."""

    def __init__(self, *a, run="eyes", winks=True, cut="auto", sounds=None, hold_view=None, speech=None, resume=None,
                 **kw):
        if run == "faces":
            raise ValueError("the faces run is in two parts now: --run faces1 or --run faces2")
        super().__init__(*a, **kw)
        self.pausable = True
        self.run_name = run
        self.length = None
        # the step order is picked by wear; a part after an off is a new wear but keeps the first part's order, or
        # its resume number would point into another order (eye thread, Dec 27 eve)
        self.order_wear = (resume or {}).get("order_wear") or self.wear
        if cut == "auto":               # the cut order of section 3 / 4, from the real voice files' lengths
            self.length = auto_cut(run, self.order_wear, winks, speech or voice_seconds)
            cut = self.length["cut"]
        self.items = script(run, self.order_wear, winks=winks, cut=cut)
        self.item_map = list(range(len(self.items)))   # this part's sections -> the whole script's (a resumed part)
        self.resume = resume
        if resume:
            self._resume_items(resume)
            self.resume_item = self.meta["resume"]["first_section"]     # paused again before it: the same place
        self.steps = [(it["label"], it["cue"], [], {"v3": True}) for it in self.items]     # for EyeRun's checks only
        self.meta["routine"] = ROUTINES[run]
        self.meta.update(order_wear=self.order_wear, cut=cut, winks=winks if run == "eyes" else None,
                         cues_version=CUES_VERSION,
                         hold_view=hold_view or HOLD_VIEW, short_repeats=short(run))
        if run in FACE_PARTS:
            self.meta["face_order"] = [f"{c[0]}:{c[1]}:{c[2]}:{c[3]}" for c in face_part_order(run, self.order_wear)]
            self.meta["face_part"] = run
        self.sounds, self.hold_view = sounds, hold_view or HOLD_VIEW
        self.short_repeats = short(run)
        self.ref_down = None
        self._ref_down_samples = []
        carry = (resume or {}).get("carry") if resume else None
        if carry and not (self.meta.get("resume") or {}).get("repeated_references"):
            self.live_ref, self.ref_down = carry.get("live_ref"), carry.get("ref_down")
        if resume:
            self.ready_worn_s = eyes.RESUME_WORN_S      # it was on through the pause (or back on BACK_ON_S)
        self.dot_at = None
        self.follow_log = []
        self.v3_dots = any(it["kind"] == "dots" for it in self.items)
        self._four = False          # inside a four-phase step (no tones, Ready instead of a count)
        self._plan, self._done = None, 0.0
        self._ready_verdict = None
        self.level_scale, self.full_holds = {}, {}
        self.rehearsal = []

    def _resume_items(self, resume):
        """A part after a pause (Trolli, Dec 26): the interrupted section from its start and the rest. Before it, the
        reference holds of the script before the interrupted section (look ahead / down normally open, eyes shut)
        only when the headset came off in the pause or the earlier part has no reference to carry over (eye thread,
        Dec 27 eve; the coordinator: no references again unless they are really needed). Carried references name the
        part that measured them (meta resume references_from)."""
        full, k = self.items, max(0, min(int(resume.get("item") or 0), len(self.items) - 1))
        carry = resume.get("carry") if not resume.get("off_in_pause") else None
        refs = [] if carry and carry.get("live_ref") is not None else \
            [i for i in range(k) if full[i].get("ref") or (full[i]["label"] == "shut" and full[i]["kind"] == "hold")]
        if any(full[j]["kind"] == "stair" for j in range(k, len(full))):    # levels: a staircase still ahead needs
            refs += [i for i in range(k) if full[i].get("full_pair")]       # this part's own full faces (its scale)
        self.item_map = refs + list(range(k, len(full)))
        items = [dict(full[i]) for i in self.item_map]
        for n, it in enumerate(items):          # "Again." means nothing without the step before it: its full cue
            key = (it["label"], it["dir"], it.get("brows"))
            if not it["again"] or (n and (items[n - 1]["label"], items[n - 1]["dir"], items[n - 1].get("brows")) == key):
                continue
            prev = [full[i]["cue"] for i in range(self.item_map[n])
                    if not full[i]["again"] and (full[i]["label"], full[i]["dir"], full[i].get("brows")) == key]
            if prev:
                it.update(cue=prev[-1], again=False)
        self.items = items
        self.meta["resume"] = dict(part=resume.get("part"), continues=resume.get("from"), first_section=k,
                                   repeated_references=refs, off_in_pause=bool(resume.get("off_in_pause")),
                                   sections=self.item_map, earlier_parts=list(resume.get("earlier") or []),
                                   references="repeated" if refs or not carry else "carried",
                                   references_from=None if refs or not carry else carry.get("from_session"))

    def _steps(self):
        """Pause (eyes.Pause): the interrupted section's segments are marked, and Babble gets an "interrupted"
        segment from its start to the pause, so no part of it reads as a good hold."""
        self._k, self._k_t0 = 0, None
        try:
            self._steps_v3()
        except Refused as e:
            if e.code == "paused":
                self._mark_interrupted()
            raise

    def _mark_interrupted(self):
        k = getattr(self, "_k", 0)
        sec = self.item_map[k] if k < len(self.item_map) else self.item_map[-1]
        self.resume_item = max(sec, (self.meta.get("resume") or {}).get("first_section", 0))   # a reference again
        for sg in self.segments:
            if sg.get("step") == k:
                sg["interrupted"] = True
        if self.session and self._k_t0 is not None:
            t1 = self.clock()
            try:
                self.c.send(dict(op="segment", label="interrupted", start_ns=self._k_t0, end_ns=t1, step=k,
                                 phase="interrupted"))
            except Refused:
                pass
            self.segments.append(dict(label="interrupted", step=k, phase="interrupted", start_ns=self._k_t0,
                                      end_ns=t1, run=self.run_name, section=self.resume_item, interrupted=True))

    # EyeRun._run checks the dots like this; V3 always needs the dot
    def _planned(self):
        return fixed_seconds(self.items, self.short_repeats)

    def _intro_line(self):
        """The run's intro. Trolli, Dec 27 worn levels run: only grey while the voice explained; the card (open eyes,
        "Listen first") and the red dot now show from the intro on."""
        if self.card is not None:
            self.card.place("ahead")
            self._dot("ahead", CARD_DOT_M)
            it0 = dict(label="normal_open", kind="hold", dir="ahead", cue=None)
            self._card3(it0, "ready", name="normal_open", title="Listen first", words="Listen first")
        # Dec 27 eve: a part after a pause has no intro again (Trolli: it sounded like starting over), only "Okay,
        # next." (an existing line), then the interrupted step
        return eyes.LINES["resumed"] if self.resume else LINES3["intro_" + self.run_name]

    def _before_start(self):
        """The faces runs (redesign 5B): each face once with its story before Babble starts, nothing recorded, then a
        rest before the first reference. Not again in a part that continues after a pause."""
        if self.run_name not in FACE_PARTS or self.resume:
            return
        it0 = dict(label="normal_open", kind="hold", dir="ahead", cue=None)
        if self.card is not None:
            self.card.place("ahead")
            self._dot("ahead", CARD_DOT_M)
        self._card3(it0, "ready", name="normal_open", title="Practice", words="Practice · nothing is recorded")
        self._say(LINES3["rehearsal"])
        for label, story in REHEARSAL:
            it = dict(it0, label=label, kind="move")
            t0 = time.monotonic_ns()
            self._card3(it, "go", name=self._shape(it), words="Practice · nothing is recorded")
            self._say(story)
            self._hold(REHEARSAL_EACH_S)
            self.rehearsal.append(dict(label=label, line=story, start_ns=t0, end_ns=time.monotonic_ns()))
        self._card3(it0, "rest", seconds=RELAX_S * self.scale, name="normal_open", motion="still", title="Relax")
        self._say(LINES3["relax_now"])
        self._hold(RELAX_S)

    def _done_line(self):
        return LINES3["done_" + self.run_name]

    def _needs_dots(self):
        return True             # V3: a dot to look at in every step

    # ---- small parts
    def _say(self, text):
        """Never over a sound, and waited for."""
        if self.sounds is not None:
            self.sounds.wait()
        self._speak(text)

    def _sound(self, name):
        if self.sounds is None:
            return None
        e = self.sounds.play(name)
        return e

    def _dot(self, d, dist):
        """The dot at the look direction d (eyecard.DIRECTIONS) at dist metres; sent only when it moves."""
        if self.dots is None:
            return None
        yaw, pitch = eyecard.DIRECTIONS[d]
        want = (yaw, pitch, dist)
        if self.dot_at != want:
            self.dots.show(yaw, pitch, dist, 0.0 if self.dot_at else eyes.DOT_GROW_S)
            self.dot_at = want
        return dict(yaw=yaw, pitch=pitch, dist_m=dist)

    def _neutral_intro(self):
        return neutral_intro(self.run_name)

    def _card3(self, it, phase, seconds=0, text=None, hint=None, count=None, half=None, motion=None, name=None,
               title=None, words=None, barc=None):
        if self.card is None:
            return
        label = it["label"]
        nm = name or self._shape(it)
        p = self._done / self._plan if self._plan else None
        self.card.set(name=nm, phase=phase, seconds=seconds, motion=motion if motion is not None else (
            "still" if it["kind"] == "hold" or phase in ("intro", "break") else None),
            title=title or TITLES3.get(label, label), text=text if text is not None else (it.get("cue") or ""),
            run_p=p, hint=hint, count=count, half=half, hold_view=self.hold_view, words=words, barc=barc,
            meta=RUN_TITLES.get(self.run_name, "Eyes"))      # the run's name only: it fits left of the drawing

    @staticmethod
    def _shape(it):
        label = it["label"]
        if label == "brows":
            return "brows_" + it["brows"]
        if label in ("blink", "slow_close"):
            return "shut"
        if label == "follow":
            return it.get("face") or "normal_open"
        if label == "talk":
            return "relaxed"
        return SHAPE3.get(label) or eyecard.shape_name(label)

    def _seg(self, it, k, label, phase, t0, t1, **extra):
        self.c.send(dict(op="segment", label=label, start_ns=t0, end_ns=t1, step=k, phase=phase))
        seg = dict(label=label, step=k, phase=phase, cue=it.get("cue"), start_ns=t0, end_ns=t1,
                   repeat=it.get("repeat"), direction=it.get("dir"), brows=it.get("brows"), run=self.run_name)
        if it["label"] != label:
            seg["of"] = it["label"]
        if self.dot_at is not None:
            seg["dot"] = dict(yaw=self.dot_at[0], pitch=self.dot_at[1], dist_m=self.dot_at[2])
        if self.card is not None:
            seg["card"] = dict(shown=self.card.st is not None, dist_m=eyecard.CARD_DIST_M, layout="v3",
                               hold_view=self.hold_view)
        seg.update(extra)
        self.segments.append(seg)
        return seg

    def _rule(self, it):
        if it["label"] == "follow":
            return RULES3.get(it.get("face") or "normal_open")
        return RULES3.get(it["label"])

    def _ref_for(self, it):
        if it.get("dir") == "down" and self.ref_down is not None:
            return self.ref_down
        return self.live_ref

    @staticmethod
    def _median_ref(samples):
        ref = {}
        for e in ("left", "right"):
            vals = {}
            for key in ("lid", "lid_raw", "widen", "squint"):
                xs = sorted(x[e][key] for x in samples
                            if isinstance(x.get(e), dict) and isinstance(x[e].get(key), (int, float)))
                vals[key] = xs[len(xs) // 2] if xs else None
            ref[e] = vals
        return ref if any(ref[e]["lid"] for e in ref) else None

    def _rel_lid(self, ref, since):
        """Mean of lid / the reference lid over the eyes that have both (values newer than `since` only)."""
        v = self._live_now()
        if v is None or (self.live.last_t or 0) < since or ref is None:
            return None
        xs = [v[e]["lid"] / ref[e]["lid"] for e in ("left", "right")
              if isinstance(v.get(e), dict) and isinstance(v[e].get("lid"), (int, float))
              and isinstance((ref.get(e) or {}).get("lid"), (int, float)) and ref[e]["lid"] > 0]
        return sum(xs) / len(xs) if xs else None

    # ---- how a step goes

    def _hold_live(self, it, seconds, rule, each=None, can_break=True):
        """A hold with the live check. Returns (fit_share or None, broke_at_ns or None). Only rules with a hint can
        break a hold (winks, relaxed... keep their loose rules)."""
        end = time.monotonic() + seconds * self.scale
        t_start = time.monotonic()
        ok = n = 0
        bad_since = None
        can_break = can_break and rule is not None and bool(eyes.HINTS.get({"half": "half_closed"}.get(rule, rule))) \
            and not it.get("loose") and it["label"] in HINT_LABELS
        ref = self._ref_for(it)
        down = it.get("dir") == "down"
        while True:
            self._check()
            if each:
                each()
            now = time.monotonic()
            if rule and self.live is not None and not self.live.off and ref is not None:
                v = self._live_now()
                if v is not None and (self.live.last_t or 0) >= t_start:
                    fit = eyes.live_fits(rule, v, ref, down=down, half_upper=not (rule == "half" and down))
                    if fit is not None:
                        n += 1
                        ok += 1 if fit else 0
                        if fit:
                            bad_since = None
                        else:
                            bad_since = bad_since or now
                            if can_break and now - bad_since >= BROKEN_AFTER_S * self.live_scale:
                                return (round(ok / n, 3) if n else None), self.clock()
            left = end - now
            if left <= 0:
                return (round(ok / n, 3) if n else None), None
            self.sleep(min(0.05, left))

    def _do_hold(self, it, k, seconds, extra=None, motion=None, card=None):
        """The hold: silent (redesign: no tones), the live check during it, one restart after a break (Ready and the
        name again). card: more for the card (bar C frozen)."""
        rule = self._rule(it)
        for attempt in (1, 2):
            self._card3(it, "hold", seconds=seconds * self.scale, motion=motion, **(card or {}))
            snd = None
            t0 = self.clock()
            is_ref = it.get("ref") if self.live is not None else None
            each = None
            if is_ref == "ahead" and self.live_ref is None:
                each = self._take_ref
            elif is_ref == "down" and self.ref_down is None:
                each = lambda: (self._live_now() and self._ref_down_samples.append(self._live_now()))
            share, broke = self._hold_live(it, seconds, rule, each, can_break=attempt == 1)
            if is_ref == "ahead" and self.live_ref is None:
                self._set_ref()
            elif is_ref == "down" and self.ref_down is None:
                self.ref_down = self._median_ref(self._ref_down_samples)
            if broke and attempt == 1:
                self._seg(it, k, it["label"], "broken", t0, broke, fit_share=share, rule=rule,
                          **({"sound": snd} if snd else {}))
                hint = eyes.live_hint(rule, self._live_now(), self._ref_for(it))
                self._card3(it, "broken", hint=hint)
                if hint:
                    self._say(hint)
                rv = self._ready(it, k)                 # redesign: Ready and the name again, never a count
                self._go(it, k, rv)
                continue
            t1 = self.clock()
            done = None
            seg = self._seg(it, k, it["label"], "hold", t0, t1, fit_share=share, rule=rule, attempt=attempt,
                            strength=it.get("strength"),
                            **({"sounds": [s for s in (snd, done) if s]} if (snd or done) else {}), **(extra or {}))
            return seg

    # ---- the four phases (redesign, Dec 27): Ready, Go (the name is the go), Hold, Relax
    def _mean_rel(self, v, ref):
        xs = [x for x in (eyes._lid_rel(v, ref, e) for e in ("left", "right")) if x is not None]
        return sum(xs) / len(xs) if xs else None

    def _live_ok(self, ref):
        """Live values to wait on (Ready, Go, bar C): not the section check's switch, which only judges holds."""
        return self.live is not None and not self.live.off and ref is not None

    def _down_ref(self, it, k):
        """Before the first Ready looking down: DOWN_REF_S of normally open eyes on the lower dot as that direction's
        reference, used only if at least DOWN_REF_MIN of straight ahead (the lid sinks by itself looking down)."""
        self._card3(it, "ready", name="normal_open", title="Eyes normally open")
        t0, since = self.clock(), time.monotonic()
        samples, seen = [], [None]

        def take():                     # one value per picture, only pictures after the dot moved down
            v, lt = self._live_now(), self.live.last_t
            if v is not None and lt is not None and lt >= since and lt != seen[0]:
                seen[0] = lt
                samples.append(v)
        self._hold(DOWN_REF_S, each=take)
        ref = self._median_ref(samples) if samples else None
        x = self._mean_rel(ref, self.live_ref) if (ref and self.live_ref) else None
        ok = x is not None and x >= DOWN_REF_MIN
        if ok:
            self.ref_down = ref
        self._seg(dict(it, label="normal_open"), k, "count", "count", t0, self.clock(), count="down_reference",
                  ref="down", reference_ok="yes" if ok else ("no" if x is not None else "no_data"),
                  reference_share=round(x, 3) if x is not None else None)

    def _ready(self, it, k):
        """Phase 1: open eyes drawn, nothing said (a new direction: its line); on when the mean lid is READY_MIN of
        normal open for READY_HOLD_S. After READY_ASK_S "Open your eyes normally." once, after READY_GIVE_UP_S more it
        goes on (start_neutral no). No live values: READY_NO_DATA_S, no_data. A "count" segment (phase names stay).
        Returns the lid share at the end (the Go's starting point) or None."""
        self._card3(it, "ready", name="normal_open", title="Eyes normally open")
        if it.get("dir_line"):
            self._say(it["dir_line"])
        if it.get("dir") == "down" and self.ref_down is None and self._live_ok(self.live_ref):
            self._down_ref(it, k)
            self._card3(it, "ready", name="normal_open", title="Eyes normally open")
        ref = self._ref_for(it)
        if it.get("dir") == "down" and self.ref_down is None:
            ref = None                  # no own reference looking down: not judged
        live_ok = self._live_ok(ref)
        self.voice_wait()
        t0, start = self.clock(), time.monotonic()
        asked, ok_since, seen, vals, calm_s = False, None, None, [], None
        verdict = "no_data"
        while True:
            self._check()
            now = time.monotonic()
            waited = now - start
            if not live_ok:
                if waited >= READY_NO_DATA_S * self.scale:
                    break
            else:
                v, lt = self._live_now(), self.live.last_t
                if v is not None and lt is not None and lt >= start and lt != seen:
                    seen = lt
                    x = self._mean_rel(v, ref)
                    if x is not None:
                        vals.append((now, x))
                        if x >= READY_MIN:
                            ok_since = ok_since if ok_since is not None else now
                            if now - ok_since >= READY_HOLD_S * self.live_scale:
                                verdict, calm_s = "yes", round((now - ok_since) / max(self.live_scale, 1e-9), 2)
                                break
                        else:
                            ok_since = None
                if not vals and waited >= READY_NO_DATA_S * self.live_scale:
                    break
                if not asked and waited >= READY_ASK_S * self.live_scale:
                    asked = True
                    self._say(LINES3["ready_again"])
                if waited >= (READY_ASK_S + READY_GIVE_UP_S) * self.live_scale:
                    verdict = "no"
                    break
            self.sleep(0.02)
        last = [x for t, x in vals if t >= time.monotonic() - READY_HOLD_S * self.live_scale] or [x for _, x in vals]
        value = round(sum(last) / len(last), 3) if last else None
        self._ready_verdict = verdict
        self._seg(it, k, "count", "count", t0, self.clock(), count="ready", start_neutral=verdict,
                  neutral_min=READY_MIN, neutral_lid=value, asked_open=asked, ready_calm_s=calm_s,
                  ready_s=round((self.clock() - t0) / 1e9, 2))
        return value

    def _go(self, it, k, ready_value=None):
        """Phase 2: the face's drawing and name; the name is the go. The hold starts when the name has ended and
        GO_MIN_S passed, the lid moved GO_MOVE from Ready (laugh, evil squint), and it was calm (range <=
        GO_CALM_RANGE) for GO_CALM_S; at the latest GO_MAX_S after the name (settled no). A "move" segment."""
        self._card3(it, "go", name=self._shape(it))
        t0 = self.clock()
        self._say(it["cue"])
        t_name = time.monotonic()
        ref = self._ref_for(it)
        live_ok = self._live_ok(ref)
        if self.run_name == "levels":      # levels v5: a stage's own move; smile and frown none (eye thread)
            need_move = it["label"] in LEVEL_GO_MOVE and ready_value is not None
            go_move = LEVEL_GO_MOVE.get(it["label"])
        else:
            need_move = it["label"] in GO_MOVERS and ready_value is not None
            go_move = GO_MOVE_LITTLE if it.get("strength") == "little" else GO_MOVE
        win, seen, moved, settled, calm_at = [], None, not need_move, "no_data", None
        while True:
            self._check()
            now = time.monotonic()
            since = now - t_name
            if not live_ok:
                if since >= GO_NO_DATA_S * self.scale:
                    break
            else:
                v, lt = self._live_now(), self.live.last_t
                if v is not None and lt is not None and lt >= t_name and lt != seen:
                    seen = lt
                    x = self._mean_rel(v, ref)
                    if x is not None:
                        win.append((now, x))
                        moved = moved or abs(x - ready_value) >= go_move
                span = GO_CALM_S * self.live_scale
                win = [(t, x) for t, x in win if t >= now - span]
                calm = len(win) >= 2 and win[0][0] <= now - span * 0.8 and \
                    max(x for _, x in win) - min(x for _, x in win) <= GO_CALM_RANGE
                if since >= GO_MIN_S * self.live_scale and moved and calm:
                    settled, calm_at = "yes", round(since / max(self.live_scale, 1e-9), 2)
                    break
                if since >= GO_MAX_S * self.live_scale:
                    settled = "no"
                    break
            self.sleep(0.02)
        self._seg(it, k, it["label"], "move", t0, self.clock(), settled=settled, moved=moved if live_ok else None,
                  **({"go_move": go_move} if need_move else {}),
                  strength=it.get("strength"), calm_after_name_s=calm_at, guided=it.get("guided", "words"),
                  go_after_name_s=round((time.monotonic() - t_name) / max(self.live_scale, 1e-9), 2))
        return settled

    def _relax(self, it, k):
        """Phase 4: "Now relax.", open eyes, RELAX_S."""
        self._card3(it, "rest", seconds=RELAX_S * self.scale, name="normal_open", motion="still",
                    title="Relax")
        self._say(LINES3["relax_now"])
        t0 = self.clock()
        self._hold(RELAX_S)
        self._seg(it, k, "rest", "rest", t0, self.clock(), after=it["label"])

    def _hold_extra(self, it):
        x = dict(guided=it.get("guided", "words"), start_neutral=getattr(self, "_ready_verdict", None))
        if it.get("asked"):
            x["asked"] = it["asked"]
        return x

    def _four_phases(self, it, k):
        """One step in the redesign's pattern, with the section check's one repeat (the whole pattern again)."""
        self._four, self.step_now = True, it
        try:
            for attempt in (1, 2):
                if attempt == 2:
                    line = LINES3["not_shut_again"] if self._last_check == "shut_face" else \
                        LINES3["full_again"] if it["label"] in CHECK_FULL else LINES3["open_again"]
                    self._card3(it, "broken", hint=line)
                    self._say(line)
                rv = self._ready(it, k)
                self._go(dict(it, cue=self._full_cue(k)) if it["again"] else it, k, rv)
                seg = self._do_hold(it, k, it["hold"], extra=self._hold_extra(it),
                                    card=dict(words=HOLD_WORDS[it["label"]]) if it["label"] in HOLD_WORDS else None)
                seg["check_try"] = attempt
                repeat = self._checked(it, k, seg, False, can_repeat=attempt == 1)
                if it.get("full_pair"):
                    self._record_full(it, seg)
                if not repeat:
                    break
            self._relax(it, k)
        finally:
            self._four = False

    def _neutral(self, it, k):
        """The neutral states (normal open, relaxed): their cue, GO_MIN_S, the hold; no Ready, no Relax."""
        for attempt in (1, 2):
            if attempt == 2:
                self._card3(it, "broken", hint=LINES3["open_again"])
                self._say(LINES3["open_again"])
            first_ref = it.get("ref") == "ahead" and self.live_ref is None
            self._card3(it, "ready", name=self._shape(it), words=TITLES3.get(it["label"]))
            self._say(self._full_cue(k) if (attempt == 2 or it["again"]) else it["cue"])
            self._hold(GO_MIN_S)
            seg = self._do_hold(it, k, it["hold"], extra=dict(guided="words"))
            seg["check_try"] = attempt
            if not self._checked(it, k, seg, first_ref, can_repeat=attempt == 1):
                break
            if first_ref:               # a reference with shut eyes would make every later check wrong
                self.live_ref, self._ref_samples = None, []

    # ---- bar C: the strength steps and half closed
    def _bar_in(self, it, k, to_p, zone, words, top, bottom, max_s, in_s, at="dot", good=None):
        """Bar C until the marker (to_p(): the eyes as a position, or None) was in the zone for in_s, max_s at most.
        Returns dict(target yes | no | no_data, value p, barc as last shown). good: words while inside, with a fill
        line under the bar for the in_s (half closed, Dec 27); leaving the green resets it."""
        t0, since = self.clock(), time.monotonic()
        t_in, shown, p, seen_any = None, "-", None, False
        barc = dict(zone=zone, marker=None, state="wait", top=top, bottom=bottom, at=at)
        while True:
            self._check()
            now = time.monotonic()
            p = to_p(since)
            seen_any = seen_any or p is not None
            q = None if p is None else round(p * 50) / 50
            inside = p is not None and zone[0] <= p and (zone[1] is None or p <= zone[1])
            fill = None
            if good is not None and inside and t_in is not None:
                fill = round(min(1.0, (now - t_in) / max(1e-9, in_s * self.live_scale)) * 10) / 10
            if (q, inside, fill) != shown:
                barc = dict(barc, marker=q, state="in" if inside else "wait",
                            **({"fill": fill} if good is not None else {}))
                self._card3(it, "stair", words=good if (good is not None and inside) else words, barc=barc)
                shown = (q, inside, fill)
            if inside:
                t_in = t_in or now
                if now - t_in >= in_s * self.live_scale:
                    target = "yes"
                    break
            else:
                t_in = None
            if not seen_any and now - since >= GO_NO_DATA_S * self.live_scale:
                target = "no_data"
                break
            if now - since >= max_s * self.live_scale:
                target = "no"
                break
            self.sleep(0.03)
        self._seg(it, k, it["label"], "target", t0, self.clock(), target=target,
                  zone=[None if z is None else round(z, 3) for z in zone],
                  value=round(p, 3) if p is not None else None, guided="bar")
        return dict(target=target, value=p, barc=barc)

    def _lid_p(self, ref, scale):
        """The eyes as a position on the staircase bar: 0 own normal open, 1 own full face (mean lid share)."""
        def f(since):
            v = self._live_now()
            if v is None or (self.live.last_t or 0) < since:
                return None
            x = self._mean_rel(v, ref)
            return None if x is None else (1.0 - x) / (1.0 - scale)
        return f

    def _stair(self, it, k):
        """The staircase (redesign 5A): Ready, the cue is the go, three zones of the own full face on bar C, each:
        into the green (STAIR_IN_MAX_S at most), STAIR_IN_S inside, the chime has ended, hold STAIR_HOLD_S with the bar
        frozen; zones 2 and 3 start with a higher chime, the release after the last. No scale: words only."""
        label = it["label"]
        scale = (self.level_scale.get(label) or {}).get("scale")
        ref = self._ref_for(it)
        rv = self._ready(it, k)
        if scale is None or not self._live_ok(ref):
            return self._stair_words(it, k, rv)
        self._card3(it, "go", name=self._shape(it))
        self._say(it["cue"])
        extra = dict(guided="bar", scale=scale, **({"asked": it["asked"]} if it.get("asked") else {}))
        for z, share in enumerate(STAIR_ZONES):
            snd = self._sound(f"chime_{z + 1}") if z else None
            zone = stair_zone(z, scale)
            words = f"{STAIR_WORDS[label]} · {STAIR_ZONE_WORDS[z]}"
            rec = self._bar_in(it, k, self._lid_p(ref, scale), zone, words, "normal", "full", STAIR_IN_MAX_S,
                               STAIR_IN_S)
            if self.sounds is not None:
                self.sounds.wait()              # the chime ends before the hold starts
            lid = [None if zz is None else round(1 - zz * (1 - scale), 3) for zz in (zone[1], zone[0])]
            self._do_hold(dict(it, strength=STAIR_ZONE_NAMES[z]), k, it["hold"],
                          extra=dict(extra, asked_share=round(share, 3), zone_lid=lid, reached=rec["target"],
                                     zone=[None if zz is None else round(zz, 3) for zz in zone],
                                     zone_half=round(stair_half(scale), 3), check="not_checked",
                                     start_neutral=self._ready_verdict, **({"chime": snd} if snd else {})),
                          card=dict(barc=dict(rec["barc"], state="frozen"), words=None))
        self._sound("release")
        self._relax(it, k)

    def _stair_words(self, it, k, rv):
        """No usable full pair (or no live values): the zones by words, "a little", "more", "all the way"."""
        label = it["label"]
        for z, share in enumerate(STAIR_ZONES):
            cue = SINGLE_CUE[(label, "little")] if z == 0 else (LINES3["more"] if z == 1 else LINES3["full_way"])
            self._go(dict(it, cue=cue, strength="little" if z == 0 else it.get("strength")), k, rv if z == 0 else None)
            self._do_hold(dict(it, strength=STAIR_ZONE_NAMES[z]), k, it["hold"],
                          extra=dict(guided="words", asked_share=round(share, 3), no_bar="no usable full pair",
                                     check="not_checked",
                                     start_neutral=self._ready_verdict, **({"asked": it["asked"]} if it.get("asked")
                                                                           else {})))
        self._relax(it, k)

    def _half(self, it, k):
        """Half closed: Ready, the cue with bar C (the live lid against normal open, top open, bottom shut), still in
        the green (HalfStill: "Hold still", then "Good, hold it" with the fill line), the hold with the bar frozen,
        relax. The hold is judged (half_hold_judge): once more if it wasn't steady half closed, then flagged; after
        giving up only flagged. No live values: the words and the drawing."""
        for attempt in (1, 2):
            if attempt == 2:
                self._card3(it, "broken", hint=LINES3["again"])
                self._say(LINES3["again"])
            if not self._half_once(it, k, attempt):
                break
        self._relax(it, k)

    def _half_once(self, it, k, attempt):
        """One try; True if it should be done once more."""
        self._ready(it, k)
        ref = self.ref_down if it["dir"] == "down" and self.ref_down is not None else self.live_ref
        lo, hi = eyecard.HALF_TARGET
        if not self._live_ok(ref):
            self._say(LINES3["half_no_live"])
            self._go(it, k, None)
            seg = self._do_hold(it, k, it["hold"], extra=dict(target=dict(target="no_live"), guided="words",
                                                              start_neutral=self._ready_verdict))
            self._checked(it, k, seg)           # recorded only
            return False
        zone = (1.0 - hi, 1.0 - lo)
        barc = dict(zone=zone, marker=None, state="wait", top="open", bottom="shut", at="dot")
        self._card3(it, "stair", words="Into the green", barc=barc)
        self._say(it["cue"])
        rec = self._half_in(it, k, ref, zone, barc)
        seg = self._do_hold(it, k, it["hold"],
                            extra=dict(target=dict(target=rec["target"], low=lo, high=hi,
                                                   reference="normal_open_down" if ref is self.ref_down
                                                   else "normal_open_ahead"),
                                       guided="bar", start_neutral=self._ready_verdict, check_try=attempt),
                            card=dict(barc=dict(rec["barc"], state="frozen")))
        if not self.section_check:
            seg["check"] = "not_checked"
            return False
        t0 = seg["start_ns"]
        pts = [((t - t0) / 1e9 / max(self.scale, 1e-9), self._mean_rel(v, ref))
               for t, v in self._live_hist(seg["start_ns"], seg["end_ns"])]
        j = half_hold_judge([t for t, _ in pts], [x for _, x in pts], it["hold"])
        seg["hold_spread"], seg["check_value"] = j["hold_spread"], j["median"]
        if j["check"] in ("ok", "no_data"):
            seg["check"] = j["check"]
            return False
        can = attempt == 1 and rec["target"] == "yes"      # giving up never repeats (eye thread)
        seg["check"] = "repeat" if can else "failed"
        if not can:
            self._flag(it, k, "not half closed" if j["check"] == "not_half" else "half closed not steady",
                       value=j["median"], hold_spread=j["hold_spread"], target=rec["target"])
        return can

    def _live_hist(self, t0_ns, t1_ns):
        if self.live is None or self.live.off:
            return []
        with self.live.lock:
            return [(t, v) for t, v in self.live.hist if t0_ns <= t <= t1_ns]

    def _half_in(self, it, k, ref, zone, barc):
        """Bar C until HalfStill is done (HALF_GIVE_UP_S at most). Returns dict(target yes | no | no_data, barc)."""
        t0, since = self.clock(), time.monotonic()
        hs, seen, shown, p, seen_any = HalfStill(*zone_to_rel(zone)), None, None, None, False
        target = None
        words = {"out": "Into the green", "settling": "Hold still", "blink": "Hold still", "still": "Good, hold it",
                 "done": "Good, hold it"}
        while True:
            self._check()
            now = time.monotonic()
            v, lt = self._live_now(), (self.live.last_t if self.live is not None else None)
            if v is not None and lt is not None and lt >= since and lt != seen:
                seen = lt
                x = self._mean_rel(v, ref)
                if x is not None:
                    seen_any = True
                    p = 1.0 - x
                    hs.feed((lt - since) / max(self.live_scale, 1e-9), x)
            q = None if p is None else round(p * 50) / 50
            inside = hs.phase in ("settling", "still", "blink", "done")
            fill = hs.fill() if hs.phase in ("still", "done", "blink") else None
            if (q, hs.phase, fill) != shown:
                barc = dict(barc, marker=q, state="in" if inside else "wait", fill=fill)
                self._card3(it, "stair", words=words[hs.phase], barc=barc)
                shown = (q, hs.phase, fill)
            if hs.phase == "done":
                target = "yes"
                break
            if not seen_any and now - since >= GO_NO_DATA_S * self.live_scale:
                target = "no_data"
                break
            if now - since >= HALF_GIVE_UP_S * self.live_scale:
                target = "no"
                break
            self.sleep(0.03)
        self._seg(it, k, it["label"], "target", t0, self.clock(), target=target,
                  zone=[round(z, 3) for z in zone], value=round(p, 3) if p is not None else None, guided="bar",
                  still_spread=hs.still_spread, still_s=hs.still_s)
        return dict(target=target, barc=barc)

    def _hum4(self, it, k, hum_heard):
        """Slow closing and the blinks: (the hum once to listen to), Ready, the cue ending "in 3, 2, 1" is the go, the
        hum starts at its end; slow closing: drawn eyes, the bar's green and the hum on one curve."""
        curve = it["curve"]
        sec = eyesound.curve_seconds(curve)
        if it.get("preview_hum") and not hum_heard:
            self._card3(it, "intro", text=LINES3["hum_intro"], name="normal_open")
            self._say(LINES3["hum_intro"])
            t0 = self.clock()
            snd = self._sound("hum_" + curve)
            self._card3(it, "preview", seconds=sec * self.scale, motion="hum:" + curve, name="normal_open")
            self._hold(sec)
            self._seg(it, k, "hum_preview", "preview", t0, self.clock(), curve=curve, hum=snd)
        self._ready(it, k)
        self._card3(it, "go", name="normal_open")
        self._say(it["cue"])
        t0 = self.clock()
        snd = self._sound("hum_" + curve)
        guide = curve == "slow"
        if guide:
            self._card3(it, "guide", seconds=sec * self.scale, motion="hum:" + curve, name="normal_open",
                        barc=dict(follow=curve, at="edge", top="open", bottom="closed", state="in"))
        else:
            self._card3(it, "hold", seconds=sec * self.scale, motion="hum:" + curve, name="normal_open",
                        words=HOLD_WORDS.get(curve))
        self._hold(sec)
        self._seg(it, k, it["label"], "move", t0, self.clock(), curve=curve, curve_parts=eyesound.CURVES[curve],
                  hum=snd, guided="bar" if guide else "words", start_neutral=self._ready_verdict,
                  note="the curve is what was asked, from the time the player was given the file; not the true lid")

    # ---- the full pairs: the staircase's scale (eye thread change 3)
    def _record_full(self, it, seg):
        vals = self.live.between(seg["start_ns"], seg["end_ns"]) if (self.live is not None and not self.live.off) \
            else []
        ref = self._ref_for(it)
        xs = sorted(x for x in (self._mean_rel(v, ref) for v in vals) if x is not None) if ref else []
        P = FULL_PAIR
        rec = dict(step=seg.get("step"), start_ns=seg["start_ns"], start_neutral=seg.get("start_neutral"), n=len(xs),
                   **{"try": it.get("repeat"), "check": seg.get("check")})
        if xs:
            med = xs[len(xs) // 2]
            calm = xs[int(len(xs) * 0.9) - 1 if len(xs) > 1 else 0] - xs[int(len(xs) * 0.1)]
            rec.update(value=round(med, 3), calm=round(calm, 3))
            rec["counts"] = rec["start_neutral"] == "yes" and calm <= P["calm"] and P["low"] <= med <= P["high"]
        else:
            rec.update(value=None, calm=None, counts=False)
        self.full_holds.setdefault(it["label"], []).append(rec)
        seg["full_pair"] = rec

    @staticmethod
    def _pair(holds):
        """The two counted holds closest together, if within FULL_PAIR["agree"]: (i, j, diff) or None."""
        ok = [(i, h["value"]) for i, h in enumerate(holds) if h.get("counts")]
        best = None
        for a in range(len(ok)):
            for b in range(a + 1, len(ok)):
                d = abs(ok[a][1] - ok[b][1])
                if best is None or d < best[2]:
                    best = (ok[a][0], ok[b][0], d)
        return best if best and best[2] <= FULL_PAIR["agree"] + 1e-9 else None

    def _full_scales(self, k):
        """After the full faces: each face's scale is the mean of its two agreeing holds; not agreeing: one third try
        (the same step again), then the two closest within the limit; still none: no bar for that face."""
        for label in ("laugh", "evil_squint"):
            holds = self.full_holds.get(label, [])
            if not holds:
                continue
            tries = {h["try"] for h in holds}
            if self._pair(holds) is None and len(tries) < FULL_PAIR["tries"] and self._live_ok(self.live_ref):
                first = next(x for x in self.items if x["label"] == label and x.get("full_pair"))
                self._four_phases(dict(first, repeat=3, third_try=True), k)
                holds = self.full_holds[label]
            pair = self._pair(holds)
            if pair:
                i, j, d = pair
                scale = round((holds[i]["value"] + holds[j]["value"]) / 2, 3)
                self.level_scale[label] = dict(scale=scale, pair=[i, j], diff=round(d, 3), holds=holds)
            else:
                self.level_scale[label] = dict(scale=None, holds=holds, why="no two full holds agree" if any(
                    h.get("counts") for h in holds) else "no full hold counted")

    def _shut(self, it, k):
        """Both eyes shut: the cue ends "Close your eyes in 3, 2, 1." (its end is the go; the card shows open eyes
        until then), SHUT_SETTLE_S silent to close (segment "count", count "voice"), the watched hold, then "Open your
        eyes." and a silent rest. The check (eyes.CHECK): the more open eye at shut_open or above for shut_break_s (or
        as the hold's median) ends the try: "Your eyes are still open. Once more.", the cue again; after shut_tries
        the section is flagged. No live values: no_data, never a fail."""
        tries = eyes.CHECK["shut_tries"]
        attempt, opened, steady_redo, again = 0, 0, False, None
        while True:
            attempt += 1
            if again:
                self._card3(it, "broken", hint=again)
                self._say(again)
            self._card3(it, "count", name="normal_open", title="Eyes shut in 3, 2, 1",
                        words="Eyes stay open until the count ends")
            self._say(it["cue"] or LINES3["shut"])
            if self.sounds is not None:
                self.sounds.wait()
            t0 = self.clock()
            self._card3(it, "count", seconds=SHUT_SETTLE_S * self.scale, words="Eyes closed")
            self._hold(SHUT_SETTLE_S)
            self._seg(it, k, "count", "count", t0, self.clock(), count="voice", check_try=attempt)
            self._card3(it, "hold", seconds=it["hold"] * self.scale)
            t0 = self.clock()
            res = self.shut_watch(it["hold"])
            t1 = self.clock()
            if res["check"] == "open":
                opened += 1
                if opened < tries:
                    self._seg(it, k, it["label"], "broken", t0, t1, rule="shut", attempt=attempt, check="open",
                              **self._shut_stats(res))
                    again = LINES3["shut_again"]
                    continue
            if res["check"] == "shut" and res.get("steady") is False and not steady_redo:
                # eye thread, Dec 27: accepted but not steady (no reliable zero): once more, this try marked repeat
                self._seg(it, k, it["label"], "hold", t0, t1, rule="shut", attempt=attempt, check="repeat",
                          strength=it.get("strength"), signal="voice", guided="words", **self._shut_stats(res))
                steady_redo, again = True, LINES3["shut_steady_again"]
                continue
            check = "failed" if res["check"] == "open" else res["check"]
            self._seg(it, k, it["label"], "hold", t0, t1, rule="shut", attempt=attempt, check=check,
                      strength=it.get("strength"), signal="voice", guided="words", **self._shut_stats(res))
            if check == "failed":
                self._flag(it, k, "eyes open in the shut hold", tries=tries, more_open_p50=res["more_open_p50"])
            elif check == "shut" and res.get("steady") is False:
                self._flag(it, k, "shut hold not steady", more_open_p10=res["more_open_p10"],
                           more_open_p90=res["more_open_p90"], open_share=res["open_share"])
            break
        self._say(LINES3["open_eyes"])
        t0 = self.clock()
        self._card3(it, "rest", seconds=it["rest"] * self.scale, name="normal_open", motion="still",
                    title="Relax")
        self._hold(it["rest"])
        self._seg(it, k, "rest", "rest", t0, self.clock(), after=it["label"])

    @staticmethod
    def _shut_stats(res):
        return dict(more_open_p50=res["more_open_p50"], pictures=res["pictures"], broke_early=res["broke_early"],
                    more_open_p10=res.get("more_open_p10"), more_open_p90=res.get("more_open_p90"),
                    open_share=res.get("open_share"), steady=res.get("steady"))

    def shut_watch(self, seconds):
        """A shut hold watched live: check shut | open | no_data, the more open eye's median, pictures, and whether
        it ended early (open for shut_break_s in a row)."""
        C = eyes.CHECK
        ref = self.live_ref
        live_ok = self.live is not None and not self.live.off and ref is not None and self.section_check
        t_start = time.monotonic()
        end = t_start + seconds * self.scale
        vals, times, open_since, seen, broke = [], [], None, None, False
        while True:
            self._check()
            now = time.monotonic()
            if live_ok:
                v, lt = self._live_now(), self.live.last_t
                if v is not None and lt is not None and lt >= t_start and lt != seen:
                    seen = lt
                    x = eyes.more_open(v, ref)
                    if x is not None:
                        vals.append(x)
                        times.append((now - t_start) / max(self.scale, 1e-9))     # in unscaled seconds
                        if x >= C["shut_open"]:
                            open_since = open_since or now
                            if now - open_since >= C["shut_break_s"] * self.live_scale:
                                broke = True
                                break
                        else:
                            open_since = None
            left = end - now
            if left <= 0:
                break
            self.sleep(min(0.05, left))
        return shut_judge(times, vals, seconds, broke)

    # ---- the section check after a hold (eyes.CHECK)
    def _flag(self, it, k, why, **extra):
        sec = self.item_map[k] if k < len(self.item_map) else k
        f = dict(run=self.run_name, step=k, section=sec, label=it["label"], why=why, **extra)
        self.flags.append(f)
        self.log(f"eyes: section {sec} ({it['label']}) flagged: {why}")
        return f

    def _judge(self, it, seg, first_ref=False):
        """After a hold: (check, value). check: ok | no_data | not_checked | closed | unmoved | out_of_range."""
        C = eyes.CHECK
        label = it["label"]
        if not self.section_check:
            return "not_checked", None
        vals = self.live.between(seg["start_ns"], seg["end_ns"]) if (self.live is not None and not self.live.off) \
            else []
        if label in CHECK_OPEN:
            if first_ref:
                xs = [x for x in (eyes.raw_open(v) for v in vals) if x is not None]
                med = eyes.median(xs)
                return ("no_data", None) if med is None else \
                    ("ok" if med >= C["first_open_raw"] else "closed", round(med, 3))
            if it.get("ref") == "down":
                return "not_checked", None          # its own reference: nothing to compare with
            ref = self._ref_for(it)
            if it.get("dir") == "down" and self.ref_down is None:
                return "not_checked", None
            xs = [x for x in (eyes.more_open(v, ref) for v in vals) if x is not None] if ref else []
            med = eyes.median(xs)
            return ("no_data", None) if med is None else ("ok" if med >= C["open_shut"] else "closed", round(med, 3))
        if self.run_name == "levels" and label == "frown":           # lids narrowing in a frown: unusable
            ref = self._ref_for(it)
            xs = [x for x in (eyes.less_open(v, ref) for v in vals) if x is not None] if ref else []
            med = eyes.median(xs)
            return ("no_data", None) if med is None else \
                ("ok" if med >= LEVEL_FROWN_MIN else "narrowed", round(med, 3))
        if self.run_name == "levels" and label in LEVEL_NOT_SHUT:    # eyes fully shut in a smile, grin, laugh, anger
            ref = self._ref_for(it)
            xs = [x for x in (self._mean_rel(v, ref) for v in vals) if x is not None] if ref else []   # both eyes
            med = eyes.median(xs)
            return ("no_data", None) if med is None else \
                ("ok" if med >= LEVEL_SHUT_MAX else "shut_face", round(med, 3))
        if label in CHECK_FULL and it.get("strength") in ("normal", "full") and it["kind"] in ("move", "hold", "two"):
            ref = self._ref_for(it)
            xs = [x for x in (eyes.less_open(v, ref) for v in vals) if x is not None] if ref else []
            med = eyes.median(xs)
            return ("no_data", None) if med is None else ("ok" if med <= C["unmoved"] else "unmoved", round(med, 3))
        if label == "half_closed":
            ref = self._ref_for(it)
            xs = [x for x in (eyes.more_open(v, ref) for v in vals) if x is not None] if ref else []
            med = eyes.median(xs)
            if med is None:
                return "no_data", None
            return ("ok" if C["half_low"] <= med <= C["half_high"] else "out_of_range"), round(med, 3)
        return "not_checked", None

    _last_check = None     # the last section check's verdict (picks the repeat line)

    WHY = dict(closed="eyes closed in an open step", unmoved="nothing moved", out_of_range="not half closed",
               narrowed="lids narrowed in the frown", shut_face="eyes fully shut in the face")

    def _checked(self, it, k, seg, first_ref=False, can_repeat=False):
        """Judge a hold and write it on its segment; True if it should be done once more (one repeat at most)."""
        check, val = self._judge(it, seg, first_ref)
        self._last_check = check
        seg["check"] = check if check in ("ok", "no_data", "not_checked") else "repeat" if can_repeat else "failed"
        seg["check_value"] = val
        if seg["check"] == "failed":
            self._flag(it, k, self.WHY[check], value=val)
        return seg["check"] == "repeat"

    def _full_cue(self, k):
        """The step's whole cue ("Again." means nothing on its own after a repeat line)."""
        it = self.items[k]
        if not it["again"]:
            return it["cue"]
        key = (it["label"], it["dir"], it.get("brows"))
        prev = [x["cue"] for x in self.items[:k] if not x["again"] and (x["label"], x["dir"], x.get("brows")) == key]
        return prev[-1] if prev else it["cue"]

    def _check_dots(self, it, k):
        """The gaze dots: flagged (never repeated) where the eyes were shut."""
        ref = self.live_ref if self.section_check else None
        for seg in [x for x in self.segments if x.get("step") == k and x.get("label") == "gaze_dot"]:
            vals = self.live.between(seg["start_ns"], seg["end_ns"]) if (self.live is not None and not self.live.off
                                                                         and ref) else []
            xs = [x for x in (eyes.more_open(v, ref) for v in vals) if x is not None]
            med = eyes.median(xs)
            seg["check"] = "no_data" if med is None else "ok" if med >= eyes.CHECK["open_shut"] else "failed"
            seg["check_value"] = round(med, 3) if med is not None else None
            if seg["check"] == "failed":
                self._flag(dict(it, label="gaze_dot"), k, "eyes closed at a gaze dot", dot=seg.get("dot"),
                           value=seg["check_value"])

    def _follow(self, it, k):
        """Section 5: the dot moves on FollowPath, asked FOLLOW_HZ times a second, each position logged."""
        path = FollowPath(it["hold"])
        cy, cp = 0.0, eyes.DOT_LAYOUT_PITCH
        rule = self._rule(it) if it.get("face") else None
        t0 = self.clock()
        tm0 = time.monotonic()
        log = []
        ok = n = 0
        while True:
            self._check()
            t = (time.monotonic() - tm0) / max(self.scale, 1e-9)
            if t > path.seconds:
                break
            dy, dp = path.at(t)
            ns = self.clock()
            if self.dots is not None:
                self.dots.show(cy + dy, cp + dp, FREE_DOT_M, 0.0)
            log.append((ns, round(cy + dy, 3), round(cp + dp, 3)))
            if rule and t <= 1.0 and self.live is not None and self.live_ref is not None:
                v = self._live_now()
                f = eyes.live_fits(rule, v, self.live_ref) if v else None
                if f is not None:
                    n, ok = n + 1, ok + (1 if f else 0)
            self.sleep(1.0 / FOLLOW_HZ * self.scale)
        self.dot_at = (cy, cp, FREE_DOT_M)
        self.follow_log.append(dict(step=k, face=it.get("face"), hz=FOLLOW_HZ, dist_m=FREE_DOT_M,
                                    layout=(cy, cp), positions=log, loops=path.loops,
                                    max_deg_s=round(max(path_speeds(path)), 2)))
        self._seg(it, k, "follow", "hold", t0, self.clock(), face=it.get("face") or "normal_open",
                  dot=dict(moving=True, dist_m=FREE_DOT_M, hz=FOLLOW_HZ, positions=len(log)),
                  fit_share_first_s=round(ok / n, 3) if n else None,
                  note="never for judging SteamVR's gaze: the eye lags behind a moving dot")

    def _steps_v3(self):
        self._plan, self._done = self._planned(), 0.0
        hum_heard = False
        self.level_scale, self.full_holds = {}, {}
        self._ready_verdict = None
        if not self.resume:                             # a part after a pause: only "Okay, next." (its intro)
            self._say(LINES3["red_dot"])
            if self._neutral_intro():
                self._say(self._neutral_intro())         # once
        for k, it in enumerate(self.items):
            self._k, self._k_t0 = k, self.clock()
            self._check()
            kind = it["kind"]
            card = kind not in ("dots", "follow")
            if card and self.card is not None:
                self.card.place(it["dir"])
                self._dot(it["dir"], CARD_DOT_M)
            elif self.card is not None:
                self.card.hide()
            if kind == "dots":
                self.dot_at = None
                self._say(it["cue"])
                if it.get("points"):
                    self._line_dots(k, it["points"])
                else:
                    self._dots(k, "gaze_dots")
                self._check_dots(it, k)
                self.dot_at = None
            elif kind == "follow":
                self.dot_at = None
                self._dot_free_middle()
                if it.get("note"):
                    self._say(it["note"])
                self._say(it["cue"])
                self._hold(CUE_GAP_S)
                self._follow(it, k)
            elif kind == "break":
                self._card3(it, "break", seconds=it["hold"] * self.scale, name="relaxed")
                self._say(it["cue"])
                t0 = self.clock()
                self._hold(it["hold"])
                self._seg(it, k, "break", "hold", t0, self.clock())
            elif kind == "overview":
                self._card3(it, "intro", name="normal_open", title=it["title"],
                            words=LEVEL_OVERVIEW_WORDS)
                t0 = self.clock()
                self._say(it["cue"])
                self._seg(it, k, it["label"], "overview", t0, self.clock(), stages=it["stages"])
            elif kind == "hum":
                self._hum4(it, k, hum_heard)
            elif kind == "half":
                self._half(it, k)
            elif kind == "stair":
                self._stair(it, k)
            elif it["label"] == "shut" and kind == "hold":
                self._shut(it, k)
            elif kind == "hold" and it["label"] in NEUTRAL_HOLDS:
                self._neutral(it, k)
            else:
                self._four_phases(it, k)
            first_hum = kind == "hum" and it.get("preview_hum") and not hum_heard
            self._done += step_seconds(it, hum_heard=not first_hum)
            hum_heard = hum_heard or first_hum
            nxt = self.items[k + 1] if k + 1 < len(self.items) else None
            if it.get("full_pair") and not (nxt and nxt.get("full_pair")):
                self._full_scales(k)

    def _line_dots(self, k, points):
        """Some of the 13 gaze dots, once each in this order, with the 13 dots' timing; segments "gaze_dot"."""
        for yaw, pitch in points:
            idx = eyes.DOTS13.index((yaw, pitch))
            shown_pitch = pitch + eyes.DOT_LAYOUT_PITCH
            asked_ns = self.clock()
            self.dots.show(yaw, shown_pitch, FREE_DOT_M, eyes.DOT_GROW_S)
            self._hold(eyes.DOT_GROW_S + eyes.DOT_SETTLE_S)
            t0 = self.clock()
            self._hold(eyes.DOT_HOLD_S)
            t1 = self.clock()
            self.c.send(dict(op="segment", label="gaze_dot", start_ns=t0, end_ns=t1, step=k, phase="hold"))
            self.segments.append(dict(label="gaze_dot", step=k, phase="hold", cue=None, start_ns=t0, end_ns=t1,
                                      dot=idx, round=1, run=self.run_name,
                                      dot_at=dict(yaw=yaw, pitch=shown_pitch, dist_m=FREE_DOT_M)))
            self.dot_log.append(dict(index=idx, round=1, yaw=yaw, pitch=shown_pitch, layout_pitch=eyes.DOT_LAYOUT_PITCH,
                                     dist_m=FREE_DOT_M, asked_ns=asked_ns, shown_ns=self.dots.shown_ns(),
                                     start_ns=t0, end_ns=t1))
        self.dots.hide()

    def _dot_free_middle(self):
        if self.dots is not None:
            self.dots.show(0.0, eyes.DOT_LAYOUT_PITCH, FREE_DOT_M, eyes.DOT_GROW_S)
            self.dot_at = (0.0, eyes.DOT_LAYOUT_PITCH, FREE_DOT_M)

    def write_manifest(self, outcome, result=None):
        super().write_manifest(outcome, result)
        import json
        p = os.path.join(self.manifest_dir(), "manifest.json")
        m = json.load(open(p))
        m["version"] = 3
        m["script"] = [{k: v for k, v in it.items() if v is not None} for it in self.items]
        m.pop("steps", None)
        m["timing"] = dict(hold_s=HOLD_S, rest_s=REST_S, relax_s=RELAX_S, shut_settle_s=SHUT_SETTLE_S,
                           broken_after_s=BROKEN_AFTER_S, half_in_s=HALF_IN_S, half_target=eyecard.HALF_TARGET,
                           card_dot_m=CARD_DOT_M, free_dot_m=FREE_DOT_M)
        m["pattern"] = dict(   # the redesign's four phases (Dec 27): numbers are the eye thread's choices
            name="ready-go-hold-relax-1", ready_min=READY_MIN, ready_hold_s=READY_HOLD_S, ready_ask_s=READY_ASK_S,
            ready_give_up_s=READY_GIVE_UP_S, go_min_s=GO_MIN_S, go_move=GO_MOVE, go_movers=list(GO_MOVERS),
            go_calm_s=GO_CALM_S, go_calm_range=GO_CALM_RANGE, go_max_s=GO_MAX_S, down_ref_s=DOWN_REF_S,
            down_ref_min=DOWN_REF_MIN, stair_zones=[round(z, 4) for z in STAIR_ZONES], stair_half_w=STAIR_HALF_W,
            stair_in_max_s=STAIR_IN_MAX_S, stair_in_s=STAIR_IN_S, stair_hold_s=STAIR_HOLD_S, full_pair=FULL_PAIR,
            bar_c=dict(dx_px=eyecard.BARC_DX, height_px=eyecard.BARC_H, p_range=eyecard.BARC_P),
            phase_names="count = Ready, move = Go, hold, rest = Relax; target = into bar C's green")
        if self.level_scale:
            m["level_scale"] = self.level_scale
        if self.rehearsal:
            m["rehearsal"] = dict(recorded=False, faces=self.rehearsal)
        if self.sounds is not None:
            m["sounds"] = dict(played=self.sounds.log, rms_dbfs=eyesound.SOUND_RMS_DBFS, quiet=self.sounds.quiet,
                               hum=dict(open_hz=eyesound.HUM_OPEN_HZ, shut_hz=eyesound.HUM_SHUT_HZ,
                                        curves=eyesound.CURVES),
                               voice="soft organ (Trolli, Dec 27): partials %s, detune %s cents" % (
                                   [k for k, _ in eyesound.PARTS], list(eyesound.DETUNE_CENTS)),
                               chosen_files=dict(getattr(self.sounds, "chosen", None) or {}))
        if self.follow_log:
            m["follow"] = self.follow_log
        if self.ref_down is not None:
            m["live_ref_down"] = self.ref_down
        if self.length is not None:
            m["length"] = {k: v for k, v in self.length.items()}
        m["sections"] = self.item_map           # this part's sections in the whole script (a resumed part: fewer)
        if outcome == "paused":
            m["paused"] = dict(interrupted_section=self.resume_item, part_step=getattr(self, "_k", None),
                               note="sections before it are complete; its segments are marked interrupted; "
                                    "this part never counts as a run, the part that continues it names it")
        tmp = p + ".tmp"
        with open(tmp, "w") as f:
            json.dump(m, f, indent=1)
        os.replace(tmp, p)


# ---- length with the real voices, and the cut that keeps a run inside its limit (section 1)
def neutral_intro(run):
    """Said once at the start of the steps; the levels intro says it itself (None)."""
    if run == "levels":
        return None
    return LINES3["neutral_intro_eyes" if run == "eyes" else "neutral_intro"]


def rehearsal_lines(run):
    if run not in FACE_PARTS:
        return []
    return [LINES3["rehearsal"]] + [t for _, t in REHEARSAL] + [LINES3["relax_now"]]


def relaxes(it):
    """Steps that end with "Now relax." (the four phases, the staircase, half closed)."""
    k = it["kind"]
    if k in ("dots", "follow", "break", "hum", "overview"):
        return False
    if k == "hold" and (it["label"] in NEUTRAL_HOLDS or it["label"] == "shut"):
        return False
    return True


def spoken_in(items, run):
    """The lines a run waits for, in order (intro and rehearsal, cues, direction lines, the hum's intro, "Now relax.",
    first and last line)."""
    out = [LINES3["intro_" + run]] + rehearsal_lines(run) + [LINES3["red_dot"]]
    if neutral_intro(run):
        out.append(neutral_intro(run))
    heard = False
    for it in items:
        if it["kind"] == "hum" and it.get("preview_hum") and not heard:
            out.append(LINES3["hum_intro"])
            heard = True
        if it.get("dir_line"):
            out.append(it["dir_line"])
        if it.get("note"):
            out.append(it["note"])
        if it.get("cue"):
            out.append(it["cue"])
        if it["label"] == "shut" and it["kind"] == "hold":
            out.append(LINES3["open_eyes"])
        if relaxes(it):
            out.append(LINES3["relax_now"])
    out.append(LINES3["done_" + run])
    return out


def wav_seconds(path):
    import wave
    try:
        with wave.open(path) as w:
            return w.getnframes() / float(w.getframerate())
    except (OSError, EOFError, wave.Error):
        return None


def voice_seconds(text):
    """The voice file's length for this line in the current language (record_poses.voice_file), or None."""
    import record_poses
    return wav_seconds(record_poses.voice_file(text))


def length(run, wear=1, winks=True, cut=0, speech=voice_seconds):
    items = script(run, wear, winks=winks, cut=cut)
    fixed = fixed_seconds(items, short(run))
    if run in FACE_PARTS:           # the rehearsal before Babble starts
        fixed = round(fixed + len(REHEARSAL) * REHEARSAL_EACH_S + RELAX_S, 3)
    lines = spoken_in(items, run)
    secs = {t: speech(t) for t in set(lines)}
    missing = sorted(t for t, v in secs.items() if v is None)
    spoken = sum(secs[t] or 0.0 for t in lines)
    return dict(run=run, wear=wear, cut=cut, fixed_s=fixed, spoken_s=round(spoken, 2),
                total_s=round(fixed + spoken, 2),
                limit_s={"eyes": EYES_LIMIT_S, "faces": FACES_LIMIT_S, "levels": LEVELS_LIMIT_S,
                         "faces1": FACES_PART_LIMIT_S, "faces2": FACES_PART_LIMIT_S}[run],
                not_measured=missing, complete=not missing, items=len(items))


def auto_cut(run, wear=1, winks=True, speech=voice_seconds):
    """The smallest cut rank that keeps the run inside its limit with the real voices. Lines without a voice file:
    cut 0 (nothing is cut on a guess) and the result says so."""
    for cut in range(0, 4):
        r = length(run, wear, winks, cut, speech)
        if not r["complete"]:
            return dict(r, cut=0, why="voice files missing: nothing cut")
        if r["total_s"] <= r["limit_s"]:
            return dict(r, why="inside the limit")
    return dict(r, why="over the limit even with every cut")


def main(argv=None):
    """python3 eyes3.py [--lang en|de] [--wear N] [--no-winks]: each run's length with the voice files there
    ($FHT_VOICE_DIR or ../voice), and the cut it would take. Lines without a file are listed, never guessed."""
    import argparse
    import lang
    ap = argparse.ArgumentParser(description=main.__doc__.split("\n")[0])
    ap.add_argument("--lang", default="en")
    ap.add_argument("--wear", type=int, default=1)
    ap.add_argument("--no-winks", action="store_true")
    a = ap.parse_args(argv)
    lang.set_current(a.lang)
    for run in ("eyes",) + FACE_PARTS + ("levels",):
        for cut in range(4):
            r = length(run, a.wear, not a.no_winks, cut)
            print(f"{run} ({a.lang}) cut {cut}: fixed {r['fixed_s']} s + spoken {r['spoken_s']} s = {r['total_s']} s "
                  f"({r['total_s'] / 60:.2f} min), limit {r['limit_s']} s" +
                  ("" if r["complete"] else f", NOT COMPLETE: {len(r['not_measured'])} line(s) without a voice file"))
        ac = auto_cut(run, a.wear, not a.no_winks)
        print(f"{run}: the run would take cut {ac['cut']} ({ac['why']})")
        for t in length(run, a.wear, not a.no_winks)["not_measured"]:
            print("   not measured:", t)
    import eyes_pupils                       # the third run, from the same command (EYE-RUN-V3-PUPILS.md)
    for cut in range(3):
        r = eyes_pupils.length(a.wear, True, cut)
        print(f"pupils ({a.lang}) cut {cut}: fixed {r['fixed_s']} s, spoken {r['spoken_s']} s (partly inside open "
              f"parts), whole run {r['total_s']} s "
              f"({r['total_s'] / 60:.2f} min), limit {r['limit_s']} s" +
              ("" if r["complete"] else f", NOT COMPLETE: {len(r['not_measured'])} line(s) without a voice file"))
    ac = eyes_pupils.auto_cut(a.wear)
    print(f"pupils: the run would take cut {ac['cut']} ({ac['why']})")
    for t in eyes_pupils.length(a.wear)["not_measured"]:
        print("   not measured:", t)
    return 0


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.exit(main())


def walk(run, wear=1, tr=None, winks=True):
    """The whole script as a person goes through it (DELIVERY-CHECKS section 1): every line in order, where the card
    and the dot are, the sounds, and the script time (speech not counted, every wait at its least) at the start of
    each part."""
    tr = tr or (lambda t: "")
    items = script(run, wear, winks=winks)
    rows, t = [], 0.0
    add = lambda what, text=None, where="", note="": rows.append((round(t, 1), what, text or "", tr(text) if text else "",
                                                                  where, note))
    add("intro", LINES3["intro_" + run], "", "waited for, before Babble starts")
    for line in rehearsal_lines(run):
        add("rehearsal", line, "card ahead", "before Babble starts, nothing recorded; "
                                             f"{REHEARSAL_EACH_S:g} s after each face, {RELAX_S:g} s rest at the end")
    add("intro", LINES3["red_dot"], "", "once, at the start of the steps")
    if neutral_intro(run):
        add("intro", neutral_intro(run), "", "once")
    heard = False
    for k, it in enumerate(items):
        kind = it["kind"]
        if kind in ("dots", "follow"):
            where = "no card; dot at 2 m"
        else:
            yaw, pitch = eyecard.DIRECTIONS[it["dir"]]
            where = f"card {it['dir']} ({yaw:g}, {pitch:g}); dot at {CARD_DOT_M} m"
        first_hum = kind == "hum" and it.get("preview_hum") and not heard
        sec = step_seconds(it, hum_heard=not first_hum)
        heard = heard or first_hum
        label = f"{k} {it['label']}" + (f" ({it['brows']})" if it["label"] == "brows" else "") + f" #{it['repeat']}"
        if kind == "dots":
            add(f"{k} gaze dots", it["cue"], where, f"{dot_count(it)} dots")
        elif kind == "follow":
            add(f"{k} follow", it["cue"], where, f"face {it.get('face') or 'normal open'}, {it['hold']} s moving dot")
        elif kind == "break":
            add(f"{k} break", it["cue"], where, f"{it['hold']} s")
        elif it["label"] == "shut" and kind == "hold":
            add(label, it["cue"], where, f"open eyes on the card until the count ends; {SHUT_SETTLE_S:g} s silent "
                                         f"to close; hold {it['hold']} s watched, no sound")
            add(label, LINES3["open_eyes"], where, f"rest {it['rest']} s, silent")
        elif kind == "hold" and it["label"] in NEUTRAL_HOLDS:
            add(label, it["cue"], where, f"{GO_MIN_S:g} s, then hold {it['hold']} s (red), no Ready, no sound")
        else:
            if first_hum:
                add(label, LINES3["hum_intro"], where, f"hum preview {eyesound.curve_seconds(it['curve'])} s")
            if it.get("dir_line"):
                add(label, it["dir_line"], where, "Ready: the dot moved")
            add(label, None, where, f"Ready: open eyes drawn, grey bar; lid >= {READY_MIN} of normal open for "
                                    f"{READY_HOLD_S:g} s (after {READY_ASK_S:g} s \"{LINES3['ready_again']}\" once)")
            if kind == "hum":
                add(label, it["cue"], where, f"the end of the count is the go: hum {it['curve']} {it['hold']} s" +
                    (", bar's green glides with it (one curve)" if it["curve"] == "slow" else ", no bar"))
            elif kind == "half":
                add(label, it["cue"], where, f"bar C into the green ({eyecard.HALF_TARGET[0]}-{eyecard.HALF_TARGET[1]}"
                                             f" of normal open) for {HALF_IN_S:g} s; hold {it['hold']} s, bar frozen "
                                             "grey, red")
                add(label, LINES3["relax_now"], where, f"relax {RELAX_S:g} s")
            elif kind == "stair":
                add(label, it["cue"], where, "the name is the go; bar C, three zones (a third, two thirds, full of "
                                             f"this run's own full face), each: green {STAIR_IN_S:g} s, hold "
                                             f"{it['hold']} s frozen; chimes G4, D5 before zones 2, 3; release")
                add(label, LINES3["relax_now"], where, f"relax {RELAX_S:g} s")
            else:
                note = f"the name is the go; hold after {GO_MIN_S:g} s at the least once calm"
                if it["label"] in GO_MOVERS:
                    note += f" and the lid moved {GO_MOVE}"
                add(label, it["cue"], where, note + f"; hold {it['hold']} s red, silent")
                add(label, LINES3["relax_now"], where, f"relax {RELAX_S:g} s")
        t += sec
    add("end", LINES3["done_" + run], "", "after the stop")
    return rows, round(t, 2)
