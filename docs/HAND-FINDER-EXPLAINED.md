# How the Trolli Tools hand finder is trained, from recording to headset

Written Dec 20, 2026 for Trolli. Plain-language tour of the whole chain, plus the planned finger correction model.
Sources are the repo docs named in each section (HANDOFF-hand-finder, FINDER-LIVE, BENCHMARK, COMPRESSION-DECISION,
STATUS, PROMOTION-RULES), `train/finder.py`, and the project notes. Where something is only a plan, it says so.
Scores are measured against a teacher model's boxes, not hand-checked truth, unless a section says otherwise.

## The whole chain in one picture

```
 HEADSET                         PC (RTX 4090) + NAS                                   HEADSET
 -------                         ---------------------                                 -------
 1 Record     2 Copy      3 Label      4 Check      5 Build       6 Train     7 Score      8 Export     9 Run live
 Hand         Frame ->    teacher      other        training      small       on never-    ONNX file    fht-trackerd
 Recording    PC, then    draws hand   people?      pictures      finder      seen         + threshold  asks our
 app          NAS         boxes        remove       (shards)      model       sessions                  finder first
 |            |           |            |            |             |           |            |            |
 raw camera   checksum    boxes +      reviewed     .npy per      model.onnx  finds /      finder.onnx  replace mode:
 video per    verified,   left/right   exclude      take on SSD   metrics     boxes /      + finder.json our boxes
 take         Frame copy  per frame    list                                   side         threshold    feed MediaPipe
              deleted                                                                                   landmarks + side
```

The model is small on purpose: 141 thousand weights, it looks at a grey 384 x 384 picture and answers three things:
where hands are (a heat map), which side each is (left or right), and a box around it.

## 1. Recording in the headset app

- The Hand Recording app (Trolli Tools tab) records the two lower "slam" cameras (1056 x 1024, about 90 pictures a
  second) and the two upper cameras (640 x 480, about 60 a second). Everything is saved raw: compression is off.
- A session is one person, one place, one light, and a set of **groups** (18 now): quick poses, crossing, lap, fast
  moves, no-hands stretches and so on. The app speaks the cue ("right hand, palm facing you"), counts down, records a
  **take**, and a guide (ghost hand) shows where to hold the hand.
- The take names carry the pose (for example `r_cross_back_sweep_2`). That name and the session name are the only
  labels a human provides. Everything else is made later.
- Guests are person numbers, never names. Test-room sessions carry `_bench` in the name and are never trained on (section 7).
- Why raw: the AV1 test showed the finder agrees 93 to 97% with raw (lap takes only 84.6%), and the later A/B runs
  (p2 holdout 96.4 vs 94.2, darkbed 84.8 vs 87.9, one seed) showed no real difference. Raw stays until you say
  otherwise ([COMPRESSION-DECISION](COMPRESSION-DECISION.md)).

## 2. Copying to the PC and the NAS

- The Frame sends sessions to the PC (about 68 MB/s over the PC's USB Wi-Fi dongle hotspot, against 8 MB/s on the mesh).
  Copies are checksum-verified, and only then are the Frame copies deleted.
- The PC folder is `hand-shots`; the NAS copy is `/mnt/nas/Trolli/Handtracking Data/`. Nothing on the PC is ever deleted.
- No heavy job runs on the Frame while you wear it (that crashed the compositor once).

## 3. Teacher labelling (OWLv2)

Nobody draws boxes by hand. A large model, OWLv2 (`google/owlv2-large-patch14-ensemble`), is asked for
"a photo of a human hand" on every picture.

```
 take video --> OWLv2 teacher --> boxes per frame --> rules --> labels
                (threshold 0.12,   (stride 2, fp16,    |        box + "left" / "right"
                 --max-area 0.45)   2 parts at once)   |        or "unknown side" or "skip"
                                                       v
                           rules (finder.py prepare): which box is the hand of the pose, using
                           the session's reference shot (resting hand spots = the other hand),
                           time filters for moving takes, ambiguous sides left open
```

- `label_queue.sh` labels each new session as soon as it is finished, one job at a time (about 2 minutes a take with
  fp16, stride 2 and two parts; the laptop was too slow for this).
- Traps we know: touching hands give one box (dropped); a hand not visible in a camera is skipped, not a "no hand";
  **lap frames without a box mean unknown, never "no hand"**; boxes over 12% of the picture used to be dropped, now
  the cap is 45%.

## 4. Exclusions and bystander checks

- `bystander.py scan` makes picture sheets (boxes with L / R letters on them). Reviewers (Sonnet agents, and you for
  the hardest ones) look for other people in the room and wrong letters.
- Doubtful moments go into a **reviewed exclude list** (JSON). `prepare` skips those spans. A hand of someone who did
  not agree must never train.
- Sessions with no consent, lap boxes that may be feet, and the test-room sessions stay out.

## 5. Shards and the "all frames" runs

- `prepare` turns every kept frame into a 384 px grey picture plus label and writes a cache. One picture is 147 KB:
  about 170 thousand pictures is 25 GB, more than the training RAM budget (12 GB).
- Old way: keep every 3rd picture so it fits ("1 in 3"). Neighbouring frames are near copies, so little is lost.
- `finder.py shardify` writes **one `.npy` file per take** (plus a label file). Training opens them with memory
  mapping, so the SSD serves what RAM can not hold, and a run can see **all frames**. That is what "full data runs
  with shards" means (`r3_full_shards2`, Dec 16 to 18 sessions).
- Honest note: the shipped version is "one file per take, memory mapped". The design with randomly mixed shards
  (every shard a mix of all sessions, a few in RAM at a time) is described in HANDOFF-hand-finder and is not built.
- Measured: all frames vs 1 in 3 gave no gain on the A/B (one seed). The shards matter for the bigger sets coming in
  round 4, not because they raised today's scores.

## 6. Training (finder.py train)

```
 pictures --> augment: shift up to 8%, turn up to 15 deg, mirror (mirror swaps left/right label)
          --> small CenterNet-style net --> heat map + side + box
          --> loss on each --> 60 epochs, batch 64 --> best epoch picked on the check pictures
                                                       (score = f1 + 0.5 x side accuracy)
```

- **Check set**: either every 5th take of the sessions it trains on (easy, optimistic), or `--holdout`: whole
  sessions never shown to the model (honest). Only holdout runs are leak-free.
- **Seeds**: one run is a lottery. The same data moved "hands found" by up to 17 points on a hard holdout; plan on
  about 5 points of noise and compare 3-seed averages.
- Where: normally on the PC (about 1.8 s per 1000 pictures), the laptop about 4 times slower for side trials. Rules:
  one heavy job at a time, nice 19, 20 GB cgroup cap, free RAM checked first. `tonight.sh` is the resumable chain.
- Round history: round 1 taught that more data beats a bigger model; round 2 added moving takes (crossed hands side
  51% to 99.7%); round 3 added a guest and daylight (guest held out: 73 / 99 / 87 to 94 / 99 / 96, finds / boxes
  right / side right).

## 7. Evaluation

| Check | What it tells | Honest limit |
|---|---|---|
| Own check pictures | training went fine | optimistic: same person, light, room |
| `--holdout` session (a guest, dark bed) | does it work on something new | one run is noisy; need 3 seeds |
| `finder.py eval` on unseen sessions | per-session finds / boxes right / side right | labels may be unreviewed |
| **Frozen benchmark** (BENCHMARK.md) | the long-term number: room never used for training, people not in the data, free and fast moves, lights switched | needs by-eye labels; used only to report, never to pick models |

- Numbers reported: **finds** (share of teacher hands found), **boxes right** (share of our boxes that are hands),
  **side right**, and **false alarms** on pictures without hands. Bench numbers also get a bootstrap interval.
- Code guards refuse to train on any `_bench` session (`is_benchmark`, `load_cache`, `prepare`, `merge_boxes.py`).
- For the app's test-set mode: mum (German), stepdad, brother and you record free play there. I could not confirm from
  the repo how many v1 sessions exist yet; `docs/STATUS.md` and the benchmark notes on the PC are the place to look.

## 8. ONNX export and running live on the headset

```
 best.pt --export--> finder.onnx (opset 17) + finder.json (threshold) --copy--> Frame
   ~/.local/share/frame-hand-tracking/models/trolli/

 camera picture --> squeeze to 384 grey exactly like training (OpenCV INTER_AREA, C++ copy, tested equal)
                --> ONNX Runtime 1.23.1 (C library the tracker already ships) --> boxes + side
```

How the tracker uses it ([FINDER-LIVE](FINDER-LIVE.md)):

1. Following a hand already found is UmeTrack's job (every frame, small crops, about 10 ms). The **backbone** of that
   network can run on the Frame's **NPU** (fork PR 10, trial of upstream PR 14; you left it on after the Dec 19 A/B).
2. Finding a new hand is the "search": it runs only for a side that has no hand, in a background thread.
   Stock UmeFrame uses MediaPipe's palm detector, then MediaPipe landmarks confirm and give the side.
3. The finder has four modes: **off**, **shadow** (logs only, changes nothing), **assist** (adds finds and our
   side when sure, with a gate: a box must repeat and must not sit still for 5 s), and **replace**
   (our boxes replace the palm detector's). Time windows close each test by themselves.
4. Cost: about 11.5 ms per search (median) while a hand is missing, nothing when both hands are held. The finder
   itself runs through ONNX Runtime on the CPU as far as the docs show; the NPU work is on the UmeTrack side.
5. Side convention: label 1 = right hand, checked live in shadow; in replace the side is fixed when tracking starts.
- Active model: `r3_full_shards2` (all frames via shards). Dec 19 worn test: 68 own hands vs 43 for `r3_all`,
  fewer false boxes, 0 false hands; the side was still weak.
- Where this stands in the promotion rules ([PROMOTION-RULES](PROMOTION-RULES.md)): finder is functional, so
  default off in code, on in your config; fork PR 4, stage 2 (in `trolli/integrated`), not merged to fork main.

## 9. The planned finger correction model

**What exists today:** nothing built. The only written trace is stage 10 of the roadmap ("finger mix-ups: middle read
as index, thumbs from behind, hands above eye height"), and the Dec 14 research report listed per-finger confidence
and a "Frame-trained" refinement as later phases. What follows is my proposed design, not a decision, and none of it
is measured.

**The problem.** Our finder only answers "where is a hand and which side". The finger shapes come from UmeTrack's
network. It was trained on other cameras (research report: models do not transfer between camera rigs; on HOT3D
UmeTrack's error fell from 24 to 26 mm to 11 to 15 mm after joint training on the target rig). On the Frame it mixes up fingers.

```
 camera pictures --> [our finder: box + side] --> UmeTrack crop --> UmeTrack joints (21 points)
                                                                          |
                                         NEW: finger correction model  <--+  (same crop + UmeTrack's joints)
                                                  |
                                                  v
                                   corrected finger angles --> tracker --> SteamVR hand
```

**Proposed shape.** A small model that sees the same hand crop the tracker already cuts out, plus UmeTrack's joint
guess, and outputs a *correction* (per-finger bend and spread, or a pose class for hard cases) rather than a whole
hand. A correction is safer: if the model is unsure, the tracker keeps UmeTrack's answer. It would run only on tracked
hands, could use the NPU, and has to respect the agreed limit of at most 2 ms extra delay.

**The hard part is the labels.** For boxes a teacher model was enough. For finger shapes no teacher exists for this
camera, so truth has to come from somewhere else. Candidate sources, cheapest first:
1. **Named poses.** The shot recorder and the ghost-hand guide already ask for known poses (pinch, middle finger, two,
   three, thumb up, half bent). The take name is a coarse finger label. Only as good as the person's pose.
2. **Two-camera agreement.** The same hand seen by both slam cameras; keep only frames where independent estimates agree
   (multi-view triangulation), as pseudo-labels.
3. **Hand-checked frames.** A few hundred frames checked by eye, used as the exam, not for training.
4. **Controller touch sensors** (stage 9): when a controller is held, its sensors say which fingers touch.

**Data it needs** (beyond what we have): many close, sharp finger views from both lower cameras; both hands; palm and
back; the finger poses listed in the roadmap; several people with different hand builds (and with and without nail
polish); different light, since IR contrast changes skin. Upper-camera and above-the-head hands are a separate later
finder. The recording app groups and ghost loops are the tool for this; a finger group list would be the next
recording design.

**Order of work (proposal).** (1) Finish and merge the finder and benchmark first, they decide where hands are.
(2) Write a finger exam: hand-checked frames and a metric (per-finger error, mix-up rate) before training anything.
(3) Collect named-pose data and test the cheap label sources. (4) Train a small correction model; first a
shadow log (compare to UmeTrack, change nothing), then assist, like the finder. (5) Only then touch tracking on the
headset, announced and time-boxed.

**Open questions I can not answer from memory:** how good the pseudo-labels are, whether a correction beats
UmeTrack fine-tuning on Frame data, and the cost on the headset. These need a short research and a probe first.
