# Hands in the lap: what the teacher can and cannot label (Dec 17)

Probe: `train/lap_probe.py` (tests in `test_lap_probe.py`), run on the PC on the three sessions that have lap takes
(owner light A 150408, owner sunlight 151302, guest 174317). Teacher: OWLv2-large, "a photo of a human hand".

## Findings

1. The hand-off said the guest's lap take had no boxes. That was wrong. The overnight labels (r3) boxed both hands in
   19 to 70% of the guest's lap frames and in 59 to 100% of the owner's sunlight lap frames. Today's probe with the
   current setting (threshold 0.12) found a box in 90 to 100% of probed frames for both.
2. The cameras: the lower slam cameras are fish-eye and turned about 45 degrees. The lap and thighs are at the picture
   rim (top-right in one camera, top-left in the other), small and often cut off by the rim.
3. Only light A (daylight, no room lights, IR off) fails: the current labeller boxes 7 to 8% of frames. Whole-picture low
   threshold (0.04), contrast boost and 2x2 tiles raise the share of frames with a box to 50 to 100%, but on the sheets
   these boxes sit on room clutter, clothing folds and the bed, not on hands. In the 2x rim crops of the middle frame
   no hand can be made out by eye: the pinching hands are pale on pale clothing, and the rim crops show sleeve and thigh only.
   A box count says nothing about correctness; do not use "share of frames with a box" as a score.

## Verdict

No threshold, contrast or tile setting gives trustworthy lap labels in light A, so none is adopted. Keep the current
labelling (threshold 0.12 plus the time filter). Frames without a box in lap takes are "unknown", never "no hand":
`prepare` already skips frames where a hand has no box; keep it so, and do not use lap takes for false-alarm counts.

## Open

- Count false alarms of `r2_all` on lap-take frames (clothes at the rim) before round 3.
- Whether the finder trained without light A lap hands misses them is unmeasured.
- Hand-check a sample of the guest's and sunlight lap boxes (about 40 frames) with a Sonnet reviewer.
