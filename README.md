# frame-hand-tests

A test kit for hand tracking on the Steam Frame with [UmeFrame](https://github.com/Minty245/UmeFrame) and its
UmeTrack models, using the headset's built-in mono cameras. It answers questions like "how often is my hand lost
when I point straight ahead?" or "does it read my middle finger as my index finger?", and checks whether a
setting or model change actually helps. The same labelled recordings can later train a small correction step on
top of UmeTrack.

Status: work in progress. Tested only against simulated camera data so far.

## Pieces

| Piece | Runs on | What it does |
|---|---|---|
| `recorder/record_poses.py` | Steam Frame (stock Python 3, no extra packages) | Guides you through a list of hand poses with spoken prompts and a countdown. Records a few seconds of all tracking cameras per pose, already labelled. Also saves the camera calibration, your UmeFrame settings and the headset's model files into the session folder. |
| `bench/fht_replay` | x86_64 Linux PC | Replays a session through UmeFrame's real tracking code (same frame grouping, hand finder and UmeTrack backend) with any `handtracking.conf`. |
| `bench/score.py` | same PC | For each pose and settings file: % of time tracked, time until first found, per-finger up/down accuracy against the labels, and jitter in mm. Writes `report.md` and `report.json`, side by side for several settings files. |

## Record (on the Frame, in Konsole)

UmeFrame's camera tap must be on (it is if UmeFrame hand tracking works). The recorder pauses `fht-trackerd`
while it records, because only one program can receive the camera frames, and always restarts it afterwards.

```
python3 record_poses.py                 # all poses, 5 s each
python3 record_poses.py --seconds 3 --only r_point_forward,r_toward_only_middle
```

Per pose: Enter keeps it, `r` redoes it, `s` skips it, `q` quits (keeping what was recorded). Sessions go to
`~/hand-poses/<date_time>/`. The pose list is the `POSES` table at the top of the script.

## Score (on a Linux PC)

```
tools/setup_bench.sh                    # once: UmeFrame (pinned), ONNX Runtime, ncnn, MediaPipe models, build
python3 bench/score.py --session ~/hand-poses/<session> --conf default.conf --conf tuned.conf
```

The bench uses the model files the recorder copied from the headset (`<session>/device/models`), so it runs exactly
what the headset runs. UmeTrack's models are CC BY-NC 4.0 and are never part of this repository.

## Privacy

Sessions hold your headset's factory calibration, which includes its serial number. Keep sessions out of git
(`.gitignore` already does) and out of anything public. The bench only needs them locally.

## Tests

```
python3 recorder/test_record_poses.py          # fake XRService feeding the recorder through memfd buffers
python3 bench/tests/test_bench.py              # after setup_bench.sh; needs numpy
```

## Credits

Built on UmeFrame by Minty and Lumince (MIT). UmeTrack is Meta's research model (CC BY-NC 4.0). MediaPipe Hands is
Google's (Apache-2.0).
