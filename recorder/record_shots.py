#!/usr/bin/env python3
"""One shot at a time: labelled camera clips for training, by lighting condition and hand position.

Each shot: the instruction is spoken, nothing is recorded until "go", then a spoken 3-2-1, the clip, an automatic check
(cameras complete, light as at the start, a hand where one is expected, the expected side), and the shot waits for
"keep" or "retake". Lighting changes happen between sessions: one session = one lighting condition.

    python3 record_shots.py sheet                         the shot sheet as a Markdown table
    python3 record_shots.py run --light C [--set first]   record (stops the tracker, starts it again at the end)
    python3 record_shots.py send go|keep|retake|skip|say|status|quit [--session DIR]
                                                          steer a running session from another shell (e.g. over SSH)
    python3 record_shots.py run --light C --group 1 --auto --guest --person p3 --place room2
                                                          hands-free, one shot group, guest capture (the app's way:
                                                          recorder/handrec runs exactly this per group)
In the terminal of `run`: Enter = go / keep, r = retake, s = skip, q = quit.
Output: ~/hand-shots/<time>_<light>/ with manifest.json (record_poses.py layout, so bench/fht_replay reads it),
one folder per shot, preview/<shot>.png (all cameras, quarter size) for a human check, status.json.
Needs record_poses.py next to this file. Env as record_poses.py (FHT_CAMTAP_SOCK, FHT_NO_SYSTEMCTL, FHT_VOICE_DIR).
"""
import argparse, csv, json, os, queue, re, shutil, signal, struct, subprocess, sys, threading, time, zlib
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import record_poses as rp  # noqa: E402
import headwatch  # noqa: E402
import findcheck  # noqa: E402
import lang  # noqa: E402

VERSION = "0.12"
IR_LED = "/sys/class/leds/mp3317-scene-illum-ir/brightness"
GX, GY = 16, 12
MIN_HAND = 0.04    # the two side-template shots (r_palm, l_palm)
MIN_SMALL = 0.02   # every other hand shot: a fist with the thumb up measured 2.5-3.6% on the Frame

# --------------------------------------------------------------------------
# The shot sheet: edit here. Rows = lighting, columns = positions; every cell is recorded once per session.
# --------------------------------------------------------------------------
LIGHTS = {
    "A": ("Natural light only", "ir_off"),     # daylight in (cloudy too), lamps off: the app's two light questions
    "B": ("Daylight, back to the window", "ir_off"),
    "C": ("Artificial light only", "ir_off"),
    "D": ("Lights off, headset infrared on", "ir_on"),
    "E": ("Dim, one lamp only", "ir_off"),
    "S": ("Natural and artificial light", "ir_off"),
}
OWN = "{side} half of your view"
# (key, column title, seconds, palm label, instruction after "<Side> hand, ", side check possible, extra labels)
ONE_HAND = [
    ("palm", "Open, palm to you", 5, "cameras", OWN + ". Open hand, palm facing you.", True, {}),
    ("back", "Open, back to you", 5, "away", OWN + ". Open hand, back of the hand facing you.", True, {}),
    ("fist_back", "Fist, back to you", 5, "away", OWN + ". Fist, back of the hand facing you.", True, {"fingers_up": ""}),
    ("pinch", "Pinch, palm to you", 5, "cameras", OWN + ". Palm facing you, pinch thumb and index, other fingers up.", True,
     {"fingers_up": "middle,ring,pinky"}),
    ("middle", "Only middle finger", 5, "cameras", OWN + ". Palm facing you, only the middle finger up.", True, {"fingers_up": "middle"}),
    ("two", "Two fingers up", 5, "cameras", OWN + ". Palm facing you, peace sign.", True,
     {"fingers_up": "index,middle"}),
    ("three", "Three fingers up", 5, "cameras", OWN + ". Palm facing you, index, middle and ring finger up.", True,
     {"fingers_up": "index,middle,ring"}),
    ("thumb_up", "Thumb up", 5, "sideways", OWN + ". Thumbs up.", True, {"fingers_up": "thumb"}),
    ("half", "All half bent", 5, "cameras", OWN + ". Palm facing you, fingers half bent, like holding a ball.", True,
     {"fingers_half": "thumb,index,middle,ring,pinky"}),
    ("hook", "Index half bent", 5, "cameras", OWN + ". Palm facing you, fist, index finger half bent like a hook.", True,
     {"fingers_half": "index"}),
    ("relaxed", "Relaxed hand", 5, "away", OWN + ". Back of the hand facing you, relaxed, fingers loose.", True,
     {"fingers_half": "relaxed"}),
    ("tips_away", "Fingertips away", 5, "sideways", OWN + ". Open hand, fingertips pointing away from you.", True,
     {"fingertips": "away"}),
    ("point", "Point ahead", 5, "sideways", "arm stretched out, point straight ahead.", False,
     {"fingertips": "away", "fingers_up": "index", "distance": "far"}),
    ("center", "In front of nose", 5, "cameras", "centre of your view, close to your face. Open hand, palm facing you.", False, {"where": "center"}),
    ("far", "Arm stretched", 5, "cameras", "arm fully stretched. Open hand, palm facing you.", False, {"distance": "far"}),
    ("turn", "Turn over slowly", 8, "turning", OWN + ". Open hand, slowly turn it over and back.", False,
     {"motion": "turn_over"}),
    # Added Dec 14 (user's ask): a hand on the other side, and the two gestures that matter for menus.
    ("cross", "On the other side", 5, "cameras", "{other} half of your view. Open hand, palm facing you.", False,
     {"where": "other_half"}),
    ("cross_back", "Other side, back", 5, "away", "{other} half of your view. Open hand, back of the hand facing you.", False,
     {"where": "other_half"}),
    ("pinch_back", "Pinch, back to you", 5, "away", OWN + ". Back of the hand facing you, pinch thumb and index.", True,
     {"fingers_up": "middle,ring,pinky"}),
    ("fist_face", "Fist at the face", 5, "away", "centre of your view, close to your face. Fist, back of the hand facing you.",
     False, {"where": "center", "fingers_up": ""}),
]
TWO_HANDS = [
    ("both_palms", "Both, palms", 6, {"left": "cameras", "right": "cameras"},
     "Both hands, side by side, palms facing you."),
    ("both_backs", "Both, backs", 6, {"left": "away", "right": "away"},
     "Both hands, side by side, backs facing you."),
    ("both_mixed", "Left palm, right back", 6, {"left": "cameras", "right": "away"},
     "Both hands. Left palm facing you, right back facing you."),
    ("both_wide", "Both, wide apart", 6, {"left": "cameras", "right": "cameras"},
     "Both hands, wide apart, palms facing you."),
    # Hands close together, crossed or touching (user's ask, Dec 14): the hardest cases for telling left from right.
    ("both_crossed", "Crossed, palms", 6, {"left": "cameras", "right": "cameras"},
     "Both hands, arms crossed, palms facing you.", {"crossed": True}),
    ("both_crossed_backs", "Crossed, backs", 6, {"left": "away", "right": "away"},
     "Both hands, arms crossed, backs facing you.", {"crossed": True}),
    ("both_overlap", "One in front", 6, {"left": "cameras", "right": "cameras"},
     "Both hands, palms facing you, right hand in front of the left.", {"overlap": "right_in_front"}),
    ("both_pray", "Palms together", 6, {"left": "sideways", "right": "sideways"},
     "Both hands, palms pressed together, fingertips up, like praying.", {"touching": "palms"}),
    ("both_folded", "Fingers interlocked", 6, {"left": "sideways", "right": "sideways"},
     "Both hands folded, fingers interlocked, thumbs toward you.", {"touching": "interlocked"}),
    ("both_fists", "Both fists", 6, {"left": "away", "right": "away"},
     "Both hands, fists side by side, touching, backs facing you.", {"touching": "fists", "fingers_up": ""}),
    ("both_tap_left", "Right finger on left palm", 6, {"left": "cameras", "right": "away"},
     "Left palm facing you, right index finger touching it.", {"touching": "right_index_on_left_palm"}),
    ("both_tap_right", "Left finger on right palm", 6, {"left": "away", "right": "cameras"},
     "Right palm facing you, left index finger touching it.", {"touching": "left_index_on_right_palm"}),
    ("both_cross_move", "Cross and uncross", 8, {"left": "cameras", "right": "cameras"},
     "Both hands, palms facing you, slowly cross them and uncross them.", {"motion": "cross"}),
    ("both_cover_left", "Right hand covers left", 6, {"left": "cameras", "right": "away"},
     "Left palm facing you, right hand flat on top of it, back facing you.", {"overlap": "right_covers_left"}),
    ("both_cover_right", "Left hand covers right", 6, {"left": "away", "right": "cameras"},
     "Right palm facing you, left hand flat on top of it, back facing you.", {"overlap": "left_covers_right"}),
    ("both_away_palms_in", "Pointing away, palms in", 6, {"left": "sideways", "right": "sideways"},
     "Both hands pointing away from you, palms facing each other.", {"fingertips": "away", "facing": "palms_in"}),
    ("both_away_backs_in", "Pointing away, backs in", 6, {"left": "sideways", "right": "sideways"},
     "Both hands pointing away from you, backs facing each other.", {"fingertips": "away", "facing": "backs_in"}),
    ("both_fists_face", "Both fists at the face", 6, {"left": "away", "right": "away"},
     "Both fists close to your face, backs of the hands facing you.", {"where": "center", "fingers_up": ""}),
    ("both_clap", "Slow clap", 8, {"left": "sideways", "right": "sideways"},
     "Both hands, palms facing each other, clap slowly.", {"motion": "clap", "touching": "palms"}),
]
# Sweeps (user, Dec 15; final protocol from the training thread, /mnt/project-files/hand-tests/sweeps/PROTOCOL.md):
# one longer clip, the intro is spoken before it, then a beep and short cue words at fixed times; the hands keep
# moving slowly between cues, the head stays still. General coverage records both hands at once, each on its own side,
# and starts with only the "first" hand in view (the other hidden behind the back) so training knows which is which
# until the hands first touch (finder.py reads extra.first). A hand on the other side and crossed hands get their own
# takes: without them the model reads left or right from the picture half.

# Staged sweeps (user's script, Dec 15 20:16 CET): both hands start behind the back; one hand comes in at half arm's
# length and holds; a countdown; the other hand joins at the same height and distance and holds; a countdown; then one
# move per instruction, each said in full and given time; a final hold. Every step waits until its sentence has been
# said, so nothing is rushed; the manifest keeps the real time of every instruction (extra.cues).
# User (Dec 15 21:09): "fingertips at the edge" fails at the bottom edge (fingers point up): say "hands at the edge".
# User (Dec 16 00:02 CET, B3): far too much text, comma chains; short sentences with full stops, card = voice.
TRIANGLE = ("Both hands up. Top edge.",
            "Apart. Left and right edges.",
            "Down. Bottom edge.",
            "Back to the center.")
# The default path (Trolli, Dec 16): a square over the whole view, then the lap (bottom centre) and straight up.
SQUARE = ("Both hands up. Top edge.",
          "Apart. Side edges.",
          "Down the sides. Bottom edge.",
          "Down onto your thighs. Keep looking ahead.",        # Alex: "lap" read as between the legs
          "Straight up. Back to the center.")
# Standing (Trolli, Dec 16): no lap, so the bottom centre is in front of the hips.
SQUARE_STANDING = SQUARE[:3] + ("Down in front of your hips.",) + SQUARE[4:]   # short: parts stay under 60 s
TRIANGLE_AGAIN = TRIANGLE


# A take's moves come in PIECES (user, Dec 15 21:45 CET): each piece is its own file. Between pieces the recording
# stops for a moment while the hands stay where they are ("Hold still"), then the next piece starts, e.g. palms near,
# then palms far. Smaller files, a pause in the writing, and training data split by distance.
LAP_STOP = ("Down into your lap.", "Back to the center.")   # Trolli, Dec 16: hands are in the lap most of the time


def edge_moves(stretch="Stretch your arms out, almost straight. Same hand shape.", square=SQUARE):
    """Near (with a stop in the lap), then stretched arms (user, Dec 15 20:41 and 21:45; lap Dec 16)."""
    return (square, (stretch,) + square)       # the second part: the same square with the arms out


EDGE_MOVES = edge_moves()
# Stretched fists cannot tilt up: they face forward, as in a punch (user, Dec 15 21:09).
FIST_MOVES = edge_moves("Stretch your arms out. Fists forward.")
STAND_MOVES = edge_moves(square=SQUARE_STANDING)
# Pinch along the square, close only: a pinch at stretched arms is too small to see.
PINCH_MOVES = (SQUARE,)
# Top and near (focus group, Dec 16): above the top edge and into the top corners (owner: the upper cameras see
# them), then the square's top and bottom edges close to the face. Arms up is tiring: a rest between the parts.
TOP_NEAR_MOVES = (("Both hands up. Above the top edge.",
                   "Out to the top corners.",
                   "Back to the center."),
                  ("Both hands close to your face. Don't touch the headset.",
                   "Up to the top edge. Still close.",
                   "Down to the bottom edge. Still close.",
                   "Back to the center. About a forearm away."))
# Quick session (user, Dec 15 21:17): one triangle near, then stretched out and back. About a minute a take.
QUICK_MOVES = EDGE_MOVES
SHAPE_MOVES = (("Make a fist. Backs facing you.",
                "Open your hands. Tap thumb and index finger together.",
                "Point up with both index fingers."),
               ("Show both middle fingers.",
                "Thumbs up.",
                "Open your hands. Palms facing you."))
SKIP_HINT = "Know this already? Say next to skip it."    # said first (Trolli, Dec 17: same every run)
BRIEF_MAIN = ("Just listen for now, with your hands down. Every take starts with your hands behind your back. "
              "Keep elbows bent, hands about a forearm away, until I say stretch. "
              "The cameras see more than you do, also your lap. Keep each hand shape until I name a new one. "
              "A high beep starts each move, two low beeps mean done.")   # no "next": it is a command (Dec 17)
ANYTIME_HINT = "Say pause to rest, or stop to end, at any time."
# Said as short lines, one after the other (training thread's script review, Dec 20: a 68-word block is too much for
# a first-timer; at most ~20 words a line). The card still shows BRIEF whole.
BRIEF_LINES = ("Just listen for now, with your hands down. Every take starts with your hands behind your back.",
               "Keep elbows bent, hands about a forearm away, until I say stretch.",
               "The cameras see more than you do, also your lap. Keep each hand shape until I name a new one.",
               "A high beep starts each move, two low beeps mean done.")
BRIEF = BRIEF_MAIN + " " + ANYTIME_HINT     # the card; said as two lines, so "stop" counts during the first one
STOPPED_EARLY = "Okay, stopped. Nothing was recorded."
STOPPED_KEPT = "Okay, stopped. Your finished takes are kept."
# The first "stop" after the start asks first (Alex, Dec 16: panicked in the lap take, said stop, and thought the
# whole run was gone). The take that was running is dropped either way; finished takes are always kept.
STOP_ASK = "I stopped this take. Your finished takes are kept. Say stop again to end, or yes to go on."
# A short practice after the brief, nothing recorded (Alex's first run, Dec 16: unsure when to lift the hands, and
# started with the arms stretched). (line, dots) with the dots as in step_targets.
# Dots at y 0.72 = chest height (Trolli, Dec 18: "chest height" showed at eye height with y 0.5).
PRACTICE = (("Let's practise once. Nothing is recorded.", {}),
            # palm, fingers, height and distance named (fresh-reader check, Dec 17: practice gave none of them)
            ("Right hand in, at chest height. Palm facing you, fingers up.", {"right": [0.67, 0.72]}),
            ("Elbow bent, about a forearm away.", {"right": [0.67, 0.72]}),     # split: 26 words in German (Dec 20)
            ("Left hand in, palm facing you. Same height, same distance.", {"left": [0.33, 0.72], "right": [0.67, 0.72]}),
            ("Now stretch your arms out in front, almost straight. Palms still facing you.",
             {"left": [0.33, 0.72, 0.6], "right": [0.67, 0.72, 0.6]}),
            ("Elbows bent again, a forearm away. That is the normal distance.",
             {"left": [0.33, 0.72], "right": [0.67, 0.72]}),
            ("Good. Hands behind your back. Now we record.", {}))
# User (Dec 15 20:39-20:41): "relaxed" and "to the sides" were unclear (read as beside the head), and the loose-hand
# takes were too long. Short, simple moves; "outside your view" only where the hands really leave it.
BEYOND_MOVES = (("Reach forward. Arms almost straight. Palms down.",
                 "Bring them back. Elbows bent, about a forearm away."),
                ("Move both hands out to the sides. Just outside your view.",
                 "Back in. To the center."))
USE_MOVES = (("Point forward with both index fingers.",
              "Open your hands. Pinch thumb and index finger. Let go."),
             ("Turn your hands over. Palms up.",
              "Turn them back. Palms down."))


def cross_one_moves(hand):
    """The square on the other side (Trolli, Dec 16): across, up, down that side, into the lap, up to the center."""
    other = "left" if hand == "right" else "right"
    across = f"Move your {hand} hand across. To the {other} edge of your view."
    square = (across,
              "Up to the top edge, same side.",
              "Down the same side. Bottom edge.",
              f"Down onto your {other} thigh. Keep looking ahead.",
              "Straight up. Back to the center.")
    return (square,)    # one part: the close-to-the-face repeat went (shorter groups, Trolli Dec 16)


def crossed_moves(first):
    """Crossing at chest height only: crossed arms raised to the top edge were hard (Trolli, B3)."""
    # Trolli (B7): crossed arms can't swap which hand is on top in place. Uncross first, then cross the other way.
    # Arms further out + crossing is tiring (Trolli, Dec 16): one crossing per part out there, a rest between parts.
    a, b = first.capitalize(), ("left" if first == "right" else "right").capitalize()
    return ((f"Cross your hands. {a} hand higher. Don't touch.",
             "Uncross. Each hand to its own side.",
             f"Cross again. {b} hand higher.",
             "Uncross. Each hand to its own side."),
            ("Stretch your arms a bit further out.",       # two parts (shorter groups, Trolli Dec 16): near in
             f"Cross your hands. {a} hand higher.",         # both orders, then one crossing further out (the other
             "Uncross. Each hand to its own side."))       # order comes from the other crossing take / person)


# Lap and low (Trolli, Dec 16: "that is where the hands are 90% of the time"; protocol in sweeps/PROTOCOL.md).
# Sitting, eyes straight ahead: the hands are below the view. First hand alone for a moment, as everywhere.
LOW_STARTS = {     # where: (first hand's line, other hand's line)
    "lap": ("{A} hand flat on your {a} thigh. Hold still.", "{B} hand flat on your {b} thigh."),   # flat = palm down
    # Trolli, Dec 17: "in front of your belly" put the hands too close; a keyboard is belly height, half an arm out
    "belly": ("{A} hand at belly height, half an arm in front of you. Palm down. Hold still.",
              "{B} hand beside it, a hand-width apart. Same height, palm down."),
    "hang": ("Let your {a} arm hang at your side. Hold still.", "Now your {b} arm too."),
}
# One place word for the lap: thighs (Alex, Dec 16: "knees" and "lap" sent his hands to different spots, and
# "tap twice" could mean tapping the knees). Fingers are named in every tap.
# Every step names palm, place and how far (Trolli, Dec 17: "towards your hips" read as beside the hips, and it was
# unclear which hand shape carried over). Nothing relies on "same as before".
LAP_REST_MOVES = (("Palms down. Slide both hands forward on your thighs, away from your body.",
                   "Palms down. Slide them back on your thighs, close to your body.",
                   "Hands stay on your thighs. Turn both palms up."),
                  ("Hands stay on your thighs. Turn both palms down.",
                   "Palms down. Both hands to your inner thighs.",
                   "Palms down. Back to the outside of your thighs."),)
# One part (Trolli, Dec 16 18:09: shorter groups): taps, palms up, fists.
LAP_PINCH_MOVES = (("Right hand, tap thumb and index finger.",       # palms down from the start line
                    "Left hand, tap thumb and index finger.",
                    "Both hands tap thumb and index finger.",
                    "Palms up. Keep tapping.",
                    "Palms down on your thighs. Make fists."),)
LOW_USE_MOVES = (("Same height, palms down. Type in the air.",
                  "Same height, palms down. Point index fingers forward, others curled.",
                  "Same height, palms down. Both hands tap thumb and index finger."),
                 ("Palms down. Raise both hands slowly into your view.",
                  "Palms down. Lower both slowly to belly height.",
                  "Rest both hands flat on your thighs, palms down."),)
HANG_MOVES = (("Swing your arms, forward and back.",
               "Arms still hanging. Tap thumb and index finger.",
               "Elbows bent. Belly height, half an arm out, palms down.",
               "Let them hang, palms to your legs."),)       # pointing is in Hands in lap (parts stay under 60 s)


# "Hands up", as when the police say so (Trolli, Dec 16): above the head and out to the sides, where only the upper
# cameras see the hands. Arms up is tiring: a rest between the parts.
HANDS_UP_MOVES = (("Both hands up above your head, palms forward.",       # palms named (Dec 17 reader check)
                   "Wider. Out to the sides, still above your head.",
                   "Back together, above your head."),
                  ("Both hands up above your head, palms forward.",
                   "Palms forward. Slowly down to shoulder height, out to the sides.",
                   "Arms down. Let them hang beside your hips."))


# Hands over the head, palms facing you (Trolli, Dec 17): only the upper cameras see them there, and nothing of it was
# recorded yet. Short, one part, in every quick session (group 1), sitting or standing.
OVERHEAD_MOVES = (("Both hands up. Above your head.",
                   "Out to the sides. Still above your head.",
                   "Back together, above your head.",
                   "Lower your hands to the top edge of your view."),)

# No hands at all, looking around the room (Trolli's list, Dec 17): pictures for the finder to learn "nothing here".
# Lower cameras only (upper = room only). Timed cues, no staged dots: the hands stay behind the back.
LOOK_CUES = ((2.0, "Look slowly to the left."), (9.0, "Now slowly to the right."), (17.0, "Look up at the ceiling."),
             (24.0, "Look down, then at the floor."), (31.0, "Look around the room, slowly."),
             (50.0, "Back to the front. Hold still."))
LOOK_INTRO = "No hands. Keep your hands behind your back. Move only your head. Follow the voice."
LOOK_SHOTS = [(f"none_look_{k}", f"No hands ({k}/3)", 56, {}, None, LOOK_INTRO if k == 1 else f"Same again, part {k} of 3. "
               "Hands stay behind your back.", LOOK_CUES, {"motion": "look_around", "no_hands": True, "upper": False,
                                                 "take": "none_look", "part": k, "parts": 3})
              for k in (1, 2, 3)]

# Benchmark free play (Trolli, Dec 18): natural, unscripted hand use for the frozen test set, never training. No dots,
# no checks that could fail (the light may change on purpose). light_switch = when the helper is asked to switch: the
# real switch follows a second or two later (the frames' brightness shows it). motion: free | fast (known_pose = all
# other takes) for the benchmark split.
FREE_SCRIPT = 2      # free play prompt list (manifest poses[].free_script; sessions before Dec 20 15:00 = 1)
# Dec 20 (Trolli, first test-set run): one hint every 15 s left him not knowing what to do. Now a short, concrete
# prompt about every 7 s (still no ghost hands, no dots: the hands move their own way), and "faster" now and then.
FREE_PLAY_CUES = ((5.0, "Wave to someone in front of you."),
                  (12.0, "Keep waving, and turn your upper body to one side, then back."),
                  (20.0, "Both hands above your head. Wave."),
                  (27.0, "Hands in front of your hips. Tap your fingers, like typing."),
                  (34.0, "Now faster."),
                  (40.0, "Count on your fingers, one to five."),
                  (47.0, "Point at things around you."),
                  (53.0, "Rub your hands together. Almost done."))
FREE_FAST_CUES = ((5.0, "Wave quickly, left and right."),
                  (12.0, "Swipe to the side, like turning pages."),
                  (19.0, "Shake your hands loose."),
                  (26.0, "Push forward, one hand, then the other."),
                  (33.0, "A bit faster, if it feels okay."),
                  (40.0, "Almost done."))
# Dec 20: alone in the room, Trolli switched the light on his own during free play: nobody had said that the voice
# asks for it. The first free play take now says so, the light take says who switches, and the cue fits both.
LIGHTS_OFF_CUE = "Now please switch the light off."
LIGHTS_ON_CUE = "Now please switch the light on again."
FREE_LIGHT_CUES = ((5.0, "Keep moving. Wave, point, or count."), (12.0, "Count on your fingers, one to five."),
                   (20.0, LIGHTS_OFF_CUE),
                   (26.0, "Keep going. Hands in front of you."), (33.0, "Turn your hands over and back."),
                   (40.0, LIGHTS_ON_CUE),
                   (46.0, "Both hands above your head. Wave."), (53.0, "Almost done."))
# Plain words for people new to VR (fresh-reader review, Dec 18): what to do, how long, nothing scary.
FREE_SHOTS = [
    ("free_play", "Free play", 60, {}, None,
     "Free play. For one minute, I'll suggest what to do. Move your hands your own way. "
     "Leave the room light as it is. I'll ask when to switch it.",
     FREE_PLAY_CUES, {"motion": "free_play", "free": True, "test_motion": "free"}),
    ("free_fast", "Faster moves", 45, {}, None,
     "Faster moves. Follow my suggestions, only as fast as feels comfortable.",
     FREE_FAST_CUES, {"motion": "free_fast", "free": True, "test_motion": "fast"}),
    ("free_lights", "Light off and on", 60, {}, None,
     "Now a test with the room light. I'll say when to switch it off, and later on again. "
     "A helper switches it. If you are alone, switch it yourself. It can get dark for a moment.",
     FREE_LIGHT_CUES, {"motion": "free_lights", "free": True, "test_motion": "free",
                       "light_switch": [{"t_s": 20.0, "state": "dark"}, {"t_s": 40.0, "state": "bright"}]}),
]


def lap_lift_moves(hand):
    return (("Palm down. Lift your hand slowly to chest height, half an arm in front of you.",   # one part (Dec 16)
             "Palm down. Higher, to eye level, the middle of your view.",
             f"Slowly back down. Flat on your {hand} thigh, palm down."),)


MOVE_S = 4.0         # time to do a move after its sentence
HOLD_S = 1.5


def staged(first, pose, moves, one_hand=False, where=None, header=True):
    """The recorded part of a staged take. Steps: ("say", text) | ("wait", s) | ("count",) three-two-one, one a
    second | ("beep",). The long explanation (staged_setup) is said BEFORE the recording starts, so the clip holds
    only short cues and the moves: Dec 15 the full sentences inside the clip made takes 2 minutes long."""
    other = "left" if first == "right" else "right"
    low = where if where in LOW_STARTS else None
    where = "center" if one_hand else f"center {first}"
    if not header:          # a later piece: the hands are already up
        st = [("wait", 0.3)]
        for m in flat(moves):
            st += [("say", m), ("wait", MOVE_S), ("beep",)]
        return st + [("say", "Hold still."), ("wait", 1.0)]
    a_in, b_in = LOW_STARTS[low] if low else ("{A} hand in. Elbow bent, about a forearm away. Hold still.",
                                                         "{B} hand in. Same height, same distance.")
    fill = dict(A=first.capitalize(), B=other.capitalize(), a=first, b=other)
    st = [("wait", 1.0), ("beep",), ("say", a_in.format(**fill)),
          ("wait", HOLD_S), ("count",), ("beep",)]
    if not one_hand:
        st += [("say", b_in.format(**fill)), ("wait", 2.0), ("beep",)]
    for m in flat(moves):
        st += [("say", m), ("wait", MOVE_S), ("beep",)]
    return st + [("say", "Hold still."), ("wait", 1.0)]   # then the two low beeps: take done


def staged_setup(first, pose, one_hand=False, where=None):
    """Said before the clip: two short sentences at most (Trolli, B3). The hand shape is in the take's title line."""
    other = "left" if first == "right" else "right"
    look = "Look straight ahead. " if where in LOW_STARTS else ""    # the hands are below the view: don't look down
    if one_hand:
        return f"{look}Only your {first} hand. Your {other} hand stays behind your back."
    return f"{look}{first.capitalize()} hand first, then {other}."


def flat(moves):
    return [x for m in moves for x in ((m,) if isinstance(m, str) else m)]


PIECE_MAX_S = 60.0   # no piece is longer than this (tests): Dec 15 the 2-minute takes overloaded the headset


PARTS = {}   # take id -> ids of its parts (filled by take())
TAKE_ARGS = {}   # take id -> take()'s arguments, to build the standing variants


TIRING = ("stretch", "reach forward", "further out", "arms almost straight", "cross your", "cross again", "cross them",
          "above your head", "above the top edge")


def tiring(moves):
    """Arms out or crossing (Trolli, Dec 16: exhausting for shoulders): a rest with "yes" follows the part."""
    return any(w in m.lower() for m in moves for w in TIRING)


SHAPE_WORDS = re.compile(r"palm|backs? facing|back of|fist|pinch|point|thumb", re.I)


def shape_now(moves, shape):
    """The hand shape named last (its sentences only), said again when a part starts after a rest."""
    for m in moves:
        hit = [x.strip() for x in re.split(r"(?<=\.)\s+", m) if SHAPE_WORDS.search(x)]
        if hit:
            shape = " ".join(hit)
    return shape


LAP_STOPS = ("into your lap", "in front of your hips", "middle of your lap", "down onto your")


def facing(shape):
    """"Palms facing you." from a shape text, or None (fists, pinch... have no plain facing line)."""
    hit = [x.strip() for x in re.split(r"(?<=\.)\s+", shape or "")
           if re.search(r"\b(palms?|backs?)\b.*\bfacing (you|up)\b", x, re.I)]
    return re.sub(r"^Backs of your hands", "Backs", hit[-1]) if hit else None     # short: parts stay under 60 s


def with_lap_shape(ms, shape):
    """Every stop in the lap or at the hips says which way the palms face (Alex, Dec 16: "into your lap" got palms
    down, the natural rest, while the take wanted palms facing him)."""
    out, far, lapped = [], False, False
    for m in ms:
        new = shape_now([m], shape)
        if "same hand shape" not in new.lower():    # "Stretch ... Same hand shape." keeps the shape named before
            shape = new
        low = m.lower()
        if any(k in low for k in ("stretch", "reach forward", "further out", "almost straight")):
            far = True
        if any(k in low for k in LAP_STOPS) and "facing" not in low:
            f = facing(shape)
            if f:   # on the thighs the palms face up; in front of the hips they still face the person
                f = re.sub(r"(still )?facing (you|up).*$", "still facing you." if "hips" in low else "up.", f)
            first, _, rest = m.partition(". ")
            m = f"{first.rstrip('.')}. {f if f else 'Same hand shape.'}" + (f" {rest}" if rest else "")
            # Alex, Dec 16: kept his hands just inside his view, not knowing the cameras see the lap too
            m = m.replace("Keep looking ahead.", "Out of view is fine.")
        elif re.match(r"(cross your hands|cross again|cross them again)\b", low) and "facing" not in low:
            # Alex, Dec 16: unsure in the crossing take whether palms or backs were wanted: say it every time
            f = facing(shape)
            if f:
                f = re.sub(r"(still )?facing (you|up).*$", "facing you.", f)
                first, _, rest = m.partition(". ")
                m = f"{first.rstrip('.')}. {f}" + (f" {rest}" if rest else "")
        elif far and lapped and low.startswith("straight up."):
            # Alex, Dec 16: after the stretched square, "back to the center" with growing dots did not tell him
            # to bend his arms again; say it
            m = "Straight up. Elbows bent again." + m[len("Straight up."):]
            far = False
        lapped = any(k in m.lower() for k in LAP_STOPS)
        out.append(m)
    return out


def take(tid, title, hands, first, intro, pose, moves, extra, one_hand=False, where=None):
    """SWEEPS rows for one staged take, one row per part (ids tid_1, tid_2, ... when cut, else tid)."""
    TAKE_ARGS[tid] = (title, hands, first, intro, pose, moves, extra, one_hand, where)
    pieces = [[m] if isinstance(m, str) else list(m) for m in moves]
    n, rows, rest_before, shape = len(pieces), [], False, shape_now([intro], intro)
    for k, ms in enumerate(pieces, 1):
        pid = tid if n == 1 else f"{tid}_{k}"
        fresh = k == 1 or rest_before     # after a tiring part the hands go down: start again, first hand alone
        ms = with_lap_shape(ms, shape)
        sc = staged(first, pose, ms, one_hand, where, header=fresh)
        setup = staged_setup(first, pose, one_hand, where)
        say = f"{intro} {setup}" if k == 1 else f"Next part. {shape} {setup}" if fresh else ""
        ex = dict(extra, **({"part": k, "parts": n, "take": tid} if n > 1 else {}))
        if not fresh:   # hands already up: training carries each hand's side over from the piece before
            ex["continues"] = rows[-1][0]
            rows[-1][7]["then_continues"] = True
        ex["rest"] = rest_before = tiring(ms)
        shape = shape_now(ms, shape)
        rows.append((pid, title + (f" ({k}/{n})" if n > 1 else ""), 0, hands,
                     None if one_hand or not fresh else first, say, sc, ex))
    PARTS[tid] = [r[0] for r in rows]
    return rows


CENTER = {"left": (0.33, 0.5), "right": (0.67, 0.5)}


def step_targets(script, first, one_hand=False, start=None):
    """Where the hands should be after each spoken step, as (x, y) in the view (0..1, outside = beyond): the card
    draws them as dots, like the eye calibration. A hand that is not listed is hidden behind the back.
    A third number is the distance as dot size (Trolli, B7): bigger = closer to the face, smaller = arms out;
    left out at the normal half arm's length (1.0)."""
    other = "left" if first == "right" else "right"
    pos, out = {k: tuple(v)[:2] for k, v in (start or {}).items()}, []
    depth = {k: (tuple(v) + (1.0,))[2] for k, v in (start or {}).items()}
    for st in script:
        if st[0] != "say":
            continue
        t = st[1].lower()
        low = next((LOW_Y[k] for k in LOW_Y if k in t), None) if not pos else None
        fy = pos.get(first, (0, 0.5))[1] if pos else 0.5
        if not pos:
            pos = {first: (CENTER[first][0], low) if low else (0.5, 0.5) if one_hand else CENTER[first]}
        elif (t.startswith(other) or t.startswith("now your")) and fy > 0.9 and other not in pos and not one_hand:
            pos = dict(pos, **{other: (CENTER[other][0], fy)})     # the second hand joins low, like the first
        elif t.startswith(other) and " hand in" in t and not one_hand:
            pos = dict(pos, **{other: CENTER[other]})
        elif "top corners" in t:
            pos = {k: (0.06 if k == "left" else 0.94, 0.08) for k in pos}
        elif "bottom corners" in t:
            pos = {k: (0.06 if k == "left" else 0.94, 0.92) for k in pos}
        elif ("into your lap" in t or "in front of your hips" in t) and len(pos) == 2:
            pos = {k: (0.42 if k == "left" else 0.58, LOW_Y["lap"]) for k in pos}     # bottom centre
        elif "out to the sides" in t and "above your head" in t:     # the dots stood still here (ghost review, Dec 17)
            pos = {k: (0.0 if k == "left" else 1.0, -0.08) for k in pos}
        elif "above your head" in t:
            pos = {k: (CENTER[k][0], -0.08) for k in pos}
        elif t.startswith("wider"):
            pos = {k: (0.0 if k == "left" else 1.0, y) for k, (_, y) in pos.items()}
        elif "shoulder height" in t and "out to the sides" in t:      # arms spread wide (Dec 17 hands up line)
            pos = {k: (0.0 if k == "left" else 1.0, 0.3) for k in pos}
        elif "shoulder height" in t:
            pos = {k: (CENTER[k][0], 0.3) for k in pos}
        elif "inner thighs" in t:
            pos = {k: (0.42 if k == "left" else 0.58, LOW_Y["thigh"]) for k in pos}
        elif "middle of your lap" in t:
            pos = {k: (0.5 if one_hand else 0.44 if k == "left" else 0.56, LOW_Y["thigh"]) for k in pos}
        elif re.search(r"\bon(?:to)? your (left|right) thigh", t) and pos and not t.startswith(("left", "right")):
            side = re.search(r"\bon(?:to)? your (left|right) thigh", t).group(1)     # also "Flat on your right thigh" (Dec 17)
            pos = {k: (CENTER[side][0] if one_hand else CENTER[k][0], LOW_Y["thigh"]) for k in pos}
        elif "other thigh" in t:
            pos = {k: (1 - x, LOW_Y["thigh"]) for k, (x, _) in pos.items()}
        elif "chest height" in t:
            pos = {k: (x, 0.72) for k, (x, _) in pos.items()}
        elif "belly height" in t or "lower both" in t:
            pos = {k: (x, LOW_Y["belly"]) for k, (x, _) in pos.items()}
        elif "into your view" in t:
            pos = {k: (x, 0.6) for k, (x, _) in pos.items()}
        elif "hang again" in t or "let them hang" in t or t.startswith("arms hang"):
            pos = {k: (CENTER[k][0], LOW_Y["hang"]) for k in pos}     # beside the hips, wherever the hands were
        elif "thigh" in t or "hips" in t or "down to your lap" in t or "into your lap" in t:
            pos = {k: (0.5 if one_hand else CENTER[k][0], LOW_Y["thigh"]) for k in pos}   # each on its own thigh
        elif "cross your hands" in t or "over to the" in t or "cross again" in t or "cross them again" in t:
            top = other if f"{other} hand higher" in t else first
            low = "left" if top == "right" else "right"
            pos = {top: (CENTER[low][0], 0.42), low: (CENTER[top][0], 0.58)}
        elif "uncross" in t:
            pos = dict(CENTER)
        elif "above the top edge" in t:
            pos = {k: (x, -0.04) for k, (x, _) in pos.items()}
        elif "top edge" in t:
            pos = {k: (x, 0.08) for k, (x, _) in pos.items()}
        elif "bottom edge" in t:
            pos = {k: (x, 0.92) for k, (x, _) in pos.items()}
        elif "lap" in t or "knees" in t:
            pos = {k: (x, 1.06) for k, (x, _) in pos.items()}
        elif "outside your view" in t and len(pos) == 2:
            pos = {"left": (-0.05, 0.5), "right": (1.05, 0.5)}
        elif "outside your view" in t:
            pos = {k: (-0.05 if x < 0.5 else 1.05, y) for k, (x, y) in pos.items()}
        elif "left and right edges" in t or "side edges" in t:
            pos = {k: (0.06 if k == "left" else 0.94, y) for k, (_, y) in pos.items()}
        elif one_hand and "edge of your view" in t:
            pos = {first: (0.94 if other == "right" else 0.06, 0.5)}
        elif "center" in t or "middle" in t or "back in" in t or "bring them back" in t:
            pos = {k: ((0.5, 0.5) if one_hand else CENTER[k]) for k in pos}
        z = NEAR if "close to your face" in t else FAR if ("stretch your arms out" in t or "reach forward" in t or
                                                           "arms almost straight" in t) else \
            FURTHER if "further out" in t else 1.0 if ("half arm's length" in t or "forearm away" in t or "lap" in t or "thigh" in t or "hips" in t
                                     or "elbows bent" in t or "elbow bent" in t) else None
        if z is not None:
            depth = {k: z for k in pos}
        out.append({k: [round(x, 2), round(y, 2)] + ([depth[k]] if depth.get(k, 1.0) != 1.0 else [])
                    for k, (x, y) in pos.items()})
        depth = {k: depth.get(k, 1.0) for k in pos}
    return out


NEAR, FURTHER, FAR = 2.0, 0.75, 0.6     # dot size for close to the face / a bit further out / arms stretched
LOW_Y = {"thigh": 1.06, "lap": 1.06, "belly": 0.98, "hang": 1.08, "arm hang": 1.08}   # below the view (dots on the edge)


def staged_intro(n, what, kind="Sweep"):
    """One short line naming the take and the hand shape, e.g. "Palms facing you." (the look-around before every
    take is gone: keep-awake keeps SteamVR from standby during a run)."""
    return what[0].upper() + what[1:] + "."


def script_texts(script):
    return [x[1] for x in script if x[0] == "say"]


SPEECH_WPS = 2.1     # words a second at Kokoro speed 0.85 (bm_fable)


def real_seconds(script):
    """Expected length with the real speech time (each step waits for its sentence)."""
    return sum(len(x[1].split()) / SPEECH_WPS + 0.4 if x[0] == "say" else 3.2 if x[0] == "count"
               else x[1] if x[0] == "wait" else 0.45 for x in script)


def script_seconds(script, say_s=4.0):
    """Rough length for the disk estimate: each sentence about 4 s, a countdown 3 s."""
    return round(sum(say_s if x[0] == "say" else 3.0 if x[0] == "count" else x[1] if x[0] == "wait" else 0.3
                     for x in script))


BOTH = {"left": "cameras", "right": "cameras"}
BACKS = {"left": "away", "right": "away"}
PALM, BACK = "open, palm facing you", "open, back of the hand facing you"
UP = ", fingers pointing up"
SWEEPS = [  # (id, title, seconds, hands, first, intro (spoken before the clip), clip script, extra); see take()
    *take("quick_palms", "Palms", BOTH, "right", staged_intro(1, "palms facing you"), PALM, QUICK_MOVES,
          {"motion": "sweep_quick"}),
    *take("quick_backs", "Backs", BACKS, "left", staged_intro(2, "backs of your hands facing you"), BACK, QUICK_MOVES,
          {"motion": "sweep_quick"}),
    *take("both_shapes", "Hand shapes", BOTH, "right", staged_intro(2, "hand shapes. Start with palms facing you"), PALM, SHAPE_MOVES,
          {"motion": "sweep_shapes"}),
    *take("both_sweep_palms", "Both palms", BOTH, "right", staged_intro(1, "palms facing you"), PALM, EDGE_MOVES,
          {"motion": "sweep_edges"}),
    *take("both_sweep_backs", "Both backs", BACKS, "left", staged_intro(2, "backs of your hands facing you"), BACK, EDGE_MOVES,
          {"motion": "sweep_edges"}),
    *take("both_sweep_fists", "Both fists", {"left": "sideways", "right": "sideways"}, "right",
          staged_intro(3, "fists. Thumbs towards you"), "making a fist, thumb towards you", FIST_MOVES,
          {"motion": "sweep_edges", "fingers_up": ""}),
    *take("both_sweep_beyond", "Past the edges", {"left": "down", "right": "down"}, "left",
          staged_intro(4, "past the edges. Palms down, fingers forward"), "palm facing down, fingers pointing forward, away from you",
          BEYOND_MOVES, {"motion": "sweep_beyond"}),
    *take("both_sweep_use", "Using the hands", BACKS, "right", staged_intro(5, "using your hands. Palms down, fingers forward"),
          "palm facing down, fingers pointing forward, away from you", USE_MOVES, {"motion": "sweep_use"}),
    *take("r_cross_palm", "Right hand, other side", {"right": "cameras"}, "right",
          staged_intro(1, "right hand, across to the other side. Palm facing you, fingers up"), PALM + UP, cross_one_moves("right"),
          {"motion": "sweep_cross_one", "where": "other_half"}, True, "the center of your view"),
    *take("l_cross_palm", "Left hand, other side", {"left": "cameras"}, "left",
          staged_intro(2, "left hand, across to the other side. Palm facing you, fingers up"), PALM + UP, cross_one_moves("left"),
          {"motion": "sweep_cross_one", "where": "other_half"}, True, "the center of your view"),
    *take("r_cross_back_sweep", "Right back, other side", {"right": "away"}, "right",
          staged_intro(3, "right hand, across to the other side. Back facing you, fingers up"), BACK + UP, cross_one_moves("right"),
          {"motion": "sweep_cross_one", "where": "other_half"}, True, "the center of your view"),
    *take("l_cross_back_sweep", "Left back, other side", {"left": "away"}, "left",
          staged_intro(4, "left hand, across to the other side. Back facing you, fingers up"), BACK + UP, cross_one_moves("left"),
          {"motion": "sweep_cross_one", "where": "other_half"}, True, "the center of your view"),
    *take("both_lap_rest", "Hands in your lap", {"left": "down", "right": "down"}, "right",
          staged_intro(1, "hands in your lap. Palms down"), "resting on the thigh, palm down", LAP_REST_MOVES,
          {"motion": "sweep_lap", "low": True}, False, "lap"),
    *take("both_lap_pinch", "Taps in your lap", {"left": "down", "right": "down"}, "left",
          staged_intro(2, "finger taps in your lap. Palms down"), "resting on the thigh, palm down", LAP_PINCH_MOVES,
          {"motion": "sweep_lap", "low": True}, False, "lap"),
    *take("r_lap_lift", "Right hand up", {"right": "down"}, "right",
          staged_intro(3, "right hand from your lap. Palm down"), "resting on the thigh, palm down",
          lap_lift_moves("right"), {"motion": "sweep_lap", "low": True}, True, "lap"),
    *take("l_lap_lift", "Left hand up", {"left": "down"}, "left",
          staged_intro(4, "left hand from your lap. Palm down"), "resting on the thigh, palm down",
          lap_lift_moves("left"), {"motion": "sweep_lap", "low": True}, True, "lap"),
    *take("both_low_use", "Hands low", {"left": "down", "right": "down"}, "right",
          staged_intro(5, "hands low, like typing on a keyboard. Belly height, half an arm in front of you. Palms down"),
          "belly height, half an arm out, palm down",
          LOW_USE_MOVES, {"motion": "sweep_low", "low": True}, False, "belly"),
    *take("both_hang", "Arms hanging", {"left": "in", "right": "in"}, "right",
          staged_intro(6, "standing, arms hanging. Palms facing your legs"), "arm hanging, palm towards the leg",
          HANG_MOVES, {"motion": "sweep_hang", "low": True, "standing": True}, False, "hang"),
    *take("both_hands_up", "Hands up", BACKS, "right",
          staged_intro(7, "hands up. Backs of your hands facing you"), BACK, HANDS_UP_MOVES,
          {"motion": "sweep_hands_up"}),
    *take("both_overhead", "Over your head", BOTH, "right", staged_intro(11, "hands over your head. Palms facing you"),
          PALM, OVERHEAD_MOVES, {"motion": "sweep_overhead"}),
    *take("stand_palms", "Standing, palms", BOTH, "right", staged_intro(8, "standing. Palms facing you"), PALM,
          STAND_MOVES, {"motion": "sweep_square", "standing": True}),
    *take("both_sweep_pinch", "Pinch", BOTH, "left", staged_intro(9, "pinch. Thumb and index finger together. Palms facing you"),
          "pinching thumb and index finger, palm facing you", PINCH_MOVES, {"motion": "sweep_square", "fingers_up": "middle,ring,pinky"}),
    *take("both_top_near", "Top and close", BOTH, "right", staged_intro(10, "top and close. Palms facing you"), PALM,
          TOP_NEAR_MOVES, {"motion": "sweep_top_near"}),
    *take("both_cross_right_first", "Crossing, right first", BOTH, "right",
          staged_intro(1, "crossing. Palms facing you, fingers up"), PALM + UP, crossed_moves("right"),
          {"motion": "sweep_crossed", "crossed": True}),
    *take("both_cross_left_first", "Crossing, left first", BACKS, "left",
          staged_intro(2, "crossing. Backs facing you, fingers up"), BACK + UP, crossed_moves("left"),
          {"motion": "sweep_crossed", "crossed": True}),
]
# Standing (Trolli, Dec 16 15:11 CET: "if you select standing up, you cannot just put your hands in your lap ...
# I cannot put my hands onto my knees while standing"). Every take that only stops in the lap gets a standing twin
# "<take>_st" with the same path, the lap stop in front of the hips. Takes that live in the lap have no twin: their
# groups are sitting only.
STANDING_LINES = {SQUARE[3]: SQUARE_STANDING[3],
                  "Down onto your left thigh. Keep looking ahead.": "Down in front of your hips.",
                  "Down onto your right thigh. Keep looking ahead.": "Down in front of your hips."}
SITTING_WORDS = re.compile(r"\b(lap|thighs?|knees?|sit|sitting|chair)\b", re.I)


def _standing_moves(moves):
    if isinstance(moves, str):
        return STANDING_LINES.get(moves, moves)
    return tuple(_standing_moves(m) for m in moves)


def _texts_of(x):
    return [x] if isinstance(x, str) else [t for m in x for t in _texts_of(m)]


def standing_twins():
    rows = []
    for tid, (title, hands, first, intro, pose, moves, extra, one_hand, where) in list(TAKE_ARGS.items()):
        if where in LOW_STARTS or not any(t in STANDING_LINES for t in _texts_of(moves)):
            continue
        new = _standing_moves(moves)
        if any(SITTING_WORDS.search(t) for t in _texts_of(new) + [intro]):
            continue        # still a sitting take: no twin
        rows += take(tid + "_st", title, hands, first, intro, pose, new, dict(extra, standing=True), one_hand, where)
    return rows


SWEEPS += standing_twins()
SWEEPS += LOOK_SHOTS
SWEEPS += FREE_SHOTS

# Fast movements (Trolli, Dec 19): the ghost hands loop a move at a steady pace (handrec/moves.py, panel "path") and
# the person follows. Free play showed the finder losing fast hands, and fast moves were never recorded on purpose.
# Each move: a slow loop to learn it (tempo 0.6), then full speed. The card shows no dots and the live hand check
# skips these steps (moving targets).
FASTER = "Faster now."
# Dec 20 (Trolli): right hand waving, then "Now your left hand" and the right one had to guess; and no time to get the
# hands up. A hand the next move doesn't use is told to go down first, with time to do it, and the slow loop is
# longer: it is also the time to get the hands there.
MOVE_LEARN_S, MOVE_FAST_S, MOVE_SWITCH_S = 5.0, 6.0, 2.0
HAND_DOWN = {"right": "Right hand down.", "left": "Left hand down."}


def move_hands(mv):
    """The hands a move uses, from its name (moves.py names end in _right, _left or _both)."""
    end = mv.rsplit("_", 1)[-1]
    return {"left", "right"} if end == "both" else {end}


def move_script(steps):
    """Steps (line, move) -> the staged script and, per spoken line, [move, tempo] or None. Between moves, a hand
    that is not used next is told to go down (the ghost already shows the next move, slowly)."""
    script, moves, prev = [("wait", 1.0), ("beep",)], [], set()
    for line, mv in steps:
        for side in sorted(prev - move_hands(mv), reverse=True):        # right first, as the lines name it
            script += [("say", HAND_DOWN[side]), ("wait", MOVE_SWITCH_S)]
            moves.append([mv, 0.6])
        script += [("say", line), ("wait", MOVE_LEARN_S), ("say", FASTER), ("wait", MOVE_FAST_S)]
        moves += [[mv, 0.6], [mv, 1.0]]
        prev = move_hands(mv)
    script += [("say", "Hands down. Rest your arms for a moment."), ("wait", 1.0)]
    return script, moves + [None]


MOVE_TAKES = [  # (id, title, hands, said before the clip, steps); the moves are the ghost thread's (moves.py)
    ("fast_waves_up", "Waves up high", {"left": "away", "right": "away"}, "Fast moves. Follow the ghost hands.",
     [("Right hand up, top of your view. Wave with the ghost.", "wave_up_right"),
      ("Left hand up, top of your view. Wave.", "wave_up_left"),
      ("Both hands up. Wave.", "wave_up_both")]),
    ("fast_waves_low", "Waves lower", {"left": "away", "right": "away"}, "More fast moves. Follow the ghost hands.",
     [("Both hands at chest height. Wave.", "wave_chest_both"),
      ("Lower. Keep waving.", "wave_low_both")]),
    ("fast_shapes", "Shake, circles, punch", {"left": "sideways", "right": "sideways"},
     "More fast moves. Follow the ghost hands.",
     [("Make fists. Shake them up and down.", "shake_both"),
      ("Open hands. Draw circles.", "circles_both"),
      ("Fists. Punch forward, take turns.", "punch_both")]),
    ("wall_circles", "Circles on a wall", {"left": "away", "right": "away"},
     "Face a wall, about an arm away. Touch it with your fingertips, elbows slightly bent.",
     [("Point with your right index finger. Draw a circle on the wall.", "wall_circle_right"),
      ("Left index finger. Draw a circle on the wall.", "wall_circle_left")]),
    ("wall_shapes", "Shapes on a wall", {"left": "away", "right": "away"},
     "Face the wall again. Fingertips on it, elbows slightly bent.",
     [("Both hands. Draw squares.", "wall_square_both"),
      ("Draw figure eights.", "wall_eight_both")]),
]
for _id, _title, _hands, _intro, _steps in MOVE_TAKES:
    _sc, _mv = move_script(_steps)
    SWEEPS.append((_id, _title, 0, _hands, None, _intro, _sc, {"motion": "sweep_fast_moves", "moves": _mv}))
SWEEP_MIN_SEEN = 0.30   # a sweep passes "hand seen" when one slam camera sees a hand in 30% of its sampled frames


def is_test(args):
    return getattr(args, "purpose", "training") == "test"


def is_sweep(shot):
    return str(shot.get("extra", {}).get("motion", "")).startswith("sweep")


def continues(shot):
    """A later piece of a take: the hands are already up, it starts right after the piece before."""
    return bool(shot.get("extra", {}).get("continues"))


def more_follow(shot):
    """Another part follows at once, hands still up (not after a rest)."""
    return bool(shot.get("extra", {}).get("then_continues"))


def needs_rest(shot):
    return bool(shot.get("extra", {}).get("rest"))


REF = dict(id="ref", text="First, a few seconds with no hands in view.",     # script review Dec 17: "hands down" + "behind your back" were two poses
           hands={}, seconds=3, title="No hands", side_check=False, extra={})
FIRST_SET = ("ref", "r_palm", "l_palm", "r_back", "l_back", "both_palms", "both_backs")
# Groups for the in-headset app (recorder/handrec) and `run --group N`. Groups 1-5 are the short guest set (about 20
# shots, report section "New Year's Eve"); 6-8 hold the rest of the sheet. Every group runs as its own session and
# starts with its own no-hands "ref" shot, which the training needs.
# Old hold groups (Dec 14 sheet): kept for `run --group h1` and older sessions; the app offers GROUPS only.
LEGACY_GROUPS = [
    ("h1", "Open hands", ("r_palm", "l_palm", "r_back", "l_back")),
    ("h2", "Fists, pinches", ("r_fist_back", "l_fist_back", "r_pinch", "l_pinch")),
    ("h3", "Fingers", ("r_two", "l_two", "r_relaxed", "l_relaxed")),
    ("h4", "Near and far", ("r_tips_away", "l_tips_away", "r_center", "l_center", "r_far", "l_far")),
    ("h5", "Both hands", ("both_palms", "both_backs", "both_crossed")),
    ("h6", "More fingers", ("r_middle", "l_middle", "r_three", "l_three", "r_thumb_up", "l_thumb_up", "r_half", "l_half",
                            "r_hook", "l_hook")),
    ("h7", "Other side", ("r_cross", "l_cross", "r_cross_back", "l_cross_back", "r_pinch_back", "l_pinch_back",
                          "r_point", "l_point", "r_fist_face", "l_fist_face", "r_turn", "l_turn")),
    ("h8", "Hands close", ("both_mixed", "both_wide", "both_crossed_backs", "both_overlap", "both_pray", "both_folded",
                           "both_fists", "both_tap_left", "both_tap_right", "both_cross_move", "both_cover_left",
                           "both_cover_right", "both_away_palms_in", "both_away_backs_in", "both_fists_face",
                           "both_clap")),
]
# Groups in three families (Trolli, Dec 16): General = the default sessions (sitting or standing), Focus = where the
# model is weakest (the app marks the current ones from focus.json), Hand shapes. Kept small on purpose: a new person
# or room doing only group 1 beats one person doing everything. Every general take runs the default path: the square
# over the whole view, into the lap (standing: in front of the hips) and straight up (sweeps/PROTOCOL.md, Dec 16).
# Group numbers 2-6 meant other groups before Dec 16; training goes by take ids, not group numbers.
GROUPS = [       # small focused groups, 1-3 min each, picked by family (Trolli, Dec 16 18:10 CET; SMALL-GROUPS.md)
    ("1", "Palms", ("quick_palms", "both_overhead")),
    ("2", "Backs", ("quick_backs",)),
    ("3", "Crossing, taps", ("both_cross_right_first", "both_lap_pinch")),
    ("4", "Arms hang, up", ("both_hang", "both_hands_up")),
    ("5", "Hands in lap", ("both_lap_rest", "both_low_use")),
    ("6", "Lift from lap", ("r_lap_lift", "l_lap_lift")),
    ("7", "Other side", ("r_cross_palm", "l_cross_palm")),
    ("8", "Reverse cross", ("both_cross_left_first",)),
    ("9", "Top and close", ("both_top_near",)),
    ("10", "Past edges", ("both_sweep_beyond",)),
    ("11", "Hands touch", ("both_pray", "both_folded", "both_clap", "both_cover_left", "both_cover_right")),
    ("12", "Fists", ("both_sweep_fists",)),
    ("13", "Fingers", ("both_sweep_pinch", "both_shapes")),
    ("14", "Using hands", ("both_sweep_use",)),
    ("15", "No hands", tuple(x[0] for x in LOOK_SHOTS)),       # general family, shown after group 4 (Trolli's list, Dec 17)
    ("16", "Free play", tuple(x[0] for x in FREE_SHOTS)),      # benchmark rooms only (TEST_ONLY_GROUPS)
    ("17", "Fast moves", ("fast_waves_up", "fast_waves_low", "fast_shapes")),         # ghost hands loop the moves (Trolli, Dec 19)
    ("18", "Draw on a wall", ("wall_circles", "wall_shapes")),                     # standing, facing a wall
]
TEST_ONLY_GROUPS = ("16",)      # free play: only for the frozen test set (test-only rooms), never training data
BENCH_TAG = "bench"             # session name part / room slug prefix the trainer refuses (benchmark contract, Dec 18)
BENCHMARK_VERSION = "v1"
FAMILIES = (("general", "General"), ("focus", "Focus"), ("shapes", "Hand shapes"))   # menu headings, in this order
GROUP_FAMILY = {**{g: "general" for g in ("1", "2", "3", "4", "15", "16")}, **{g: "focus" for g in ("5", "6", "7", "8", "9", "10", "11", "17", "18")},
                **{g: "shapes" for g in ("12", "13", "14")}}
SHORT_SET = ("1", "2", "3")     # the quick session: palms, backs, crossing (with the lap taps when sitting)
GUEST_ROLES = ("slam_left", "slam_right")   # the two lower cameras; the upper ones see the room and people
GUEST_NODES = ("0", "3")                    # their nodes on the Frame, used when the tracker log names no roles
GUEST_FPS = 30                              # one lit frame per group of three (HANDOVER.md, frame timing)
BUSY_PHRASE = ("Another app is using a lot of the headset's power. Please close it, for a smooth recording and a "
               "steady picture.")
CAMERA_LOST = "The cameras paused. Look around a little. I'll wait."     # no "standby": read as a false alarm (B3)
CAMERA_BACK = "The cameras are back. We'll do that take again."
# Dec 17 (CVP hang, headwatch.py): head tracking broke during a run and the run went on for ten more minutes.
HEAD_LOST = "Head tracking stopped working, so I stopped the recording. Your finished takes are saved."
# Live hardware encode (--live-hw, docs/LIVE-HW-ENCODE.md): a take whose video could not be saved is done again,
# and after two such takes the run records raw again (Receiver.live_disabled); the person hears both, once each.
LIVE_FAILED = "That take could not be saved. Once more, please."
LIVE_TO_RAW = "From now on I save the takes the normal way. Just carry on."
PHRASES = (LIVE_FAILED, LIVE_TO_RAW, SKIP_HINT, *BRIEF_LINES, ANYTIME_HINT, STOPPED_EARLY, STOPPED_KEPT, STOP_ASK, "Hands behind your back. Say yes when you're ready.", *(p[0] for p in PRACTICE), "Ready? Say yes.", "Paused. Hands down and rest. We do this part again.",
           "Hands down. Rest your arms for a moment.", "Take your time. Say yes when you're ready.", "Say yes when you're ready. Or say next to skip.", "Stopped. That take was not saved.", BUSY_PHRASE, "3, 2, 1.", "Three.", "Two.", "One.", "Go.", "Check passed.", "Please check this one.", "Kept.", "Again.", "Skipped.",
           "That was the last shot. Thank you.", "Once more, please.", "Look straight ahead. Both hands down, out of view.",
           "Group done.", "Hold still.", CAMERA_LOST, CAMERA_BACK, HEAD_LOST,
           "The cameras did not come back. The recording stops here. What was recorded is kept.",
           "The camera connection was lost. The recording stops here. What was recorded is kept.")
AUTO_PAUSE_S = 4.0   # after the spoken instruction, time to get into position (user rule: no per-shot "ready")
HEAD_READY_S = 6.0       # at most this long reading XRService's log back to its start before the run begins
READY_TIMEOUT_S = 20.0   # --start hand: the countdown starts anyway after this long
READY_SAMPLES = 3        # --start hand: this many still looks in a row (4 a second) start the countdown


def build_shots():
    shots = [REF]
    for key, title, sec, palm, text, side_check, extra in ONE_HAND:
        for side in ("right", "left"):
            shots.append(dict(id=f"{side[0]}_{key}", title=title, seconds=sec, hands={side: palm},
                              text=f"{side.capitalize()} hand, " + text.format(side=side, other="left" if side == "right" else "right"), side_check=side_check,
                              extra=dict(extra)))
    for key, title, sec, hands, text, *extra in TWO_HANDS:
        shots.append(dict(id=key, title=title, seconds=sec, hands=hands, text=text, side_check=False,
                          extra=dict(extra[0]) if extra else {}))
    for key, title, sec, hands, first, text, cues, extra in SWEEPS:
        script = None
        if cues and isinstance(cues[0][0], str):          # a staged script: times come from the recording
            script, sec = cues, script_seconds(cues)
            cues, t = [], 0.0
            for x in script:
                if x[0] == "say":
                    cues.append((round(t, 1), x[1]))
                t += 4.0 if x[0] == "say" else 3.0 if x[0] == "count" else x[1] if x[0] == "wait" else 0.3
        ex = dict(extra, cues=[[t, c] for t, c in cues], **({"first": first} if first else {}))
        prev = ex.get("continues")
        start = next((s["targets"][-1] for s in shots if s["id"] == prev and s.get("targets")), None) if prev else None
        if prev and not script_texts(script):
            start = None
        tg = step_targets(script, first or next(iter(hands)), len(hands) == 1, start) if script else None
        if script and "moves" in ex:        # fast moves: the ghost carries the step, the card shows no dots
            tg = [{} for _ in script_texts(script)]
        if start:
            ex_start = {k: list(v) for k, v in start.items()}
        shots.append(dict(id=key, title=title, seconds=sec, hands=hands, text=text, side_check=False, extra=ex,
                          cues=[dict(t=t, text=c) for t, c in cues],
                          **({"script": script, "targets": tg} if script else {}),
                          **({"start_targets": ex_start} if script and start else {})))
    return shots


SHOTS = build_shots()


def all_phrases():
    return sorted({s["text"] for s in SHOTS} | set(PHRASES) | {c["text"] for s in SHOTS for c in s.get("cues", [])}
                  | {t for s in SHOTS for t in script_texts(s.get("script") or [])})


def sheet_markdown():
    cols = [(t, f"R {s} s, L {s} s") for _, t, s, *_ in ONE_HAND] + [(t, f"{s} s") for _, t, s, *_ in TWO_HANDS]
    cols.append((REF["title"], f"{REF['seconds']} s"))
    total = sum(s["seconds"] for s in SHOTS)
    out = ["| Lighting | " + " | ".join(t for t, _ in cols) + " | Recorded |",
           "| --- |" + " --- |" * (len(cols) + 1)]
    for k, (name, _) in LIGHTS.items():
        out.append(f"| {k}: {name} | " + " | ".join(c for _, c in cols) + f" | {total} s in {len(SHOTS)} shots |")
    return "\n".join(out)


# --------------------------------------------------------------------------
# Image checks (plain Python, no numpy on the headset)
# --------------------------------------------------------------------------
def grid_of(img, w, h, gx=GX, gy=GY, step=8):
    """Mean brightness of a gx x gy grid, from every `step`-th pixel."""
    g = []
    for cy in range(gy):
        y0, y1 = cy * h // gy, (cy + 1) * h // gy
        row = [0] * gx
        n = [0] * gx
        for y in range(y0, y1, step):
            base = y * w
            for cx in range(gx):
                seg = img[base + cx * w // gx:base + (cx + 1) * w // gx:step]
                row[cx] += sum(seg)
                n[cx] += len(seg)
        g += [row[i] / max(n[i], 1) for i in range(gx)]
    return g


def mean(v):
    return sum(v) / len(v) if v else 0.0


def clip_frames(pdir, pairs=4, samples=None):
    """node -> (width, height, [frame bytes]): for a few moments of the clip, the brighter of two consecutive frames
    (the cameras alternate a normal and a very short exposure).
    samples: from a live-encoded take (no raw file): node -> (w, h, [frames kept in memory, spread over the take]).
    A finished live take read later is decoded from its compressed file (compressed.json)."""
    if samples:
        out = {}
        for node, (w, h, fr) in samples.items():
            if fr:
                step = max(1, len(fr) // (2 * pairs))
                out[str(node)] = (w, h, [max(fr[i:i + 2], key=lambda im: sum(im[::997])) for i in range(0, len(fr), 2 * step)][:pairs])
        return out
    if not os.path.exists(os.path.join(pdir, "frames.csv")):
        return {}
    if os.path.exists(os.path.join(pdir, "compressed.json")) and not any(
            f.startswith("cam") and (f.endswith(".raw") or f.endswith(".raw.z")) for f in os.listdir(pdir)):
        return _clip_frames_compressed(pdir, pairs)
    rows = {}
    with open(os.path.join(pdir, "frames.csv")) as f:
        for r in csv.DictReader(f):
            rows.setdefault(r["node"], []).append((int(r["width"]), int(r["height"]), int(r["file_offset"])))
    out = {}
    for node, rs in rows.items():
        raw, z = os.path.join(pdir, f"cam{node}.raw"), os.path.join(pdir, f"cam{node}.raw.z")
        try:  # a raw clip is read frame by frame (cheap on the headset); a packed one has to be unpacked whole
            fh, data = open(raw, "rb"), None
        except OSError:
            fh, data = None, zlib.decompress(open(z, "rb").read())
        frames = []
        for k in range(pairs):
            i = min(len(rs) - 1, (2 * k + 1) * len(rs) // (2 * pairs))
            cand = []
            for j in (i, min(i + 1, len(rs) - 1)):
                w, h, off = rs[j]
                if fh:
                    fh.seek(off)
                    img = fh.read(w * h)
                else:
                    img = data[off:off + w * h]
                if len(img) == w * h:
                    cand.append((sum(img[::997]), img))
            if cand:
                frames.append(max(cand, key=lambda c: c[0])[1])
        if fh:
            fh.close()
        if frames:
            out[node] = (rs[0][0], rs[0][1], frames)
    return out


def _clip_frames_compressed(pdir, pairs):
    """clip_frames for a take that only has compressed files: the sampled frames are decoded in one pass per camera."""
    import subprocess
    info = json.load(open(os.path.join(pdir, "compressed.json")))
    out = {}
    for node, cam in info["cameras"].items():
        n, w, h = cam["frames"], cam["width"], cam["height"]
        idx = sorted({min(n - 1, (2 * k + 1) * n // (2 * pairs) + d) for k in range(pairs) for d in (0, 1)})
        sel = "+".join(f"eq(n\\,{i})" for i in idx)
        vf = f"select={sel},crop={w}:{h}:0:0" + (",setparams=range=pc" if cam.get("y_range") == "as_is" else "") + ",format=gray"
        r = subprocess.run([os.environ.get("FFMPEG", "ffmpeg"), "-v", "error", "-nostdin", "-i", os.path.join(pdir, cam["file"]),
                            "-vf", vf, "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                           capture_output=True, timeout=600)
        imgs = [r.stdout[i:i + w * h] for i in range(0, len(r.stdout) - w * h + 1, w * h)]
        pairs_ = [max(imgs[i:i + 2], key=lambda im: sum(im[::997])) for i in range(0, len(imgs), 2)]
        if pairs_:
            out[node] = (w, h, pairs_)
    return out


def clip_grids(frames):
    """node -> mean grid over the sampled frames."""
    out = {}
    for node, (w, h, imgs) in frames.items():
        gs = [grid_of(i, w, h) for i in imgs]
        out[node] = [mean([g[c] for g in gs]) for c in range(GX * GY)]
    return out


def activity(grids, ref):
    """Cells that differ from the no-hands reference, as one 0/1 vector over all cameras (sorted by node)."""
    v = []
    for node in sorted(ref):
        g, r = grids.get(node), ref[node]
        if g is None:
            v += [0] * len(r)
            continue
        v += [1 if abs(a - b) > max(10.0, 0.18 * b) else 0 for a, b in zip(g, r)]
    return v


def overlap(a, b):
    """Jaccard overlap of two 0/1 vectors."""
    inter = sum(1 for x, y in zip(a, b) if x and y)
    union = sum(1 for x, y in zip(a, b) if x or y)
    return inter / union if union else 0.0


def seen_fraction(frames, ref):
    """node -> share of the sampled frames in which a hand changes at least MIN_SMALL of that camera's picture."""
    out = {}
    if not ref:
        return out
    for node, (w, h, imgs) in frames.items():
        if node in ref and imgs:
            hits = sum(1 for img in imgs if mean(activity({node: grid_of(img, w, h)}, {node: ref[node]})) >= MIN_SMALL)
            out[node] = hits / len(imgs)
    return out


def check_shot(shot, counts, grids, ref, templates, ir, light, expect_cameras=2, seen=None, min_fps=20):
    """[(name, ok, text)]: ok None = information only. `ref` and `templates` may be missing early in a session."""
    res = []
    n = [v for v in counts.values()]
    # The cameras run at different rates (60 and 90 a second seen): each needs 20 a second; with --frames lit15 the
    # recorder keeps 15 a second by design, so it needs 12 (B3 Dec 15: every take "failed" the old fixed 20).
    need = int(min_fps * shot["seconds"])
    ok = len(n) >= expect_cameras and min(n) >= need
    res.append(("cameras", ok, f"{len(n)} cameras, {min(n) if n else 0}-{max(n) if n else 0} frames each (needs {need})"))
    bright = mean([mean(g) for g in grids.values()])
    if ir is not None:
        want_on = LIGHTS[light][1] == "ir_on"
        # Information only: the headset switches its infrared light itself (B3, Dec 15: on at 1279 in lighting C,
        # room lights on). It is stored per take (measured.ir), so the trainer can sort by it; never a failed take.
        res.append(("infrared", None, f"headset infrared light {'on' if ir > 0 else 'off'} ({ir}); "
                    f"lighting {light} usually has it {'on' if want_on else 'off'}"))
    if shot["id"] == "ref" or ref is None or shot.get("extra", {}).get("no_hands") or shot.get("extra", {}).get("free"):
        res.append(("light", None, f"brightness {bright:.0f} of 255"))   # looking around: the picture changes, fine
        return res
    ref_b = mean([mean(g) for g in ref.values()])
    ratio = bright / max(ref_b, 1.0)
    res.append(("light", 0.7 <= ratio <= 1.45, f"brightness {bright:.0f}, {ratio * 100:.0f}% of this session's start"))
    act = activity(grids, ref)
    frac = mean(act)
    # A hand sweeping close to the cameras changes much of the picture by itself: allow more before calling it a moved head.
    if frac > (0.85 if str(shot.get("extra", {}).get("motion", "")).startswith("sweep") else 0.6):
        res.append(("view", False, f"{frac * 100:.0f}% of the picture changed since the no-hands shot: the head moved "
                    "or the light changed. Record the no-hands shot again (command: ref)"))
        return res
    tfrac = [mean(t) for t in templates.values()]
    need = max(0.01, 0.3 * min(tfrac)) if tfrac else 0.01
    if shot["hands"] and seen is not None:
        best = max(seen.values()) if seen else 0.0
        if shot.get("extra", {}).get("low"):    # lap, thighs, arms hanging: small hands at the picture's edge
            res.append(("hand seen", None, f"a hand in {best * 100:.0f}% of one camera's sampled frames "
                        "(low take: information only)"))
        else:
            res.append(("hand seen", best >= SWEEP_MIN_SEEN, f"a hand in {best * 100:.0f}% of one camera's sampled "
                        f"frames (needs {SWEEP_MIN_SEEN * 100:.0f}%)"))
    elif shot["hands"]:
        # A hand held up in view changes at least 4% of the cameras' pictures (first Frame sessions: 6-35%; 2.6% was a
        # hand still on its way up, and as the side template it then failed every right-hand shot after it).
        need = max(need, MIN_HAND if shot["id"] in ("r_palm", "l_palm") else MIN_SMALL)
        res.append(("hand seen", frac >= need, f"{frac * 100:.1f}% of the picture differs from no hands (needs {need * 100:.1f}%)"
                    + ("" if frac >= need else ": hold the hand higher, in front of your chest, before the beep")))
    else:
        res.append(("no hands", frac < need, f"{frac * 100:.1f}% of the picture differs from no hands"))
    if shot["side_check"] and len(shot["hands"]) == 1 and len(templates) == 2:
        side = next(iter(shot["hands"]))
        other = "left" if side == "right" else "right"
        s, o = overlap(act, templates[side]), overlap(act, templates[other])
        res.append(("side", s > o, f"looks like the {side if s > o else other} hand's place "
                    f"(match {s:.2f} {side}, {o:.2f} {other})"))
    return res


def write_png(path, w, h, gray):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\x00" + gray[y * w:(y + 1) * w] for y in range(h))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) +
                chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def write_preview(path, frames, scale=4):
    """All cameras side by side at 1/scale size, from the middle of the clip."""
    tiles = []
    for node in sorted(frames):
        w, h, imgs = frames[node]
        img = imgs[len(imgs) // 2]
        tw, th = len(range(0, w, scale)), len(range(0, h, scale))
        tiles.append((tw, th, [img[y * w:y * w + w:scale] for y in range(0, h, scale)]))
    if not tiles:
        return
    H = max(t[1] for t in tiles)
    rows = []
    for y in range(H):
        rows.append(b"".join(t[2][y] if y < t[1] else bytes(t[0]) for t in tiles))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_png(path, sum(t[0] for t in tiles), H, b"".join(rows))


def write_zoom(path, frames, grids, ref, size=448):
    """Cut-outs of everything that differs from the no-hands shot (the whole arm and hand, never cut off), one per
    camera that shows a difference, scaled to `size`: enough for a person to tell palm from back and count fingers."""
    tiles = []
    for node in sorted(frames):
        w, h, imgs = frames[node]
        if ref is None or node not in ref or node not in grids:
            continue
        cells = [(i % GX, i // GX) for i, (a, b) in enumerate(zip(grids[node], ref[node])) if abs(a - b) > max(10.0, 0.18 * b)]
        if len(cells) < 2:
            continue
        x0, x1 = min(c[0] for c in cells) * w // GX, (max(c[0] for c in cells) + 1) * w // GX
        y0, y1 = min(c[1] for c in cells) * h // GY, (max(c[1] for c in cells) + 1) * h // GY
        side = min(max(x1 - x0, y1 - y0, size // 2) + w // GX, w, h)   # a square with a margin, inside the picture
        x0 = min(max((x0 + x1 - side) // 2, 0), w - side)
        y0 = min(max((y0 + y1 - side) // 2, 0), h - side)
        img = imgs[len(imgs) // 2]
        tile = []
        for ty in range(size):
            row = img[(y0 + ty * side // size) * w + x0:(y0 + ty * side // size) * w + x0 + side]
            tile.append(bytes(row[tx * side // size] for tx in range(size)))
        tiles.append(tile)
    if not tiles:
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write_png(path, size * len(tiles), size, b"".join(b"".join(t[y] for t in tiles) for y in range(size)))
    return True


def previews(args):
    """Writes preview/<shot>_zoom.png for every kept shot of a finished session (needs its ref shot)."""
    sdir = args.session or os.path.expanduser("~/hand-shots/latest")
    man = json.load(open(os.path.join(sdir, "manifest.json")))
    ids = [p["id"] for p in man["poses"]]
    if "ref" not in ids:
        print("this session has no ref shot", file=sys.stderr)
        return 1
    ref = clip_grids(clip_frames(os.path.join(sdir, "ref")))
    for i in ids:
        if i == "ref":
            continue
        fr = clip_frames(os.path.join(sdir, i))
        ok = write_zoom(os.path.join(sdir, "preview", i + "_zoom.png"), fr, clip_grids(fr), ref)
        print(f"{i}: {'written' if ok else 'nothing differs from the no-hands shot'}")
    return 0


def read_ir():
    try:
        return int(open(os.environ.get("FHT_IR_LED", IR_LED)).read().strip())
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------
# Session
# --------------------------------------------------------------------------
def spoken_commands(text):
    """The any-time words a sentence of ours says itself (the microphone hears our speaker). In another language the
    words of what is actually played count ("Sag „stopp“" guards "stop"), named by their English command word, and so
    do the English ones (English fallback audio)."""
    if lang.current() == "en":
        return tuple(w for w in ("stop", "pause", "next") if re.search(r"\b" + w + r"\b", (text or "").lower()))
    # Both texts count: the English WAV plays when voice/<lang> lacks the line (record_poses.voice_file), and a
    # guard word too many only ignores that word while we speak (review B2, Dec 18).
    english = (text or "").lower()
    said = lang.tr(text or "").lower()
    return tuple(w for w in ("stop", "pause", "next")
                 if re.search(r"\b" + w + r"\b", english)
                 or any(c == w and re.search(r"\b" + re.escape(k) + r"\b", said) for k, c in lang.command_words().items()))


class Session:
    def __init__(self, sdir, light, shots, recv, comp, roles, quiet=False, tags=None, expect_cameras=None, group=None):
        self.sdir, self.light, self.shots, self.recv, self.comp, self.roles = sdir, light, shots, recv, comp, roles
        self.i, self.phase, self.done, self.quiet = 0, "ready", 0, quiet
        self.abort = False      # "stop" said at any time (voice commands)
        self.pause_req = False  # "pause" said: cut the take, rest, then redo it after "yes" (Trolli, Dec 16)
        self.stop_req = self.stop_armed = False     # first "stop" asks; a second one ends (Alex, Dec 16)
        self.phase_before_stop = None
        self.skip_intro = False         # "next" during the brief/practice (Trolli, Dec 17)
        self.resting = False    # the card shows "rest your arms" while asking
        self.ref, self.templates, self.last = None, {}, None
        self.kept, self.retakes = [], 0
        self.expect_cameras, self.group, self.attempt, self.no_hand_streak = expect_cameras, group, 0, 0
        self.view_resets = 0
        self.keep_all = False
        self.head = None        # headwatch.HeadWatch: SteamVR's head tracking (run() sets it)
        self.start_mode, self.ready_timeout, self.watch = "timer", READY_TIMEOUT_S, None
        self.cue = None
        self.hint = None
        self.cue_q = queue.Queue()
        threading.Thread(target=self._say_cues, daemon=True).start()
        self.manifest = dict(tool="record_shots.py", version=VERSION, light=light, light_name=LIGHTS[light][0],
                             started=datetime.now().isoformat(timespec="seconds"), cameras={}, poses=[])
        self.manifest.update(tags or {})

    def bench_fields(self, s):
        """Per take, for the benchmark split: posture, motion (known_pose | free | fast) and the light switches."""
        ex = s.get("extra", {})
        out = dict(posture=self.manifest.get("position") or "", motion=ex.get("test_motion", "known_pose"))
        if ex.get("light_switch"):
            out["light_switch"] = [dict(x) for x in ex["light_switch"]]
        if ex.get("free"):      # Dec 20: free play prompts every ~7 s (script 2); before that one hint per 15 s (1)
            out["free_script"] = FREE_SCRIPT
        return out

    def _say_cues(self):
        """Cue words in order, never over each other (a late cue is said late; the manifest has the planned times)."""
        while True:
            t = self.cue_q.get()
            rp.tone(1100, 80)
            rp.speak(t)

    STALL_S = 3.0      # no frame for this long: cameras lost (standby turns them off)
    DARK_CHECKS = 3    # this many black looks in a row (one a second): cameras off

    def head_fault(self):
        """SteamVR's head-tracking fault (headwatch.py) now, or any seen since this run began (a 6 s IMU-only stretch
        that recovered in an unpolled moment still ends the run: the person saw the world freeze), or None. A fault
        ends the run: takes so far are kept."""
        head = getattr(self, "head", None)
        if head is None:
            return None
        return head.fault() or head.tripped_since(getattr(self, "head_t0", 0.0))

    def cams_problem(self):
        """None while the cameras deliver, else why not: "closed", "no frames", "dark", "head tracking". Dec 15: in
        SteamVR standby the cameras stopped and the run went on without a word."""
        if self.head_fault():
            return "head tracking"
        if self.recv.closed.is_set():
            return "closed"
        t = getattr(self.recv, "last_frame_t", None)
        if t is not None and time.monotonic() - t > self.STALL_S:
            return "no frames"
        # No "dark" check any more: it looked at single frames and raised false camera alarms while the cameras
        # streamed (B4, Dec 16). Lost cameras show as "no frames" within 3 s.
        return None


    def wait_cameras(self, limit=60.0, sleep=time.sleep):
        """Says what happened, shows it, and waits for frames to come back. True when they did."""
        self.phase = "camera_lost"
        self.status("Cameras stopped: waiting for them", final=False)
        self.say(CAMERA_LOST)
        t0 = time.time()
        while time.time() - t0 < limit:
            if self.recv.closed.is_set() or self.head_fault():     # head tracking: run() ends the run
                return False
            if not self.cams_problem():
                s = self.shots[self.i] if self.i < len(self.shots) else None
                if s is not None and continues(s):       # hands came down: the rest of that take is skipped
                    while self.i < len(self.shots) and continues(self.shots[self.i]):
                        self.manifest.setdefault("skipped", []).append(dict(id=self.shots[self.i]["id"],
                                                                            why="camera"))
                        self.i += 1
                self.say(CAMERA_BACK)
                return True
            sleep(0.5)
        return False

    def say(self, text):
        print("   " + text, flush=True)
        if not self.quiet:
            self.speak(text)
        else:
            self.silent(text)
            self.read_wait(text)

    def speak(self, text):
        """Our own voice; a voice-command listener ignores words meanwhile (its "Say yes" must not count)."""
        lis = getattr(self, "listener", None)
        guard = spoken_commands(text)      # "Say stop or pause any time.": only those words wait (Dec 17)
        if lang.current() != "en":         # Trolli, Dec 19: the German voice set off "stopp" by itself every time
            guard = tuple(sorted(set(guard) | {"stop", "pause"}))   # (limited Vosk-de grammar); "weiter" still works
        if lis:
            lis.speaking(True, guard=guard)
        try:
            return rp.speak(text)
        finally:
            if lis:
                lis.speaking(False, guard=guard)

    @staticmethod
    def silent(text):
        """A line a quiet run doesn't speak, logged like a spoken one (desk checks read the log, C6)."""
        if (text or "").strip():
            print("say: " + text.strip() + " (quiet)", file=sys.stderr, flush=True)

    def read_wait(self, text):
        """Without voice but with someone reading the card (--read-pace): as long as saying it would take. Dec 15 B2
        ran voiceless and recorded before Trolli could read what to do."""
        if getattr(self, "read_pace", False) and text:
            time.sleep(len(text.split()) / SPEECH_WPS + 0.4)

    def status(self, text, final=True):
        """status.json for `send` and the app. `done` counts answers to commands; `seq` counts every update (the
        countdown and recording phases in between)."""
        self.done += 1 if final else 0
        self.seq = getattr(self, "seq", 0) + 1
        s = self.shots[self.i] if self.i < len(self.shots) else None
        L = self.last if self.phase in ("recorded", "kept", "again") else None
        hint = self.hint if self.phase == "waiting" else None
        key = (self.phase, self.i, self.cue, getattr(self, "step", None))
        if key != getattr(self, "since_key", None):
            self.since_key, self.since = key, time.time()
        st = dict(since=self.since, staged=bool(s and s.get("script")), done=self.done, seq=self.seq, index=self.i + 1, total=len(self.shots), shot=s and s["id"], phase=self.phase,
                  instruction=s and s["text"], title=s and s["title"], seconds=s and s["seconds"],
                  hands=s and s["hands"], group=self.group, cue=self.cue,
                  cues=[c["text"] for c in s.get("cues", [])] if s else [], attempt=self.attempt, kept=len(self.kept),
                  kept_ids=list(self.kept), ok=L and L["ok"],
                  failed=[c[0] for c in L["checks"] if c[1] is False] if L else [], hint=hint, time=time.time(),
                  text=text, step=getattr(self, "step", None),
                  part=s and s.get("extra", {}).get("part"), parts=s and s.get("extra", {}).get("parts"),
                  piece=bool(s and continues(s)), says=len(script_texts(s.get("script") or [])) if s else 0,
                  more=bool(s and more_follow(s)), targets=self.targets_now(s), rest=getattr(self, "resting", False),
                  record_mode=self.record_mode(), **self.move_now(s))
        if self.phase == "practice":    # the card draws the practice's dots; both hands named, so a missing one is
            st.update(shot="practice", title="Practice", instruction=text,      # "behind your back"
                      hands={"left": "practice", "right": "practice"}, targets=getattr(self, "practice_targets", None),
                      staged=False, cues=[])
        tmp = os.path.join(self.sdir, "status.json.tmp")
        with open(tmp, "w") as f:
            json.dump(st, f, indent=1)
        os.replace(tmp, os.path.join(self.sdir, "status.json"))
        self.live_update(st)
        print(text, flush=True)

    def record_mode(self):
        """"live" while takes go to the hardware encoder, "raw" otherwise (also after two failed live takes)."""
        r = self.recv
        return "live" if getattr(r, "live_cfg", None) and not getattr(r, "live_disabled", False) else "raw"

    def live_note(self, after=None):
        """After a take: once the run has switched from live encoding to raw, say so (once) and note it."""
        if getattr(self.recv, "live_disabled", False) and not getattr(self, "live_raw_said", False):
            self.live_raw_said = True
            self.manifest["live_switched_to_raw"] = dict(after=after, at=datetime.now().isoformat(timespec="seconds"))
            rp.write_manifest(self.sdir, self.manifest)
            self.say(LIVE_TO_RAW)

    LIVE_PHASES = ("practice", "asking", "ready", "waiting", "countdown", "recording")

    def live_update(self, st):
        """The live hand check (findcheck.py, Trolli Dec 18): the lower cameras through the finder while dots are
        shown, and small pictures of all four cameras for the app's camera window. Since Dec 19 the app picks the
        cameras from where the head looks now (the dots follow the head; left and right too), so every camera's
        picture is kept fresh (a cheap every-k-th-pixel copy, 3 a second). Info only; it never changes what is
        recorded."""
        live = getattr(self, "live", None)
        if live is None:
            return
        tg = st.get("targets") or {}
        up = st.get("phase") in self.LIVE_PHASES and not getattr(self, "resting", False)
        on = up and bool(tg)
        pics = on or (up and bool(st.get("move")))      # fast moves: no dots to check, but the camera window shows
        live.set(check=on, inset=(list(live.upper) + list(live.lower)) if pics else ())   # where they go (Dec 20)

    def practice(self, pause_s=2.5):
        """The practice after the brief: voice + card dots, nothing recorded; "stop" ends it at once."""
        self.phase = "practice"
        try:
            for line, dots in PRACTICE:
                if self.abort:
                    return False
                if getattr(self, "skip_intro", False):
                    return True
                self.practice_targets = dots
                self.status(line, final=False)
                if not self.quiet:
                    self.speak(line)
                else:
                    self.silent(line)
                end = time.time() + (pause_s if dots else 0.5)
                while time.time() < end and not self.abort and not getattr(self, "skip_intro", False):
                    time.sleep(0.1)
            return not self.abort
        finally:
            self.practice_targets = None

    def move_now(self, s):
        """The fast move the current cue plays: dict(move, move_tempo) for the ghost hands (moves.py), else {}."""
        mv = (s or {}).get("extra", {}).get("moves") if s else None
        if not mv or self.cue is None or self.cue >= len(mv) or not mv[self.cue] or self.phase == "practice":
            return {}
        return dict(move=mv[self.cue][0], move_tempo=mv[self.cue][1])

    def targets_now(self, s):
        """Where the card's dots are: the current cue's, the last one while saving, the hands' place before a later
        piece starts; None = hands behind the back."""
        if not s or not s.get("targets"):
            return None
        if self.cue is not None and self.cue < len(s["targets"]):
            return s["targets"][self.cue]
        if self.phase in ("saving", "recorded", "kept"):
            return s["targets"][-1]
        return s.get("start_targets")

    def announce(self):
        if self.i >= len(self.shots):
            self.phase = "finished"
            print("   That was the last shot.", flush=True)     # "Group done." follows: one closing line (Dec 17)
            return "All shots done."
        s = self.shots[self.i]
        self.phase = "ready"
        self.status(f"{s['id']}: listen", final=False)      # the card shows the text WHILE it is said
        print("\n" + "=" * 70 + f"\n  [{self.i + 1}/{len(self.shots)}] {s['id']}: {s['text']}\n" + "=" * 70, flush=True)
        if not self.quiet and s["text"]:
            self.speak(s["text"])
        elif s["text"]:
            self.silent(s["text"])
            self.read_wait(s["text"])
        return f"Shot {self.i + 1}/{len(self.shots)} {s['id']} ({s['seconds']} s): {s['text']}  -> go when in position"

    ASK = "Hands behind your back. Say yes when you're ready."      # Alex: start from behind the back
    ASK_AGAIN = "Say yes when you're ready. Or say next to skip."
    ASK_TRIES, ASK_WAIT_S = 6, 20.0
    ASK_REST = "Take your time. Say yes when you're ready."

    def cutting(self):
        return self.abort or getattr(self, "pause_req", False) or bool(self.head_fault())

    PAUSED = "Paused. Hands down and rest. We do this part again."
    REST = "Hands down. Rest your arms for a moment."

    def first_piece(self, i):
        while i > 0 and continues(self.shots[i]):
            i -= 1
        return i

    def stop_ask(self):
        """The first "stop": the running take is dropped, then ask: stop again ends, yes goes on."""
        self.pause_req = self.stop_req = False
        self.stop_armed = True
        rp.unmute()
        self.i = self.first_piece(self.i)
        self.manifest.setdefault("voice_commands", []).append(
            dict(shot=self.shots[self.i]["id"], word="stop (asked)", time=round(time.time(), 1)))
        rp.write_manifest(self.sdir, self.manifest)
        self.phase = "stopask"
        self.status(STOP_ASK, final=False)
        self.speak(STOP_ASK)

    def paused(self):
        """After "pause": the cut clip is set aside, and the take starts again from its first part after "yes"."""
        self.pause_req = False
        rp.unmute()
        self.i = self.first_piece(self.i)
        self.manifest.setdefault("voice_commands", []).append(
            dict(shot=self.shots[self.i]["id"], word="pause", time=round(time.time(), 1)))
        rp.write_manifest(self.sdir, self.manifest)
        self.phase = "paused"
        self.status(self.PAUSED, final=False)
        self.speak(self.PAUSED)
        self.resting = True

    def ask_ready(self):
        """Voice start (Trolli, B3): after the instructions, ask and wait for "yes" (or "next", "again", "stop").
        Nobody answering for about two minutes = stop (the person left)."""
        lis = self.listener
        self.phase = "asking"
        self.status(self.ASK, final=False)
        lis.ask()
        try:
            if not (getattr(self, "stop_req", False) or getattr(self, "pause_req", False)):
                self.speak(self.ASK)    # a stop/pause already heard is answered first (C9: a muted ask was logged)
            rest_said = False
            k = 0
            while k < self.ASK_TRIES:       # a "pause" is not a try: only silence counts towards giving up
                end = time.time() + self.ASK_WAIT_S
                w = lis.wait(0.25)
                while w is None and not self.abort and not getattr(self, "pause_req", False) and time.time() < end \
                        and not self.head_fault():
                    w = lis.wait(0.25)
                if self.head_fault():
                    return "head"
                if self.abort:
                    return "stop"
                if getattr(self, "stop_req", False):           # first "stop" while asking: ask before ending
                    self.stop_ask()
                    self.phase = "asking"
                    continue
                if getattr(self, "pause_req", False):          # nothing records now: just more time
                    self.pause_req = False
                    rp.unmute()
                    self.resting = True
                    if not rest_said:       # said once, then quiet (Trolli, Dec 16: it repeated five times)
                        rest_said = True
                        self.status(self.ASK_REST, final=False)
                        self.speak(self.ASK_REST)
                    continue
                if w:
                    print(f"heard: {w}", file=sys.stderr, flush=True)    # into recorder.log
                    self.manifest.setdefault("voice_commands", []).append(
                        dict(shot=self.shots[self.i]["id"], word=w, time=round(time.time(), 1)))
                    if w == "yes":
                        self.stop_armed = False
                    return "go" if w == "yes" else w
                if k + 1 < self.ASK_TRIES:
                    self.status(self.ASK_AGAIN, final=False)
                    self.speak(self.ASK_AGAIN)
                k += 1
            return "stop"
        finally:
            lis.close_ask()

    def cams_for(self, s):
        """Node numbers to keep for this take, or None for all (Trolli, Dec 17): the upper cameras see a hand only from
        about arm's length up, never in the lap, so lap/low takes and no-hands stretches keep the lower ones only."""
        base, lower = getattr(self, "base_nodes", None), getattr(self, "lower_nodes", None)
        ex = s.get("extra", {})
        if base is None and lower and s["id"] != "ref" and (ex.get("low") or ex.get("upper") is False):
            return list(lower)
        return base

    def use_cams(self, s):
        nodes = self.cams_for(s)
        lock = getattr(self.recv, "lock", None)
        if lock is not None and hasattr(self.recv, "keep_nodes"):
            with lock:          # frame rate state stays as it is; only which cameras are written changes
                self.recv.keep_nodes = set(nodes) if nodes is not None else None
        self.take_cams = nodes

    def record(self, auto=False):
        s = self.shots[self.i]
        self.use_cams(s)
        pdir = os.path.join(self.sdir, s["id"])
        shutil.rmtree(pdir, ignore_errors=True)
        if continues(s):
            return self.record_staged(s, pdir, auto)
        self.phase = "countdown"
        self.status(f"{s['id']}: 3, 2, 1", final=False)
        if not self.quiet:
            self.count()
            if s.get("script"):
                rp.speak("Go.")
            rp.tone(990, 300)
        if s.get("script"):
            return self.record_staged(s, pdir, auto)
        self.recorded_any = True
        self.recv.start_recording(pdir)
        self.phase = "recording"
        self.status(f"{s['id']}: recording {s['seconds']} s", final=False)
        t0 = time.time()
        cues, k = s.get("cues") or [], 0
        try:
            while time.time() - t0 < s["seconds"] and not self.cams_problem() and not self.cutting() and not self.recv.live_dead():
                while k < len(cues) and time.time() - t0 >= cues[k]["t"]:
                    self.cue = k
                    self.status(f"{s['id']}: cue {k}", final=False)
                    if cues[k]["text"] and not self.quiet:   # a beep, then the short cue, while the clip runs
                        self.cue_q.put(cues[k]["text"])
                    elif cues[k]["text"]:
                        self.silent(cues[k]["text"])
                    k += 1
                time.sleep(0.02)
        finally:
            res = self.recv.stop_recording()
            self.cue = None
        if not self.quiet:
            rp.tone(660, 300)
        return self.after_clip(s, pdir, res, auto)

    def count(self):
        """Three, two, one: three recordings, one a second (user: "3, 2, 1" in one breath was far too quick)."""
        for w in ("Three.", "Two.", "One."):
            t = time.time()
            if not self.speak(w):
                print("   " + w, flush=True)
            time.sleep(max(0.0, 1.0 - (time.time() - t)))

    def record_staged(self, s, pdir, auto):
        """A staged sweep: the clip runs while the steps are said one after the other, each waiting for the last."""
        scale = 1.0
        if os.environ.get("FHT_TEST_SECONDS"):
            scale = 0.02
        self.recorded_any = True
        self.recv.start_recording(pdir)
        self.phase = "recording"
        self.status(f"{s['id']}: recording, staged", final=False)
        t0, done, k = time.time(), [], 0
        try:
            for step in s["script"]:
                if self.cams_problem() or self.cutting() or self.recv.live_dead():
                    break
                if step[0] == "say":
                    self.cue = k
                    self.step = "listen"
                    done.append([round(time.time() - t0, 2), step[1]])
                    self.status(f"{s['id']}: cue {k}", final=False)
                    k += 1
                    if not self.quiet:
                        self.speak(step[1])
                    else:
                        self.silent(step[1])
                elif step[0] == "wait":
                    end = time.time() + step[1] * scale
                    while time.time() < end and not self.cutting():     # "stop"/"pause" cut the clip at once
                        time.sleep(0.05)
                elif step[0] == "count":
                    self.step = "count"
                    self.status(f"{s['id']}: hold, 3 2 1", final=False)
                    if not self.quiet:
                        self.count()
                    self.step = "move"
                elif step[0] == "beep" and not self.quiet:
                    rp.tone(1100, 120)
        finally:
            res = self.recv.stop_recording()
            self.cue = None
            self.step = None
        self.shots[self.i] = s = dict(s, extra=dict(s["extra"], cues=done, planned_cues=s["extra"]["cues"]))
        self.phase = "saving"
        self.status(f"{s['id']}: saving", final=False)
        if not self.quiet and not more_follow(s):    # two low beeps: the take is done (not between pieces)
            rp.tone(660, 250)
            rp.tone(660, 250)
        return self.after_clip(s, pdir, res, auto)

    def after_clip(self, s, pdir, res, auto):
        if self.phase != "saving":
            self.phase = "saving"
            self.status(f"{s['id']}: saving", final=False)
        if self.cutting():      # "stop"/"pause": the clip as it is, no checks or previews (B5: stop took 25 s)
            self.last = dict(res=res, grids={}, checks=[], ok=None)
            return f"Shot {s['id']}: stopped"
        live_failed = bool(res.get("live")) and not res["live"]["ok"]      # a failed live take has no files left: no pictures to read
        frames = ({} if live_failed else
                  clip_frames(pdir, pairs=12 if is_sweep(s) else 4, samples=res.get("samples")) if sum(res["counts"].values()) else {})
        grids = clip_grids(frames)
        checks = check_shot(s, res["counts"], grids, self.ref, self.templates, read_ir(), self.light,
                            expect_cameras=(len(self.take_cams) if getattr(self, "take_cams", None)
                                            else self.expect_cameras or max(2, len(self.recv.nodes))),
                            seen=seen_fraction(frames, self.ref) if is_sweep(s) else None,
                            min_fps=getattr(self, "min_fps", 20))
        if not live_failed:
            write_preview(os.path.join(self.sdir, "preview", s["id"] + ".png"), frames)
            write_zoom(os.path.join(self.sdir, "preview", s["id"] + "_zoom.png"), frames, grids, self.ref)
        if res.get("live"):      # live hardware encode: the encoder's own verdict is a check like the others (a failed take is retaken)
            lv = res["live"]
            checks.append(("live encode", lv["ok"], f"{lv['codec']}, {lv['bytes'] / 1e6:.1f} MB" if lv["ok"] else f"FAILED: {lv['reason']}"))
        if res.get("live_switched_off"):      # information only (not a camera problem): later takes of this run are raw
            print("   NOTE: " + res["live_switched_off"], flush=True)
            checks.append(("live encode off", None, res["live_switched_off"]))
        ok = all(c[1] is not False for c in checks)
        self.last = dict(res=res, grids=grids, checks=checks, ok=ok)
        self.phase = "recorded"
        if ok and not more_follow(s):
            if auto:        # hands-free: a passed check is silent (script review, Dec 17: said after every take)
                print("   Check passed.", flush=True)
            else:
                self.say("Check passed.")
        elif not auto:
            self.say("Please check this one.")
        lines = [f"Shot {s['id']}: {'CHECK PASSED' if ok else 'PLEASE CHECK'}"]
        lines += [f"   [{'ok' if c[1] else 'info' if c[1] is None else 'CHECK'}] {c[0]}: {c[2]}" for c in checks]
        lines.append("   -> keep or retake (the automatic check cannot see palm/back or fingers: preview/"
                     f"{s['id']}.png shows the clip)")
        return "\n".join(lines)

    def set_aside(self, why):
        """A take that was not kept stays as rejected/<shot>_takeN with its checks in the manifest: still training data,
        to be labelled again later (user's ask)."""
        s, L = self.shots[self.i], self.last
        src = os.path.join(self.sdir, s["id"])
        if not os.path.isdir(src) or not L:
            return
        rej = self.manifest.setdefault("rejected", [])
        name = f"{s['id']}_take{1 + sum(1 for r in rej if r['id'] == s['id'])}"
        os.makedirs(os.path.join(self.sdir, "rejected"), exist_ok=True)
        os.rename(src, os.path.join(self.sdir, "rejected", name))
        res = L["res"]
        rej.append(dict(id=s["id"], dir="rejected/" + name, why=why, instruction=s["text"], hands=s["hands"],
                        frames=res["counts"], dropped=res.get("dropped", {}), start_timestamp_ns=res["start_ts_ns"], end_timestamp_ns=res["end_ts_ns"],
                        checks=[dict(name=c[0], ok=c[1], text=c[2]) for c in L["checks"]], check_passed=L["ok"],
            measured=dict(brightness={str(n): round(mean(g), 1) for n, g in L["grids"].items()}, ir=read_ir()),
            **(self.bench_fields(s) if self.manifest.get("purpose") == "test" else {})))
        rp.write_manifest(self.sdir, self.manifest)
        self.comp.q.put(os.path.join(self.sdir, "rejected", name))

    def discard(self, why):
        """The take that was running is deleted, files and all: only a note without pictures stays in the manifest."""
        s = self.shots[self.i]
        src = os.path.join(self.sdir, s["id"])
        shutil.rmtree(src, ignore_errors=True)
        self.manifest.setdefault("discarded", []).append(dict(id=s["id"], why=why, time=round(time.time(), 1)))
        rp.write_manifest(self.sdir, self.manifest)
        print(f"discarded {s['id']}: {why}", file=sys.stderr, flush=True)

    def keep(self):
        s, L = self.shots[self.i], self.last
        if s["id"] == "ref":
            self.ref = L["grids"]
        elif self.ref is not None and len(s["hands"]) == 1 and s["id"] in ("r_palm", "l_palm"):
            self.templates[next(iter(s["hands"]))] = activity(L["grids"], self.ref)
        hand = "both" if len(s["hands"]) == 2 else (next(iter(s["hands"])) if s["hands"] else "none")
        palms = set(s["hands"].values())
        res = L["res"]
        self.manifest["poses"] = [p for p in self.manifest["poses"] if p["id"] != s["id"]]
        self.manifest["poses"].append(dict(
            id=s["id"], instruction=s["text"], hand=hand, palm=palms.pop() if len(palms) == 1 else "mixed" if palms else "none",
            fingers={}, extra=dict(s["extra"], hands=s["hands"], seconds=s["seconds"], light=self.light),
            pose_set="shots", frames=res["counts"], total_frames=sum(res["counts"].values()),
            cameras=[str(n) for n in self.take_cams] if getattr(self, "take_cams", None) else "all",
            dropped=res.get("dropped", {}), attempt=self.attempt + 1,
            **({"live": res["live"]} if res.get("live") else {}),
            **({"live_note": res["live_note"]} if res.get("live_note") else {}),
            **({"live_switched_off": res["live_switched_off"]} if res.get("live_switched_off") else {}),
            **({"tee": True} if res.get("tee") else {}),
            start_timestamp_ns=res["start_ts_ns"], end_timestamp_ns=res["end_ts_ns"],
            checks=[dict(name=c[0], ok=c[1], text=c[2]) for c in L["checks"]], check_passed=L["ok"],
            measured=dict(brightness={str(n): round(mean(g), 1) for n, g in L["grids"].items()}, ir=read_ir()),
            **(self.bench_fields(s) if self.manifest.get("purpose") == "test" else {})))
        self.manifest["cameras"] = {str(k): dict(v, role=self.roles.get(str(k), "")) for k, v in sorted(self.recv.nodes.items())}
        self.manifest["retakes"] = self.retakes
        rp.write_manifest(self.sdir, self.manifest)
        self.comp.q.put(os.path.join(self.sdir, s["id"]))
        self.kept = [k for k in self.kept if k != s["id"]] + [s["id"]]   # a new no-hands shot replaces the old one
        self.i += 1
        self.attempt = 0

    def look(self):
        """node -> brightness grid of the live picture (between clips), for the nodes being recorded."""
        out = {}
        nodes = self.watch or [str(n) for n in sorted(self.recv.nodes)]
        for node in nodes:
            snap = self.recv.snapshot(int(node))
            if snap:
                w, h, img = snap
                out[node] = grid_of(img, w, h)
        return out

    def wait_ready(self, s, sleep=time.sleep, clock=time.monotonic):
        """--start hand: the countdown starts once the pose is held up and still (no hands and still for a no-hands
        shot), like the eye calibration waiting for the user. With this session's no-hands picture the hand must be
        seen; before it exists, a still picture is enough. Gives up waiting after ready_timeout (the check after
        the clip still decides). Returns "ready" or "timeout"."""
        t0, prev, still = clock(), None, 0
        ref = self.ref
        while clock() - t0 < self.ready_timeout:
            grids = self.look()
            if not grids:
                sleep(0.25)
                continue
            if ref is not None and all(n in ref for n in grids):
                act = activity(grids, {n: ref[n] for n in grids})
                frac = mean(act)
                present = frac >= MIN_SMALL if s["hands"] else frac < 0.02
                cur = act
                same = prev is not None and (overlap(prev, cur) >= 0.6 if any(cur) or any(prev) else True)
            else:
                present = True
                cur = [v for n in sorted(grids) for v in grids[n]]
                same = prev is not None and len(prev) == len(cur) and mean([abs(a - b) for a, b in zip(prev, cur)]) < 6
            still = still + 1 if present and same else 0
            hint = "still" if still else "show" if not present else "move"
            if hint != self.hint:
                self.hint = hint
                self.phase = "waiting"
                self.status({"show": "show the pose" if s["hands"] else "hands down, out of view",
                             "move": "hold still", "still": "hold still"}[hint], final=False)
            if still >= READY_SAMPLES:
                return "ready"
            prev = cur
            sleep(0.25)
        return "timeout"

    def auto_shot(self, pause=AUTO_PAUSE_S, sleep=time.sleep):
        """Hands-free: one shot from instruction to kept (user rule for recordings: run all shots in one go, a short
        pause, no per-shot "ready"). A failed check is retaken once; the second take is kept with its failed checks
        (training can still use or drop it). A head that moved too far gets a new no-hands shot first. Returns
        "next", "finished" or "paused" (two shots in a row without a hand: the person has stopped or left)."""
        if self.i >= len(self.shots):
            self.status(self.announce())
            return "finished"
        piece = continues(self.shots[self.i])
        tired = (not piece and self.i > 0 and needs_rest(self.shots[self.i - 1])
                 and self.shots[self.i - 1]["id"] in self.kept)
        if tired:                       # Trolli (Dec 16): arms out and crossing are tiring: a break, then "yes"
            self.resting = True
            if self.start_mode == "voice" and getattr(self, "listener", None):
                self.speak(self.REST)   # first the rest, then what comes (script review Dec 17: it was the other way)
        self.status(self.announce())
        if not piece and self.start_mode == "voice" and getattr(self, "listener", None):
            w = self.ask_ready()
            self.resting = False
            if w == "stop":
                return "stopped"
            if w == "head":             # head tracking failed while asking: run() ends the run
                return "camera"
            if w == "again":            # say the instructions once more
                return "next"
            if w == "next":             # skip this take, all its pieces
                skipped = self.shots[self.i]["id"]
                self.i += 1
                while self.i < len(self.shots) and continues(self.shots[self.i]):
                    self.i += 1
                self.manifest.setdefault("skipped", []).append(dict(id=skipped, why="voice: next"))
                rp.write_manifest(self.sdir, self.manifest)
                return "next"
        elif not piece:                 # a later piece starts at once: the hands are up and holding still
            sleep(pause)
            # Not for staged takes: they start with the hands behind the back, so "wait for the hand" would only
            # stand still for 20 seconds (found Dec 15 evening).
            if self.start_mode == "hand" and not self.shots[self.i].get("script"):
                self.hint = None
                self.last_ready = self.wait_ready(self.shots[self.i], sleep=sleep)
        if self.abort:
            return "stopped"
        if getattr(self, "stop_req", False):    # first "stop" during the instructions: ask
            self.stop_ask()
            return "next"
        if getattr(self, "pause_req", False):   # "pause" during the instructions: nothing recorded yet
            self.paused()
            return "next"
        if self.head_fault():           # head tracking failed during the instructions: nothing recorded yet
            return "camera"
        self.status(self.record(auto=True))
        if self.abort:                  # "stop": nothing of the cut take is kept (Trolli, Dec 16: someone walked in)
            self.discard("voice: stop")
            return "stopped"
        if getattr(self, "stop_req", False):    # first "stop": nothing of the cut take is kept, then ask
            self.discard("voice: stop")
            self.stop_ask()
            return "next"
        if getattr(self, "pause_req", False):   # the cut clip is set aside (still data); the take starts again after "yes"
            self.set_aside("voice: pause")
            self.paused()
            return "next"
        s, L = self.shots[self.i], self.last
        why = self.cams_problem()
        if why:                         # standby or lost cameras: the take is set aside and done again
            self.set_aside("camera: " + why)
            return "camera"
        failed = {c[0] for c in L["checks"] if c[1] is False}
        if piece or self.keep_all:
            failed_ = failed
            failed = set()              # no retake in the middle of a take: kept with its checks
        else:
            failed_ = failed
        if "view" in failed and s["id"] != "ref" and self.view_resets < 2:
            self.set_aside("auto-view")
            self.retakes += 1
            self.view_resets += 1
            self.attempt = 0
            self.shots.insert(self.i, dict(REF, text="Look straight ahead. Both hands down, out of view."))
            self.phase = "again"
            self.status("The head moved: a new no-hands shot first")
            return "next"
        if failed and self.attempt == 0:
            self.set_aside("auto-retake")
            self.retakes += 1
            self.attempt += 1
            self.phase = "again"
            self.status(f"{s['id']}: once more ({', '.join(sorted(failed))})")
            self.say(LIVE_FAILED if "live encode" in failed else "Once more, please.")
            self.live_note(s["id"])
            return "next"
        failed = failed_
        self.no_hand_streak = self.no_hand_streak + 1 if "hand seen" in failed else 0
        self.keep()
        self.live_note(s["id"])
        self.phase = "kept"
        self.i -= 1                     # status() shows the shot that was just kept
        self.status(f"{s['id']}: kept" + (f" with failed checks ({', '.join(sorted(failed))})" if failed else ""))
        self.i += 1                     # no extra beep here: beeps mean steps (user)
        sleep(1.6)                      # the "Saved" card stays readable (Trolli, Dec 17: cards went too fast)
        if self.no_hand_streak >= 2 and not self.keep_all:
            return "paused"
        return "finished" if self.i >= len(self.shots) else "next"

    def command(self, cmd):
        """Runs one command, returns the text for the status file. False ends the session."""
        cmd = cmd.strip().lower()
        cmd = {"": "go" if self.phase == "ready" else "keep", "r": "retake", "s": "skip", "q": "quit", "k": "keep",
               "g": "go", "next": "keep", "redo": "retake"}.get(cmd, cmd)
        if cmd == "quit":
            return False
        if cmd == "status":
            return f"phase {self.phase}, kept {len(self.kept)}: {', '.join(self.kept)}"
        if self.phase == "finished":
            return "All shots done. quit ends the session."
        s = self.shots[self.i]
        if cmd == "say":
            return self.announce()
        if cmd == "ref":
            self.shots.insert(self.i, REF)
            return "A new no-hands shot comes first.\n" + self.announce()
        if cmd == "skip":
            if self.phase == "recorded":
                self.set_aside("skip")
            shutil.rmtree(os.path.join(self.sdir, s["id"]), ignore_errors=True)
            self.i += 1
            self.say("Skipped.")
            return self.announce()
        if cmd == "go" and self.phase == "ready":
            return self.record()
        if cmd == "keep" and self.phase == "recorded":
            self.keep()
            self.say("Kept.")
            return self.announce()
        if cmd in ("retake", "go") and self.phase == "recorded":
            self.set_aside("retake")
            self.retakes += 1
            self.say("Again.")
            return self.announce()
        return f"'{cmd}' does not fit here (phase {self.phase}). Commands: go, keep, retake, skip, say, ref, status, quit"


def wire_voice(sess, lis, q):
    """The listener's any-time words: "stop" ends the run, "pause" cuts the take for a rest (Trolli, Dec 16: pause
    was heard but never wired up in 3480958, so it did nothing)."""
    sess.listener = lis

    def hush():
        rp.stop_audio()                    # silence now: cut the sentence, drop queued cues
        while not sess.cue_q.empty():
            sess.cue_q.get_nowait()

    def on_stop():
        if sess.abort or getattr(sess, "stop_req", False):
            return
        if not getattr(sess, "stop_armed", False) and sess.phase not in ("brief", "practice"):
            print("heard: stop (asking first)", file=sys.stderr, flush=True)
            sess.stop_req = sess.pause_req = True      # the take loop cuts the clip, drops it and asks
            hush()
            return
        print("heard: stop", file=sys.stderr, flush=True)
        sess.phase_before_stop = sess.phase
        sess.abort = True
        hush()
        sess.phase = "stopped"
        sess.status("Stopped", final=False)
        q.put("stop")

    def on_pause():
        if sess.abort or getattr(sess, "pause_req", False):
            return
        print("heard: pause", file=sys.stderr, flush=True)
        sess.pause_req = True              # the take loop cuts the clip; paused() unmutes and says PAUSED
        hush()
    def on_skip():
        """"next" during the brief or the practice: skip the rest of both (Trolli, Dec 17: same every run)."""
        if sess.phase not in ("brief", "practice") or getattr(sess, "skip_intro", False):
            return
        print("heard: next (skipping the intro)", file=sys.stderr, flush=True)
        sess.skip_intro = True
        rp.cut_audio()                      # not hush(): that mutes for "stop", and the run went silent (Dec 17)
        while not sess.cue_q.empty():
            sess.cue_q.get_nowait()
    lis.on_stop, lis.on_pause = on_stop, on_pause
    sess.on_skip = on_skip


def run_brief(sess, quiet=False, offer_skip=True):
    """The rules once per visit, then the practice; "next" skips both (Trolli, Dec 17). The test set doesn't offer the
    skip (Dec 20: a first-timer hears "know this already?" before knowing anything)."""
    lis_ = getattr(sess, "listener", None)
    if lis_ is not None and getattr(sess, "on_skip", None):
        lis_.on_next = sess.on_skip     # "next" skips brief + practice (Trolli, Dec 17)
    sess.phase = "brief"
    sess.status(BRIEF, final=False)
    try:
        if not quiet:
            if offer_skip:
                sess.speak(SKIP_HINT)       # names "next" itself: guarded
            for line in BRIEF_LINES:        # "stop" counts here (Trolli, Dec 16: nothing worked in the brief)
                if sess.abort or sess.skip_intro:
                    break
                sess.speak(line)
            if not sess.abort and not sess.skip_intro:
                sess.speak(ANYTIME_HINT)    # names the words itself: guarded
        if not sess.abort and not sess.skip_intro:
            sess.practice()
    finally:
        if lis_ is not None:
            lis_.on_next = None


def reader(q, f):
    for line in f:
        q.put(line)


def fifo_reader(q, path, stop):
    while not stop.is_set():
        try:
            with open(path) as f:  # blocks until a writer opens it
                for line in f:
                    q.put(line)
        except OSError:
            return


SWAP_FIRST = {"both_cross_right_first": "both_cross_left_first", "both_cross_left_first": "both_cross_right_first",
              # other side: palms for odd person numbers, backs for even ones (both kinds, no longer group)
              "r_cross_palm": "r_cross_back_sweep", "l_cross_palm": "l_cross_back_sweep"}


# Which posture each group is for (Trolli, Dec 16): the lap group needs a chair, arms hanging need standing.
GROUP_POSTURE = {"4": "standing", "5": "sitting", "6": "sitting", "18": "standing"}
# Standing, palms are the standing twin and crossing runs without the lap taps (research thread, Dec 16); every take
# with a lap stop becomes its "_st" twin (in front of the hips) in group_takes.
STANDING_TAKES = {"1": ("stand_palms", "both_overhead"), "3": ("both_cross_right_first",)}


def group_note(key):
    """Why a group may not run everywhere ("" = runs in any posture and room). Menu and `handrec.py groups`."""
    k = str(key)
    if k in TEST_ONLY_GROUPS:
        return "Test set rooms only"
    return {"sitting": "Sitting only", "standing": "Standing only"}.get(GROUP_POSTURE.get(k), "")


def group_available(key, posture=None):
    need = GROUP_POSTURE.get(str(key))
    return need is None or posture is None or need == posture


def group_takes(key, posture=None, person=None):
    """Take ids of a group for this posture (standing: twins with no lap) and person (crossing order)."""
    for k, _, ids in GROUPS + LEGACY_GROUPS:
        if k == str(key):
            ids = list(STANDING_TAKES.get(k, ids) if posture == "standing" else ids)
            m = re.match(r"p(\d+)$", person or "")
            if m and int(m.group(1)) % 2 == 0:
                ids = [SWAP_FIRST.get(i, i) for i in ids]
            if posture == "standing":
                ids = [i + "_st" if i + "_st" in PARTS else i for i in ids]
            return ids
    raise KeyError(key)


def group_ids(key, person=None, posture=None):
    """Shot ids of a group, with the no-hands shot first. Even person numbers (p2, p4, ...) get the crossing take with
    the other hand first, so right-first and left-first come out about even (training thread)."""
    return ["ref"] + [p for i in group_takes(key, posture, person) for p in PARTS.get(i, [i])]


def guest_nodes(roles):
    """The lower (slam) cameras' nodes, by the tracker's role names, else the Frame's known nodes."""
    nodes = sorted((n for n, r in roles.items() if r in GUEST_ROLES), key=int)
    return nodes if len(nodes) == 2 else list(GUEST_NODES)


IR_JOURNAL_ID = "XRService"      # it switches the IR light and says so: "[IREmitters] IR Emitters Turned On|Off"
IR_LOOKBACK_S = 12 * 3600         # how far back to look for the state the light was in when the run started


def boot_id():
    try:
        return open("/proc/sys/kernel/random/boot_id").read().strip().replace("-", "")
    except OSError:
        return ""


def ir_journal(since_s, until_s, run=None):
    """XRService's IR light lines between two wall-clock times: [(realtime_us, monotonic_us or None, state)], state
    "on" | "off" | "mode <X>"; None when the journal can't be read. monotonic_us is None for lines of an earlier boot.
    The LED's sysfs brightness does NOT show this (Dec 19: 1279 in every take, also all through 14:45-14:59 when
    XRService had the light off), so the journal is the only record."""
    run = run or subprocess.run
    base = ["journalctl", "--user", "--no-pager", "-o", "json", f"SYSLOG_IDENTIFIER={IR_JOURNAL_ID}",
            "--since", f"@{int(since_s)}", "--until", f"@{int(until_s) + 1}"]
    p = None
    for args in (base + ["--grep", "IREmitters"], base):      # --grep needs journalctl built with pcre2
        try:
            p = run(args, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        err = (p.stderr or "").lower()
        if p.returncode == 0 or (not p.stdout.strip() and ("no entries" in err or not err.strip())):
            break
        if "grep" not in err and "pcre" not in err:
            return None
    else:
        return None
    return ir_parse(p.stdout, boot_id())


def ir_parse(text, boot=None):
    """journalctl -o json lines -> [(realtime_us, monotonic_us or None, state)] for XRService's IR light lines.
    monotonic_us only for lines of boot `boot` (None: every line keeps it; the backfill trusts its own export)."""
    out = []
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        m = e.get("MESSAGE") if isinstance(e, dict) else None
        if not isinstance(m, str) or "IREmitters" not in m:
            continue
        low = m.lower()
        if "turned on" in low:
            st = "on"
        elif "turned off" in low:
            st = "off"
        elif "mode changed to" in low:
            st = "mode " + m.rsplit(" ", 1)[-1].strip()
        else:
            continue
        try:
            rt = int(e.get("__REALTIME_TIMESTAMP"))
            mono = int(e.get("__MONOTONIC_TIMESTAMP")) if boot is None or e.get("_BOOT_ID", boot) == boot else None
        except (TypeError, ValueError):
            continue
        out.append((rt, mono, st))
    return out


def ir_spans(events, t0_ns, t1_ns):
    """How long the IR light was on and off between two CLOCK_MONOTONIC times (a take's start/end_timestamp_ns):
    dict(at_start, on_s, off_s, changes) or None when the journal says nothing about the light's state before t1."""
    state, t, on, off, changes, at_start = None, t0_ns, 0, 0, 0, None
    for _rt, mono, st in sorted(e for e in events if e[1] is not None):
        if st not in ("on", "off"):
            continue
        tn = mono * 1000
        if tn <= t0_ns:
            state = at_start = st
            continue
        if tn >= t1_ns:
            break
        if state == "on":
            on += tn - t
        elif state == "off":
            off += tn - t
        changes += state is not None and state != st
        state, t = st, tn
    if state is None:
        return None
    if state == "on":
        on += t1_ns - t
    else:
        off += t1_ns - t
    return dict(at_start=at_start, on_s=round(on / 1e9, 1), off_s=round(off / 1e9, 1), changes=changes)


class IrLog:
    """The headset's infrared light over the whole run (Trolli, Dec 19: in dim window light it switches on and off by
    itself, and hand tracking dies while it is off). XRService switches it and logs each switch in the journal; at the
    end of the run one journalctl call reads those lines (no polling while recording) and writes ir.csv in the session
    folder: CLOCK_MONOTONIC ns (the clock of frames.csv's timestamp_ns; empty for an earlier boot), wall clock in us,
    state. Every take in the manifest gets ir_light = dict(at_start, on_s, off_s, changes)."""

    def __init__(self, sdir, journal=None, clock=None):
        self.sdir = sdir
        self.path = os.path.join(sdir, "ir.csv")
        self.journal = journal or ir_journal
        self.t0 = (clock or time.time)()
        self.events = None

    def start(self):
        return self

    def close(self, manifest=None, now=None):
        self.events = self.journal(self.t0 - IR_LOOKBACK_S, now or time.time())
        if not self.events:
            return None
        with open(self.path, "w") as f:
            f.write("monotonic_ns,realtime_us,ir_light\n" + "".join(
                f"{'' if m is None else m * 1000},{rt},{st}\n" for rt, m, st in self.events))
        n = 0
        for key in ("poses", "rejected"):
            for p in (manifest or {}).get(key) or ():
                t0, t1 = p.get("start_timestamp_ns"), p.get("end_timestamp_ns")
                if t0 and t1:
                    sp = ir_spans(self.events, int(t0), int(t1))
                    if sp:
                        p["ir_light"] = sp
                        n += 1
        return n


def start_live_check(sdir, recv, roles):
    """findcheck.Watcher for this run, or None. Without the helper there is no check, but the upper-camera pictures
    still work. Camera names come from the tracker's roles (slam_left ... upper_right), the names xrservice.json uses."""
    lower = {r: n for n, r in roles.items() if r in GUEST_ROLES} or dict(zip(GUEST_ROLES, GUEST_NODES))
    upper = {r: n for n, r in roles.items() if r.startswith("upper")}
    path = findcheck.helper_path()
    helper = findcheck.Helper(path) if path else None
    if not path:
        print("findcheck: helper not installed (live check off; top-camera pictures only)", file=sys.stderr, flush=True)
    w = findcheck.Watcher(recv.snapshot, lower, upper, sdir, helper=helper if helper and helper.ok else None)
    w.start()
    return w


def clean_tag(v):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", v) if v else ""


CALM = {"vrcompositor", "vrserver", "vrmonitor", "vrwebhelper", "vrdashboard", "xrservice", "XRService", "pipewire",
        "wireplumber", "pipewire-pulse", "fht-trackerd", "kwin_wayland", "gamescope", "python3", "steam",
        "steamwebhelper", "handrec-panel",
        "eyetracking"}      # SteamVR's eye tracking, 13-16% of a core all the time (Dec 17: 3 false busy warnings)


STEAMVR_PARTS = ("xrservice", "vrserver", "vrcompositor", "vrmonitor", "vrdashboard", "vrstartup", "steamvr",
                 "fht_", "handrec")


def calm_process(proc, pid, name):
    """SteamVR's own processes (their main thread can carry a thread name such as XRServiceLoopTh, Dec 15 dry run),
    the hand tracker and our tools never count as "another app"."""
    if name in CALM or name.startswith("kworker"):
        return True
    low = name.lower()
    if any(p in low for p in STEAMVR_PARTS):
        return True
    try:
        cmd = open(os.path.join(proc, pid, "cmdline"), "rb").read().split(b"\0")
    except OSError:
        return False
    exe = cmd[0].decode(errors="replace").lower()
    if any(x in b" ".join(cmd) for x in (b"encode_session", b"hand-shots")):
        return True     # our own compressor (encode_session.py and its ffmpeg); C9: it set off the busy warning
    return any(p in os.path.basename(exe) for p in STEAMVR_PARTS)


BUSY_LIMIT = 80.0   # % of one core per app (Dec 20: 40 fired on a YouTube tab; 8 cores, compositor has room). Dec 17 (Trolli): 15 % fired on SteamVR eye tracking (~2 % of the 8 cores);
                    # Dec 15's real problem was a Firefox tab at 60 %. Sampled over 2 s so a short spike doesn't count.


def busy_apps(seconds=2.0, limit=BUSY_LIMIT, proc="/proc", sleep=time.sleep):
    """[(name, percent of one core)] of other programs busy right now (Dec 15: a Firefox tab using 60% of a core plus a
    recording made SteamVR's compositor miss its deadline). SteamVR, audio and our own tools are not counted."""
    def snap():
        out = {}
        for pid in os.listdir(proc):
            if not pid.isdigit():
                continue
            try:
                raw = open(os.path.join(proc, pid, "stat")).read()
                name = raw[raw.index("(") + 1:raw.rindex(")")]
                f = raw[raw.rindex(")") + 2:].split()
                if calm_process(proc, pid, name):
                    continue
                out[pid] = (name, int(f[11]) + int(f[12]))
            except (OSError, ValueError, IndexError):
                pass
        return out
    a = snap()
    sleep(seconds)
    b = snap()
    hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    per = {}
    for pid, (name, t) in b.items():
        if pid in a and name not in CALM and not name.startswith("kworker"):
            pct = (t - a[pid][1]) * 100.0 / hz / seconds
            short = name.split("/")[0]
            per[short] = per.get(short, 0.0) + pct
    return sorted(((n, round(p)) for n, p in per.items() if p >= limit), key=lambda x: -x[1])


BUSY_QUIET_S = 1800   # Dec 20 (Trolli): YouTube in Firefox while recording is his normal; say it once per 30 min, not per group


def busy_say_ok(now=None, path=None):
    """True at most once per BUSY_QUIET_S (a stamp file in the runtime dir), so the spoken warning doesn't nag."""
    path = path or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "handrec-busy-said")
    now = time.time() if now is None else now
    try:
        if now - os.path.getmtime(path) < BUSY_QUIET_S:
            return False
    except OSError:
        pass
    try:
        open(path, "w").close()
        os.utime(path, (now, now))
    except OSError:
        pass
    return True


def run(args):
    ids = FIRST_SET if args.set == "first" else [s["id"] for s in SHOTS]
    if args.group:
        try:
            ids = group_ids(args.group, args.person, args.position)
        except KeyError:
            print(f"unknown group {args.group}", file=sys.stderr)
            return 2
    if args.only:
        ids = [x.strip() for x in args.only.split(",") if x.strip()]
        bad = [x for x in ids if x not in {s["id"] for s in SHOTS}]
        if bad:
            print("unknown shot ids: " + ", ".join(bad), file=sys.stderr)
            return 2
    shots = [s for i in ids for s in SHOTS if s["id"] == i]
    if os.environ.get("FHT_TEST_SECONDS"):   # tests: short clips
        k = float(os.environ["FHT_TEST_SECONDS"])
        shots = [dict(s, seconds=k, **({"cues": [dict(c, t=c["t"] * k / s["seconds"]) for c in s["cues"]]}
                                        if s.get("cues") else {})) for s in shots]
    root = os.path.expanduser("~/hand-shots")
    name = "_".join(x for x in (datetime.now().strftime("%Y%m%d_%H%M%S"), args.light, clean_tag(args.person),
                                  clean_tag(args.place), clean_tag(args.tag), f"g{args.group}" if args.group else "",
                                  BENCH_TAG if is_test(args) else "") if x)
    sdir = args.out or os.path.join(root, name)
    os.makedirs(sdir, exist_ok=True)
    secs = sum(s["seconds"] for s in shots)
    free = shutil.disk_usage(sdir).free
    est = secs * rp.EST_FPS_PER_NODE * rp.EST_NODES * rp.EST_BYTES_PER_FRAME
    if args.guest:
        est = secs * (15 if args.frames == "lit15" else GUEST_FPS) * (2 if args.lower_only else 4) * rp.EST_BYTES_PER_FRAME
    if not os.environ.get("FHT_TEST_SECONDS"):
        busy = busy_apps()
        if busy:
            print("WARNING: busy apps: " + ", ".join(f"{n} {p}%" for n, p in busy) + " (close them: the recording plus "
                  "these can make SteamVR glitch or crash)", file=sys.stderr, flush=True)
            if not args.quiet and busy_say_ok():
                rp.speak(BUSY_PHRASE)
    print(f"Lighting {args.light}: {LIGHTS[args.light][0]}. {len(shots)} shots, {secs} s of recording, up to "
          f"{est / 1e9:.1f} GB before compression. Free: {free / 1e9:.1f} GB. Session: {sdir}")
    if free < max(args.min_free_gb * 1e9, 1.2 * max(s["seconds"] for s in shots) * est / max(secs, 1)):
        print("ERROR: not enough free space.", file=sys.stderr)
        return 3
    if not args.out:
        link = os.path.join(root, "latest")
        try:
            if os.path.islink(link):
                os.unlink(link)
            os.symlink(sdir, link)
        except OSError:
            pass
    if os.access(rp.CALIB, os.R_OK):
        try:
            shutil.copy(rp.CALIB, os.path.join(sdir, "xrservice.json"))
        except OSError as e:
            print(f"warning: could not copy {rp.CALIB}: {e}", file=sys.stderr)
    roles = rp.camera_roles()
    # Trolli (Dec 16): all four cameras for everyone. The upper ones see the hands above the head and at the sides;
    # --lower-only keeps only the two lower ones (the old guest default).
    nodes = [x.strip() for x in args.cameras.split(",")] if args.cameras else (
        guest_nodes(roles) if args.guest and args.lower_only else None)
    frames = args.frames or ("lit30" if args.guest else "all")
    tags = dict(person=args.person or "", place=args.place or "", position=args.position or "", tag=args.tag or "",
                group=args.group or "", start=args.start if args.auto else "", capture=dict(cameras=nodes or "all", frames=frames,
                                                     mode="guest" if args.guest else "full"))
    if is_test(args):       # the frozen benchmark set: the trainer refuses these sessions (contract, Dec 18)
        tags.update(purpose="test", benchmark_version=BENCHMARK_VERSION, person_kind=args.person_kind or "",
                    lang=args.lang or "en", hand_build=args.hand_build or "", nails=args.nails or "",
                    vr_experience=args.vr_experience or "")
    if args.consent:
        try:
            tags["consent"] = json.load(open(args.consent))
        except (OSError, ValueError) as e:
            print(f"ERROR: consent file {args.consent}: {e}", file=sys.stderr)
            return 2
    try:
        rp.copy_device_files(sdir)
    except OSError as e:
        print(f"warning: could not copy settings/models: {e}", file=sys.stderr)
    sock_path = os.environ.get("FHT_CAMTAP_SOCK") or f"/run/user/{os.getuid()}/fht-camtap.sock"
    ctl = os.path.join(sdir, "ctl")
    if not os.path.exists(ctl):
        os.mkfifo(ctl)
    comp = rp.Compressor()
    if not args.no_compress:
        comp.start()
    q, stop, recv, rc, stopped, sess = queue.Queue(), threading.Event(), None, 0, False, None
    outcome = "quit"
    head, head_t0 = None, time.time()      # faults count from here, before the tracker stops (review, Dec 18)
    if not args.no_headwatch and not os.environ.get("FHT_NO_HEADWATCH"):
        since = os.environ.get("FHT_HEADWATCH_SINCE")     # tests: where the fake journal starts
        head = headwatch.HeadWatch(journalctl=os.environ.get("FHT_HEADWATCH_JOURNALCTL"),
                                   since=float(since) if since else None,
                                   log=lambda m: print(m, file=sys.stderr, flush=True)).start()
        if not head.ready.wait(HEAD_READY_S):   # XRService's log since it started: a broken one must not be recorded on
            print("warning: head tracking: the earlier log is still being read; a fault found there stops the run",
                  file=sys.stderr, flush=True)
        if not head.available():
            print("warning: head tracking watch off (the journal can't be read)", file=sys.stderr, flush=True)
        if head.fault():                # broken (or on IMU only right now): nothing is recorded
            print(f"ERROR: head tracking: {headwatch.MESSAGES[head.fault()]} Nothing recorded.", file=sys.stderr)
            head.stop()
            if comp.is_alive():
                comp.finish()
            for p in (ctl, os.path.join(root, "latest") if not args.out else None):
                try:
                    if p and (p == ctl or os.path.realpath(p) == os.path.realpath(sdir)):
                        os.unlink(p)
                except OSError:
                    pass
            if not any("frames.csv" in f for _, _, f in os.walk(sdir)):
                shutil.rmtree(sdir, ignore_errors=True)    # nothing was recorded: no empty session folder
            return 4
    old_term = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit(143)))
    try:
        if not args.tracker_stopped:
            rp.systemctl("stop")
            stopped = True
        recv = rp.Receiver(sock_path)
        recv.set_filter(nodes=[int(n) for n in nodes] if nodes else None,
                        lit_every_ns={"all": 0, "lit": 1, "lit30": int(0.85e9 / GUEST_FPS),
                                      "lit15": int(0.85e9 / 15)}[frames])
        if args.live_hw:       # live hardware encode instead of raw files (livehw.py, docs/LIVE-HW-ENCODE.md); raw stays the default
            recv.live_cfg = dict(bitrate=args.live_bitrate)
            print(f"live hardware encode on: H.264 {args.live_bitrate}, no raw files (two failed takes switch the run back to raw)")
        print(f"Waiting for the cameras on {sock_path} ...")
        if not recv.wait_connection(args.connect_timeout):
            print("ERROR: no camera connection (is the camtap shim loaded into XRService?).", file=sys.stderr)
            return 1
        recv.start()
        time.sleep(0.5)
        sess = Session(sdir, args.light, shots, recv, comp, roles, quiet=args.quiet, tags=tags,
                       expect_cameras=len(nodes) if nodes else None, group=args.group)
        sess.read_pace = getattr(args, "read_pace", False)
        sess.head, sess.head_t0 = head, head_t0
        sess.base_nodes = [int(n) for n in nodes] if nodes else None
        sess.lower_nodes = [int(n) for n in guest_nodes(roles)] if args.guest else None
        sess.min_fps = {"lit15": 12, "lit30": 24}.get(frames, 20)
        sess.start_mode, sess.ready_timeout, sess.watch = args.start, args.ready_timeout, nodes
        sess.ir_log = IrLog(sdir).start()
        if args.live_check:
            sess.live = start_live_check(sdir, recv, roles)
        if args.start == "voice":
            import voicecmd
            lis = voicecmd.Listener()
            why = None if args.quiet else lis.start()
            if args.quiet or why:
                print(f"voice commands off: {why or 'quiet run'}; starting by hand instead", file=sys.stderr, flush=True)
                sess.start_mode = "hand"
            else:
                wire_voice(sess, lis, q)
        sess.keep_all = args.keep_all
        threading.Thread(target=fifo_reader, args=(q, ctl, stop), daemon=True).start()
        if not args.no_stdin:
            threading.Thread(target=reader, args=(q, sys.stdin), daemon=True).start()
        if args.brief:
            run_brief(sess, args.quiet, offer_skip=not is_test(args))
        while args.auto:
            try:
                cmd = q.get_nowait().strip().lower()
            except queue.Empty:
                cmd = ""
            if sess.head_fault():       # SteamVR's head tracking failed: stop now, keep what is done (Dec 17)
                outcome, rc = "head tracking", 4
                rp.unmute()
                sess.phase = "head_lost"
                sess.status(f"Head tracking: {headwatch.MESSAGES[sess.head_fault()]}", final=False)
                sess.say(HEAD_LOST)
                break
            if cmd in ("quit", "q", "pause", "stop"):
                outcome = "stopped"
                if sess.abort:
                    rp.unmute()
                    sess.say(STOPPED_EARLY if getattr(sess, "phase_before_stop", None) in ("brief", "practice") else STOPPED_KEPT)
                break
            if recv.closed.is_set():
                print("Camera connection lost.", file=sys.stderr)
                outcome, rc = "camera lost", 1
                sess.say("The camera connection was lost. The recording stops here. What was recorded is kept.")
                break
            if shutil.disk_usage(sdir).free < args.min_free_gb * 1e9:
                outcome, rc = "disk full", 3
                break
            r = sess.auto_shot(pause=args.pause)
            if r == "camera" and sess.head_fault():
                continue                # the check at the top of the loop ends the run
            if r == "camera":
                if not sess.wait_cameras():
                    if sess.head_fault():
                        continue        # the check at the top of the loop ends the run (head tracking, rc 4)
                    outcome, rc = "camera lost", 1
                    sess.say("The cameras did not come back. The recording stops here. What was recorded is kept.")
                    break
                continue
            if r == "finished":
                outcome = "finished"
                sess.say("Group done.")
                break
            if r == "paused":
                outcome = "no hands"
                break
            if r == "stopped":
                outcome = "stopped"
                rp.unmute()
                sess.say(STOPPED_KEPT)
                break
        if not args.auto:
            sess.status(sess.announce())
        while not args.auto:
            try:
                cmd = q.get(timeout=0.5)
            except queue.Empty:
                if recv.closed.is_set():
                    print("Camera connection lost.", file=sys.stderr)
                    rc = 1
                    break
                continue
            out = sess.command(cmd)
            if out is False:
                break
            sess.status(out)
    except KeyboardInterrupt:
        rc = 130
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if sess is not None and getattr(sess, "listener", None):
            sess.listener.stop()                 # the microphone program ends with the run
        if sess is not None and getattr(sess, "ir_log", None):
            try:
                sess.ir_log.close(sess.manifest)    # before the manifest below is written: adds ir_light per take
            except OSError as e:
                print(f"warning: ir.csv: {e}", file=sys.stderr)
        if sess is not None and getattr(sess, "live", None):
            sess.live.close()                    # before the cameras close: it reads their buffers
            sess.live = None
        stop.set()
        if recv is not None:
            try:
                recv.stop_recording()
            except Exception:
                pass
            recv.close()
        if stopped and not args.leave_tracker_stopped:
            rp.systemctl("start")
        if head is not None:
            head.stop()
        if sess is not None:          # before the compression wait, so a stop during it loses nothing
            sess.manifest["finished"] = datetime.now().isoformat(timespec="seconds")
            sess.manifest["outcome"] = outcome
            if head is not None:
                sess.manifest["head_tracking"] = head.summary()
            rp.write_manifest(sdir, sess.manifest)
        if comp.is_alive():
            comp.finish()
            if sess is not None:      # a camera that never connected: no session to report (review U3-3)
                sess.phase = "ended"
                sess.i = min(sess.i, len(sess.shots))
                sess.status(f"Session ended ({outcome}). Kept {len(sess.kept)} shots: {', '.join(sess.kept)}."
                            + (" Tracker started again." if stopped and not args.leave_tracker_stopped else ""))
        try:
            os.unlink(ctl)
        except OSError:
            pass
        signal.signal(signal.SIGTERM, old_term)
    print(f"Session saved in {sdir}")
    return rc


def send(args):
    sdir = args.session or os.path.expanduser("~/hand-shots/latest")
    spath, ctl = os.path.join(sdir, "status.json"), os.path.join(sdir, "ctl")
    if not os.path.exists(ctl):
        print(f"no running session in {sdir}", file=sys.stderr)
        return 1
    before = json.load(open(spath))["done"] if os.path.exists(spath) else 0
    fd = os.open(ctl, os.O_WRONLY | os.O_NONBLOCK)
    os.write(fd, (args.cmd + "\n").encode())
    os.close(fd)
    t0 = time.time()
    while time.time() - t0 < args.wait:
        try:
            st = json.load(open(spath))
            if st["done"] > before:
                print(st["text"])
                return 0
        except (OSError, ValueError):
            pass
        time.sleep(0.2)
    print("no answer from the session", file=sys.stderr)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="what", required=True)
    sub.add_parser("sheet")
    r = sub.add_parser("run")
    r.add_argument("--light", choices=sorted(LIGHTS), required=True)
    r.add_argument("--set", choices=("first", "full"), default="full", help="first = 7 shots to try the kit")
    r.add_argument("--only", help="comma separated shot ids (retakes)")
    r.add_argument("--out")
    r.add_argument("--tag", help="free label, e.g. sleeves or the place in the room")
    r.add_argument("--min-free-gb", type=float, default=3.0)
    r.add_argument("--connect-timeout", type=float, default=5.0)
    r.add_argument("--no-stdin", action="store_true", help="commands only through `send` (background run)")
    r.add_argument("--live-hw", action="store_true",
                   help="encode the camera frames live with the hardware H.264 encoder instead of writing raw files (test branch, off by default)")
    r.add_argument("--live-bitrate", default="16M", help="--live-hw: video bitrate, 8M or 16M tested offline (docs/HW-ENCODER.md)")
    r.add_argument("--no-compress", action="store_true",
                   help="leave the clips unpacked (about 2x the space, far less work on the headset while it is worn)")
    r.add_argument("--quiet", action="store_true", help="no voice, beeps or countdown (tests)")
    r.add_argument("--read-pace", action="store_true",
                   help="with --quiet: still wait as long as each sentence would take to say (someone reads the card)")
    r.add_argument("--group", choices=[g[0] for g in GROUPS + LEGACY_GROUPS],
                   help="one shot group (the app's groups 1-6, or the old hold groups h1-h8), ref first")
    r.add_argument("--brief", action="store_true", help="say the rules for every take once, before the first take")
    r.add_argument("--keep-all", action="store_true", help="dry run with nobody in the headset: keep every take, no "
                   "retakes, no stop when no hand is seen")
    r.add_argument("--auto", action="store_true", help="hands-free: instruction, pause, 3-2-1, clip, check, next")
    r.add_argument("--pause", type=float, default=AUTO_PAUSE_S, help="--auto: seconds to get into position")
    r.add_argument("--start", choices=("timer", "hand", "voice"), default="timer",
                   help="--auto: start each clip after the pause (timer) or once the pose is held still (hand)")
    r.add_argument("--ready-timeout", type=float, default=READY_TIMEOUT_S, help="--start hand: wait at most this long")
    r.add_argument("--guest", action="store_true",
                   help="one lit frame per group of three; all four cameras unless --lower-only")
    r.add_argument("--lower-only", action="store_true", help="--guest: only the two lower cameras (default: all four)")
    r.add_argument("--cameras", help="comma separated camera nodes to keep (default: all, --guest: the lower two)")
    r.add_argument("--frames", choices=("all", "lit", "lit30", "lit15"),
                   help="all, only lit frames, or 30 or 15 lit frames/s (lit15: half the data, for long sweeps)")
    r.add_argument("--person", help="person number, e.g. p3 (never a name)")
    r.add_argument("--place", help="room or place tag, e.g. room2")
    r.add_argument("--position", choices=("sitting", "standing"))
    r.add_argument("--purpose", choices=("training", "test"), default="training",
                   help="test = the frozen benchmark set: 'bench' in the session name, never used for training")
    r.add_argument("--person-kind", choices=("seen", "unseen"), help="--purpose test: has this person's hands been "
                   "in training data (seen) or not (unseen)")
    r.add_argument("--lang", help="the language the person heard (en, de), for the benchmark manifest")
    r.add_argument("--hand-build", choices=("slim", "medium", "heavy"), help="--purpose test: as the wearer says")
    r.add_argument("--nails", choices=("polish", "none"), help="--purpose test")
    r.add_argument("--vr-experience", choices=("none", "some"), help="--purpose test")
    r.add_argument("--consent", help="JSON file with the consent text and time, copied into the manifest")
    r.add_argument("--tracker-stopped", action="store_true", help="the tracker is already stopped (the app does it)")
    r.add_argument("--no-headwatch", action="store_true",
                   help="do not watch SteamVR's head tracking (headwatch.py); by default a failure ends the run")
    r.add_argument("--leave-tracker-stopped", action="store_true", help="do not start the tracker at the end")
    r.add_argument("--live-check", action="store_true", help="check twice a second where the hands are (fht_findcheck,"
                   " lower cameras) and keep small upper-camera pictures for hands-above-the-head steps (findcheck.py)")
    s = sub.add_parser("send")
    s.add_argument("cmd")
    s.add_argument("--session")
    s.add_argument("--wait", type=float, default=60.0, help="seconds to wait for the answer (quit: for the end of compression)")
    pv = sub.add_parser("previews", help="zoomed pictures for a finished session")
    pv.add_argument("--session")
    a = ap.parse_args(argv)
    if a.what == "previews":
        return previews(a)
    if a.what == "sheet":
        print(sheet_markdown())
        return 0
    return run(a) if a.what == "run" else send(a)


if __name__ == "__main__":
    sys.exit(main())
