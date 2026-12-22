# Hand tracking test kit (recorder, replay bench, scoring)

A test kit for hand tracking on the Steam Frame with [UmeFrame](https://github.com/Minty245/UmeFrame) and its
UmeTrack models, using the headset's built-in mono cameras. It answers questions like "how often is my hand lost
when I point straight ahead?" or "does it read my middle finger as my index finger?", and checks whether a
setting or model change actually helps. The same labelled recordings can later train a small correction step on
top of UmeTrack.

> **Work in progress.** A personal project: trying out how far hand tracking on my own Steam Frame can be
> improved for my use. Expect rough edges and breaking changes. Not affiliated with Valve, Meta or the UmeFrame
> authors.
>
> **Built with Claude.** The code and docs here were written by [Claude](https://claude.ai) (Anthropic's AI) under
> my direction, and tested on my headset as noted in each change.

Status: the on-headset live scoring has run on a Frame; the recorder's raw mode and the bench are tested against
simulated data and Meta's public UmeTrack sample recording. The tracker changes now live in the hand tracking fork
(see [STATUS](STATUS.md#fork-features-hand-tracking)).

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

## Live scoring on the headset (no images, a few KB)

```
python3 record_poses.py --live --hands-free --tag baseline   # then change a setting and run again with --tag tuned
python3 record_poses.py --compare baseline tuned       # side by side (session dirs, or tags under ~/hand-poses)
```

`--hands-free` needs no key presses: each pose is announced (spoken if `spd-say`/`espeak` is installed, printed
always), counted down with beeps through PipeWire, recorded, and followed by the next one. Use it in the headset,
where your hands are busy and SteamVR shows no tracked hands during a live run.

`--live` scores the tracker's own output instead of recording camera frames. It backs up `handtracking.conf`, sets
`pc_host = 127.0.0.1`, `pc_driver_port = 27880` and `local_driver = 0` (so every packet arrives once), restarts
`fht-trackerd`, and reads the hand packets on UDP 127.0.0.1:27880 (raw v2 and compact v3, decoded by `fht_wire.py`).
On exit, Ctrl-C or SIGTERM the original conf is put back byte for byte and the tracker restarted; if that fails the
exact `cp ... && systemctl --user restart fht-trackerd` command is printed. (SteamVR's Frame driver gets no hands
while a live run is going, since the port moved.) Scoring is the same code as `bench/score.py` (`scoring.py`).
The session folder gets `report.md` (also printed), `live_results.csv.gz` (per hand and packet: timestamp,
tracked, confidence, pinch/grip/button/gesture bits, 26 joints in 0.01 mm), `conf_used.conf` (your conf without
`pc_host`) and `live_meta.json`. The header of the report lists backend, `umetrack_model`, `umetrack_backbone`,
the `fast_hands` file and the smoothing keys of `driver.txt` (the driver applies those after these packets, so they
do not change the numbers). Copy `record_poses.py`, `scoring.py` and `fht_wire.py` together; stock Python 3 is enough.

## Score (on a Linux PC)

```
tools/setup_bench.sh                    # once: UmeFrame (pinned), ONNX Runtime, ncnn, MediaPipe models, build
python3 bench/score.py --session ~/hand-poses/<session> --conf default.conf --conf tuned.conf
```

The bench uses the model files the headset ran. Older sessions hold a copy (`<session>/device/models`); newer ones
list them by name and sha256 (`device/models.json`, ~115 MB less per session) and the bench finds the matching folder
in `$FHT_MODELS`, `~/.local/share/frame-hand-tracking/models` or `~/hand-models/*`. UmeTrack's models are CC BY-NC 4.0 and are never part of this repository.

## Privacy

Sessions hold your headset's factory calibration, which includes its serial number. Keep sessions out of git
(`.gitignore` already does) and out of anything public. The bench only needs them locally.

## Tests

```
python3 recorder/test_record_poses.py          # fake XRService (memfd buffers) and fake tracker (UDP packets, --live)
python3 bench/tests/test_bench.py              # after setup_bench.sh; needs numpy
```

The decoder is checked against packets made by UmeFrame's own encoder: `recorder/tests/fixtures.bin`, rebuilt with
`g++ -std=c++17 -I$UME/src -I$UME/include recorder/tests/gen_fixtures.cpp $UME/src/output/packet.cpp -o gen_fixtures`.

## Licence and credits

This repository's own code is under the MIT licence (`LICENSE`).

| Used | By | Licence | How |
|---|---|---|---|
| [UmeFrame](https://github.com/Minty245/UmeFrame) | Minty and Lumince | MIT | our changes to its code live in the [fork](https://github.com/DerTrolli/trolli-hand-tracking) (MIT); the bench builds against a pinned checkout fetched by `tools/setup_bench.sh` |
| [UmeTrack](https://github.com/facebookresearch/UmeTrack) model and sample data | Meta | CC BY-NC 4.0 (non-commercial) | Never included here. Models come from your own headset or are built on your machine; `bench/tools/convert_umetrack.py` reads a local checkout |
| MediaPipe Hands models | Google | Apache-2.0 | Fetched with UmeFrame |
| [Frametop](https://github.com/DeeJanuz/frametop) | DeeJanuz | MIT, Copyright (c) 2026 DeeJanuz | Gaze tools; see `gaze/README.md` Credits |
| ONNX Runtime / ncnn | Microsoft / Tencent | MIT / BSD-3-Clause | Downloaded or built by the setup script and CI |

The patched tracker built by CI contains no UmeTrack model files. Anything trained or built from UmeTrack stays
non-commercial.
