# State: Hand Recording app

Written 2026-12-21, updated 2026-12-26 (cloud, no device access). Sources: project memory entries written right after each install,
the app thread's messages, GitHub.

## What it is

The in-headset app (Trolli Tools tab) that records hands for training: groups in three families, voice prompts in
English and German, guide hands (ghost hands), a live hand check, game modes, a test-set mode for the frozen benchmark,
named rooms and light levels. Docs: [recorder/handrec/README](../../recorder/handrec/README.md) (on the app branch),
[GHOST-HAND](../GHOST-HAND.md), [GAME-MODES](../GAME-MODES.md), [DELIVERY-CHECKS](https://github.com/DerTrolli/frame-hand-tests/blob/claude/project-thread-lpgvfl/docs/DELIVERY-CHECKS.md).

## On the headset

| Item | Value | Source |
|---|---|---|
| App | kit b01a7df (frame-hand-tests PR 51), kit sha256 starts 93701d8a, installed Dec 21 14:32 CET: new "Still open" screen; consent still v4. Not worn-tested yet. Previous app kept as `handrec.before-mon21` | install report (coordinator, Dec 21), `hand-tests/handrec/INSTALL-MON-DEC21.md` |
| Start and stop | `~/.local/share/trolli-tools/handrec/trolli-tab run|stop|status` (no systemd unit; never `systemctl`, never `pkill -f` with a pattern that matches the ssh command) | same |
| Test rooms | one test room only (the frozen benchmark room) | `hand-recording-rooms.md`, Dec 20 15:23 CET |

## Update Dec 26

Kit c74aa51 (Dec 23) puts new training takes on every third frame, compressed with the hardware H.265 encoder after
set-down. First worn group passed; compression after set-down failed because the headset slept. Fixes (be59881, 232d561:
sleep inhibitor while encoding, screens off) were built Dec 23; the app was stopped that evening. Which kit runs now:
**not verified**. The eye test (PR 56, stacked on the app branch, do not merge) runs unpackaged from `~/eyes-test`,
version 5436284; its screen check still fails, a fix is coming. PR 51 was closed Dec 26: its commits are in PR 28.
Merging PR 28 to `main` waits for the app thread to finish the fix that is coming.

## Built, not installed

| Commit | What | Blocker |
|---|---|---|
| 5cfa52b | Practice run for first-timers (records nothing) | none |
| 49f2b52 | Guest words (3 rules, how to stop, "Round n of m", end line, plain names) and consent v5 | Trolli must OK the consent v5 wording; everyone agrees once more |
| PR 49 (menu redesign, on top of the app branch) | Home / Settings / Help structure | see [menu.md](menu.md) |
| PR 43 | Game scoring 2 (grid-cell board) | Trolli's review |
| PR 48 | Live hardware encode, app side | test branch, do not merge (see [hw-encoder.md](hw-encoder.md)) |

The Dec 21 kit (b01a7df) added the "Still open" screen (room + light + posture + groups that would help most). Which of
the commits above it contains is listed in `INSTALL-MON-DEC21.md` section 1; consent v5 is not in it.

## Code and branches

- The app lives on `claude/project-thread-lpgvfl` (draft PR 28, head 49f2b52). It is **48 commits ahead of `main`**;
  `main` holds the Dec 18 state. Ghost, game and menu branches are based on this branch, not on `main`.
- Tests (app thread, Dec 20 18:06 CET): full suite 474 passed and 6 failed before the wording update; the 6 old wording
  tests were updated and pass. One voice test (`test_kokoro_and_every_sentence_listed`) fails on the base branch
  (menu thread, Dec 20). Not re-run here.
- Voice files: German lines `hand-tests/german-voice/lines_de-dec20g.json` (538 lines); new English lines listed in
  `new-en-dec20g.json`. Renders happen on the PC (Kokoro English, Piper Thorsten German).

## Open decisions (Trolli)

1. Consent v5 wording (shown in the app thread, Dec 20 18:06 CET).
2. Game scoring 2 (PR 43): board ranks by grid cells or by points.
3. Wall distance for group 18 (0.50 m from the shoulders is an estimate): do the ghost fingertips sit on the wall?
4. Live hand-shape check: plan only (`hand-tests/handrec/PLAN-LIVE-SHAPE-CHECK.md`); needs a small extra model.

## Next fixed tasks

1. Bring the app branch onto `main`: merge PR 28 (and the merged ghost work in it) after a rebase onto `main`, so
   `main` is what runs on the headset. Done when `main` equals the installed app plus tests.
2. After the Monday update: write its result into this doc and `STATUS.md`.
3. Open review items from Dec 19: shared take reader (`takeio.py`), "clips" in the consent text.
4. Every new group, take, move or window rule gets its line in `test_workflow.py` in the same change.
