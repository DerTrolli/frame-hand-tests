# Upper cameras: what they see (Dec 17)

Probe: `train/upper_probe.py` (7f1364e). For moments where the lower (slam) labels hold a hand box, the nearest upper frame
(640x480) is run through the OWLv2 teacher; the table shows how often an upper camera also has a hand box, by where the
hand is in the slam picture (3 x 3 grid, row 0 = top). 300 moments from sessions 151302 (owner, sunlight), 174317 and 175904
(guest). Session 125340 has no upper files (manifest lists the cameras anyway) and is left out. Counts boxes, not correct hands.

| Take kind | Cell (row, col) | Moments | Upper cameras show a box |
|---|---|---|---|
| cross | (1, 0) | 13 | 15% |
| cross | (1, 1) | 67 | 19% |
| cross | (1, 2) | 17 | 41% |
| cross | (2, 0) | 12 | 8% |
| cross | (2, 1) | 60 | 8% |
| cross | (2, 2) | 19 | 53% |
| lap | (1, 0) | 25 | 8% |
| lap | (1, 1) | 12 | 8% |
| lap | (1, 2) | 18 | 0% |
| quick | (1, 0) | 19 | 63% |
| quick | (1, 1) | 48 | 31% |
| quick | (1, 2) | 12 | 33% |
| quick | (2, 0) | 8 | 50% |
| quick | (2, 1) | 21 | 10% |
| quick | (2, 2) | 13 | 85% |
Source: project files upper3-grid.md..

## Reading (by eye on the upper-only sheets, 151302)
- The upper cameras look sideways and slightly down: they show the room at about horizon level. A hand held in front at
  arm's length appears in the BOTTOM part of the upper pictures and is boxed well. Lap and low hands are not in view (0 to 8%).
- Not measured: hands raised above the head (no recording has them in the upper cameras).
- The teacher also boxes forearms in the upper pictures (arm plus hand in one big box): check or filter before training.

## Recommendations
1. Record all four cameras in every take except lap/low takes and no-hands stretches.
2. Add one take per person with hands raised above the head, front and sides.
3. Label with `owl_label.py --cameras upper` on non-lap takes after a 30-frame look for arm boxes, then train a separate small
   finder for the upper pictures (other size and viewpoint). Not part of tonight's round 3.
