# State: Trolli Tools menu and installer

Written 2026-12-21 (cloud). Sources: GitHub, the menu thread's messages, project memory `menu-redesign.md`.

## What it is

Two things share the name:

1. **The installer menu** (`trolli-tools/`, version 0.2.0 on `main`): one curl line on the Frame, pick a tool, install
   or remove it. It follows `main` on every start.
2. **The Trolli Tools tab** in the SteamVR dashboard: the screens of the Hand Recording app plus everyday settings.

## State

| Piece | State | Source |
|---|---|---|
| Installer 0.2.0 | On `main` since Dec 18 (PR 21). Tests: 171 passed in the Dec 19 cloud run. Version 0.1 was tried on the headset Dec 14-15; 0.2.0 never was. | [STATUS](../STATUS.md) |
| Tab redesign | Draft PR 49 (branch `claude/project-thread-rwbbb8`, head 09bd665, based on the app branch). Home for everyday users; recording, game modes and storage behind the opt-in "Help improve hand tracking" (on for Trolli's headset). Renders in English and German with 0 layout problems (menu thread, Dec 20). **Not installed.** | PR 49, plan page "Trolli Tools menu redesign: plan and mockups" |
| Settings | Language plus the Help row only. No switches for older versions (Trolli, Dec 21). 3D hands and finder settings live in `driver.txt` and are not in the tab. | `menu-redesign.md` |
| First-time-user walk | Sonnet agent with no project context, report `menu-redesign/walk1/REPORT.md`; the recorder and voice items went to the app thread and are in 49f2b52. | menu thread |

## Open decisions (Trolli)

From [DECISIONS](../DECISIONS.md) "Open": rename the repository to `trolli-tools`; a `stable` release channel;
publish a public tab kit (which voice); one program with the fork (ONE-PROGRAM-PLAN); Babble model licences.
The status-line wording for the finder ("Improved finder") is not decided.

## Next fixed tasks

1. Run the DELIVERY-CHECKS walk on PR 49 merged with the newest app head, then include it in a combined update when
   Trolli says go.
2. First headset run of installer 0.2.0 on a clean path (unworn, read-only `--check` first).
3. Hand tracking still shows "soon" in the installer: change only after promotion stage 3 (fork `main`).
