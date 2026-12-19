# One Trolli Tools program, with hand tracking inside

Written 2026-12-18 evening, after Trolli's note that the headset shows two menus (UmeFrame's and Trolli Tools) and
feels like two programs running side by side. This is a plan; nothing here is built or installed yet.

## Where we really are

Trolli's picture (one package, hand tracking included, our fixes on top) was agreed on Dec 15, and a rebrand plan was
written then. **It was never built.** What is on the headset today:

| What you see | What it is |
|---|---|
| UmeFrame's dashboard tab | UmeFrame's own settings program, unchanged, installed by UmeFrame's installer |
| The Trolli Tools tab | Our separate program: mode switches (hand, gaze, touch) and Hand Recording |
| The tracking itself | UmeFrame's files with single files swapped for our patched builds (driver, hand view) |

So the "two programs" feeling is accurate. Our fixes are file swaps on top of someone else's install, not a fork.

## Facts checked today (UmeFrame source at 95c407a, cloned 2026-12-18)

1. **UmeFrame is MIT.** We may fork, rename and ship our build, keeping its copyright line and licence text.
   Its own `docs/LEGAL.md` lists what must never be shipped: UmeTrack models (CC BY-NC), Meta's Quest models, Valve
   files. Same limits apply to us.
2. **No PC is needed.** Earlier notes of ours said UmeFrame needs a PC to build its models. That was wrong: its
   Frame-side installer (`frame_install.sh install-prebuilt ... --build-models umetrack`) builds the UmeTrack models
   on the headset itself, from Meta's public release, in about 1.5 minutes (about 1 GB of downloads the first time).
   This is already in the version we pin (v1.1.4). The models are downloaded from Meta to the person's own headset and
   built there, so we redistribute nothing.
3. **Its settings program is small and extendable**: about 1,200 lines (RmlUi), three tabs today (Tracking, Hand
   model, Gestures), fonts Inter and JetBrains Mono. Adding tabs is a list entry plus rows.
4. **Upstream moves fast.** 38 commits since v1.1.4 (Dec 12 to Dec 18): settings inside SteamVR's own Settings,
   per-hand recovery, lost-hand hold, auto 60 Hz, a reworked dashboard gesture. 71 files changed.
5. **None of our 8 patches apply to today's upstream** (0001-0006, gaze aim, touch). All fail on the first file.
   Some upstream changes cover the same ground as ours (recovery of a missing hand, the dashboard gesture), so part of
   our patches may now be unnecessary. That has to be checked patch by patch.
6. Only about 15 places hold the visible name "UmeFrame" (dashboard title, binding names, device names, SteamVR
   settings page). The internal names (`fht`, `frame-hand-tracking`) can stay, which keeps settings, bindings and
   upstream merges working. This matches the Dec 15 decision.

## Target

**One install, one menu, one name.** A friend runs the Trolli Tools link, picks "Hand tracking", and gets our fork:
tracking, hand model, gestures, gaze, touch and recording in one dashboard tab called Trolli Tools. No UmeFrame
installer, no second tab.

| Today | Target |
|---|---|
| UmeFrame tab + Trolli Tools tab | One tab "Trolli Tools": Home (the mode switches) · Hand tracking (Tracking, Hand model, Gestures) · Gaze · Touch · Record · About |
| UmeFrame installer, then our file swaps (Hand driver, 3D hands fix) | One component "Hand tracking": our fork's ready-built bundle, installed by Trolli Tools |
| Models built by UmeFrame's installer | Same build, started from our menu, on the headset, with the non-commercial note shown |
| Patches as files in `umeframe/patches/` | Commits in a public fork, synced with upstream weekly (as the Babble fork already does) |
| About: nothing | "Hand tracking is based on UmeFrame by Minty and Lumince (MIT)" with licences, in the About tab |

What stays separate, on purpose: Frame Cord (GPL-3.0, its own app and window) and the Babble eye tracking runtime
(GPL-3.0, a separate service). They appear in the installer menu, and Gaze shows eye tracking's state, but their code
cannot be merged into an MIT program.

## Licence limits, concretely

- Ship: our fork's code and builds (MIT, with UmeFrame's notice), MediaPipe models (Apache-2.0, UmeFrame ships them
  too), our own hand finder (trained on our own recordings with OWLv2 boxes, Apache-2.0).
- Never ship: UmeTrack models or anything built from them; Meta's Quest models. The installer builds UmeTrack on the
  headset from Meta's own download. Quest models only from firmware the person provides themselves.
- Later, "our own models for correction": if they are trained from UmeTrack's output they stay non-commercial and
  should also be built or fetched under that label; if trained only on our recordings and Apache-licensed teachers
  they are ours to ship. Decide per model and write the teacher down (already a rule in THIRD-PARTY-NOTICES).

## Steps

1. **Fork.** Done Dec 18: [DerTrolli/trolli-hand-tracking](https://github.com/DerTrolli/trolli-hand-tracking), with
   feature branches and the combined `trolli/integrated` build ([PROMOTION-RULES](PROMOTION-RULES.md)).
2. **Bring our patches onto today's upstream**, one commit each, with their tests: for each patch decide "still
   needed", "upstream fixed it" or "rework". Order: 0005 and 0006 (hand view, self-contained), 0001-0004 (tracker),
   touch, gaze aim, then 0007 (our hand finder) when its headset test is done. Add the weekly upstream sync workflow
   and a CI job that builds the Frame bundle (`fht-frame.tar.gz`) and runs all tests.
3. **One menu.** In the fork's settings program: rename visible strings, apply the style sheet (colours, sizes,
   names from STYLE.md sections 1, 2 and 13), add Home, Gaze, Touch, Record and About tabs. Home carries the mode
   switches the Trolli Tools tab has now. Retire the separate tab program (`gaze/trolli-tools`). Record starts the
   Hand Recording app, which stays its own program at first.
4. **One installer.** New component "Hand tracking" in the Trolli Tools menu: downloads the fork's bundle (sha256
   checked), runs the Frame-side installer, offers the model build. On a headset that already has UmeFrame or our file
   swaps it upgrades in place and keeps settings and models. "Hand driver" and "3D hands fix" disappear as menu items.
   Uninstall offers "back to stock UmeFrame" or "remove hand tracking".
5. **Checks before any headset step**: all unit and render tests in CI, an install rehearsal against a fake home
   folder for three starting states (nothing, stock UmeFrame, today's patched state), then one announced, time-boxed
   combined update through the coordinator.

Steps 2 and 3 are the bulk of the work. Step 2 is needed anyway: without it we cannot take any of upstream's 38 new
commits.

## Risks

- **Upstream pace.** A fork that falls behind loses upstream's fixes. Weekly sync plus small, separate commits keeps
  merges cheap. Offering our general fixes (hand view depth, false pinch) to upstream as pull requests would shrink
  what we carry; that is Trolli's call, it speaks in his name.
- **Regression on the way.** Upstream changed tracking behaviour (recovery on by default, new gesture). Our scores
  from the recordings give a before and after; run the bench on both before switching the headset.
- **Driver change needs a SteamVR restart.** One combined update, as always.

## Decisions for Trolli

1. Create the fork (step 1) and confirm the name.
2. May we offer general fixes to UmeFrame as pull requests under your GitHub name?
3. UmeFrame now also puts its settings into SteamVR's own Settings window. Keep that page (renamed) next to our tab,
   or have only the Trolli Tools tab? Recommended: keep it, it costs nothing and follows upstream.

## Addendum, Dec 18 evening: name, contents and what goes upstream (proposal)

Trolli's direction: support the community by offering general fixes to UmeFrame; one menu for everything
hand-based; Frame Cord separate; name "Trolli Hand Tools".

**Names.** "Trolli Hand Tools" = the UmeFrame fork with everything hand-based. "Frame Cord" = Discord, separate.
"Trolli Tools" stays only as the name of the small installer link that offers both.

**Trolli Hand Tools contains:** hand tracking (UmeFrame base with our fixes), our hand finder, the finger position
fixer (planned), Gaze select, Touch, Hand Recording. Gaze select also needs eye tracking (the Babble runtime, GPL-3.0,
stays a separate install that the menu checks for).

**Our UmeFrame changes.** (Written Dec 18; since then 0004-0007 are ported and in headset testing, see
[STATUS](STATUS.md#fork-features-hand-tracking).)

| Change | What it fixes | Proposal |
|---|---|---|
| 0005 3D hands | Folded or touching hands were drawn as two flat pictures | Offer upstream. Works on the headset since Dec 15. |
| 0002 second hand | A second hand close to the first was skipped as a duplicate | Offer upstream, after checking against upstream's new per-hand recovery. |
| 0004 Steam menu gesture | The menu gesture fired by accident | Check first: upstream reworked this gesture on Dec 15-17. Offer what is still missing. |
| 0001 + 0003 left/right test | Wrong hand side for a new hand; off by default | Keep in our fork. Not proven enough to offer. |
| 0006 guide hands | See-through hands that show a pose | Keep. Only our recording app uses it. |
| 0007 hand finder | Our own model finds hands next to MediaPipe's | Keep until its headset test and scores are in. Offer later as an option if it clearly helps. |
| Gaze aim | The laser follows the eyes | Keep. A feature of ours. |
| Touch | Finger taps and scrolls panels | Keep. A feature of ours. |

**Where things live.** Do not delete `frame-hand-tests`: its `main` is empty but all work is on its branches and in
PR 21.
- Into the fork: `umeframe/` patches (as commits), `gaze/`, `touch/`, `recorder/`, the installer, the style sheet.
- Stays here, as the workshop: `train/`, `bench/`, research and data docs. Rename it later (for example
  `trolli-hand-lab`); GitHub redirects old links.

## Addendum 2, Dec 18 evening: what UmeFrame changed since our version, and work briefs

### UmeFrame since v1.1.4 (38 commits on main, Dec 11-18)

In plain words:
- **Settings inside SteamVR's own Settings window**, next to the UmeFrame tab, with the same choices in both.
- **A lost hand comes back faster.** "Recovery" looks for a missing hand on its own and is on by default; upstream
  measured long dropouts roughly halved.
- **Lost hand hold** (optional): a lost hand stays where it was for a moment, dimmed, instead of vanishing.
- **The drawn hand fades in and out and moves smoothly** at the display's rate instead of in steps.
- **Steam menu gesture reworked**: instant by default, one settings row (off, either, left, right).
- **Auto 60 Hz** when both hands are tracked; **game input pauses in Room View** by default.
- **Camera and Wi-Fi fixes**: cameras keep their order after a reconnect, no stalls on Wi-Fi.
- **Held pinches survive unsure frames** (fewer broken drags and double clicks).

Overlap with our patches: recovery and the "second hand" patch (0002) touch the same code; the gesture rework and
our false-pinch patch (0004) touch the same gesture; the hand view changes sit in the same file as 0005 and 0006.

### Upstream branch `steffan-prediction-fixes` (not merged, 58 files, last change Dec 18)

Work by Steffan Donal with Lumince on how hand motion is predicted and sent: poses computed for the moment the
picture is shown (on the Frame and over Steam Link), smoothed velocity, a clock that follows Steam Link's own timing,
a new compact packet format (v5), a "prediction strength" setting. It also **removes** standalone MediaPipe tracking
(keeping it only to find hands), Meta's look-ahead models and firmware extraction.

Why it matters to us if it merges:
- Our recorder and scoring read hand packets in formats v2 and v3 (`recorder/fht_wire.py`); v5 needs a decoder.
- Guide hands (0006) mark packets with a spare byte; the packet layout changes.
- Our hand finder (0007) plugs into the MediaPipe hand search, which this branch restructures.
- Gaze aim and Touch patch the driver file this branch rewrites large parts of.
So: port to `main` first, keep each patch small, and test-apply against this branch weekly. Where we can help them:
our replay bench and labelled recordings can measure their prediction changes (jitter, dropouts) before and after.

### Briefs for separate threads (Opus for design and porting, Sonnet for mechanical work)

Each brief stands alone. Rules for all: no headset changes (installs go through the coordinator's combined update);
public repositories, so no names, recordings, serials or home network addresses; follow `docs/STYLE.md`; update
README, STATUS and DECISIONS with every change; simple overview first, details below it.

**A. Port the 3D hands fix to current UmeFrame and prepare it for upstream (Opus).**
Repo: the new fork. Take `umeframe/patches/0005-hands-share-depth-when-together.patch` and its tests
(`umeframe/tests/`, workflow `build-handview.yml`) from frame-hand-tests. Upstream changed `tools/fht_handview.cpp`
(fade, hold dimming, display-time drawing). Re-implement 0005 on upstream `main` as one commit, port the render
tests, CI green. Deliver a branch ready to offer upstream plus a short pull request text in plain words. Do not open
the upstream pull request; Trolli does.

**B. Decide the fate of 0001-0004 against current UmeFrame (Opus).**
For each of 0001/0003 (left/right test), 0002 (second hand), 0004 (menu gesture): read upstream's recovery and
gesture changes, then say "still needed", "covered upstream" or "rework", with evidence from the replay bench
(`bench/`, `docs/TEST-KIT.md`) on existing recordings on the PC (one heavy job at a time, PC rules in project
memory). Port what is still needed as one commit each. Output: a table in the fork's DECISIONS.

**C. Port guide hands (0006), hand finder (0007), gaze aim and touch (Opus, after A).**
Same method. Keep each as its own commit with its tests. Check each against `steffan-prediction-fixes` too and note
what would break (packet format v5, MediaPipe search, driver rewrite).

**D. Fork plumbing (Sonnet).**
In the fork: weekly upstream-sync workflow (copy the Babble fork's), CI that builds the Frame bundle
(`release/make_frame_bundle.sh`) and runs tests, THIRD-PARTY notices kept, README top section "Trolli Hand Tools,
based on UmeFrame by Minty and Lumince", STATUS and DECISIONS files, a weekly job that test-applies our commits to
`steffan-prediction-fixes` and reports.

**E. One menu (Opus design, Sonnet build; after C).**
In the fork's settings program (`tools/settings/`, RmlUi): rename visible strings to Trolli Hand Tools, apply
STYLE.md, add tabs Home (mode switches from `gaze/trolli-tools`), Gaze, Touch, Record, About (credits and licences).
Retire the separate tab program. Rendered pictures of every tab for review before any headset step.

**F. One installer (Sonnet, after D).**
In `trolli-tools/`: new component "Hand tracking" that installs the fork's bundle (sha256 pinned) with
`frame_install.sh install-prebuilt`, offers the on-headset model build with the non-commercial note, upgrades from
stock UmeFrame and from today's file swaps, and can go back to stock. Remove "Hand driver" and "3D hands fix" as menu
items. Rehearse against fake home folders for the three starting states. Tests in `trolli-tools/tests/run.sh`.

**G. Move the headset code into the fork (Sonnet, after Trolli's OK on layout).**
Move `gaze/`, `touch/`, `recorder/`, `trolli-tools/`, `docs/STYLE.md` from frame-hand-tests into the fork with
history-free copies and working CI; leave `train/`, `bench/` and research docs; fix links both ways.

**H. Simple docs (Sonnet).**
One page per repository that a non-developer can skim in two minutes: what it is, what works today, how to install,
how to undo, what we are working on, who it builds on. No internal names (STYLE.md section 13). Detailed docs stay
below it and are linked. Check every claim against STATUS before writing it.

**I. Clean-up after the squash merge (Sonnet).**
After Trolli merges PR 21: close the old pull requests with a one-line note, list the branches to delete for Trolli
(all `claude/...` branches whose work is in main and whose threads are finished), restart active threads' branches
from main.
