"""Every sentence the app speaks (make_voice.py renders them all to WAV, so the headset needs no speech engine)."""

CONSENT_VERSION = 1
CONSENT = ("This records short infrared video clips of your hands from the headset's two lower cameras. "
           "No sound, and the upper cameras that see the room are not recorded. "
           "The clips stay on Trolli's computer and home server and are used only to train the headset's hand "
           "tracking. They are never published. You get a number, no name is stored, and you can stop at any time "
           "and have your recording deleted.")
WELCOME = "Hand recording. Pick your number, then the room and the light."
CONSENT_ASK = "Please listen to how your recording is used. If you agree, press I agree."
GROUPS_ASK = "Pick the groups you want to record, then press start. Groups one to five take about four minutes."
START = ("Starting. The hand tracking switches off while recording. Follow the voice and the picture. "
         "After each shot the next one starts by itself.")
FIRST_REF = "First, look straight ahead and put both hands down, out of view."
BREAK = "Short break. Hand tracking is back on."
PAUSED = "Paused, because no hands were seen. Hand tracking is back on."
ALL_DONE = "All done. Thank you! Your recording is saved."
DELETED = "Your recording was deleted."

ALL = (CONSENT, WELCOME, CONSENT_ASK, GROUPS_ASK, START, FIRST_REF, BREAK, PAUSED, ALL_DONE, DELETED)
