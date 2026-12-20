# Finger teacher for a future small finger-correction model

Status: research verdict, Dec 20 2026. **Provisional: no candidate has been run on Frame pictures yet** (the PC GPU was busy
with the overnight run, the cloud cannot download the models). `train/finger_probe.py` is the tool that produces the numbers.

## What is needed
A model that gives 21 hand points per hand on the Frame's grey fisheye camera pictures (slam cameras, hands 30-300 px). Our own
finder already boxes hands (`train/owl_label.py`); the teacher works on crops of those boxes and labels fingers for a small
student. Nothing is labelled at finger level today, so a teacher is also the only way to get a score at all.

## Candidates (sources checked Dec 20)
| Candidate | Output | Size / speed | Licence (as stated by the source) | Notes |
|---|---|---|---|---|
| MediaPipe hand landmarker | 21 pts 2D (+ rough 3D) | tiny, CPU | Apache-2.0 | Already our baseline; weak on lap/low/IR in our data (finds 70% of hands). |
| RTMPose-m hand5 (via rtmlib, ONNX) | 21 pts 2D, 256x256 SimCC | small, CPU ok | rtmlib [Apache-2.0](https://github.com/Tau-J/rtmlib); page warns weights from non-commercial datasets need separate review; Hand5 AUC 83.9 | Cheap second opinion. RTMW-x whole-body hand AP 66.4 on COCO-WholeBody ([RTMW paper](https://arxiv.org/html/2407.08634v1)) |
| HaMeR | MANO mesh, project to 21 pts | ViT-H, GPU | paper/code open, needs MANO (non-commercial) ([paper](https://arxiv.org/abs/2312.05251)) | Strong on egocentric RGB; heavy. |
| WiLoR | MANO mesh + own detector | ViT, GPU, `--fast` 1.6x | **CC-BY-NC-ND**, needs MANO, Ultralytics ([repo](https://github.com/rolpotamias/WiLoR)) | Newer than HaMeR, trained in-the-wild; 2D points come from the mesh. |
| Sapiens-1B pose | 308 body points incl. hands | 1.2 B params, 1024x768 | CC-BY-NC-4.0 ([model card](https://huggingface.co/facebook/sapiens-pose-1b)) | Whole-body, needs a person crop; too big for hand crops; keep as optional. |

Licence note: all strong 3D teachers are non-commercial. Using them privately to label our own recordings is research use; the
student model we ship must not contain their weights. Whether labels from a CC-BY-NC-ND model are fine for an MIT-licensed
student is **not settled** - needs Trolli's call before any label set is published (labels are not committed anyway).

## Recommendation
1. **Stage A (CPU, laptop, no GPU needed):** RTMPose-m hand vs MediaPipe on ~300 crops. Cheap, shows how hard the IR fisheye domain is.
2. **Stage B (PC GPU, after the overnight run):** WiLoR as primary large teacher, HaMeR as second, on the same crops.
   Keep what both agree on. Sapiens only if both fail.
3. **Fisheye:** crop from the *rectified* picture (virtual pinhole camera aimed at the box centre) instead of the raw fisheye
   crop; the models were trained on pinhole images. Map points back with the inverse. Try raw vs rectified in stage A/B.
4. **Grey input:** replicate grey to 3 channels; try CLAHE and an IR-ish contrast stretch; pick by agreement/jitter, not by looks.

## How labels are made and checked
- Crops from existing teacher boxes (OWLv2 tracks, `--max-area 0.45`), stride 3, only role "hand".
- Test-time augmentation per crop (scale 0.9/1.1, rotate +-15 deg); keep a label only if the points agree (mean distance < 5% of hand size).
- Temporal check per track: jitter and bone-length spread (`finger_probe.py` computes both); drop frames that break the track.
- Cross-teacher agreement (WiLoR vs HaMeR vs RTMPose) as a confidence tier: all agree = train, two agree = weak, else drop.
- **Ground truth for scoring:** a hand-clicked check set of ~150 frames (fingertips + knuckles, covering lap, low, crossed, dark),
  scored as PCK at 10% hand size. Needs an on-PC click tool (not built yet) and ~1 h of Trolli's time, or Sonnet-agent
  pre-picks that Trolli confirms (agent labelling alone was unreliable, see project memory vision-agent-labels).
- A teacher is accepted when PCK@0.1 on the check set beats MediaPipe by a clear margin and its agreement tier covers >50% of hands.

## Tool and how to run stage A (laptop)
`train/finger_probe.py` (tests: `train/test_finger_probe.py`, run offline; the models are not in the repo).
```
pip install rtmlib mediapipe opencv-python-headless onnxruntime   # ~/lab venv, nice -n 10
python3 train/finger_probe.py ~/hand-shots ~/hand-boxes-r4 --session <S> --takes <take names> \
    --rtmpose <rtmpose-m_hand5.onnx from the rtmlib zip> --mediapipe hand_landmarker.task --out ~/lab/finger-A --frames 30
```
Output: `metrics.json` (found rate, jitter, bone spread, agreement) and `sheet.jpg` (crops with each candidate's skeleton).
Metrics without ground truth only rank candidates by stability; the click check set decides the winner.

## Stage B recipe (PC GPU, one heavy job, <=30 GB RAM, only in a free slot)
Source: [WiLoR README](https://github.com/rolpotamias/WiLoR) (checked Dec 20; tested there with PyTorch 2.0.0 / CUDA 11.7, Python 3.10).
1. **Human step (cannot be automated):** MANO needs a free account at mano.is.tue.mpg.de; download the MANO zip, put
   `MANO_RIGHT.pkl` on the PC (`~/finger/WiLoR/mano_data/`). Without it WiLoR and HaMeR cannot run.
2. In the distrobox/venv (separate from `handtrain`): `git clone --recursive https://github.com/rolpotamias/WiLoR`, Python 3.10 env,
   torch matching the PC's CUDA, `pip install -r requirements.txt`, then fetch `detector.pt` and `wilor_final.ckpt` into `pretrained_models/`
   (URLs in the README, hosted on huggingface.co).
3. Run WiLoR on the same crops/boxes as stage A (its demo takes boxes + a right/left flag; our one-hand shots know the side, other
   boxes get both flips and the better-scoring one is kept). Project the 21 joints with the predicted camera. Write the same
   per-crop point arrays as `finger_probe.py` so `metrics()` compares all candidates. (The runner is written once step 2 works,
   because the WiLoR API cannot be tested from the cloud.)
4. Tuning tests (each ~30 min on 300 crops): raw vs rectified crop, pad 0.2/0.35/0.5, CLAHE on/off, TTA on/off, `--fast` on/off. Pick by agreement + jitter first, by the clicked check set later.
Fallback if MANO is refused: Sapiens-0.6B/1B pose (no MANO, CC-BY-NC) on whole-person crops is poor for small hands, so RTMPose + MediaPipe + our own student would be the only teachers.

## Stage A results (Dec 20, PC CPU, 30-40 contiguous frames per take, `finger_probe.py`)
Metrics (dist/jitter as fraction of the 256 px crop; scores are NOT comparable between models):
| Take group | RTMPose found / jitter / bone spread | MediaPipe found / jitter / bone spread | both / mean dist |
|---|---|---|---|
| Lap rest + low use (bedroom, Dec 17, 187 crops) | 100% / - / 0.273 | 18.7% / - / 0.077 | 35 / 0.028 |
| Crossed hands (Dec 17 g3, 278 crops) | 100% / 0.0103 / 0.072 | 78.4% / 0.0144 / 0.041 | 218 / 0.021 |
| Fast waves (Dec 20 g17, 230 crops) | 100% / 0.0259 / 0.13 | 50.9% / 0.020 / 0.07 | 117 / 0.022 |
By eye (sheets are private, never committed): on clearly visible hands (crossed, fast waves, hands in the middle of the view) RTMPose and MediaPipe
draw nearly the same skeleton (2% of the crop apart) and both look right. On lap hands at the fisheye rim, RTMPose draws plausible skeletons
for most crops but with a few wrong ones (fingers collapsed, a spread-out web), and MediaPipe mostly finds nothing.
Reading: RTMPose always answers (even when wrong), so it needs the confidence/agreement filter; MediaPipe is stricter but loses
the hard cases that matter most. Their agreement on easy hands says the crop recipe is sound. **No ground truth yet**, so
"correct" is by eye only. A bone-spread filter (<~0.15) plus agreement with a second model is the cheapest way to get a clean
subset today. WiLoR/HaMeR (stage B) still need MANO.
Caveat: laptop mediapipe fails (needs `libGLESv2.so.2`, sudo) and needs Python 3.12 (not 3.14) there.

## Verdict so far
Use the stage A pair as a *bootstrap* teacher on easy frames now (RTMPose + MediaPipe agreement tier) and add WiLoR/HaMeR for the hard
frames (lap, rim, crossed, dark) once MANO is there. Do not train a finger student on RTMPose alone.

## Stage B first result and safe loading (Dec 20)
WiLoR runs on the PC (WiLoR fcb9113, torch 2.16, MANO in `mano_data`, never committed). On crossed hands / fast waves it agrees with
RTMPose to 1.4% / 3.7% of the crop, with lower bone spread (0.033 / 0.114 vs 0.072 / 0.147); no confidence output.
Caveat: for takes without a side in the label the flip was chosen by closeness to RTMPose, so agreement is optimistic there.
Safe loading: `wilor_final.ckpt` holds only tensors and loads with torch's default `weights_only=True`; `detector.pt` is a whole pickled
ultralytics model and is not used. `train/wilor_probe.py` never relaxes torch.load.

## Stage B on hard frames (lap rim, Dec 17 bedroom; 256 crops; ~30 s per variant, peak GPU 5.5 GB)
| variant | WiLoR jitter / bone spread | mean dist to RTMPose |
|---|---|---|
| base | 0.0233 / 0.117 | 0.0198 |
| rescale 1.5 | 0.0221 / 0.110 | 0.0194 |
| rescale 2.5 | 0.0248 / 0.118 | 0.0209 |
| CLAHE | 0.0238 / 0.105 | 0.0194 |
| fp16 `--fast` | identical to base (check that fast does anything) | 0.0198 |
RTMPose on the same crops: jitter 0.0251, bone spread 0.151.
By eye (lap sheet, private): in most crops both skeletons sit on the same hand and agree; in the crops where RTMPose collapses into a
tangled web, WiLoR stays a sane hand shape on the same spot. So WiLoR is the more robust teacher, and RTMPose-vs-WiLoR disagreement
(per crop > 5% of the crop) is a usable flag for "do not trust". Caveats: WiLoR's mesh prior always draws a plausible hand, even
where fingers are not visible at the fisheye rim, so agreement alone does not prove correctness there; tuning variants differ by
less than the noise (no reason to leave the defaults; rescale 1.5 and CLAHE marginally better). Ground truth (click set) still decides.

## Stage C: all takes of three sessions (Dec 20, 40 frames per take, ~40-50 s per session, GPU peak 5.5 GB)
| session (condition) | WiLoR jitter / bone | RTMPose jitter / bone | agree mean (p50 / p90 / p99) | share > 5% apart |
|---|---|---|---|---|
| g5 turned, bedroom, lap | 0.034 / 0.145 | 0.039 / 0.225 | 0.026 (0.018 / 0.037 / 0.188) | 6.6% |
| g3 crossed hands | 0.020 / 0.059 | 0.023 / 0.136 | 0.022 (0.014 / 0.037 / 0.164) | 8.1% |
| g17 fast waves (Dec 20) | 0.024 / 0.102 | 0.025 / 0.136 | 0.033 (0.015 / 0.124 / 0.172) | 13.1% |
WiLoR is steadier than RTMPose in all three (bone spread 35-60% lower, jitter a bit lower). Models agree within ~1.5% of the crop for
half of all crops; 7-13% of crops disagree by more than 5% (most in fast moves, where motion blur is highest): those are the
frames the filter would drop or send to the check set. Note: `all_takes` had a bug (rejected takes; fixed, test added).

## First blind check: 147 items, WiLoR vs RTMPose (Dec 20, one rater, Trolli)
Rater meaning: "closer" = nearer the real hand shape, not perfect; "both wrong" = fingers clearly in wrong places; "no hand" = no visible hand
(the pictures were shown upside down; v2 of the picker turns them 180 deg). Items drawn 2x more from the high-disagreement stratum.
| Stratum (how far apart the two models were) | WiLoR closer | RTMPose closer | both good | both wrong | no hand |
|---|---|---|---|---|---|
| all 147 | 29% | 19% | 13% | 22% | 16% |
| low (<2% of crop apart), 36 | 8% | 47% | 44% | 0 | 0 |
| mid (2-5%), 36 | 47% | 31% | 8% | 14% | 0 |
| high (>5%), 75 | 31% | **0%** | 0 | 37% | 32% |
Reading: where they disagree (mid/high) WiLoR is the one that is right (RTMPose won 0 of 75 high items; 31% WiLoR, 37% both wrong, 32% no hand).
Where they agree closely (low) both are good, and RTMPose's slightly tighter fingertips are preferred. In the fast-move session 92% of the
high-disagreement items had no visible hand: those are box/blur failures, not teacher failures, and are removed by a hand-present check.
Among items with a decisive pick WiLoR wins 43 : 28 (61%). Small sample, one rater, so treat as direction not proof.
**Decision:** WiLoR is the teacher. Label rule: keep a frame only when WiLoR and RTMPose are within 2% of the crop (about half of
all crops, both good in 44%) - for these RTMPose or the mean of both may be used for tighter fingertips; use WiLoR alone in the 2-5% band
with a lower training weight; drop >5% (both wrong or no hand in ~70%).
