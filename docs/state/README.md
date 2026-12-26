# State docs, one per area

Each doc says what is on the headset, what is built but not installed, the open pull requests, the open decisions for
Trolli and the next fixed tasks. Every value names its source; "not verified" means nobody read it from its source
after the last change ([GUIDEBOOK](../GUIDEBOOK.md) section 6). Update the area's doc in the same change that moves
its state.

| Area | Doc | Thread state (2026-12-26) |
|---|---|---|
| Hand finder training | [hand-finder.md](hand-finder.md) | active (main objective) |
| Hand Recording app | [recording-app.md](recording-app.md) | active |
| Trolli Tools menu and installer | [menu.md](menu.md) | active |
| Driver, fork and NPU | [driver-fork-npu.md](driver-fork-npu.md) | active; waits on the fork `main` decision and a worn test |
| Hardware video encoder | [hw-encoder.md](hw-encoder.md) | parked (worn tests wait for Trolli) |
| Finger teacher | [finger-teacher.md](finger-teacher.md) | active, low priority |
| Frame Cord | [frame-cord.md](frame-cord.md) | active, small |
| Gaze select and touch | [gaze-touch.md](gaze-touch.md) | parked |
| Babble fork | [babble.md](babble.md) | active (eye expressions) |
