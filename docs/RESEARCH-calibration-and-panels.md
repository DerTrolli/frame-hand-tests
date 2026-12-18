# Research: eye calibration flows and panel legibility

Collected 2026-12-18 from the pages linked in each line. "Not stated" means the page was read and does not say.
Nothing here is from memory; where no source was found, it says so.

## 1. How others calibrate eye tracking

| System | Points | Target | Result shown | Redo | Source |
|---|---|---|---|---|---|
| Tobii (screen trackers) | 2, 5 or 9; "usually 5 points yields a very good result"; more than 9 gives no noticeable gain | Slow-moving, rests about 0.5 s, shrinks so you look at its centre | Optional validation on new points: accuracy and precision, an offset plot per eye; bad points are re-run | Until satisfied | [Tobii](https://developer.tobiipro.com/commonconcepts/calibration.html) |
| Varjo | Fast = five dots; OneDot = one dot using data from other users | | A quality value 0-1 per eye, no stated threshold | Every put-on, first wear only, or by button | [Varjo](https://developer.varjo.com/docs/native/eye-tracking) |
| Pupil Core | about 9 | Follow markers, head still | Accuracy test: mean offset in degrees | Validate on points not used for the fit; redo if high | [Pupil Labs](https://docs.pupil-labs.com/core/best-practices/) |
| EyeTrackVR | Not stated | "Follow the dots" overlay | No score; a gaze ring to check by eye | Start again | [EyeTrackVR](https://docs.eyetrackvr.dev/software_guide/eyetrackvr_app_guide) |
| Baballonia | Continuous sweeps (edge ring, grid, cross) | Moving dot, dark room advised, separate eyes-closed step | Not stated | Not stated | [BabbleDocs PR 95](https://github.com/Project-Babble/BabbleDocs/pull/95/files) |
| Vive Pro Eye, PSVR2, Quest Pro, Apple Vision Pro | Not stated | "Follow the dot" | Not stated | Any time, per user | [Vive](https://developer.vive.com/eu/support/sdk/category_howto/how-to-calibrate-eye-tracking.html), [PSVR2](https://www.playstation.com/en-us/support/hardware/ps-vr2-set-up/), [Meta](https://www.meta.com/help/quest/articles/getting-started/getting-started-with-quest-pro/eye-tracking/), [Apple](https://support.apple.com/en-gb/118503) |

Not found for any system: a published rule for rejecting blinks, or a prompt after the headset moves. VRCFaceTracking: nothing found.

Research numbers:
- A third-order polynomial fit needs about 16 points; manual calibration rarely uses more than 9 ([JEMR](https://bop.unibe.ch/JEMR/article/view/4183/10969)). With 9-13 dots, stay at affine or second order.
- In a VR headset study, each marker was shown 3 s and only the middle 1 s was used; 2D fits need a redo when the headset shifts ([arXiv 2311.00391](https://arxiv.org/html/2311.00391v2)).
- Smooth-pursuit calibration reached 0.53 degrees in 38 s against 0.47 for 45 dots ([PMC7141046](https://pmc.ncbi.nlm.nih.gov/articles/PMC7141046)).
- Accuracy drops away from the centre and with glasses ([JEMR](https://bop.unibe.ch/JEMR/article/view/8286)).
- "Good": under 1 degree in ideal conditions (Pupil Core); Microsoft says about 1.5 degrees and to plan for 2-3 ([Microsoft](https://learn.microsoft.com/windows/mixed-reality/eye-tracking)).

## 2. Sizes for text and gaze targets

- Gaze targets at least 3 degrees, formula 2·d·tan(1.5°) ([Meta](https://developers.meta.com/horizon/design/eyes-best-practices/)). Microsoft: at least 2 degrees, preferably more ([Microsoft](https://learn.microsoft.com/th-th/windows/mixed-reality/design/eye-gaze-interaction)).
- visionOS: eye targets 60 pt, or centres 60 pt apart; round shapes are easier to look at ([Apple](https://developer.apple.com/design/human-interface-guidelines/eyes.md)).
- Text at least 1.5 degrees in the visual field (Daydream requirement UX-D1; whether that is cap height or font size is not stated) ([Google](https://developers.google.com/vr/distribute/daydream/design-requirements)).
- Android XR: text 14 dp or more, targets 56 dp ([Android](https://developer.android.com/design/ui/xr/guides/visual-design)).
- No published guidance for SteamVR overlays was found.

## 3. What it means for Trolli Tools

At 1.3 m, 1 degree is 2.27 cm (arithmetic).

1. **Gaze targets: 3 degrees or more, about 6.8 cm at 1.3 m**, centres at least that far apart. Never below 2 degrees (4.5 cm). Our calibrated error of about 1.2 degrees fits inside a 3 degree target.
2. **Small text controls stay hand-selectable**; gaze-only controls get the big targets.
3. **Text: aim for 1.5 degrees, about 3.4 cm at 1.3 m.** Whether the style sheet's 28 px body meets that depends on the panel's real width in metres, which has to be measured on the headset. To do before changing any size.
4. **Keep 13 dots and the affine fit**; do not go to higher order.
5. **Add a validation pass**: 4-5 new dots, the error in degrees, and a verdict. Proposed, our own numbers: good under 1.5, redo above 2.5. Score without the outermost dots.
6. **Offer a quick 5-dot redo** next to the full run.
7. **Use the middle of each dwell only**; at about 15 samples a second that is about 15 samples a dot.
8. **Say when to redo**: after the headset was reseated, and per person. A guest gets their own calibration.
