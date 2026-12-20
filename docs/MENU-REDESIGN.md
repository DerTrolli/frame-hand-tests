# Trolli Tools menu redesign (Dec 20, 2026)

**Why.** Recording was the biggest button on Home, Game mode sat in the main row, and Settings held only recording
options. Everyday users saw a research tool first (Trolli, Dec 20).

**What changed** (recorder/handrec/handrec.py):
- Home: how you point, hand tracking on/off, Settings, and a small Record shortcut once helping is on.
- Settings: language, and the opt-in row "Help improve hand tracking".
- Help improve hand tracking: intro page (first visit) -> Record my hands, Game mode, More options.
- More options: Storage, Recording options (the old Settings), Home shortcut, Test-set rooms, Turn off.
- Setting keys `help` (off on a fresh headset; on for one that already has consents), `help_home`, `test_option`.
- Place screen hides "This room is for: Training / Test set only" unless Test-set rooms is on or the room is a test room.
- The first-time practice run is the app's own screen (after Start, for new people), not part of the menu.

**First-time-user read-through** (a context-free Sonnet reader, walk1 pictures and script in the project folder
menu-redesign/walk1). Fixed in the menu: jargon on Home ("help" -> "help us improve"), the Settings row wording, time and
camera/room facts on the intro page, a hub with one primary action, test-set jargon hidden. Left for the recorder and
voice (listed to the app thread): long consent, the 38 s rules speech, "hands behind your back, now we record", how to
stop with tracking off, progress, the end line, jargon in group names.
