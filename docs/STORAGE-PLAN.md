# Storage plan: compressed recordings are the storage format (Dec 22)

**Goal (Trolli, Dec 22 11:28 UTC):** not 500 GB of training data on the PC, and not a terabyte that only grows. Compressed recordings are the format, even if each picture is worth a bit less and more recordings are needed, as long as the total stays about 1/50 of the raw size. This replaces the earlier question "does the compressed twin pass the 1.8-point rule?": the rule now decides how much the format costs, not whether we use it. It is **not** a go to delete raw recordings. Nothing is deleted until Trolli says so after the gates in section 1.

## What is verified, what is not
| Fact | Status |
|---|---|
| Plain every-3rd archive hevc_sw_crf22: 490,196,226,519 B raw -> 9,242,024,914 B, 1,232 camera tracks, failed 0 (coordinator report from the lab) | reported, not re-measured by this thread |
| Final archive `hevc_sw_crf22_final` (with the training frames): 11,611,332,578 B | measured on the lab (coordinator, Dec 22). The earlier 2.4 GB figure was only a tool estimate |
| Raw test: A1 f1 0.894, A2 0.889, B1 (twin) 0.833, B2 0.917, N1 (twin + noise 1.38) 0.869 on 9,219 raw test-room pictures | relayed by the coordinator |
| Does more compressed data make up for the loss | **not measured**; see section 4 |
| Test-room (bench) recordings: 7 sessions, 37.60 GB raw on the NAS | measured (`du -sb`, coordinator, Dec 22) |
| Whether the codec is the reason the relabel pilot failed | **not known**; ablation in docs/RELABEL-ON-ARCHIVE.md section 9 |

## 1. What still needs the raw copies, and what to save first
Raw stays on the NAS (and the laptop copy) until each item is done AND Trolli says go.
1. **Ablation, 9 takes** (R2, R3 arms need raw pictures: the laptop copy `~/lab/shrink/data`). Needed only until `ablation_eval.txt` exists.
2. **Finger labels.** 228,259 of 531,202 rows (including boxes/canon) have no picture in the FINAL archive (coordinator, measured; 313,643 was the first every-3rd archive). Two ways: keep their frames (`KEEP_FINGER_FRAMES=1`, price not reported yet: `shrink_label_loss.py ... --combine`), or relabel fingers on the archive (no pilot yet). Decide before deletion; the old finger rows are lost otherwise.
3. **Only on the PC** (measured by name and size, coordinator): box labels of 4 livingroom sessions of Dec 20 (g7, g8, g9, g14), the boxes' summary files, exclude.r4b.json, the shards r3 / r4a / r4b (25.08 / 1.06 / 5.17 GB; the laptop has a verified copy) and the bench caches (full2 is 1.37 GB). The finger labels are on the NAS. Back the PC-only items up to the NAS first (requested, not done yet). The shards cannot be rebuilt from the archive at other frame picks, because only the kept frames exist there.
4. **Archive gates** (not done): independent check of EVERY take (not a sample), `to_nas.sh` copy with checksum dry-run to `recordings-hevc_sw_crf22-thinned`, a restore test (decode a take from the NAS copy only).
5. **Test-room (bench) sessions** stay raw, see section 3.
6. Risk to state to Trolli before any deletion: raw is not recoverable; nothing that needs every consecutive frame (motion, tracking over time) can be built on the archive; every-3rd picks are fixed by today's labeller.

## 2. New recordings go straight to compressed
Verified: `train/owl_label.py` labelled archive takes (the pilot ran at 0.254 s/frame, relayed), `autolabel.Clip` maps kept frames, `shrink_session.py` makes the format. Reported but not verified here: the headset hardware HEVC encoder works (PR 54).
To build (nothing is built yet, all need the promotion rules and delivery checks):
- Recording app: for training sessions write every 3rd frame (or the thinned stream) as HEVC, test-room sessions unchanged. The cameras still run at full rate; whether the headset load drops is not measured.
- Transfer to the PC/NAS, then labels are made on the kept frames only (the filter must be spacing-aware first: ablation section 9).
- One format end to end: the same pictures are labelled and trained on. That is the best argument for the plan: the model never sees a picture that the labeller did not see.
- Open: the headset's own `compressed.json` layout (recorder/encode_session.py) versus the archive's `kept` layout; not compared yet.

## 3. Test recordings: lossless, fewer frames (Trolli, Dec 22: reduce the size, no 50 GB of test data per session)
Rule: sessions matching `_bench[a-z0-9]*(_|/|$)` are never trained on and never converted to a lossy codec: the live finder reads raw camera pictures, so they are the yardstick. Today: 37.60 GB raw on the NAS (7 sessions, `du -sb`, measured).
Options, all tested only on a few takes first (`tools/shrink/lossless_bench.sh variants`, scored with `tools/shrink/variants_pc.sh`, table and rule in `tools/shrink/variant_table.py`; the rule is fixed before the numbers):
- **(a) lossless, all frames** (`lossless_copy.py`: FFV1, FFV1 with larger contexts, x265 lossless). Every frame bit-exact; sizes not measured yet (earlier test, PR 53: FFV1 19 -> 12 GB on 16 finger-test takes, about 0.63; not enough for 20 GB of 37.60 GB, which needs 0.53).
- **(b) lossless, bench frames plus every 3rd** (`shrink_session.py --codec ffv1|hevc_sw_lossless --labels <bench boxes> --stride 3`). Frames the bench scores are bit-exact; the rest of the take is gone.
- **(d) lossless, bench frames plus every 2nd**: same with `--stride 2`, size reported next to (b).
- **(c) near-lossless x265 crf 8/12/16, all frames**: only a size reading (largest and mean pixel difference are measured and stored).
- No interpolated frames in test data: an interpolated picture is an invented picture, so a score on it would not be a score on the camera. (Video codecs already store frame differences; deleting frames is the bigger lever, as in (b) and (d).)
Pass rule: lossless variants must be bit-exact on every camera AND give identical counts (found, missed, false boxes, side, empty-picture alarms) for A2 and B2 against the raw pictures of the same takes. Near-lossless: mean difference <= 0.5 gray level, share of pixels off by more than 4 <= 0.5%, found and false-box counts within max(2, 0.5%). Size: ratio <= 0.53 (= 20 GB of 37.60 GB), measured on the sample takes; the real total is only known after converting all 7 (an extrapolation from 3 takes is not a result).
What (b) and (d) make impossible later: anything that needs consecutive frames of a test take: tracking over time, smoothing and jitter measurements, latency or frame-drop analysis from the pictures, relabelling at another frame step or with another labeller on frames that were removed, and any new bench box set that asks for other frames. frames.csv stays whole (timestamps, sequence numbers), so timing facts survive; the pictures do not.
Suggestion: keep ONE test session with all frames lossless (a) for tracking tests. Candidate: one of the elternschlafzimmer sweep sessions, where the false boxes of B1 were (relayed; which session is not verified yet). Its size is unmeasured until (a) is run.
Future test sessions: label at the step the bench uses, keep exactly those frames plus every 3rd as lossless video, and keep all frames only for the one tracking-test session of a round. Not built into the recording app; today's recordings are converted afterwards with the tools above. Originals are never deleted without Trolli's explicit go.

## 4. Does more compressed data make up for the loss?
Nothing measured shows it yet. A test that can be done with what exists (whole-take subsets, raw and twin arms with the same pictures):
- Arms: raw and twin, each trained on the SAME 50% of the takes (chosen by session/take name hash, sessions kept whole), plus the full-data runs that exist (A1, A2, B1, B2, N1; seed 3 running).
- Reading: if twin at 100% is not better than raw at 50%, the loss costs more than half the data; the slope raw 50% -> 100% says how much a doubling is worth. We have no more than 100% of today's recordings, so this measures the SLOPE inside the range, not an extrapolation to 50x.
- Seeds: B1 and B2 differ by 0.084 f1, so 2 seeds per point cannot separate small effects; 3 per point at least. Report f1 and false boxes together.
- Cost: each full run took 1 h 46 min (r4_third_s1); half-data runs are shorter, not measured.
- The real answer needs new recordings: record a defined extra amount, compressed, and score the same raw test room. Also open: false boxes depend on a few rare distractors (a blown-out lamp), so more recordings in the same rooms may not help, but more rooms might. Plan the extra recordings by rooms and lights, not by minutes.
