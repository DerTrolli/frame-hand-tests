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
from eyes import LIVE, Refused

CUE_GAP_S = 1.5           # silence between the end of a cue and the count (Trolli: "It was a little bit fast")
COUNT_S = 1.0             # one tick a second: 3, 2, 1
RAMP_S, HOLD_S, REST_S = 2, 3, 2
BROKEN_AFTER_S = 1.0      # not fitting this long in a row during a hold: the hold starts again (once)
HALF_IN_S = 0.5           # the half-closed value inside the target this long: tone, the bar goes, the hold starts
HALF_GIVE_UP_S = 8.0      # never inside: the hold starts anyway (target "no")
EYES_LIMIT_S, FACES_LIMIT_S = 420, 480        # with the real voices, everything but the live wait
LEVELS_LIMIT_S = 240      # the levels run (EYE-RUN-V3-LEVELS.md): 4 min with the real voices (eye thread, Dec 26)
NEUTRAL_MIN = 0.85        # neutral before the count: lid at least this share of the run's normal open (eye thread)
HINT_LABELS = ("wide",)     # Trolli, Dec 26: no spoken correction during a laugh, squint or other face, nor shut eyes
NEUTRAL_SKIP = ("half_closed", "relaxed")   # no neutral check (relaxed: 0.82-0.97 of normal open, eye thread Dec 26)
LITTLE = 0.4              # the drawing's strength for "just a little" (a picture, not a target)
SLOW_S = 4                # the slow move and the way back, one soft tick a second
CARD_DOT_M = eyecard.CARD_DIST_M              # the dot while the card shows: the card's own distance
FREE_DOT_M = eyes.DOT_DIST_M                  # the gaze dots and the moving dot: 2 m, no card
HOLD_VIEW = "small"       # Dec 26 eve (eye thread review): the red dot sits between the drawn eyes now, so the eyes
                          # stay in the hold too ("small" draws the big eyes since then). Before:
                          # during a hold: no drawing, the dot only (eye thread, Dec 26: a drawing above the dot can pull
                          # the eyes up; it was just shown before the count and in the ramp); "small" stays an option
LINE_DOTS = [(0, 20), (0, 9), (0, 0), (0, -9), (0, -24)]     # the faces run's own reference: five of the 13, a line
ROUTINES = {"eyes": "eyes-v3", "faces": "faces-v3", "pupils": "pupils-v3", "levels": "levels-v3",
            "faces1": "faces1-v3", "faces2": "faces2-v3"}
FACE_PARTS = ("faces1", "faces2")     # the faces run in two (eye thread, Dec 26: 9.4-9.8 min was too long for one)
FACES_PART_LIMIT_S = 360              # each part, with the real voices; never cut automatically
CUES_VERSION = "faces-cues-1"     # Trolli: "I think that's very personal to me": the cue wording's version, per run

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
    "relax": "Relax.",
    "half_no_live": "Halfway, like when you're sleepy.",
    "break": "Short break. Blink and relax.",
    "intro_levels": "This one is about how much. Sometimes just a little, sometimes all the way.",
    "done_levels": "Levels run done. Thank you.",
    "neutral_intro": "Before each face you hear ticks. Keep your eyes normally open until they stop.",
    "neutral_intro_eyes": "Before each step you hear ticks. Keep your eyes normally open until they stop.",
    "neutral_again": "Eyes open first.",
    "all_the_way": "Now all the way.",
    # Trolli, Dec 26: the ticks and tones while the eyes were shut read as "open now"; the only signal is the voice
    "shut": "Close both eyes now, and keep them closed until I tell you to open them.",
    "open_eyes": "Open your eyes.",
    "red_dot": "Look at the red dot.",              # Trolli, Dec 26: the dot between the drawn eyes, said once
    # the section check (eyes.CHECK, Dec 26 evening): said only when a section is done once more
    "shut_again": "Your eyes are still open. Once more.",
    "open_again": "Keep your eyes open. Once more.",
    "full_again": "Once more, all the way.",
}
CHECK_OPEN = ("normal_open", "relaxed")         # flagged if the eyes were shut; one repeat
CHECK_FULL = ("laugh", "evil_squint")           # full / normal strength only: flagged if nothing moved; one repeat
SHUT_SETTLE_S = 1.5       # after the shut cue: time to close, silent (no count, no tone), sent as a "count" segment
TITLES3 = dict(eyes.TITLES, smile="Smile", puppy="Puppy eyes", shock="Shocked", brows="Eyebrows", blink="Blink",
               half_closed="Half closed", follow="Follow the dot", gaze_dots="Follow the dot")
SHAPE3 = {"evil_squint": "evil_squint_strong", "brows": None}
RULES3 = {      # label -> live rule (eyes.live_fits); None: no check. Rules without a hint never restart a hold.
    "normal_open": "not_shut", "relaxed": "not_shut", "wide": "wide", "half_closed": "half", "shut": "shut",
    "wink_left": "wink_left", "wink_right": "wink_right", "laugh": "squint", "smile": "not_shut",
    "frown": "not_shut", "evil_squint": "squint", "sad": "not_shut", "puppy": "not_shut", "shock": "wide",
    "sun_squint": "squint", "brows": "not_shut",
}


def item(label, kind, d="ahead", cue=None, hold=HOLD_S, ramp=0, rest=0, strength="normal", repeat=1, again=False,
         cut=None, brows="neutral", **kw):
    """One repeat. kind: hold (a still hold, no ramp), move (ramp, hold, rest), hum (a movement with the hum),
    half (half closed with its target), dots (the 13 gaze dots), follow (the moving dot), break."""
    return dict(label=label, kind=kind, dir=d, cue=cue, hold=hold, ramp=ramp, rest=rest, strength=strength,
                repeat=repeat, again=again, cut=cut, brows=brows, **kw)


def move(label, d, cue, repeat=1, again=False, cut=None, brows="free", **kw):
    return item(label, "move", d, cue, HOLD_S, RAMP_S, REST_S, repeat=repeat, again=again, cut=cut, brows=brows, **kw)


# ---- the eyes run (section 3). cut: the order in which repeats go if the run is too long (1 first)
def eyes_script(winks=True):
    S = []
    S += [item("normal_open", "hold", "ahead", "Look at the dot, as if you're talking to someone.", 5, ref="ahead"),
          item("normal_open", "hold", "ahead", LINES3["again"], 5, repeat=2, again=True, cut=3),
          item("relaxed", "hold", "ahead", "Relax, as if you're watching TV.", 5),
          item("relaxed", "hold", "ahead", LINES3["again"], 5, repeat=2, again=True, cut=3)]
    # down first (section 6: the half-closed target looking down is against this normal open)
    S += [item("normal_open", "hold", "down", "Now look down at the dot, as if we're talking.", 3, ref="down"),
          item("relaxed", "hold", "down", "Still down. Relax, as if you're watching TV.", 3),
          item("normal_open", "hold", "up", "Now look up at the dot, as if we're talking.", 3)]
    S += [item("gaze_dots", "dots", None, "Follow the dot with your eyes, normally open. Keep your head still.", 0)]
    S += [item("follow", "follow", None, "Follow the moving dot with your eyes, normally open.", 30, face=None)]
    half_cues = {"ahead": "Close your eyes halfway, like when you're sleepy. Watch the bar.",
                 "up": "Now look up. Halfway again.", "down": "Now look down. Halfway again.",
                 "left": "Now look left. Halfway again.", "right": "Now look right. Halfway again."}
    S += [item("half_closed", "half", d, half_cues[d], 4) for d in ("ahead", "up", "down", "left", "right")]
    S += [item("slow_close", "hum", "ahead", "Close your eyes slowly with the sound, then open them.",
               eyesound.curve_seconds("slow"), curve="slow", preview_hum=True)]
    S += [item("slow_close", "hum", "ahead", LINES3["again"], eyesound.curve_seconds("slow"), repeat=k, again=True,
               curve="slow") for k in (2, 3)]
    S += [item("blink", "hum", "ahead", "Blink three times with the sound.", eyesound.curve_seconds("blink3"),
               curve="blink3"),
          item("blink", "hum", "ahead", LINES3["again"], eyesound.curve_seconds("blink3"), repeat=2, again=True,
               curve="blink3", cut=1)]
    S += [move("wide", "ahead", "Eyes wide, but keep your eyebrows still.", brows="neutral"),
          move("wide", "ahead", LINES3["again"], 2, True, brows="neutral"),
          move("wide", "ahead", LINES3["again"], 3, True, brows="neutral")]
    S += [item("shut", "hold", "ahead", LINES3["shut"], 5, rest=REST_S)]
    if winks:
        S += [item("wink_left", "hold", "ahead", "Wink with your left eye.", 3, rest=REST_S, cut=2, loose=True),
              item("wink_right", "hold", "ahead", "Now wink with your right eye.", 3, rest=REST_S, cut=2, loose=True)]
    return S


# ---- the faces run (section 4)
FACE_CUES = {   # (label, direction or brows) -> cue; the situation is part of the cue
    ("laugh", "ahead"): "Laugh with a wide grin, like at a really good joke.",
    ("laugh", "up"): "Look up at the dot. Laugh with a wide grin.",
    ("laugh", "down"): "Look down at the dot. Laugh with a wide grin.",
    ("smile", "ahead"): "A small, friendly smile.",
    ("frown", "ahead"): "Look angry, eyes open. Someone just broke your phone.",
    ("frown", "up"): "Look up, angry, eyes open.",
    ("frown", "down"): "Look down, angry. Someone very short right in front of you just broke your phone.",
    ("evil_squint", "ahead"): "Now very angry. Narrow your eyes and stare them down.",
    ("evil_squint", "up"): "Look up, very angry. Narrow your eyes.",
    ("evil_squint", "down"): "Look down, very angry. Narrow your eyes.",
    ("sad", "ahead"): "Look sad, like at the end of a sad film.",
    ("sad", "down"): "Look down, sad, like at the end of a sad film.",
    ("puppy", "up"): "Puppy eyes. Look up and beg.",
    ("shock", "ahead"): "Look shocked. Eyes wide, eyebrows up.",
    ("sun_squint", "ahead"): "Squint, as if the sun is in your eyes.",
    ("brows", "up"): "Eyes normally open. Raise your eyebrows.",
    ("brows", "neutral"): "Eyes normally open. Eyebrows normal.",
    ("brows", "down"): "Eyes normally open. Lower your eyebrows.",
}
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
    # the live check's reference (lid against this wear's normal open): every run stands alone, so this one has its own
    S = [item("normal_open", "hold", "ahead", "First, look at the dot, as if you're talking to someone.", 3, ref="ahead")]
    # the run's own reference points (eye thread, Dec 26: every run is scaled by its own open and shut eyes): five
    # gaze dots in a vertical line, once each, and both eyes shut; never cut
    S += [item("gaze_dots", "dots", None, "Follow the dot with your eyes.", 0, points=LINE_DOTS),
          item("shut", "hold", "ahead", LINES3["shut"], 3, rest=REST_S)]
    previewed = False
    order = face_order(wear)
    breaks = {len(order) // 3, 2 * len(order) // 3}
    seen = {}               # repeats numbered in the order they come (the cut rank stays with its chunk)
    for i, (label, d, brows, reps) in enumerate(order):
        if i in breaks:
            S.append(item("break", "break", "ahead", LINES3["break"], 15))
        key = (label, brows if label == "brows" else d)
        for j, (k, cut) in enumerate(reps):
            pre = None
            if label in ("frown", "evil_squint") and not previewed and j == 0:
                pre, previewed = ["frown", "evil_squint_strong"], True   # both drawings, one after the other
            seen[(label, d, brows)] = n = seen.get((label, d, brows), 0) + 1
            S.append(move(label, d, FACE_CUES[key] if j == 0 else LINES3["again"], n, j > 0, cut,
                          brows=brows if label == "brows" else "free", preview=pre))
    S.append(item("talk", "hold", "ahead", "Talk normally. Tell me about your day.", 10, brows="free"))
    S.append(item("follow", "follow", None, "Now smile and follow the dot around.", 15, face="smile", brows="free"))
    S.append(item("follow", "follow", None, "Now look angry and follow the dot around.", 15, face="frown",
                  brows="free"))
    return S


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
    then the part's end steps. Repeat numbers go on from faces1 into faces2."""
    S = [item("normal_open", "hold", "ahead", "First, look at the dot, as if you're talking to someone.", 3, ref="ahead"),
         item("gaze_dots", "dots", None, "Follow the dot with your eyes.", 0, points=LINE_DOTS),
         item("shut", "hold", "ahead", LINES3["shut"], 3, rest=REST_S)]
    before = {}
    if part == "faces2":
        for lb, d, br, n in FACE_PART_TABLE["faces1"]:
            before[(lb, d, br)] = before.get((lb, d, br), 0) + n
    order = face_part_order(part, wear)
    mid = len(order) // 2
    previewed = False
    seen = dict(before)
    for i, (label, d, brows, n) in enumerate(order):
        if i == mid:
            S.append(item("break", "break", "ahead", LINES3["break"], 15))
        key = (label, brows if label == "brows" else d)
        for j in range(n):
            pre = None
            if label in ("frown", "evil_squint") and not previewed and j == 0:
                pre, previewed = ["frown", "evil_squint_strong"], True
            seen[(label, d, brows)] = r = seen.get((label, d, brows), 0) + 1
            S.append(move(label, d, FACE_CUES[key] if j == 0 else LINES3["again"], r, j > 0, None,
                          brows=brows if label == "brows" else "free", preview=pre))
    for kind, face in FACE_PART_END[part]:
        if kind == "talk":
            S.append(item("talk", "hold", "ahead", "Talk normally. Tell me about your day.", 10, brows="free"))
        elif face == "smile":
            S.append(item("follow", "follow", None, "Now smile and follow the dot around.", 15, face="smile",
                          brows="free"))
        else:
            S.append(item("follow", "follow", None, "Now look angry and follow the dot around.", 15, face="frown",
                          brows="free"))
    return S


# ---- the levels run (EYE-RUN-V3-LEVELS.md section 1): how much, and the way there
RUN_TITLES = {"eyes": "Eyes", "faces": "Faces", "levels": "Levels", "faces1": "Faces 1", "faces2": "Faces 2"}
LEVEL_BASE = {"laugh": "Laugh with a wide grin.", "evil_squint": "Very angry. Narrow your eyes."}
LEVEL_SHORT = {"laugh": "Laugh", "evil_squint": "Very angry"}    # later repeats: still names the expression


def levels_mix(wear):
    """Two steps and slow, laugh and evil squint, twice each, mixed by wear; never one label three times in a row,
    counting the two full moves before them. [(label, kind)]"""
    pool = [(lb, kd) for lb in ("laugh", "evil_squint") for kd in ("two", "slow") for _ in (1, 2)]
    rng = random.Random(f"levels-v3-{wear}")
    for _ in range(2000):
        rng.shuffle(pool)
        labels = ["laugh", "evil_squint"] + [x[0] for x in pool]
        if all(not (labels[i] == labels[i + 1] == labels[i + 2]) for i in range(len(labels) - 2)):
            return list(pool)
    raise RuntimeError("no order without one label three times in a row")


def levels_script(wear):
    S = [item("normal_open", "hold", "ahead", "First, look at the dot, as if you're talking to someone.", 3, ref="ahead"),
         item("shut", "hold", "ahead", LINES3["shut"], 3, rest=REST_S)]
    S += [move("laugh", "ahead", LEVEL_BASE["laugh"] + " All the way.", strength="full", pace="normal"),
          move("evil_squint", "ahead", LEVEL_BASE["evil_squint"] + " All the way.", strength="full", pace="normal")]
    seen = {}
    for label, kind in levels_mix(wear):
        seen[(label, kind)] = n = seen.get((label, kind), 0) + 1
        if kind == "two":
            cue = LEVEL_BASE[label] + " Just a little." if n == 1 else LEVEL_SHORT[label] + ", just a little."
            S.append(item(label, "two", "ahead", cue, 2, ramp=RAMP_S, rest=REST_S,
                          repeat=n, brows="free", loose=True, pace="normal", strength="little"))
        else:
            cue = LEVEL_BASE[label] + " Slowly get stronger with the ticks, then slowly back." if n == 1 else \
                LEVEL_SHORT[label] + ", slowly."
            S.append(item(label, "slow", "ahead", cue, 2,
                          ramp=SLOW_S, rest=SLOW_S, repeat=n, brows="free", loose=True, pace="slow",
                          strength="full"))
    S.append(item("half_closed", "half", "ahead", "Close your eyes halfway, like when you're sleepy. Watch the bar.",
                  4))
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
    out = set(LINES3.values()) | set(FACE_CUES.values())
    for run in ("eyes", "faces", "levels") + FACE_PARTS:
        for wear in (1, 2, 3):
            out |= {it["cue"] for it in script(run, wear) if it.get("cue")}
    out |= set(eyes.HINTS.values())
    return sorted(out)


# ---- planned length (exact for what the script fixes; speech comes from the voice files: eye_run_length.py)
def fixed_seconds(items, short_repeats):
    """Seconds the script fixes, speech not counted: gaps, counts, ramps, holds, rests, the dots, the follow, the hum
    preview, the half-closed target at its minimum."""
    t = 0.0
    hum_heard = False
    for it in items:
        k = it["kind"]
        if k == "dots":
            t += dot_count(it) * (eyes.DOT_GROW_S + eyes.DOT_SETTLE_S + eyes.DOT_HOLD_S)
            continue
        if k == "break":
            t += it["hold"]
            continue
        if k == "hum" and it.get("preview_hum") and not hum_heard:
            t += eyesound.curve_seconds(it["curve"])
            hum_heard = True
        if k == "follow":
            t += CUE_GAP_S + it["hold"]
            continue
        if k == "half":
            t += CUE_GAP_S + HALF_IN_S + it["hold"] + REST_S
            continue
        if k == "two":            # a little (ramp, hold), then all the way (ramp, hold), then the rest
            t += count_seconds(it, short_repeats) + 2 * (it["ramp"] + it["hold"]) + it["rest"]
            continue
        t += count_seconds(it, short_repeats) + it["ramp"] + it["hold"] + it["rest"]
    return round(t, 3)


def dot_count(it):
    return len(it["points"]) if it.get("points") else len(eyes.DOTS13) * 2


def short(run):
    """The faces runs: later repeats are "Again", one tick and a second."""
    return run == "faces" or run in FACE_PARTS


def count_seconds(it, short_repeats):
    if it["label"] == "shut" and it["kind"] == "hold":
        return CUE_GAP_S + SHUT_SETTLE_S        # no count before shut eyes (_shut)
    return COUNT_S if (it["again"] and short_repeats) else CUE_GAP_S + 3 * COUNT_S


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
        if cut == "auto":               # the cut order of section 3 / 4, from the real voice files' lengths
            self.length = auto_cut(run, self.wear, winks, speech or voice_seconds)
            cut = self.length["cut"]
        self.items = script(run, self.wear, winks=winks, cut=cut)
        self.item_map = list(range(len(self.items)))   # this part's sections -> the whole script's (a resumed part)
        self.resume = resume
        if resume:
            self._resume_items(resume)
            self.resume_item = self.meta["resume"]["first_section"]     # paused again before it: the same place
        self.steps = [(it["label"], it["cue"], [], {"v3": True}) for it in self.items]     # for EyeRun's checks only
        self.meta["routine"] = ROUTINES[run]
        self.meta.update(cut=cut, winks=winks if run == "eyes" else None, cues_version=CUES_VERSION,
                         hold_view=hold_view or HOLD_VIEW, short_repeats=short(run))
        if run in FACE_PARTS:
            self.meta["face_order"] = [f"{c[0]}:{c[1]}:{c[2]}:{c[3]}" for c in face_part_order(run, self.wear)]
            self.meta["face_part"] = run
        self.sounds, self.hold_view = sounds, hold_view or HOLD_VIEW
        self.short_repeats = short(run)
        self.ref_down = None
        self._ref_down_samples = []
        self.dot_at = None
        self.follow_log = []
        self.v3_dots = any(it["kind"] == "dots" for it in self.items)

    def _resume_items(self, resume):
        """A part after a pause (Trolli, Dec 26): the reference holds of the script before the interrupted section
        (look ahead / down normally open, eyes shut), then the interrupted section from its start and the rest.
        A part is its own Babble session, so it needs its own references, also when the headset stayed on."""
        full, k = self.items, max(0, min(int(resume.get("item") or 0), len(self.items) - 1))
        refs = [i for i in range(k) if full[i].get("ref") or (full[i]["label"] == "shut" and full[i]["kind"] == "hold")]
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
                                   sections=self.item_map)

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
        return LINES3["intro_" + self.run_name]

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

    def _card3(self, it, phase, seconds=0, text=None, hint=None, count=None, half=None, motion=None, name=None):
        if self.card is None:
            return
        label = it["label"]
        nm = name or self._shape(it)
        p = self._done / self._plan if self._plan else None
        self.card.set(name=nm, phase=phase, seconds=seconds, motion=motion if motion is not None else (
            "still" if it["kind"] == "hold" or phase in ("intro", "break") else None),
            title=TITLES3.get(label, label), text=text if text is not None else (it.get("cue") or ""), run_p=p,
            hint=hint, count=count, half=half, hold_view=self.hold_view,
            meta=f"Eyes · {RUN_TITLES.get(self.run_name, 'Eyes')}")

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
    def _count(self, it, k):
        """The count: CUE_GAP_S of silence after the cue, then 3, 2, 1 (or, for a later repeat in the faces run, one
        tick and a second). A "count" segment, so the eyes getting ready are never in a hold.
        Neutral check (EYE-RUN-V3-LEVELS section 2): in the count's last second the lid is compared with the run's
        normal open; under NEUTRAL_MIN (median) "Eyes open first." and the count once more, then it goes on.
        start_neutral: yes | no | no_data (no check for steps that don't start from open eyes)."""
        check = it["label"] not in NEUTRAL_SKIP and it["kind"] != "half"
        for attempt in (1, 2):
            self.voice_wait()
            if self.sounds is not None:
                self.sounds.wait()
            short = it["again"] and self.short_repeats
            if not short:
                self._hold(CUE_GAP_S)
            t0 = self.clock()
            n = 1 if short else 3
            self._card3(it, "count", count=n, seconds=n * COUNT_S,      # the eyes asked for now: open (review Dec 26)
                        name="relaxed" if it["label"] == "relaxed" else "normal_open")
            vals = []
            for i in range(n):
                self._sound("tick")
                if check and i == n - 1:
                    since, ref = time.monotonic(), self._ref_for(it)
                    self._hold(COUNT_S, each=lambda: self._neutral_sample(vals, ref, since))
                else:
                    self._hold(COUNT_S)
            extra = {}
            if check:
                verdict = self._neutral_verdict(vals)
                extra = dict(start_neutral=verdict, neutral_min=NEUTRAL_MIN, count_attempt=attempt,
                             neutral_lid=round(sorted(vals)[len(vals) // 2], 3) if vals else None)
            self._seg(it, k, "count", "count", t0, self.clock(), count="short" if short else "full", **extra)
            return      # Trolli, Dec 26: "eyes open first" during a laugh's count forced the eyes open: recorded only

    def _neutral_sample(self, vals, ref, since):
        v = self._rel_lid(ref, since) if self.live is not None and not self.live.off else None
        if v is not None:
            vals.append(v)

    def _neutral_verdict(self, vals):
        if not vals:
            return "no_data"
        return "yes" if sorted(vals)[len(vals) // 2] >= NEUTRAL_MIN else "no"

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

    def _do_hold(self, it, k, seconds, extra=None, motion=None, end_tone=True):
        """The hold (tone at its start and end), the live check during it, one restart after a break."""
        rule = self._rule(it)
        for attempt in (1, 2):
            self._card3(it, "hold", seconds=seconds * self.scale, motion=motion)
            snd = self._sound("start")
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
                self._count(dict(it, again=True), k)       # once more: a short count, then the hold again
                continue
            t1 = self.clock()
            done = self._sound("done") if end_tone else None
            seg = self._seg(it, k, it["label"], "hold", t0, t1, fit_share=share, rule=rule, attempt=attempt,
                            strength=it.get("strength"),
                            **({"sounds": [s for s in (snd, done) if s]} if (snd or done) else {}), **(extra or {}))
            return seg

    def _ramp(self, it, k, seconds=None, motion=None, phase="ramp", ticks=False, card_phase=None):
        """The move (or, phase "back", the way back). ticks: one soft tick at the start of every second."""
        sec = it["ramp"] if seconds is None else seconds
        t0 = self.clock()
        self._card3(it, card_phase or phase, seconds=sec * self.scale, motion=motion)
        if ticks:
            for _ in range(int(round(sec))):
                self._sound("tick")
                self._hold(1.0)
        else:
            self._hold(sec)
        self._seg(it, k, it["label"], phase, t0, self.clock(), strength=it.get("strength"),
                  **({"pace": it["pace"]} if it.get("pace") else {}))

    def _shut(self, it, k):
        """Both eyes shut: the cue says the only signal ("until I say: open your eyes"); a silent settle (segment
        "count", count "none"), the hold without tones, then the voice says "Open your eyes." and the rest is
        silent. The check (Dec 26 evening, eyes.CHECK): the more open eye at shut_open or above for shut_break_s
        (or as the hold's median) ends the try: "Your eyes are still open. Once more.", the cue again; after
        shut_tries the section is flagged. No live values: no_data, never a fail."""
        tries = eyes.CHECK["shut_tries"]
        for attempt in range(1, tries + 1):
            if attempt > 1:
                self._card3(it, "broken", hint=LINES3["shut_again"])
                self._say(LINES3["shut_again"])
                self._card3(it, "preview")
                self._say(it["cue"] or LINES3["shut"])
            self.voice_wait()
            if self.sounds is not None:
                self.sounds.wait()
            t0 = self.clock()
            self._card3(it, "count", seconds=(CUE_GAP_S + SHUT_SETTLE_S) * self.scale)
            self._hold(CUE_GAP_S + SHUT_SETTLE_S)
            self._seg(it, k, "count", "count", t0, self.clock(), count="none", check_try=attempt)
            self._card3(it, "hold", seconds=it["hold"] * self.scale)
            t0 = self.clock()
            res = self.shut_watch(it["hold"])
            t1 = self.clock()
            if res["check"] == "open" and attempt < tries:
                self._seg(it, k, it["label"], "broken", t0, t1, rule="shut", attempt=attempt, check="open",
                          **self._shut_stats(res))
                continue
            check = "failed" if res["check"] == "open" else res["check"]
            self._seg(it, k, it["label"], "hold", t0, t1, rule="shut", attempt=attempt, check=check,
                      strength=it.get("strength"), signal="voice", **self._shut_stats(res))
            if check == "failed":
                self._flag(it, k, "eyes open in the shut hold", tries=tries, more_open_p50=res["more_open_p50"])
            break
        self._say(LINES3["open_eyes"])
        t0 = self.clock()
        self._card3(it, "rest", seconds=it["rest"] * self.scale)
        self._hold(it["rest"])
        self._seg(it, k, "rest", "rest", t0, self.clock(), after=it["label"])

    @staticmethod
    def _shut_stats(res):
        return dict(more_open_p50=res["more_open_p50"], pictures=res["pictures"], broke_early=res["broke_early"])

    def shut_watch(self, seconds):
        """A shut hold watched live: check shut | open | no_data, the more open eye's median, pictures, and whether
        it ended early (open for shut_break_s in a row)."""
        C = eyes.CHECK
        ref = self.live_ref
        live_ok = self.live is not None and not self.live.off and ref is not None and self.section_check
        t_start = time.monotonic()
        end = t_start + seconds * self.scale
        vals, open_since, seen, broke = [], None, None, False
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
        med = eyes.median(vals)
        check = "no_data" if not vals else "open" if broke or med >= C["shut_open"] else "shut"
        return dict(check=check, more_open_p50=round(med, 3) if med is not None else None, pictures=len(vals),
                    broke_early=broke)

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

    WHY = dict(closed="eyes closed in an open step", unmoved="nothing moved", out_of_range="not half closed")

    def _checked(self, it, k, seg, first_ref=False, can_repeat=False):
        """Judge a hold and write it on its segment; True if it should be done once more (one repeat at most)."""
        check, val = self._judge(it, seg, first_ref)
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

    def _rest(self, it, k):
        if self.sounds is not None:
            self.sounds.wait()
        self.say(LINES3["relax"])
        t0 = self.clock()
        self._card3(it, "rest", seconds=it["rest"] * self.scale)
        self._hold(it["rest"])
        self.voice_wait()
        self._seg(it, k, "rest", "rest", t0, self.clock(), after=it["label"])

    def _preview(self, it):
        """The drawing plays the movement once while the cue is spoken (both drawings for frown / evil squint)."""
        names = it.get("preview") or [self._shape(it)]
        for nm in names:
            self._card3(it, "preview", name=nm)
            if len(names) > 1:
                self._hold(1.2)

    def _fit_before(self, it, k):
        """V2's wait before a hold (eyes.EyeRun._fit_wait): until the asked eyes held for a moment, give_up_s at most."""
        rule = self._rule(it)
        ref = self._ref_for(it)
        if rule is None or self.live is None or self.live.off:
            return "off" if (self.live is None or self.live.off) else None
        if ref is None:
            return "reference"
        t0 = time.monotonic()
        ok_since, seen = None, False
        down = it.get("dir") == "down"
        while True:
            self._check()
            now = time.monotonic()
            v = self._live_now()
            if v is not None and (self.live.last_t or 0) < t0:
                v = None
            fit = eyes.live_fits(rule, v, ref, down=down, half_upper=not (rule == "half" and down)) if v else None
            seen = seen or fit is not None
            if fit:
                ok_since = ok_since or now
                if now - ok_since >= LIVE["fit_hold_s"] * self.live_scale:
                    return "yes"
            else:
                ok_since = None
            if not seen and now - t0 >= LIVE["no_data_s"] * self.live_scale:
                return "no_data"
            if now - t0 >= LIVE["give_up_s"] * self.live_scale:
                return "no"
            self.sleep(0.02)

    def _half_target(self, it, k):
        """Section 6: the bar with the live lid against this wear's normal open (looking down: against normal open
        looking down) until it was inside HALF_TARGET for HALF_IN_S; a tone; the bar goes. Returns the target's record."""
        ref = self.ref_down if it["dir"] == "down" and self.ref_down is not None else self.live_ref
        lo, hi = eyecard.HALF_TARGET
        if self.live is None or self.live.off or ref is None:
            return dict(target="no_live")
        t0, t_in, since = self.clock(), None, time.monotonic()
        shown = None
        while True:
            self._check()
            v = self._rel_lid(ref, since)
            q = None if v is None else round(v * 50) / 50
            if q != shown:
                self._card3(it, "half", half=dict(value=q, low=lo, high=hi))
                shown = q
            now = time.monotonic()
            if v is not None and lo <= v <= hi:
                t_in = t_in or now
                if now - t_in >= HALF_IN_S * self.live_scale:
                    rec = dict(target="yes", value=round(v, 3))
                    break
            else:
                t_in = None
            if now - since >= HALF_GIVE_UP_S * self.live_scale:
                rec = dict(target="no", value=round(v, 3) if v is not None else None)
                break
            self.sleep(0.05)
        self._seg(it, k, it["label"], "target", t0, self.clock(), target=rec["target"], low=lo, high=hi,
                  reference="normal_open_down" if ref is self.ref_down else "normal_open_ahead")
        return rec

    def _hum(self, it, k):
        """The movement with the hum: one file, the drawing on the same curve from the moment the player was given it."""
        curve = it["curve"]
        sec = eyesound.curve_seconds(curve)
        if self.sounds is not None:
            self.sounds.voice_wait()
        t0 = self.clock()
        snd = self._sound("hum_" + curve)
        self._card3(it, "hold", seconds=sec * self.scale, motion="hum:" + curve, name="normal_open")
        self._hold(sec)
        self._seg(it, k, it["label"], "move", t0, self.clock(), curve=curve,
                  curve_parts=eyesound.CURVES[curve], hum=snd,
                  note="the curve is what was asked, from the time the player was given the file; not the true lid")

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
        self._say(LINES3["red_dot"])
        self._say(self._neutral_intro())             # once (EYE-RUN-V3-LEVELS section 2)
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
                self._done += dot_count(it) * (eyes.DOT_GROW_S + eyes.DOT_SETTLE_S + eyes.DOT_HOLD_S)
                continue
            if kind == "follow":
                self.dot_at = None
                self._dot_free_middle()
                self._say(it["cue"])
                self._hold(CUE_GAP_S)
                self._follow(it, k)
                self._done += CUE_GAP_S + it["hold"]
                continue
            if kind == "break":
                self._card3(it, "break", seconds=it["hold"] * self.scale, name="relaxed")
                self._say(it["cue"])
                t0 = self.clock()
                self._hold(it["hold"])
                self._seg(it, k, "break", "hold", t0, self.clock())
                self._done += it["hold"]
                continue
            if it["cue"]:
                if not it["again"]:
                    self._preview(it)
                self._say(it["cue"])
            if kind == "hum" and it.get("preview_hum") and not hum_heard:
                self._card3(it, "intro", text=LINES3["hum_intro"], name="normal_open")
                self._say(LINES3["hum_intro"])
                t0 = self.clock()
                snd = self._sound("hum_" + it["curve"])
                sec = eyesound.curve_seconds(it["curve"])
                self._card3(it, "preview", seconds=sec * self.scale, motion="hum:" + it["curve"], name="normal_open")
                self._hold(sec)
                self._seg(it, k, "hum_preview", "preview", t0, self.clock(), curve=it["curve"], hum=snd)
                hum_heard = True
                self._done += sec
            if kind == "two":         # a little, then all the way (EYE-RUN-V3-LEVELS section 1)
                self._count(it, k)
                little = dict(it, strength="little")
                self._ramp(little, k, motion=f"range:0:{LITTLE}")
                self._do_hold(little, k, it["hold"], motion=f"range:{LITTLE}:{LITTLE}", end_tone=False)
                self._say(LINES3["all_the_way"])
                full = dict(it, strength="full")
                self._ramp(full, k, motion=f"range:{LITTLE}:1")
                self._checked(full, k, self._do_hold(full, k, it["hold"]))      # flagged only: no repeat
                self._rest(it, k)
                self._done += count_seconds(it, self.short_repeats) + 2 * (it["ramp"] + it["hold"]) + it["rest"]
                continue
            if kind == "slow":        # 4 s there with a tick a second, hold, 4 s back with ticks
                self._count(it, k)
                self._ramp(it, k, motion="range:0:1", ticks=True)
                self._do_hold(it, k, it["hold"])
                self._ramp(it, k, it["rest"], motion="range:1:0", phase="back", ticks=True, card_phase="rest")
                self._done += count_seconds(it, self.short_repeats) + it["ramp"] + it["hold"] + it["rest"]
                continue
            if kind == "half":
                self.voice_wait()
                self._hold(CUE_GAP_S)
                rec = self._half_target(it, k)
                if rec["target"] == "no_live":       # no live values: the drawing and the words, then the count
                    self._say(LINES3["half_no_live"])
                    self._count(it, k)
                self._checked(it, k, self._do_hold(it, k, it["hold"], extra=dict(target=rec)))   # recorded only
                self._rest(it, k)
                self._done += CUE_GAP_S + HALF_IN_S + it["hold"] + REST_S
                continue
            if it["label"] == "shut":   # no count, no tones: closed until the voice says to open (Trolli, Dec 26)
                self._shut(it, k)
                self._done += CUE_GAP_S + SHUT_SETTLE_S + it["hold"] + it["rest"]
                continue
            if kind == "hum":
                self._count(it, k)
                self._hum(it, k)
                self._done += count_seconds(it, self.short_repeats) + it["hold"]
                continue
            for attempt in (1, 2):      # the section check: one repeat of an open step with shut eyes, or a full
                if attempt == 2:        # laugh / evil squint where nothing moved (said after the hold, never in it)
                    line = LINES3["full_again"] if it["label"] in CHECK_FULL else LINES3["open_again"]
                    self._card3(it, "broken", hint=line)
                    self._say(line)
                    self._say(self._full_cue(k))
                first_ref = it.get("ref") == "ahead" and self.live_ref is None
                self._count(it, k)
                if it["ramp"]:
                    self._ramp(it, k)
                fit = self._fit_before(it, k)
                seg = self._do_hold(it, k, it["hold"], extra=dict(fit=fit) if fit is not None else None)
                seg["check_try"] = attempt
                if not self._checked(it, k, seg, first_ref, can_repeat=attempt == 1):
                    break
                if first_ref:           # a reference with shut eyes would make every later check wrong
                    self.live_ref, self._ref_samples = None, []
            if it["rest"]:
                self._rest(it, k)
            self._done += count_seconds(it, self.short_repeats) + it["ramp"] + it["hold"] + it["rest"]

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
        m["timing"] = dict(cue_gap_s=CUE_GAP_S, count_s=COUNT_S, ramp_s=RAMP_S, hold_s=HOLD_S, rest_s=REST_S,
                           broken_after_s=BROKEN_AFTER_S, half_in_s=HALF_IN_S, half_target=eyecard.HALF_TARGET,
                           card_dot_m=CARD_DOT_M, free_dot_m=FREE_DOT_M)
        if self.sounds is not None:
            m["sounds"] = dict(played=self.sounds.log, rms_dbfs=eyesound.SOUND_RMS_DBFS, quiet=self.sounds.quiet,
                               hum=dict(open_hz=eyesound.HUM_OPEN_HZ, shut_hz=eyesound.HUM_SHUT_HZ,
                                        curves=eyesound.CURVES))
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
    return LINES3["neutral_intro_eyes" if run == "eyes" else "neutral_intro"]


def spoken_in(items, run):
    """The lines a run waits for, in order (cues, the hum's intro, the breaks' words, first and last line)."""
    out = [LINES3["intro_" + run], LINES3["red_dot"], neutral_intro(run)]
    heard = False
    for it in items:
        if it.get("cue"):
            out.append(it["cue"])
        if it["label"] == "shut" and it["kind"] == "hold":
            out.append(LINES3["open_eyes"])
        if it["kind"] == "two":
            out.append(LINES3["all_the_way"])
        if it["kind"] == "hum" and it.get("preview_hum") and not heard:
            out.append(LINES3["hum_intro"])
            heard = True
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
    and the dot are, the sounds, and the script time (speech not counted) at the start of each part."""
    tr = tr or (lambda t: "")
    items = script(run, wear, winks=winks)
    short_rep = short(run)
    rows, t = [], 0.0
    add = lambda what, text=None, where="", note="": rows.append((round(t, 1), what, text or "", tr(text) if text else "",
                                                                  where, note))
    add("intro", LINES3["intro_" + run], "", "waited for, before Babble starts")
    add("intro", LINES3["red_dot"], "", "once, at the start of the steps")
    add("intro", neutral_intro(run), "", "once")
    heard = False
    for k, it in enumerate(items):
        kind = it["kind"]
        if kind in ("dots", "follow"):
            where = "no card; dot at 2 m"
        else:
            yaw, pitch = eyecard.DIRECTIONS[it["dir"]]
            where = f"card {it['dir']} ({yaw:g}, {pitch:g}); dot at {CARD_DOT_M} m"
        if kind == "dots":
            add(f"{k} gaze dots", it["cue"], where, f"{dot_count(it)} dots")
            t += dot_count(it) * (eyes.DOT_GROW_S + eyes.DOT_SETTLE_S + eyes.DOT_HOLD_S)
            continue
        if kind == "follow":
            add(f"{k} follow", it["cue"], where, f"face {it.get('face') or 'normal open'}, {it['hold']} s moving dot")
            t += CUE_GAP_S + it["hold"]
            continue
        if kind == "break":
            add(f"{k} break", it["cue"], where, f"{it['hold']} s")
            t += it["hold"]
            continue
        label = f"{k} {it['label']}" + (f" ({it['brows']})" if it["label"] == "brows" else "") + f" #{it['repeat']}"
        add(label, it["cue"], where, "drawing plays it" if not it["again"] else "")
        if kind == "hum" and it.get("preview_hum") and not heard:
            add(label, LINES3["hum_intro"], where, f"hum preview {eyesound.curve_seconds(it['curve'])} s")
            t += eyesound.curve_seconds(it["curve"])
            heard = True
        if kind == "half":
            t += CUE_GAP_S
            add(label, None, where, "target bar until 0.5 s in 0.4-0.7, start tone")
            t += HALF_IN_S
            add(label, None, where, f"hold {it['hold']} s, done tone")
            t += it["hold"]
            add(label, LINES3["relax"], where, f"rest {REST_S} s")
            t += REST_S
            continue
        if it["label"] == "shut" and kind == "hold":
            add(label, None, where, f"{CUE_GAP_S + SHUT_SETTLE_S:g} s silence to close; hold {it['hold']} s, no "
                                    "tones, no ticks")
            t += CUE_GAP_S + SHUT_SETTLE_S + it["hold"]
            add(label, LINES3["open_eyes"], where, f"rest {it['rest']} s, silent")
            t += it["rest"]
            continue
        cnt = "one tick, 1 s" if (it["again"] and short_rep) else "1.5 s silence, 3-2-1 ticks"
        if it["label"] not in NEUTRAL_SKIP:
            cnt += "; neutral lid measured in the last second (recorded only, nothing said)"
        add(label, None, where, cnt)
        t += count_seconds(it, short_rep)
        if kind == "two":
            add(label, None, where, f"a little: ramp {it['ramp']} s, start tone, hold {it['hold']} s")
            add(label, LINES3["all_the_way"], where, f"ramp {it['ramp']} s, start tone, hold {it['hold']} s, done tone")
            t += 2 * (it["ramp"] + it["hold"])
            add(label, LINES3["relax"], where, f"rest {it['rest']} s")
            t += it["rest"]
            continue
        if kind == "slow":
            add(label, None, where, f"slowly {it['ramp']} s, a tick a second; start tone, hold {it['hold']} s, done "
                                    f"tone; back {it['rest']} s with ticks")
            t += it["ramp"] + it["hold"] + it["rest"]
            continue
        if kind == "hum":
            add(label, None, where, f"hum {it['curve']} {it['hold']} s")
            t += it["hold"]
            continue
        if it["ramp"]:
            add(label, None, where, f"ramp {it['ramp']} s")
            t += it["ramp"]
        add(label, None, where, f"start tone, hold {it['hold']} s, done tone")
        t += it["hold"]
        if it["rest"]:
            add(label, LINES3["relax"], where, f"rest {it['rest']} s")
            t += it["rest"]
    add("end", LINES3["done_" + run], "", "after the stop")
    return rows, round(t, 2)
