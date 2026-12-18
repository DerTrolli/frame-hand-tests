# Group checklist (Trolli Tools hand recording)

Every group, new or changed, goes through this list before anyone records with it. The same rules make every group
work, look and sound the same. Lines marked **[test]** are enforced by `recorder/test_groups.py`: a group that breaks
them fails the build. The other lines need a person to look at the renders (`recorder/handrec/render_takes.py OUT`).
Style and wording rules live in [STYLE.md](STYLE.md). This list is about whether a group works.

## 1. Start, stop, pause
- [ ] **[test]** Every take starts only after the person says "yes". The app's default start is voice. Without a microphone
      or speech model it falls back to "hand" and the log says why.
- [ ] **[test]** The brief and the start sentence say that "pause" (rest) and "stop" (end) work at any time.
      The running screen says so too. It never mentions SSH or other tools.
- [ ] **[test]** "stop" and "pause" are command words. "pause" cuts the take, sets the clip aside (kept as data), says
      "Paused. Hands down and rest. We do this part again.", and the take starts again from its first part after "yes".
- [ ] **[test]** Our own sentences that say "stop" or "pause" never trigger them (listener guard).
- [ ] **[test]** Both words are wired from the listener to the session (`wire_voice`): "heard: pause" / "heard: stop"
      in the log, the voice cut at once. (3480958 heard "pause" and threw it away: no test covered the wiring.)
- [ ] **[test]** Every spoken line is in the log as `say: ...`, so a desk run can check the brief, "Ready? Say yes."
      and the rest lines.

## 2. Breaks for arms and shoulders
- [ ] **[test]** A part with arms out ("stretch", "reach forward", "further out", "arms almost straight") or with
      crossing is marked tiring. After it the hands go down, "Hands down. Rest your arms for a moment." is said,
      the card shows "Rest your arms first", and the next part waits for "yes". It then starts again with the first
      hand alone and a 3-2-1.
- [ ] **[test]** With the arms further out there is at most one crossing per part.
- [ ] **[test]** No part is longer than 60 s.

## 3. Show what comes next (text, voice, picture)
- [ ] **[test]** Every take has a spoken setup before it, which is also the card text: what it is, the hand shape
      (palm or back), and which hand goes first.
- [ ] **[test]** Before a staged take, while it asks for "yes", the card shows the take's route. Each hand's path is a
      dotted line in its colour, and with GL pictures the dots walk it. Next to the words is a hand-shape picture: the
      take's own picture, else one for its badge, else a stand-in.
- [ ] **[test]** Every spoken step has hand targets. Dots stay inside the view box, and their size follows the distance:
      2x "close to your face", 0.75x "a bit further out", 0.6x "arms stretched out".
- [ ] **[test]** The badge never contradicts the words: it comes from the last shape that was said.
- [ ] Missing pose pictures are listed in the release notes. Stand-ins say what they are; no empty boxes.

## 4. Text and voice
- [ ] **[test]** Every sentence the app or recorder says is in the voice prompt list (`make_voice`), so it's
      pre-rendered and works offline.
- [ ] **[test]** Each sentence is at most 70 characters and ends with a full stop. It doesn't use the words standby,
      relax, clip, sweep, piece or SSH.
- [ ] **[test]** No card text runs into the status bar, and no title ends in "…", in any phase of any take.
- [ ] Voice and card say the same thing (STYLE.md section 9). Listen to one take after `make_voice`.

## 5. Drawing and motion
- [ ] **[test]** Dot letters fit inside their dot at every size, using a smaller letter below 46 px.
- [ ] **[test]** With file pictures (no GL) nothing animates: dots jump and moving poses show one still picture, because
      every redraw reloads the whole card (Trolli, Dec 16: "every position is one flicker"). With GL the card changes
      in place.
- [ ] Two dots never cover each other: crossing and uncrossing renders were checked by eye.

## 6. The tab (menu)
- [ ] **[test]** Every screen and the naming walk are clicked through `App.click` at each button's centre
      (`recorder/handrec/render_menu.py OUT` renders each click before and after). No button leaves the tab, overlaps
      another, or has cut text; no screen has two Back, Close or Next buttons.
- [ ] **[test]** Nothing on the person screen is marked before a person is picked. "Give a name" changes the title to
      "Tap a person to name"; while the keyboard is open the title says "Name Person N" and only that person is
      marked; afterwards "Saved: <name>" shows. Done, Enter, Search and closing the keyboard all keep the typed name.
- [ ] **[test]** Consent is asked once per person: after "I agree" the same person skips it on later visits
      (stored per person number with the consent text version; a new version asks again).
- [ ] **[test]** Any press in the tab cuts what the voice is saying; nothing keeps talking on a new page.
- [ ] The walk sheet was looked at by eye, and by one reviewer who has never seen the app.

## 7. Before it goes to a person
- [ ] All tests pass: `python3 -m pytest recorder` and panel_core.
- [ ] Every take of the group was rendered (`render_takes.py`) and looked at as a sequence. One reviewer who has never
      seen the app reads the sheets as a first-time user.
- [ ] Unworn check on the headset (on the charger), then one worn run by Trolli, before anyone else uses it.

## What a working group still needs (Dec 16)
- Real hand-shape pictures for the staged takes: quick palms, backs, crossing, near/far, shapes. Today the preview uses the
  closest hold picture or a stand-in. Later: 3D-rendered hand sprites, so no real hands ship in the public kit.
- During a recording the card's bar shows the step, not the pause/stop hint (it is spoken in the brief and
  shown while asking for yes and on the tab).
- A "Pause" button on the card for people without a working microphone (today: voice only, or Stop recording in the tab).
- The near/far group has no on-card distance hint besides the dot size.
