# Can the Frame's cameras detect the room lighting? (Dec 17, offline study)

Question (Trolli): the recording app should ask only two plain questions, "Is there natural light in the room?" and
"Is there artificial light on?". Can the four cameras answer them, so the app can check the answers or skip the questions?
"Natural light" here includes overcast daylight, not only direct sun (Trolli, Dec 17: in winter it is cloudy 99% of the time).

Data: existing recordings only, nothing recorded, nothing changed on the Frame. Probe `train/light_probe.py` (852cbc8, 551 s on the PC,
numbers only), analysis `train/light_analyze.py`. 28 sessions, 7728 frame rows, lower ("slam") cameras 0 and 3 used, upper cameras 9/13 read but not analysed.

## Evidence from outside
- The Steam Frame has four monochrome fisheye cameras and infrared illuminators; no wavelength, filter or exposure details are published ([vr.org specs](https://vr.org/steam-frame-specs)). So whether the sensors see daylight's infrared is **unknown**, not measured here.
- White LEDs emit "very little infrared radiation" ([ICNIRP on LEDs](https://www.icnirp.org/en/applications/led/led.html)); incandescent lamps and the sun are strong in near infrared (general physics, see [Weber State EEE ch. 6](https://physics.weber.edu/schroeder/EEE/chapter6.pdf)). That predicts daylight looks brighter than LED light in a camera that sees NIR, but our data cannot tell IR from visible, so the hypothesis "LED = little IR, daylight = lots" is **untested**. What we measured is picture statistics only.

## Findings (what separated, what did not)
Ground truth is the app's light letter: S sunlight (3 sessions), A daylight without room lamps (4, three of them overcast Dec 17 bedroom), C evening with lamps (21). Caveats first: nearly all data is one room and one person; C sessions are mostly night, but 115229 (midday), 160521 and 161634 (dusk) may have had daylight too; there is **no clean "both on" and no D (dark, IR on) session**.

| Hypothesis | Result |
|---|---|
| Brightness shows darkness | **No.** Mean brightness is 52-71 in every session: auto exposure normalises it. Mean, p50, p99 do not separate (single-feature AUC 0.56-0.83). |
| Alternating normal/short exposure reveals darkness | **Only Dec 14.** Pairs differ there (short frame near black), from Dec 15 on both frames of a pair look the same, so it cannot be used on current recordings. |
| Gain/noise reveals light level | **Yes, for strong daylight.** Noise in dark pixels (mean neighbour difference, a gain proxy): sunlight 3.5-4.0, everything else 5.2-9.8. Overcast A (5.5-6.9) overlaps with lamp sessions (5.2-9.8), so noise finds *bright* daylight but not overcast. |
| Window = big saturated region | **Yes in this room.** Left camera: biggest saturated blob 0.8-1.3% of the picture centred 30-37% down for all 7 natural sessions; the lamp sessions' blob sits at 9-12% down (ceiling lamp) with 0.4-0.9% area. Sessions 232002, 115229 and 160521 have a blob elsewhere or small and are not marked natural. |
| Direction from which camera sees it | **Partly.** In the left camera the window blob is at x 0.26-0.30; the right camera sees it at x 0.27-0.30 low in the picture (cy 0.87). Needs a head-pose reference to turn into "left/right/front/behind"; Trolli decided that happens later on the servers anyway. |
| Dark (IR needed) | **Not testable**, no dark recording. Darkest sessions are night lamp sessions: 5th percentile 0, dark pixels (<4) 8%, noise 7-9.8. A D session is needed. |
| OWLv2 open vocabulary ("window", "ceiling lamp") | **Not run** (GPU busy with labelling). Likely unneeded: the blob statistics already give it; revisit only if the blob rule fails on new rooms. |

## Draft detector (a hypothesis fitted by eye on this room, not validated)
Left camera, brighter frame of a pair: **natural** = saturated blob >= 0.75% of the picture with centre 25-45% down,.
**Artificial** = saturated blob >= 0.3% in the top 15% of the picture. Result on the 28 sessions (`light_analyze.py`): all 7 natural sessions flagged natural,
0 of 21 C sessions flagged natural, 18 of 21 C sessions flagged artificial (the 3 missed are 232002, 115229 and 160521: p0's seat, midday and dusk), 0 of 7 natural flagged artificial. The thresholds were
chosen after looking at the same sessions, so expect worse on another room, other seat or hair/clothing change.

## What still must be asked
1. Keep both toggles "natural light" and "artificial light on" (answers become the labels; the detector cannot yet be trusted on its own).
2. Use the detector only as a check ("you said no lamps but the camera sees a ceiling lamp"), after a second room confirms it.
3. "Too dark / IR needed": ask, until a D session exists.

## Next steps (need a recording, so Trolli's go)
- 2 min per case in one room, same seat: natural only, lamps only, both, neither (IR on). That is the missing test for "both" and "dark".
- Another room and the guest's seat, to see if blob position rules transfer.
- Log camera exposure/gain from the driver if UmeFrame exposes it (not checked): that would be a cleaner darkness signal than picture noise.

## Update (Dec 17 evening): first dark and lamps-only test sessions
Sessions `20261217_190208_D_p1_bedroom_g15` (lights off, usual chair, IR on) and `20261217_191047_C_p1_bedroom_g15` (all lamps on, standing at the bed, so a different seat). Stats: `light-light_stats_new.csv`, one session each, so indications only.

| Signal | Dark (IR on) | Lamps, standing | Earlier lamp / natural sessions |
|---|---|---|---|
| Lower cameras, noise in dark pixels | **17-18** | 3.9-4.3 | lamps 5.2-9.8, natural 3.5-6.9 |
| Lower cameras, mean brightness | 60-77 (IR illuminators) | 57 | 52-71 |
| Upper cameras, mean brightness | **7-9** (94% pixels < 16) | 89-97 | 16-96 (overcast bedroom 16-19, lamps 20-71, sun 96) |
| Short/normal exposure pairs | identical | identical | identical since Dec 15 |

- **Dark is detectable, two ways:** lower-camera noise above about 12 (3x anything seen before) and upper-camera mean below about 10. The upper-camera test is the safer one, but overcast daylight in the bedroom (16-19) is only a factor 2 above it, so it needs a margin check on more dark and dusk data.
- **The draft natural rule from above fails here:** the lamps-only session has noise 3.9 (< 4.5), so the rule calls it natural. Noise is not a natural-light signal; it mostly tracks the room's overall light level and sun happened to be bright. Drop the noise clause. The blob clause still says not-natural for this session (blob 0.4% at 47% down), but it was tuned on another seat, so it stays unvalidated.
- **Upper cameras are a strong "lamps on" cue when a lamp is in view** (mean 93, 7% saturated), but in the Dec 16 evening and Dec 17 daylight data they are 16-71, so it is a hint, not a rule.
- Still missing: natural only in the same seat, natural plus lamps. Needs daylight tomorrow.
