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

## Results

### Round 2, Dec 23 (the result)

Full ABCCBA, worn, sitting, on battery. Every part ran its full 75 s (`full=1` in marks), giving 7 counted 10 s windows
per part and 14 per arm. The journal shows each part's own backbone line (A `ncnn (ncnn_int8)`, B and C
`CDSP HMX (cdsp_hmx)`), and the old tracker came back at the end (dev-9fdda88, 687ef625e87c1d8c).

Conditions: in front of a PC screen playing a video (light and movement in view). Hands up meant palms facing the
headset, opening and closing every 3 s on the voice. At rest, hands were on the thighs. The report was regenerated from
the data with `npu_ab_report.py` (bfc3877) and is identical.

| | A: 1.2 CPU | B: + PR 14 | C: B + ours |
|---|---|---|---|
| Sets/s tracked (all windows) | 29.9–30.1 | 29.9–30.1 | 29.9–30.1 |
| Backend p95, median (range of windows) | 15.50 ms (14.75–16.75) | 11.00 ms (10.75–11.25) | 10.75 ms (10.50–11.00) |
| Backend p50, range | 8.25–12.50 ms | 9.25–9.75 ms | 9.25–9.75 ms |
| Backend max, range | 16.4–24.3 ms | 11.0–15.4 ms | 11.0–15.6 ms |
| Tracker CPU, median (part medians) | 66% (66, 68) | 32% (30, 34) | 28% (28, 29) |
| Power draw, median (part medians) | 8.91 W (8.45, 9.80) | 8.66 W (8.42, 9.07) | 9.08 W (9.06, 9.10) |
| Hands in packets | 100% / 100% | 100% / 100% | 100% / 100% |
| Dropouts > 200 ms | 0 in 2.5 min | 0 in 2.5 min | 0 in 2.5 min |
| NPU failures | n/a | 0 error lines (lower bound) | 0 of 3388 runs |

What it shows:
- The NPU backbone cuts the tracker's CPU to about half (A 66% vs B 32% of one core). The two parts of each arm agree,
  and the arms don't overlap in part medians.
- The NPU makes frame times steadier: p95 11.00 against 15.50 ms, and the worst window max 15.6 against 24.3 ms. The
  per-window p95 ranges don't overlap. The p50 is about the same (A's median p50 spreads more).
- Power: no difference shown. A's own two parts are 1.35 W apart, more than any gap between arms. The power rose over
  the session (part 1 8.45 W, part 6 9.80 W), so drift is larger than the effect.
- C vs B: C's CPU is a little lower (28 vs 32%), but within one part's spread, so not shown. C had no hand losses this
  time. Round 1's hand losses in C did not repeat in either C part.

Tracker CPU is a share of one core's time. In round 1 it fell within every part. The ABCCBA order balances that.

### Round 1, Dec 22 (pilot, kept separate)

Runs A, B and C once each; run 4 (C) was stopped after 16 s and is left out. Report:
`hand-tests/umeframe-port/npu-ab-results/report-20261222-runs1-3.md` (project files). It agrees on p95 (A 14.5–16.25,
B/C 10.25–11.25 ms). It isn't pooled with round 2: ABC alone isn't balanced, and it was another day and battery level.
C lost hands 4 times in its full part (including the right hand for 16.6 s) and twice in the cut part. Not seen again.

### Fixes found by the runs
- Round 1: 1.2 logs the battery as negative while discharging, so the report read no power. Also, a stopped part was
  logged "done". Both fixed in bfc3877.
- Round 2: the first start stopped about 2 s after switching to A ("arm A didn't start"). Cause (reproduced in a test,
  not checked against that start's journal, which isn't in the result): `--since` works in whole seconds, so the old
  tracker's 10 s "frames/s" line could fall in the restart's second and pass the health check at once. The backbone
  line wasn't logged yet, and with `pipefail` grep's "no match" failed the arm. Fixed in 613e15a: only frames after the
  last "Started" line count, and the log-only lines can't fail a switch.

## Upstream PR 14 update (Dec 24)

PR 14 was rebased onto upstream main 40f8e19 (after 1.2.0) and is now three commits: 623fc4d (the backbone, same
kernel and upload code as the two commits we measured), 8b1bfcb (new) and 182f3b4 (README). 8b1bfcb adds what our arm C
did, in upstream's own code:

- Empty slots are skipped inside `CdspHmxBackbone`, and the inactive result is cached once. Ours sent one empty crop
  to the NPU on every run.
- `ncnn_fp16` is used when `cdsp_hmx` can't load, in the umetrack backend and the Meta detector. Ours did it in
  `Backbone::load`.
- It switches to `ncnn_fp16` after 3 failed runs in a row, behind an atomic flag and a mutex. Ours wasn't thread-safe.

What this means for the numbers: arm B (Dec 23) is still PR 14's NPU without the mask. The new PR is close to arm C,
but not the same code, so it is not measured as such. Fork draft PR 13 (`claude/npu-upstream-v2`, on the 1.2 port
branch) swaps our three changes for 8b1bfcb and keeps only our 10 s status line. `npu_ab` now also catches upstream's
fallback lines.

### Dec 25: fallback checked on the headset, PR 13 is the daily build

- Unworn on the Frame, all with arm D: `check CD`, `fallback load` (the NPU failing at start) and `fallback run`
  (every NPU run failing, with a hand in view) all passed. Each time the tracker carried on in `ncnn_fp16` at 30 sets/s
  without restarting. That makes this the first headset run of upstream's 8b1bfcb fallback.
- Fork PR 13 (`dev-17234ee`, tracker 42e4c3c5251ba767) is now the daily build on the Frame, running on the NPU with
  0 failures. The driver, config and model are unchanged.
- The worn C D D C run hasn't happened yet. Before it, `npu_ab.sh prep --new-backup` (2ff2de7) replaces the
  `~/npu-ab/backup` from Dec 22 (687ef625) with the running daily tracker, so `restore` puts back 42e4c3c5. It refuses
  while a test arm is the running tracker. Runbook: project files `hand-tests/umeframe-port/NPU-CD-RUNBOOK.md`. PC side
  is now `~/Trolli-Hand-Tracking/frame-installs/npu-ab/`.

## Upstream closed PR 14 (Dec 28)

On Dec 28, Minty245 closed PR 14 without merging. They said they won't merge it as it is, because they want NPU access
to go through an external program for compatibility. They pointed to Hexecutor
([Futuremappermydud/hexecutor-frame](https://github.com/Futuremappermydud/hexecutor-frame)) and said they would work
on it there. The PR's code didn't change after Dec 24 (head still 182f3b4), and upstream main (43296a2) has no NPU
code.

What Hexecutor is, from its docs (branch `monorepo/hexecutor`, 3ecf66e, Dec 24):
- A broker daemon, `hexecutord`. Apps send it jobs over a Unix socket.
- It installs with sudo once, together with a kernel module (`cdsp_mem.ko`) built for the exact kernel.
- Its install doc says the one-line installer only works once release bundles are uploaded, and none were found.
- It already lists hand-tracker graphs among its workloads.
- License: LGPL-3.0-or-later, with GPL-2.0 for the kernel module.

What this means for us:
- Fork PR 13 (installed Dec 25) stays our own NPU build. It no longer tracks an upstream PR, so the step "offer it
  upstream first" doesn't apply any more.
- When upstream ships NPU access through Hexecutor, we switch to that and drop our `cdsp_hmx` path. Until then we follow
  zymooll's new repo (next section).
- The worn C D D C run was meant to give upstream numbers for PR 14's new version. That reason is gone. D's fallback is
  already checked on the headset (Dec 25), and D's code is what runs daily. The run is on hold, and Trolli decides
  whether it's still wanted.
- Risk to check before trying Hexecutor: it and our `cdsp_hmx` both take the CDSP, and our setup also changes the DSP
  firmware drop-in. They are unlikely to work side by side. Use one or the other.

## The NPU work moved to its own repo (Dec 28)

Later on Dec 28, zymooll wrote on PR 14 that the work now lives in a standalone repo for NPU research:
[zymooll/UmeFrame-NPU](https://github.com/zymooll/UmeFrame-NPU). Its `main` (425f886, checked with git) is upstream
v1.3.2 (43296a2) plus:
- 04b02da and 214332a, the same code as PR 14's 623fc4d and 8b1bfcb (`git range-diff`: identical);
- 882c9a8, the README;
- f16d130, the "v6" kernel. It goes back to a single DSP thread (htid 4) and drops the 3-thread wake through Valve's
  firmware slot. During each NPU run it raises the Q6 AXI master clock from 19.2 MHz to 750 MHz by writing the Core2 PLL
  and AXIM RCG registers, and puts the old values back afterwards. `FHT_HMX_AXIM=stock` turns the boost off. zymooll's
  report gives the umetrack backbone as 7.68 ms on v5 and 4.56 ms on v6, on their headset (not measured by us);
- 425f886, a README rewrite plus installs from a source folder or a GitHub archive.

What we did:
- Ported f16d130 into fork draft PR 15 (`claude/npu-zymooll-v6`, stacked on PR 13). It applied with no conflicts. The
  kernel compiles with no warnings to 14,080 bytes (limit 45,056). This used clang 18 with `-mv73` as a stand-in, since
  clang 18 has no v75 target; the real build happens on the Frame. It is not installed. Installing it means running
  `cdsp_hmx_setup.sh enable` again, because the kernel changes, not only the tracker.
- 425f886 was not ported: our bundle already ships `fht_hmx_bench` and `src/cdsp`.
- The daily "UmeFrame watch and fork sync" task now also watches UmeFrame-NPU. When its main moves, the task ports new
  NPU commits onto a `sync/npu-*` branch and builds it. The task never installs anything.
- Before a worn v6 run: clock register writes are new, so watch power and temperature, and keep `FHT_HMX_AXIM=stock`
  as a quick way back.
- Not done: our fork has no UmeFrame 1.3.x yet. The daily sync is stuck because fork main can't fast-forward (it has 2
  extra docs commits), which is waiting on Trolli's fork main decision.

