# NPU A/B/C test on UmeFrame 1.2 (for upstream PR 14)

Goal: real numbers for upstream [PR 14](https://github.com/Minty245/UmeFrame/pull/14), the cdsp_hmx NPU image
backbone. The test compares it with UmeFrame 1.2's normal CPU backbone, and with our own NPU changes on top, using
what upstream's CONTRIBUTING.md asks for. The earlier numbers (Dec 19) came from one 60 s run per mode on our fork
build, not from 1.2 or PR 14 alone.

## Arms (fork DerTrolli/trolli-hand-tracking)

| Arm | Branch | What runs | `umetrack_backbone` |
|---|---|---|---|
| A | `claude/npu-ab-base` (9ebfb26) | UmeFrame 1.2 (6d71622) | `ncnn_int8` (CPU, default) |
| B | `claude/npu-ab-pr14` (547015a) | A + PR 14's two code commits (5eaec82, c361530), ported to 1.2 | `cdsp_hmx` |
| C | `claude/npu-ab-ours` (4c0c3ee) | B + our NPU changes from `trial-npu-pr14` (empty-slot mask, ncnn fallback after 3 failures, 10 s status line, setup script) | `cdsp_hmx` |

- All three carry one measurement-only commit (9ebfb26): a log line every 10 s with the backend time p50/p95 and how
  often each hand was in the sent packets. 1.2's own 10 s line only has avg/max, and we need p95. Nothing else changes.
- Porting PR 14 to 1.2 had one conflict. 1.2's `Backbone::run` gained an `active` (empty-slot) argument, and PR 14's
  NPU path ignores it, as the PR does. PR 14's README change was left out: CONTRIBUTING says README.md is generated.
- PR 14 only adds a branch for `cdsp_hmx`; its ncnn path is the same code as 1.2. So the B build with `ncnn_int8`
  would equal A. We still run A from the plain 1.2 build, which is the cleanest baseline. Switching arms costs the same
  either way: one tracker restart, no SteamVR restart.
- The Hexagon kernel (`src/cdsp/*`) and `cdsp_hmx_backbone.cpp` are byte-identical in B and C. The NPU firmware patch
  already enabled on the Frame serves both.
- Builds: Release runs 51080006593 (A), 51080012057 (B), 51080018212 (C). Every job passed, including the arm64 build
  and `fht_tests`. On x64, `fht_tests` passes on all three, plus a new `test_time_hist`.

## On the Frame

`bench/npu_ab/npu_ab.sh` only swaps the tracker binary and the `umetrack_backbone` line. The installed driver, viewer
and settings stay as they are.

1. **Unworn:** `prep` (backup), then `bench` (fht_hmx_bench, NPU vs CPU accuracy and speed), then `check` (each arm
   starts, loads its backbone, runs 25 s without NPU errors).
2. **Worn:** `run` in the order ABCCBA. Each arm gets 20 s of rest while the tracker switches, then 75 s with both
   hands up. Short spoken cues (`cues/*.wav`, `render_cues.sh`, Kokoro bm_fable): "rest", "hold up", then "open" and
   "close" in turn every 3 s (`--pace-s`), on the same clock in every part so the load is equal, and "that's all". The
   order cancels out slow drifts such as heat and battery level. About 10 minutes in total.
3. At the end the old tracker and config go back by themselves, and `collect` packs the journal and marks.

## Measured (`npu_ab_report.py`)

Per arm, from the tracker's own 10 s lines that lie fully inside a "hands up" window:

- power (battery line, must say Discharging)
- tracker CPU (% of one core)
- sets/s tracked (confirms the same tracking frequency)
- backend avg and p95
- share of packets with each hand (confirms the same conditions)
- dropouts (upstream's "dropout watch" lines: a hand missing for more than 200 ms)
- NPU trouble:
  - C has a failure counter.
  - B only logs an error line when the error text changes, so B's count is a lower bound.

The report shows each run's median, so you can see how much the repeats differ.

- Power is the size of the battery flow. The tracker logs it negative while discharging (seen on the Frame, Dec 22).
- Cut-off parts never count. `run` writes `planned_s` and `full` per part, and a stopped part gets `full=0` and a
  "CUT OFF" log line. For older marks without that column, a part that lasted less than 95% of the longest part is left
  out. `--skip-runs` leaves out more runs by number. Left-out parts are listed in the report.
- "Tracker CPU" is a share of one core's time, so it also moves with the CPU clock. In the first round it fell in
  every part over the 75 s (first to last counted window: A 70 to 48%, B 36 to 12%, C 55 to 17%), which is why the alternating order matters.

## Limits

- One tracking frequency (whatever is set, normally Default), one person, one headset. CONTRIBUTING asks for every
  frequency for behaviour changes; that would multiply the time worn. A follow-up at 90 Hz is the next step if
  wanted.
- Hands held up and moving slowly is a steady load, not games. It is enough for power and CPU, not a full feel test.
  The general cases (dashboard, OpenXR games, Steam Link) are not part of this test.
- The test runs on the installed driver (fork dev-9fdda88, packet v5 like 1.2), not upstream's 1.2 driver. The
  driver is the same for all arms.
