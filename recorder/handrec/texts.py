"""Every sentence the app speaks (make_voice.py renders them all to WAV, so the headset needs no speech engine)."""

CONSENT_VERSION = 4     # 2 (Dec 16): all four cameras, review before sending, stop deletes the take
                        # 3 (Dec 18): a given name stays on the headset only, never in the clips (review S1)
                        # 4 (Dec 18 eve): "improve and test" (the test set is used for testing, not training)
                        # v5 (short points, the room first) is written (git 49f2b52) but NOT shipped: Trolli has not
                        # approved its wording (Dec 21). The words below are exactly v4, only split into four lines
                        # for the screen; everyone who agreed to v4 is not asked again.
CONSENT_POINTS = ("This records short infrared video clips from the headset's four cameras, to see your hands. "
                  "They also see parts of the room. No sound is recorded.",
                  "Saying stop during a take deletes that take. Before anything is sent, you can look through every "
                  "take and delete any of it. Nothing is sent by itself.",
                  "The clips go to Trolli's computer and home server and are used only to improve and test the "
                  "headset's hand tracking. They are never published.",
                  "The clips carry only a number, never your name. A name you give stays on this headset, and "
                  "deleting your recording deletes it too.")
CONSENT = " ".join(CONSENT_POINTS)
WELCOME = "Hand recording. Pick your number, then the room and the light."
HEIGHT_ASK = "How tall are you? Tap the closest. The guide hands then reach as far as your arms."   # once per person
CONSENT_ASK = "Please listen to how your recording is used. If you agree, press I agree."
GROUPS_ASK = ("The quick session is already picked. Press start, or pick your own groups instead.")   # Dec 20: own pick replaces it
GROUPS_ASK_MISSING = "The groups still missing here are picked. Press start, or pick your own groups instead."
# no minutes in the voice: the Start button shows the time for what is picked (Dec 17: a fixed number went stale)
# First-time walkthrough (Dec 20): say how to stop, and that the hands can't point or tap while it records.
START_LINES = ("Starting. Hand tracking is off while we record, so your hands can't point or tap menus.",
               "To end at any time, just say stop.",
               "Tuck long hair behind your ears. It can cover the top cameras.")   # Alex, Dec 16: hair, upper cams
START = " ".join(START_LINES)
# Test set, first time in VR (Trolli's parents, Dec 18): plain words, one thing at a time, no tech words.
FIRST_TIME = ("Welcome. This is easy. I will tell you every step. Just listen, and move your hands the way I say. "
              "If you want to stop, just say stop.")
START_SIMPLE = "Let's start. If you have long hair, please tuck it behind your ears."
NO_POINTING = "While we record, your hands can't point or tap menus."
FIRST_START = FIRST_TIME + " " + START_SIMPLE
# Said in three lines, one after the other (script review, Dec 20: 41 words at once was too long)
FIRST_START_LINES = ("Welcome. This is easy. I will tell you every step.",
                     "Just listen, and move your hands the way I say. If you want to stop, just say stop.",
                     NO_POINTING, START_SIMPLE)
GROUPS_ASK_TEST = "This room is for the test set. The test set is picked. Press start."
STOPPED_EARLY = "Okay, stopped. Nothing was recorded."      # "stop" before the first take (Trolli, Dec 16)
FIRST_REF = "First, look straight ahead and put both hands down, out of view."
BREAK = "Short break. Hand tracking is back on."
STOPPED_DONE = "Stopped. Your finished takes are kept. Hand tracking is back on."   # C9: "Short break" sounded like more
PAUSED = "Paused, because no hands were seen. Hand tracking is back on."
# Walkthrough (Dec 20): say where it is, that nothing leaves without an OK, and that it can still be deleted.
ALL_DONE = ("All done. Thank you! Your recording stays on this headset. Nothing is sent without your OK, and you "
            "can still delete any of it.")
DELETED = "Your recording was deleted."

NUMBERS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
           "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty")
TENS = {20: "twenty", 30: "thirty"}


def number_word(n):
    if n < len(NUMBERS):
        return NUMBERS[n]
    t = n // 10 * 10
    return TENS[t] + ("" if n == t else "-" + NUMBERS[n - t]) if t in TENS else str(n)


# Between groups of a run of several (walkthrough, Dec 20: nobody knew how long it still takes). "Round", because
# "part" already counts the pieces of one take on the card. Spoken lines are rendered ahead, so the numbers are
# capped: rounds up to ROUNDS_MAX, minutes up to MINUTES_MAX, then "more than half an hour".
ROUNDS_MAX, MINUTES_MAX = 12, 30
MORE_THAN_HALF_HOUR = "More than half an hour left."


def round_line(k, n):
    return f"Round {number_word(k)} of {number_word(n)}." if 2 <= n <= ROUNDS_MAX and 1 <= k <= n else None


def minutes_line(m):
    m = max(1, int(round(m)))
    if m > MINUTES_MAX:
        return MORE_THAN_HALF_HOUR
    return "About one minute left." if m == 1 else f"About {number_word(m)} minutes left."


def progress_lines():
    return (tuple(round_line(k, n) for n in range(2, ROUNDS_MAX + 1) for k in range(1, n + 1))
            + tuple(minutes_line(m) for m in range(1, MINUTES_MAX + 2)))


def group_intro(key, title, shots, sweep=False, plain=False):
    """Spoken before a group; the card shows the same. plain (test set, Dec 20 script review): no group number, no
    "takes": "Free play. Three parts." """
    if plain:
        n = NUMBERS[shots].capitalize() if shots < len(NUMBERS) else str(shots)
        return f"{title}. {n} part{'' if shots == 1 else 's'}."
    n = number_word(int(key)) if key.isdigit() else key
    how = ("Follow the voice and the card." if sweep     # small groups (Dec 16): the brief explains the rest once
           else "For each one, copy the pose on the card, in front of your chest, and hold still.")
    word = ("take" if sweep else "shot") + ("" if shots == 1 else "s")
    return f"Group {n}: {title.lower()}. {shots} {word}. {how}"


def unit(key, posture, n):
    """"take(s)" for groups the voice walks through, "shot(s)" for hold-still groups: the same word on the menu tile,
    in the group's intro and on the card."""
    import record_shots as rs
    word = "take" if group_is_sweep(rs.group_ids(key, posture=posture)) else "shot"
    return word if n == 1 else word + "s"


def group_is_sweep(ids):
    import record_shots as rs
    return any(rs.is_sweep(s) or s.get("extra", {}).get("no_hands") or s.get("extra", {}).get("free")   # also "takes"
               for s in rs.SHOTS if s["id"] in ids or s.get("extra", {}).get("take") in ids)


def group_intros():
    import record_shots as rs
    return tuple(group_intro(k, t, len(rs.group_takes(k, pos)), group_is_sweep(rs.group_ids(k, posture=pos)), plain)
                 for k, t, ids in rs.GROUPS for pos in ("sitting", "standing") for plain in (False, True))


NOTHING = "Nothing was recorded this time. Hand tracking is back on."
STILL_THERE = ("The headset thinks nobody is wearing it. If you are still here, move your head a little, or open "
               "the menu for a moment.")
TAKEN_OFF = "The headset was taken off, so the recording stops here. What was recorded is kept."
# Dec 17 (headwatch.py): SteamVR's head tracking broke mid-run; only a SteamVR restart brings it back.
HEAD_RESTART = "Head tracking is not working right now. Please restart SteamVR before you record again."
NEEDS_SIT = "This group needs you to sit down."
NEEDS_STAND = "This group needs you to stand up."
# Dec 20 (Trolli): his stepdad had no "first time? try it once without recording". Offered before the first
# real take of a person who has never recorded (or is new to VR in the test set); the takes run exactly as for
# real, nothing is saved.
PRACTICE_ASK = "First time? Try a short practice run first. Nothing is recorded."
PRACTICE_START = "This is a practice run. Nothing is recorded. Just do what the voice says."
PRACTICE_DONE = "Practice done. Tap Start recording when you are ready, or practice once more."
ALL = (*START_LINES, NO_POINTING, PRACTICE_ASK, PRACTICE_START, PRACTICE_DONE, HEIGHT_ASK, NEEDS_SIT, NEEDS_STAND, STOPPED_EARLY, CONSENT, WELCOME, CONSENT_ASK, GROUPS_ASK, GROUPS_ASK_MISSING, GROUPS_ASK_TEST, *FIRST_START_LINES, START, FIRST_REF, BREAK, STOPPED_DONE, PAUSED, ALL_DONE, DELETED, NOTHING,
       STILL_THERE, TAKEN_OFF, HEAD_RESTART)


def all_sentences():
    return ALL + group_intros() + progress_lines()
