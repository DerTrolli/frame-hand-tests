# Guidebook: how work on Trolli Tools is planned, delegated, checked and reported

Written 2026-12-21 for the coordinator and every work thread. Every thread reads this before it starts and follows it.
If Trolli says something different in a thread, Trolli wins; write the change into this file the same day.

Sources: Trolli's standing rules (project instructions, Dec 17 and Dec 19), the token rule book
(`AGENT-TOKEN-RULES.md`, uploaded Dec 13), [PROMOTION-RULES](PROMOTION-RULES.md), [DELIVERY-CHECKS](https://github.com/DerTrolli/frame-hand-tests/blob/claude/project-thread-lpgvfl/docs/DELIVERY-CHECKS.md)
(on the app branch until it merges), and the mistakes listed in section 10.

## 1. The goal everything serves

1. **Hand tracking on the Steam Frame that is clearly better than stock UmeFrame**: our own hand finder trained on our
   own recordings, then finger correction. This is the main objective (Trolli, Dec 16).
2. **Trolli Tools**: one installer and one SteamVR tab that friends can use, in one style
   ([STYLE](STYLE.md)), with the recording area hidden behind an opt-in.
3. **Frame Cord**: Discord on the Frame with voice and Go Live, shareable with friends.
4. Gaze select, touch and eye calibration: built, parked until hand tracking is good.

A task that does not move one of these forward needs Trolli's OK before it starts.

## 2. Hard rules (Trolli's words, short)

| # | Rule | Since |
|---|---|---|
| R1 | **Never estimate.** Report a number or a state only when it was read from a log, a file, an API or the device in this turn. Otherwise write "not verified yet" and give no guess. Corrections after the fact are not acceptable. | Dec 21 |
| R2 | Say what a number covers: which run, which data set, how many pictures or takes, which date. Never compare numbers from different sets. | Dec 20 |
| R3 | "Running" only after the first progress line of the job was seen. "Done", "merged", "installed" only after checking the result (exit code, API, hash on the device). | Dec 20 |
| R4 | Fact-check Trolli too. Say when Trolli is wrong or when you are unsure, then research and write the finding down. | Dec 17 |
| R5 | No tech facts from memory alone. Search for current evidence and cite it in the doc. | Dec 17 |
| R6 | One style for everything ([STYLE](STYLE.md)). Extend the style sheet for a new case; never invent a one-off look. | Dec 17 |
| R7 | Document as you go: README, STATUS and DECISIONS of the repo, the area's state doc in [docs/state](state/), and the key fact in project memory. | Dec 17 |
| R8 | Follow [PROMOTION-RULES](PROMOTION-RULES.md) for anything that touches the tracker, driver or viewer. | Dec 19 |
| R9 | Only better versions ship. No switch to bring back an old version; the old one is removed. | Dec 21 |
| R10 | No headset delivery until builds, automated tests, the DELIVERY-CHECKS walk and a rendered, eye-checked look at every changed screen have passed. | Dec 14, Dec 20, Dec 21 |
| R11 | One combined headset update and one SteamVR restart per round. No piecemeal installs. Never switch a feature on by installing it. | Dec 14 |
| R12 | Model tiers from the rule book. Fable only when Trolli asks, or as a short consult on a problem Opus could not solve. | Dec 17 |
| R13 | Public repositories never get recordings, serial numbers, guest names, family details, IP addresses or home paths that identify people. | Dec 13 |

## 3. Environments: where each kind of work runs

| Environment | What it can do | What it cannot do | Use it for |
|---|---|---|---|
| **Cloud thread** (this kind) | Git and `gh api` REST on the four repositories; draft PRs; Python and C++ builds on a few CPU cores; read and write project files; web search | No SSH to the PC, laptop or Frame. No GPU. Cannot download GitHub Actions artifacts. Branch deletes are refused (403). GraphQL `gh` commands are refused. | Code, tests, docs, reviews, offline checks, runbooks, research |
| **PC Remote Control thread "Run commands on Frame and PC"** | Runs on Trolli's PC: GPU training, labelling, kit builds, voice renders, copying to and from the Frame (`ssh frame`) and the NAS, CI artifact downloads | Pauses when idle; nothing runs while the PC is off. Trolli uses the PC while awake. | Every PC and Frame command. Cloud threads send exact commands to the coordinator, who relays them |
| **Laptop Remote Control thread "Run jobs on the laptop server"** | CPU jobs on the laptop server: finger labelling, evals, sheet builds | No GPU training worth the time; loud fans | Long CPU jobs while the PC is busy or off. Stop all jobs when Trolli goes to bed |
| **Frame** | Reached only through the PC thread | No heavy jobs while worn; sleeps 5-8 min after it is taken off; installs need it awake | Installs, read-only checks, announced time-boxed tests |

Rules for picking:

- A task that needs a device gets a cloud thread for the code **and** uses the PC or laptop thread for the commands.
  Never start a second Remote Control session for the same machine.
- A command is sent as one block with: what it does, how long it takes, how to see it is working, how to stop it,
  and what to send back. The PC thread runs it, checks the first progress line, and only then says "running".
- Files move between the cloud and the PC through the project files folder; anything large (recordings, models) goes
  PC to NAS, never through the cloud.

## 4. Which model and agent for which task

The thread's own model is chosen when the thread is started. Subagents inside a thread follow the same table.

| Task in this project | Thread model | Subagents | Effort |
|---|---|---|---|
| Relaying commands, copying files, running a runbook step by step | Sonnet | none | medium |
| Training chain operations (start, watch, collect results, write the morning report) | Sonnet | none | medium |
| Recording app features, fixes, tests, kit runbooks | Sonnet | Sonnet for narrow reviews (2 runs per lens) | medium |
| Menu and screen design, new flows | Opus for the plan, then Sonnet builds | Sonnet first-time-user walk with pictures | high for the plan |
| Tracker, driver or viewer patches (fork) | Opus | Sonnet reviewers per lens | high |
| Unknown-cause bugs on the device (crashes, tracking loss) | Opus | Haiku to pull and summarise logs | high |
| Model training design, data rules, benchmark method | Opus | Sonnet to check pictures (Trolli: Sonnet for images) | high |
| Labelling quality checks on pictures | Sonnet | Sonnet readers, own look at doubtful ones | medium |
| Docs and status updates | Sonnet | Haiku for mechanical edits across files | medium / low |
| Translation (German lines) | Haiku drafts with a glossary | Opus reviews and lists bad lines | low / medium |
| Cross-repo consistency or bug review | Sonnet lenses (2-3 runs each) | merged and verified by one Opus pass | medium |
| Research with web sources | Sonnet | Haiku scouting | medium |
| Big coordination, this guidebook, final verdicts | Opus | as above | high |

- Start at the cheapest tier a check can catch. Two failed checks: move up one tier.
- At most 3 rounds per item; if open problems do not drop, stop and ask Trolli.
- Every subagent gets a 3-5 line brief: goal, what is decided, what is ruled out, what to return. Tell it
  "Do not call the advisor tool." Trolli allowed parallel threads (Dec 16), so the rule book's "2 agents at once"
  applies per thread, not to the whole project.

## 5. How a thread is set up

Every thread gets, in its first message:

```
Task: <one sentence, a single result>
Done when: <checkable end state: a merged PR, a file with given content, a verified number>
Environment: cloud | PC thread | laptop thread (and which repo branch it owns)
Model: <from section 4>
Owns: <files, branch, PR numbers it may change>
Does not touch: <other threads' files>
Read first: docs/GUIDEBOOK.md, docs/state/<area>.md, project memory <file>
Report to: coordinator (and which thread waits for the result)
```

- One goal per thread. Several separable goals mean several threads.
- One owner per branch and per file area (section 7). A thread that needs a change in another area asks that
  thread through the coordinator.
- A thread with no work left resolves itself. A thread waiting on Trolli says exactly what it needs, once.

## 6. Checking before reporting (the "never estimate" checklist)

Before any message to Trolli or the coordinator, each line must hold:

1. **Source.** Every number and state names where it was read: a log line, a file path, a PR, a command output.
2. **Coverage.** A score says the run, the data set and its size (for example "r4_third_s1 on the 41,439 check
   pictures of all days"). A test-set number says which sessions and takes went in. If the set was smaller than
   intended, say so in the first sentence, not as a caveat at the end.
3. **Same set.** Rankings compare models on the same pictures with the same settings. Each run's own validation
   numbers are not comparable across runs.
4. **Live state.** "Running" needs a progress line seen after the start. "Merged" needs the API to show it.
   "Installed" needs the hash or version read from the Frame after the install. "Deleted" needs the object gone.
5. **Time.** Times are in Trolli's time zone (CET) and come from the log, not from arithmetic in your head.
6. **Other threads' claims** are checked before they are passed on. If they cannot be checked, pass them on as
   "thread X reports ..., not verified".
7. **Unknown stays unknown.** "Not verified yet" with the step that would verify it. No ETA unless the job prints one.

## 7. Areas, owners and where the code lives

| Area | State doc | Code | Owner thread (Tuesday plan) |
|---|---|---|---|
| Hand finder training | [state/hand-finder.md](state/hand-finder.md) | `train/`, `bench/` (PR 32, 37) | Hand finder training |
| Recording app | [state/recording-app.md](state/recording-app.md) | app branch `claude/project-thread-lpgvfl` (PR 28) | Recording app |
| Menu and Trolli Tools | [state/menu.md](state/menu.md) | `trolli-tools/`, PR 49 | Menu |
| Driver, fork, NPU | [state/driver-fork-npu.md](state/driver-fork-npu.md) | trolli-hand-tracking | Fork and integrated build |
| Hardware video encoder | [state/hw-encoder.md](state/hw-encoder.md) | PR 39, 47, 48 | parked |
| Finger teacher | [state/finger-teacher.md](state/finger-teacher.md) | PR 45 | Finger teacher |
| Frame Cord | [state/frame-cord.md](state/frame-cord.md) | frame-cord | Frame Cord |
| Gaze and touch | [state/gaze-touch.md](state/gaze-touch.md) | `gaze/`, `touch/`, fork PR 6, 7 | parked |
| Babble fork | [state/babble.md](state/babble.md) | Babble-Frame-Runtime | parked |

## 8. Machines and jobs

- **PC:** one heavy job at a time, at most 4 workers, `nice 19` and idle IO, check free RAM first (total use up to
  29-30 GB of 31 is fine, more is not), queue the rest in one chain. The PC belongs to Trolli while Trolli is awake;
  training runs when Trolli says so (usually overnight) and stops by the time Trolli gives.
- **Laptop:** `nice 10`, work only in its lab folder, leave a few GB of RAM free, never touch the services that already
  run there. Stop our jobs by process id when Trolli goes to bed (fans).
- **Long chains:** stop on the first error, write a morning report, and are checked within 15 minutes of starting
  (first epoch or first labelled take seen). A chain that fails at night must be visible in the morning report's
  first line.
- **Frame:** no heavy job while worn (Dec 14 and Dec 17 crashes); copy recordings to the PC first, verify checksums,
  only then delete on the Frame; keep the Frame awake for installs (ask Trolli to press power once and leave it on the
  desk).
- The router restarts at night around 03:20-03:30; cloud-to-PC links drop then, LAN jobs survive.

## 9. Headset delivery

1. All code merged into the one build branch for this round; tests green in CI.
2. [DELIVERY-CHECKS](https://github.com/DerTrolli/frame-hand-tests/blob/claude/project-thread-lpgvfl/docs/DELIVERY-CHECKS.md) walk passes; every changed screen rendered in English and German and
   looked at by eye (a Sonnet image check plus your own look at anything it flags).
3. One runbook: PC prep, unworn checks, backup, install, one SteamVR restart, self-check (hashes, versions, app
   starts, tab opens upright twice), then the first worn step. Every step has its expected output.
4. Trolli is asked only for steps that need a person. One instruction at a time; wait for "ready" (a thumbs-up on the
   "say ready" post counts).
5. Each test is announced, time-boxed (about 30 s for risky features) and switches itself off.
6. The result of every device test is written into the area's state doc and `STATUS.md`, failures included.

## 10. Mistakes we made and the rule each one created

| Date | What went wrong | Rule now |
|---|---|---|
| Dec 14 | Touch beta switched on live broke passthrough and the laser | R11, announced time-boxed tests |
| Dec 14, Dec 17 | Heavy jobs on a worn Frame killed the compositor / head tracking | Section 8, Frame |
| Dec 15 | Training plus 4 labellers froze the PC for 2 minutes | Section 8, PC |
| Dec 18 | Install failed because the Frame was asleep | Keep it awake for installs |
| Dec 20 | Night chain failed at 04:46, reported as running, found at noon | R3, chains checked within 15 min |
| Dec 20 | Branch deletes reported as done although the API refused them | R3: "deleted" needs the object gone |
| Dec 20 | Empty leftover run folders made the next chain skip two runs | Chains treat a folder without results as not done |
| Dec 20 | Test-set numbers were reported for one take group as if for the whole test room | R2, coverage in the first sentence |
| Dec 20 | Several "corrections" to earlier numbers | R1 |

Add a line here every time something goes wrong, in the same change that fixes it.

## 11. Reporting

- Lead with the result or the one question. Short, plain sentences. No replay of the work.
- Keep the task sheet (an artifact Trolli watches) current whenever a task changes state.
- Every reply that delivers a file links it. Every number follows section 6.
- When a thread finishes, its state doc, the repo STATUS and project memory are updated before it reports done.
