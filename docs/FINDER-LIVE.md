# Running our hand finder live in the tracker

Status (2026-12-17 evening): built and tested offline, CI green on arm64; not yet on the Frame. First headset step:
the morning runbook ([`tools/finder/RUNBOOK.md` in the fork](https://github.com/DerTrolli/trolli-hand-tracking/blob/trolli/integrated/tools/finder/RUNBOOK.md)).

## How hand tracking works today (UmeFrame on the Frame)

1. **Cameras.** XRService's camera tap gives the tracker the lower (slam) and upper camera pictures, grey.
2. **Following.** A hand the tracker knows is followed every frame by UmeTrack's network on small crops (~10 ms).
3. **Search.** While a side has no hand, a search runs in a background thread at nice 10: once a second with one hand
   followed, faster with none (`umetrack_search_interval_ms`, `idle_search_ms`). On Trolli's Frame the search is
   MediaPipe's palm detector on one lower camera per search (Meta's DET_V81 isn't installed: checked on the headset,
   Dec 17 21:12 CET). MediaPipe's landmark model confirms each find and gives the side.
4. **Side.** Decided at the find from MediaPipe's handedness (trained on colour selfies), then kept. This is where swaps
   and palm/back flips start (docs: hand-tracking research, Dec 14).

## Where the finder plugs in

In `MediaPipeBackend::run_camera`, right after the palm detector, on the same picture. Shadow: our boxes, the palm
finds and the confirmed hands (with MediaPipe's own side) are logged; nothing else changes. Assist: a palm find inside
one of our boxes gets our side when we are sure (p_right <= 0.2 or >= 0.8, `trolli_finder_side_min`); our boxes with
no palm find are tried as new hands (crop = 1.25 x the box's long side, `trolli_finder_size_scale`, to be measured from
the shadow log's "crop/box" number). In Meta's direct mode (not used on this Frame) the same happens to Meta's guesses.

## Decisions

| Decision | Why |
|---|---|
| Use the tracker's own ONNX Runtime (C API), not a new runtime or ncnn | The Frame has no Python onnxruntime, but UmeFrame ships the ONNX Runtime 1.23.1 C library and the tracker links it (`installer/frame_install.sh`, `fht-version.txt`; Frame check Dec 17). The round-1 model runs as exported (opset 17: Conv, Clip, Resize, Add). ncnn only if the bench says it's too slow. |
| Squeeze the whole picture like training did | finder.py prepare: `cv2.resize(INTER_AREA)` to uint8, / 255. The C++ copies OpenCV's `computeResizeAreaTab` (opencv/modules/imgproc/src/resize.cpp) and rounds half to even like `saturate_cast<uchar>`; tested equal. |
| Time windows instead of a restart per test | The mode is read at start (backends get no live config), and every device test must close by itself (device rule, Dec 14). The tracker itself refuses a window more than 120 s ahead; `finder.sh step` caps a step at 60 s. |
| Off by default, and shadow before assist | Shadow can't change tracking (replay: identical output); assist only after shadow shows our side is right on the Frame. |
| Model from round 3 loads as is | The tracker reads S from the model's input, the threshold from `finder.json` (the run's metrics.json) beside it; `trolli_finder_threshold` overrides. |

## Overnight review (Dec 18, u1c) and what changed

- Search log: reopened when the day changes, capped at 50 MB a day, written buffered and flushed with the 2-s summary,
  folder 0700 and file 0600. finder.sh falls back to the newest log.
- Assist: at most one of our boxes per search becomes a find (a steady false box costs one landmark run per search).
  In Meta's direct mode every guess is logged, as in shadow, so the counts compare.
- finder.sh: a step refuses when the running tracker didn't load the finder at its start, or when
  trolli_finder_window_max_s is shorter than the step; ELF check without `file`; here-strings instead of pipes into grep -q.
- Picture squeeze: each output column summed in a register, no zero-fill (same floats; still identical to OpenCV).
- Side convention (review F4): the training label 1 = right hand, and MediaPipe's `right_score >= 0.5` = right hand on
  the Frame's unmirrored cameras (mp_hands.h). In the UmeTrack backend the side is fixed when the track starts, so an
  assist side holds. The shadow "same side" figure must confirm this before assist is used.

## Shadow test on the headset (Dec 18, 18:57-19:04 CET)

Full numbers: /mnt/project-files/hand-tests/finder-live/SHADOW-TEST-DEC18.md (project files; log
finder-live-searches-20261218.jsonl). One lamp, Trolli facing a different way than usual.
- Left hand only, 18 s: MediaPipe confirmed **no** hand; its palm detector fired near the hand 15 times and the
  landmark check refused all. Ours boxed it in 90% of searches, side left 96%.
- Right hand only: ours 94%, side 100%; MediaPipe 7 hands, first after 3.1 s, side right 6 of 7.
- None: 1 false box of ours (score 0.419), 0 of MediaPipe's.
- 60 s of overlap/crossing/hiding: 11 side disagreements; 8 are MediaPipe's own side score swinging (0.05-0.80) on a
  hand it already followed while ours stayed 0.98-1.00; 3 are fast overlaps where ours flipped for one search.
- Speed 11.4-11.7 ms median per search (max 48.6). Searches run only while a hand is missing: ~8/s with none (cameras
  alternate), ~3/s with one, none with both held. So ours costs ~11-14% of one core while hunting and nothing otherwise.
- Consequence: assist's extra finds still need the same landmark check, so it may not fix the left hand on its own.
  From this build the log also records every find the search tried (`tries`: source, presence, became a hand /
  refused / skipped because the spot was refused moments ago) so the assist test shows why a hand is refused.

## fht_findcheck: the finder for the recording app (Dec 18 evening)

The tracker is stopped while the recording app records, so the app's live position check (is each hand where the ghost
hand is, 2x a second; design hand-tests/handrec/research-dec18/LIVE-POSITION-CHECK.md in project files) can't use it.
`fht_findcheck` (patch 0007, tools/) runs the same finder code and ONNX Runtime as a pipe:
- start: `ready <px> <threshold> <model>`; in: `frame <cam> <w> <h> [t]\n` + w*h grey bytes; out per frame:
  `boxes <cam> <n>` + 7 values per box (x0 y0 x1 y1 score p_right gate) + ms. gate 1 = also in that camera's frame
  before (<= 1.5 s), 2 = still spot; trust a box with gate exactly 1 (same Gate as assist).
- One ORT thread (intra and inter op), nice 19, pinned to cpu0-1 (A520s) on arm64 by default.
- Model/threshold: ~/.local/share/frame-hand-tracking/models/trolli/finder.{onnx,json} (as the tracker).
- Lower cameras only: the finder has never seen upper-camera pictures (hands at their bottom, forearms boxed there).
- Checked: tools/finder/test_findcheck.py (fork) (same boxes as Python ORT + reference.decode, max 0.34 px with r3_all on a
  real frame; gate seen/gap/still; bad header, short frame, missing model), in CI on arm64 and x86-64.
- Speed on the Frame (Dec 18, nice 19, 1 thread, 50 runs): cpu0/1 A520 48.3/46.9 ms median, cpu2 A720 10.9, cpu7 X4 7.6
  (lscpu: 0-1 A520 2.27 GHz, 2-6 A720, 7 X4). 2 cams x 2 Hz on cpu0-1 = ~190 ms per second = ~10% of the two little
  cores. The binary must sit in ~/.local/share/frame-hand-tracking/bin/ (rpath ../onnxruntime/lib).

## Comparing models on the same frames (Dec 19)
The Dec 19 worn test ran each model in its own 30 s steps, so the hands moved differently in each step. Totals:
r3_full_shards2 added 68 hands, r3_all 43; boxes in an empty room 17 vs 42; 0 false hands for both. Side:
MediaPipe's own side was wrong on 23 of 61 new hands, the final side (ours when sure) on 6. Rules tried on that log
(side_min 0.9, a vote over 2-4 searches) left 5-8 wrong, so no rule change: the rest are model errors on hands moving
in fast. For a fair pick, `bench/compare_finders.py SESSION --model a=A.onnx --model b=B.onnx` runs both models on
identical recorded frames at the tracker's search pace with the tracker's gate (no tracker, no MediaPipe) and writes
compare.md/compare.json: gated boxes, side split, side flips, false boxes on the ref shot, agreement, ms per picture.

## Open

- Before assist is used: the hand-finder thread asks that a box must persist over a few looks before it acts (r3_all at 0.4 had 10/321 false alarms on unseen empty guest pictures, all 10 one static pale object at the left rim of a single guest take, 0 on the other 311). DONE Dec 18 evening (finder_core.h `Gate`, settings `trolli_finder_need_seen` / `_still_px` / `_still_s`): an assist-only extra find needs our box in that camera's previous search too (centres within half a box, at most 1.5 s apart) and is skipped while it sits within 2 px of where it first showed for more than 5 s (hand-finder thread's still-object rule). Shadow logs the flags (7th value of each box) but changes nothing. On the Dec 18 shadow log the gate keeps 144 of 175 left-hand boxes and 34 of 52 right-hand boxes (the first box of each appearance waits one search) and drops the one false box of the "none" step. Fallback knob: threshold 0.5 in finder.json.

- Speed on the Frame (`finder.sh bench` times cpu0, cpu4, cpu7; cpu0-1 are the slow Cortex-A520s per UmeFrame's cpu_place.h, which of 2-7 are A720 or X4 is not checked: `lscpu -e` in the runbook). PC core: ~4-5 ms.
- Whether the side convention holds live (1 = right in training labels; slam pictures are raw, unmirrored in both).
- The crop size for assist finds (shadow log "crop/box" median).
- Upper cameras: not trained; `trolli_finder_cameras` keeps them out.
