# State: Frame Cord (Discord on the Frame)

Written 2026-12-21 (cloud). Sources: DerTrolli/frame-cord (`docs/STATUS.md`, releases, PRs), the Frame Cord threads.

## What it is

Vesktop (open-source Discord client) built for the Frame with a patch queue, a launcher with an update check on every
start, hardware H.264 Go Live of the headset view, and an installer. GPL-3.0, its own repository.

## State

| Item | Value | Source |
|---|---|---|
| Newest release | `app-v1.7.2-frame.24`, published Dec 20 (PR 5 merged, CI green): the app quits cleanly on TERM/INT/HUP and logs its start environment | frame-cord thread, Dec 20 23:44 UTC; release on GitHub |
| On the headset | **Not verified.** The launcher picks up frame.24 on the next app start. Last confirmed device build: frame.23. | frame-cord STATUS |
| Go Live | Hardware H.264 since Dec 14 (frame.6): about 7 % of a core for the encode at 720p30; Vulkan scaler stays default (Dec 20 A/B in Beat Saber, no stutter) | frame-cord STATUS, Dec 20 |
| Biggest cost left | The renderer, about 53 % of a core while streaming | frame-cord STATUS |
| Friend-ready build | PR 4 (frame.25: welcome screen, friendly installer, `--check`, README), draft since Dec 18. Needs a version rebase now that frame.24 is published. Merging it publishes a release (Trolli's call). | PR 4 |

## Docs

README, CONTRIBUTING, ARCHITECTURE, TESTING, STATUS and DECISIONS exist on `main`. STATUS is a dated log; a current
state summary is at its top since 2026-12-21.

## Open decisions (Trolli)

1. Merge PR 4 (publishes frame.25 for friends).
2. Floating window: own SteamVR overlay (built as opt-in `FRAME_CORD_OVERLAY=1`) vs Steam's detach.
3. Mute gesture (fist near the face) and an optional controller menu: probe built (frame.22), design not started.

## Next fixed tasks

1. Rebase PR 4 onto frame.24, bump to frame.25, tests green; then wait for Trolli's merge go.
2. Renderer CPU profile during a live Go Live, with and without the self-preview (needs Trolli in a call).
3. Confirm on the headset which build runs after the next start (read `app.log` version line).
