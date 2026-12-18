# Running our hand finder live in the tracker

Status (2026-12-17 evening): built and tested offline, CI green on arm64; not yet on the Frame. First headset step:
the morning runbook (`umeframe/finder/RUNBOOK.md`).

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

## Open

- Before assist is used: the hand-finder thread asks that a box must persist over a few looks before it acts (r3_all at 0.4 had 10/321 false alarms on unseen empty guest pictures, all 10 one static pale object at the left rim of a single guest take, 0 on the other 311). Plan: an assist-only extra find needs our box in 2 consecutive searches of that camera (centres within half a box), on top of MediaPipe's landmark check. Second rule (hand-finder thread, Dec 18): ignore a box that stays within 2 px for more than 5 s (a still object, not a hand). Shadow is not affected; the shadow log can measure both rules first. Fallback knob: threshold 0.5 in finder.json.

- Speed on the Frame (`finder.sh bench` times cpu0, cpu4, cpu7; cpu0-1 are the slow Cortex-A520s per UmeFrame's cpu_place.h, which of 2-7 are A720 or X4 is not checked: `lscpu -e` in the runbook). PC core: ~4-5 ms.
- Whether the side convention holds live (1 = right in training labels; slam pictures are raw, unmirrored in both).
- The crop size for assist finds (shadow log "crop/box" median).
- Upper cameras: not trained; `trolli_finder_cameras` keeps them out.
