# Trolli Tools style sheet

This sheet applies to every Trolli Tools screen: the floating card and the dashboard tab. The values live in
`recorder/handrec/theme.py`. Change them here and there together. It was set on Dec 16, 2026, from the hand
recording card Trolli liked, after a fresh-eyes review and a design review.

Design rule: it must read at a glance, with your hands moving, at 1.3 m. The look is dark and calm, with one accent colour.

## 1. Colour tokens (RGB)
| Token | Value | Role |
|---|---|---|
| BG | 22,24,30 | card and tab background |
| PANEL | 34,37,45 | view box, picture frames |
| CARD | 46,50,60 | buttons, idle status bar |
| LINE | 70,75,88 | dividers, empty bar tracks |
| FRAME | 120,126,140 | the view box frame ("edge of your view") |
| TEXT | 242,243,246 | primary text |
| DIM | 160,165,178 | secondary text, bullets |
| ACCENT | 255,153,51 | the one primary action, countdown, progress, the right hand, warnings |
| GREEN | 62,168,104 | done, saved, on |
| RED | 214,64,64 | **recording only** |
| BLUE | 64,140,230 | the left hand only |
| INK | 22,24,30 | text on ACCENT and GREEN |

Rules:
- Text on ACCENT and GREEN uses INK.
- Red means recording and nothing else. A problem shows as the *warn* bar: CARD fill, a 4 px ACCENT outline and ACCENT text.
- Never rely on colour alone: every state also has words.

## 2. Type scale (Inter Regular / SemiBold)
Each pixel is about 0.04° at 1.3 m on the card (1120 px per metre). The tab is 640 px per metre.
| Style | px | Weight | Use |
|---|---|---|---|
| title | 52 | SemiBold | tab screen title |
| card_head | 44 | SemiBold | card title: the take's name only, 16 characters at most |
| bar_* | 40 | SemiBold | status bar |
| card_text | 38 | Regular | the instruction (it outranks the title) |
| h2 | 34 | SemiBold | tab headings |
| btn | 30 | SemiBold | buttons, badges, hand dots |
| body / card_small | 28 | Regular | tab text, the brief |
| card_meta | 28 | Regular | one meta row: "Group 1 · Quick session · Step 2 of 7" |
| dim / btn_sub / pic | 22-24 | Regular | hints on the tab and the view caption only |

Anything read while moving is 28 px or more. Titles are never cut off: shorten the text instead.

## 3. Layout, spacing, radii
- Base unit 8 px. The card margin is 40 px; the tab margin is 60 px.
- Card regions:
  - top progress bar (16 px);
  - view box at x 40 (390 px) on the left;
  - text column at x 500: meta row, title with the badge on its right, then 1-3 instruction lines;
  - status bar 40-1080 × 480-560 with a clock on the right;
  - take bar under it.
- Radii: card corners 36 (transparent outside), bars and buttons 16, view box 12-16, badges and dots fully round.
- The card is 85% opaque, never lower. It stands slightly below eye level, 1.3 m away (near) or 1.8 m (far).

## 4. Status bar
Wording is 28 characters at most, as "State · detail", with "·" as the separator.
| State | Look | Wording |
|---|---|---|
| wait | CARD / TEXT | Please wait · Listen, then we record |
| ask | ACCENT / INK | Say: yes · next · again · stop |
| count (before a take) | ACCENT / INK | 3 · 2 · 1 |
| count (inside a take) | RED / TEXT | Recording · 3 · 2 · 1 (it already records: stays red) |
| recording | RED / TEXT | Recording · part 1 of 2 · Recording · 8 s |
| checked / saved | GREEN / INK | Looks good · Saved ✓ · Group done |
| warn | CARD + ACCENT outline / ACCENT | Waiting for the cameras |
| stopped | CARD / TEXT | Stopped · saving (not red: red means recording) |

## 5. Badges, dots, bars
- **Badge:** a pill in the title row that names the hand shape held, uppercase, 10 characters at most.
  - PALM(S), PALMS DOWN, PALMS UP are ACCENT/INK. BACK(S), FIST(S), PINCH, POINT, THUMB UP are BLUE/TEXT.
  - It comes from the WORDS said so far in the take: the latest text that names a shape wins, and inside one
    text a hand shape (fist, pinch, point) beats where the palm faces. So it never contradicts the bullets.
  - No badge when no single shape applies (clap, palms together, middle fingers, open hands), on the ref,
    and on stopped, done and camera alerts. It is never a status.
- **Hand dots:** 54 px. L is BLUE with a white letter; R is ACCENT with an INK letter.
  - A dot is where the hand should be in the view box. Outside the frame means past the edge of your view.
  - A hidden hand has no dot; the caption says "Left hand behind your back".
  - Each dot has a 3 px PANEL ring. Two dots never hide each other: closer than 62 px, both are pushed apart
    along the line between them (crossing and uncrossing stay readable, which hand is higher stays visible).
  - No dots on stopped, done or camera alerts.
  - Dot size is the distance: 54 px at half arm's length, 2x for "close to your face", 0.75x for "a bit further
    out", 0.6x for arms stretched out (third number in the step's target). Size glides with the position.
- **Ghost hands (3D guide, fht_handview):** L is BLUE, R is ACCENT, see-through like the dots' colours. When the
  app sees your hand in place, the outline, ring and palm dot turn GREEN (the body keeps BLUE/ACCENT, so the side stays
  readable). GREEN means "done" here too.
- **Bars:** the top bar shows group progress (ACCENT on LINE). The take bar is RED while recording and GREEN when kept.
  - There are no percentages on screen.

## 6. Characters
Use ASCII plus `· – — … ° ✓ ×`. The font has no curly quotes, emoji or arrows: write "yes" with straight quotes.
Bullets are 12 px DIM dots, never orange, because orange could be mistaken for the R dot.

## 7. Motion
- The card stays put. It glides (eased) only after a head turn of more than 35° or a 0.5 m walk.
- Dots glide to their next place over 1.2 s (smoothstep).
- The title is the take's name for the whole take, parts included. "Hold still. The next part starts soon."
  is instruction text, never a title. Only stop, done, ask and alerts change the title.
- Text, bars and the clock change in place in one frame. The panel uses GL textures, so nothing blinks or reloads.
- The clock ticks once a second.

## 8. Text rules
- One idea per sentence, at most about 7 words, each ending in a full stop. No comma chains.
- Every step uses ONE form: bullets, one per sentence, also a single sentence ("• Hold still"). Plain text only
  for a sentence over 70 characters (avoid those). The brief has 4 points at most.
- No bullet repeats the title (the title already says "Crossing").
- Use the imperative: "Hold still." "Move your right hand across."
- Always say palm or back: "Palms facing you." "Backs of your hands facing you."
- The card shows 3 lines at most.
- Never use: standby, relax, technical words (SSH, file names, ids), or "piece", "clip" and "sweep" on screen.
- Vocabulary:
  - take: one recording, which may have parts;
  - part: one file of a take;
  - group: a set of takes;
  - step: the counter.
- No presence or "are you there" warnings on screen. They were always false alarms (B3-B5).

## 9. Voice
- The spoken text is close to the card text, not identical: the voice keeps full sentences, and the card drops filler.
- Prompts:
  - "Ready? Say yes." (the card shows: Ready? Say "yes");
  - "Say yes when you're ready. Or say next to skip.";
  - "Stopped. What was recorded is kept."
- Crossing says "X hand higher", never above / below. Crossed arms can't swap which hand is on top in place
  (Trolli, B7): always "Uncross" before "Cross again. Y hand higher."
- Voice and card never contradict each other on hand, side, order or palm/back.
- Kokoro bm_fable, speed 0.85, pre-rendered (offline). After a text changes, run make_voice.

## 10. Naming
- A group is "Group N · Name". The name is sentence case, 1-3 words ("Quick session", "Near and far").
- A take title is the action only ("Palms", "Crossing", "Hand shapes"). No hand order and no "(1/2)".

## 11. Checklist for a new group or instruction
- [ ] The group name has 1-3 words, and each take title is at most 16 characters.
- [ ] Every sentence is short and imperative, and palm or back is named.
- [ ] The card shows at most 3 lines, at 28 px or more.
- [ ] Hand dots are given for every step, and a hidden hand has a caption.
- [ ] The voice is rendered (make_voice) and the Voice tests pass.
- [ ] Red is used only for recording. There are no characters outside the font and no technical words.
- [ ] `handrec.py render OUT` was checked: no "…" in titles, nothing overlaps the bars.
- [ ] Whole takes were rendered frame by frame (every cue, +0.5 s mid-move, saving, kept) and looked at as a
      sequence: dots never overlap, the badge matches the bullets, the title never changes mid-take.

## 12. Languages (Dec 17: German for guests who speak no English)
- English stays the key everywhere (code, logs, card state, voice file names). What a person sees or hears is
  translated at the last moment: recorder/lang.py, tables recorder/lang_<code>.json. Never translate a string before
  it reaches App.said or the card state: ghost.py and the badge read the English words.
- The language button sits on the home screen where Back is elsewhere, and names the OTHER language in itself
  ("Deutsch" / "English"), so a guest who reads no English finds it.
- German: informal "du"; take = Durchgang, shot = Pose, part = Teil, group = Gruppe, palm = Handfläche, back =
  Handrücken (never "Rücken" or "Fläche" alone), pinch = "Daumen und Zeigefinger zusammen" (title and badge: Zwicken),
  edge = Blickfeldrand, "in" = "ins Bild". Decimal comma (1,3 m). A count of 1 has its own "<key>|1" entry.
- A German line never contains ja, weiter, nochmal, stopp or Pause unless its English line says yes, next, again,
  stop or pause: the microphone hears our own speaker (test_lang checks every spoken line).
- Menu tile titles at most 13 characters in every language; brief bullets fit one line each (7 bullets).
- German voice: Piper de_DE-thorsten-high (Trolli's pick), pre-rendered to voice/de/ with the same file names.
  Leave Piper's phonemes alone (joining "c" + cedilla into "ç" silenced the ich-sound).
- A changed English sentence fails test_lang until its German line is added to lang_de.json.

## Dec 16 additions (group checklist work)
- Before a staged take, while asking for "yes": the take's route as dimmed dotted paths in the hand colours (GL: the
  dots walk it, one step every 1.6 s) and a 170 px hand-shape picture right of the words, captioned "Hand shape".
  No real picture yet: the badge word and "picture soon" on the panel colour (never the kit's tiny stand-in text).
- Asking bar: `Say "yes" · next · pause · stop`. Paused: head "Paused", text "Hands down and rest. We do this part
  again.", bar "Paused · rest your arms", no dots, no badge. After a tiring part the first bullet is "Rest your arms first".
- Dots under 46 px use the small letter styles dot_l_s / dot_r_s (18 px). A long title next to a wide badge uses
  card_head_s (36 px) instead of being cut.
- File pictures (no GL): nothing animates (dots jump, moving poses show one still, no preview walk), because every
  change reloads the whole card and blinks.
- Tab: Back and Close top right on every screen, no second Back anywhere. Nothing pre-marked on the person screen;
  only the person being named is marked.

## 13. Product and tool names (Dec 18)
One name per thing, everywhere a person can read it (menus, dashboard, README, spoken text). Internal ids stay as they
are (they keep settings, bindings and upstream merges working) and never appear on screen.

| Say | For | Never on screen |
|---|---|---|
| **Trolli Tools** | the whole package, the installer menu, the dashboard tab | TT, trolli-tools (only as the command to type), hub |
| **Frame Cord** | the Discord app | FrameCode, Vesktop (credits only) |
| **Hand tracking** | UmeFrame with our patches, as one thing | fht, tracker daemon, driver, "Hand driver" outside the installer's detail view |
| **3D hands fix** | the hand model view patch | handview, patch 0005 |
| **Touch** | finger tap and scroll | touchd, touch beta N |
| **Gaze select** | look and pinch | gazed, gazehit, gaze aim, gazepinch |
| **Eye calibration** | the dot calibration | gazecal, Babble (credits and "Needs" lines only) |
| **Hand Recording** | the recording app | handrec, trolli-tab, shot recorder |

- A tool that is not finished carries its state as a word after the name: "Touch (beta)". States: stable, beta, soon.
- Upstream names appear where they give credit or tell a person what to install: "Needs UmeFrame".
- Versions shown to a person are short ("1.1.4"). Build ids go in logs and `list --long`.

## 14. Terminal (installers and scripts)
The terminal follows the same tokens, through one helper: `trolli-tools/lib/style.sh` (copied by marker block into
single-file installers; `TT_STYLE_VERSION` says which copy).

| Line | Look | Function |
|---|---|---|
| Heading | ACCENT, bold | `tt_head` |
| Progress | bold `[tool]` tag, plain text | `tt_info` |
| Finished | GREEN word "Done:" | `tt_ok` |
| Something to know | ACCENT word "Note:" | `tt_warn` |
| Cannot continue | ACCENT bold word "Problem:" | `tt_die` |
| Detail | dim | `tt_dim` |
| A question | ACCENT | `tt_ask` |

- Never red: red means recording. A problem is ACCENT plus the word "Problem:".
- Every state has its word, so the text reads the same with colours off (`NO_COLOR`, pipes, logs).
- A message says what happened and the one thing to do next. No stack traces, no internal names (section 13).
- Sentences as in section 8: short, imperative, one idea each.

## Dec 18 additions (game modes, docs/GAME-MODES.md)
- Game chip: one short word right-aligned on the card's meta row, `card_small` (28 px, TEXT), 14 characters at most, ASCII
  only: "15 pts", "Streak 3". The meta text gives way to it, never the other way round.
- Saved bar in the points modes: "Saved ✓ · +20" or "Saved ✓ · streak 3" (28 characters at most, still GREEN / INK).
- Score text after a take: short sentences, one per bullet: "+20 points." "Clean take." "New pose." "Combo x1.1."
- Mode names are one word: Off, Stars, Score, Rotate. A mode never uses red, never shows a loss, and never
  says "failed", "miss" or "late".
- Rating screen: five equal number buttons (1-5), the chosen one ACCENT; favourites are three equal buttons below.
- Tab: "Game mode" is a home tile next to Settings; Back goes home, the rating screen's Back goes to the done screen.
- Game intro card (Dec 18): the "note" card without the view box (wide text): meta "Game mode", head "<Mode> mode", three
  short sentences, bar "Best to beat · N" or "First run · set a score". Group-done card adds "Group bonus: 20 points."
  and "N points in all."; its bar says "Group done · +20".

## Dec 19 additions (camera window, live hand check; style audit)
- The camera window is a card: BG, 36 px corners (transparent outside), 85% opaque, 1 m wide, 40 px margin. It stands
  0.03 m above the card (hands over the head) or below it (hands below the view), or 1.03 m to the left or right of
  the card's centre (hands out of view to that side).
- Heading: card_small (28 px), one line: "Cameras above you. The top of each picture is up." (below your view / on
  your left / on your right).
- Each camera sits in a PANEL frame, radius 12. What the camera does not show (cut part, turned-away corners) is PANEL,
  never black. Camera names above the frame in card_meta (28 px, DIM): "Left camera" / "Right camera", or in side
  windows "Upper left camera", "Lower left camera" and so on.
- Camera dots are small hand dots: 40 px, 3 px PANEL ring, letter L (TEXT on BLUE) or R (INK on ACCENT). In place: the
  same 8 px GREEN ring as on the card. A dot past the picture's edge sits on the edge.
- Finder boxes: a 3 px outline, GREEN when the hand counts for the check, FRAME when it does not. Never red.
- A card dot outside the view box (lap, over the head) is dimmed one third towards PANEL; it still keeps its letter.
- Take bar: 10 px high, radius 5, 12 px under the status bar.
- Tab buttons use the card radius for buttons: 16 (outline 3 px LINE, inner 13 for "can't be picked now").

## 15. Tab screens and opt-in areas (Dec 20, menu redesign)
The tab is 1280 x 800 (640 px per metre). It follows the same tokens and type scale as the card.
- **Visibility tiers.** Home and Settings hold only what everyone needs: how you point, hand tracking on/off,
  language. Anything for helpers (recording, game modes, storage and their options) lives behind one opt-in area,
  "Help improve hand tracking", reached from the last row of Settings. The area is per headset and off on a fresh one.
  A headset that already has consents starts with it on. Its rarely used items sit one level deeper on "More options".
- **Screen anatomy.** Title (title style) at (60, 44), Back and Close top right, an optional intro line in body
  style, then bands: a dim 24 px label, buttons under it. Margin 60, gap 20, button heights 100-200.
- **One primary action.** At most one ACCENT button per screen, and it is the thing a visitor came to do. GREEN means
  on/done (hand tracking is on). Everything else is CARD. The opt-in row in Settings is plain CARD: an invitation.
- **Intro page.** Title, one sentence, then two labelled blocks of three bullets ("What happens", "What stays
  private"), then Not now (CARD) and Turn on (ACCENT). Bullets are 12 px DIM squares, never orange; one sentence each.
- **Shortcut on Home.** After opting in, Home shows a small "Record" button next to Settings (CARD, not ACCENT); it can
  be hidden again under More options.
- **Words.** "Help improve hand tracking" and "Record my hands" on tab screens. "Training data" stays in docs and code.
  Say what a thing is for in the small line ("help us improve", not "help"). Helpers never see test-set choices unless
  the owner turns "Test-set rooms" on.
- **No switch for an older version.** Only the better version ships and the old one is removed (Trolli, Dec 20), so a
  setting never reads "use the old one". Switches are for choices between current things.
- **Check before delivery.** `render_menu.py OUT` (every screen and click, overlaps, cut labels, German) and a
  first-time-user read-through: a reader with no context goes through the pictures and the spoken script and reports
  what they understand and where they stall (Dec 20 report: docs/MENU-REDESIGN.md).

## 16. Eye card (Dec 25, eye run version 2)
The eye run uses the hand recording's card, not a second look: same size (1120 x 600, 1.0 m), colours, fonts, 85%
opacity, 1.3 m, top progress bar, meta row ("Eyes · Part 2 of 3"), title, status bar and take bar
(`recorder/handrec/eyecard.py`). New pieces:
- The **eye drawing** fills the view box (the hand card's picture box: 420 px at x 40, y 46; text column at x 500): two eyes, front view, a mirror (the wearer's left eye
  on the left). Eye white 226,228,234; iris 88,132,196; pupil INK; upper lid edge FRAME, lower lid edge DIM; brows TEXT;
  the laugh's cheek line DIM. Drawn from a few numbers per shape, never from photos. Openness order: half closed <
  relaxed < normal open < wide.
- **No reading during a part:** the instruction text shows before a step only. During ramp, hold and rest the card
  shows the drawing, the title and the bar.
- Bars: ramp "Recording · <name>" and hold "Recording · Hold" (RED); rest "Relax", breaks "Short break · blink",
  intro "Watch the drawing" (CARD). The take bar is RED only while a hold counts, DIM otherwise.
- The live check's hint is the warn bar (CARD, 4 px ACCENT outline, ACCENT words), with no take bar under it.
- Placement: the drawing's middle, not the card's centre, sits at the look direction.

### 16b. Eye card, version 3 (Dec 26, EYE-RUN-V3-SPEC section 2)
Same card size, colours, fonts, opacity and distance. New layout (`eyecard.draw_card_v3`, `EyeCard(layout="v3")`):
- The drawing in the **middle** of the card (a 520 x 230 strip at y 40), the title centred under it, one line (two
  at most) of the cue under that, the status bar and take bar at the bottom as before. Trolli: "the eye was in the
  center of vision but the text was right of it".
- The drawing's middle (between the eyes, at eye height: x 560, y 196) sits at the look direction. The **dot** (the
  panel's own overlay, 0.05 m, drawn over the card) is there in every step, at the card's distance.
- From the count on (count, ramp, hold, rest, the half-closed target) the card is in **focus**: the drawing small
  above the dot, gone during the hold (default since the eye thread review, Dec 26; `--hold-view small` keeps it), a count ring around the dot (ACCENT, emptying over each
  second, the number beside it), a thin ring while recording (RED in the hold).
- The half-closed **target bar** stands beside the dot: a GREEN band for the target (0.4-0.7 of the normal open lid), a
  TEXT mark at its middle, and a pointer on both sides (GREEN inside the band, ACCENT outside). Never shown in a hold.
- Bars: count "Get ready", restart "Once more", target "Into the green" (CARD); follow "Recording · Follow the dot" (RED).
- Looking down (drawing middle at -25 degrees), the two-line text ends about 35 degrees and the bar about 39 degrees
  below straight ahead (`eye_render3.py` draws it); whether that is inside the headset's view is not verified yet.
- **Dec 26 evening (Trolli, after the first German try):** the drawing is a 600 x 265 strip at (260, 40) in **every**
  phase (it was very small from the count on), with the dot between the eyes; the count number stands under the title
  (no ring on the eyes); only a hold with `hold_view none` shows the dot alone with its RED ring. Since the eye
  thread's review the default is `small`, which now draws the big eyes in the hold too; during the count the
  drawing is normally open (relaxed for relaxed steps), the target face only in the preview and the ramp. The check uses this
  layout too (it showed the old one, text beside the drawing). The half-closed bar moved right of the drawing.
- **Exception: the dot is RED** (DOT_RED 230,40,40 with a thin dark edge, 0.05 m picture, solid 0.38 of it). Trolli
  asked for "a single red dot ... look at the red dot"; it is the one red thing that is not "recording".

