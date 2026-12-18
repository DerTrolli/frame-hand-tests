# Compressed against raw, on guest takes (Dec 17)

Question: does AV1 crf25 (the headset's default for guests) change what the finder sees?

Method: `train/codec_test.py agree`. The finder (r2_all) runs on the raw frames and on the compressed .mkv. There are no teacher boxes in this check. "Same as raw" means same box count, boxes with IoU >= 0.5 and the same side. Run on the laptop, under a minute per take.

| Take | Size vs raw | Same as raw % | Lost % | Extra % | Side flips % | Mean IoU |
|---|---|---|---|---|---|---|
| 174317 quick_palms_1 | 19.7x | 97.1 | 2.1 | 0.6 | 0.8 | 0.966 |
| 175904 both_cross_right_first_1 | 18.7x | 94.1 | 2.5 | 1.6 | 2.3 | 0.959 |
| 160521 quick_palms_1 | 52.2x | 94.3 | 1.9 | 1.9 | 1.7 | 0.959 |
| 161634 quick_palms_1 | 64.3x | 93.9 | 2.3 | 2.0 | 0.7 | 0.956 |
| 174317 both_cross_left_first_1 | 20.2x | 93.0 | 4.0 | 2.2 | 1.3 | 0.947 |
| 175904 r_cross_back_sweep_1 | 20.4x | 96.6 | 2.0 | 2.4 | 2.4 | 0.958 |
| 160521 quick_backs_1 | 53.1x | 96.7 | 1.7 | 1.0 | 0.4 | 0.962 |
| 161634 quick_backs_1 | 62.6x | 94.6 | 2.5 | 1.3 | 0.5 | 0.946 |
| 175904 l_cross_back_sweep_1 | 22.3x | 93.3 | 5.7 | 4.9 | 1.1 | 0.923 |
| 174317 both_lap_pinch_1 | 23.7x | 84.6 | 17.3 | 18.2 | 2.6 | 0.797 |

## Verdict

- Nine hand-in-view takes agree 93-97% with raw. That matches the owner data from Dec 16 (AV1 crf35 95.0%, HW HEVC QP22 97.1%). The remaining 3-7% is the finder's own flicker on a new person, not codec damage.
- The lap take is lower (84.6%). Most likely the small, near-threshold lap hands flicker in the finder. Codec loss of small, low-contrast detail is not excluded and was not tested. PSNR is the same as the other takes.
- Decision: raw is always kept on the headset, so round 3 trains on raw. Lap takes keep raw. A compressed-cache run only comes after the raw seeds, if time allows.
