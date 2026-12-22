# Storage plan: compressed recordings are the storage format (Dec 22)

**Goal (Trolli, Dec 22 11:28 UTC):** not 500 GB of training data on the PC, and not a terabyte that only grows. Compressed recordings are the format, even if each picture is worth a bit less and more recordings are needed, as long as the total stays about 1/50 of the raw size. This replaces the earlier question "does the compressed twin pass the 1.8-point rule?": the rule now decides how much the format costs, not whether we use it. It is **not** a go to delete raw recordings. Nothing is deleted until Trolli says so after the gates in section 1.

## What is verified, what is not
| Fact | Status |
|---|---|
| Plain every-3rd archive hevc_sw_crf22: 490,196,226,519 B raw -> 9,242,024,914 B, 1,232 camera tracks, failed 0 (coordinator report from the lab) | reported, not re-measured by this thread |
| Final archive `hevc_sw_crf22_final` (with the training frames): 11,611,332,578 B | measured on the lab (coordinator, Dec 22). The earlier 2.4 GB figure was only a tool estimate |
| Raw test: A1 f1 0.894, A2 0.889, B1 (twin) 0.833, B2 0.917, N1 (twin + noise 1.38) 0.869 on 9,219 raw test-room pictures | relayed by the coordinator |
| Does more compressed data make up for the loss | **not measured**; see section 4. Test room, 3 runs each (relayed): raw f1 mean 0.889, compressed 0.870 (B3: 0.860, 134 false boxes) |
| Test-room (bench) recordings: 7 sessions, 37.60 GB raw on the NAS | measured (`du -sb`, coordinator, Dec 22) |
| Whether the codec is the reason the relabel pilot failed | **not known**; ablation in docs/RELABEL-ON-ARCHIVE.md section 9 |

## 1. What still needs the raw copies, and what to save first
Raw stays on the NAS (and the laptop copy) until each item is done AND Trolli says go.
1. **Ablation, 9 takes** (R2, R3 arms need raw pictures: the laptop copy `~/lab/shrink/data`). Needed only until `ablation_eval.txt` exists.
2. **Finger labels.** 117,208 of 281,794 finger rows with a tier have no picture in the FINAL archive, 164,586 do (PC count by `finger_tier_count.py`, Dec 22; rows as written, NOT yet de-duplicated across the out-* folders). The earlier figures 228,259 of 531,202 (and 313,643 for the first every-3rd archive) were wrong: they counted the 249,408 box-only rows of boxes/canon. Two ways: keep their frames (`KEEP_FINGER_FRAMES=1`, price not reported yet: `shrink_label_loss.py ... --combine`), or relabel fingers on the archive (no pilot yet). Decide before deletion; the old finger rows are lost otherwise.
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
- Headset format (recording-app thread, final per its message, frame-hand-tests 3543718 on branch claude/project-thread-lpgvfl, docs/HEADSET-TRAINING-FORMAT.md; not read by this thread): compressed.json `cameras[node]` has file, frames, kept (sorted, unique), width, height, bytes, sha256, source_sha256, psnr_min/mean, mean_diff, plus stride and codec hevc_hw_qp26, bare .hevc, frames.csv whole. The readers here need only file, width, height and kept; a bare .hevc decodes through `autolabel.decode_compressed` (tested with a software-made bare stream, not with a hardware stream). To check on the first real headset take: decoded byte count equals len(kept) x w x h and `archive_audit.py`/`independent_check.py` pass on it.

## 3. DECISION (Dec 22, 13:40 UTC): test recordings = lossless FFV1, every 3rd frame plus the test's frames
Trolli: shorten the tests, the point is only to save about 10 GB. The variant comparison (a/b/c/d), its PC scoring with A2 and B2 and the pass table are CANCELLED; the tools stay in the repo unused (`lossless_bench.sh variants`, `variants_pc.sh`, `variant_table.py`), nothing more is built for this.
Decision: the laptop converts all 7 test sessions (37.60 GB raw on the NAS, measured) straight to FFV1 into a NEW folder, keeping every 3rd frame (`shrink_session.py --codec ffv1 --stride 3`) plus every frame the bench boxes name (`--labels <bench boxes>`, hand-boxes-bench-full2, 25 takes); the take p4 g14 keeps ALL frames. Checks, deliberately small: every kept frame is bit-exact against the raw frame (the tool compares each kept frame and records psnr inf), and no labelled test frame is missing. Not checked: model scores on the converted pictures (cancelled). Earlier lab size reading on one 1,872,871,364-byte take with all frames: FFV1 65.5%, x265 lossless 67.3%, ffv1_ctx 67.8%, all bit-exact.
**Result (lab, Dec 22 14:10 UTC, relayed): all 7 sessions converted, 0 failed, 12,359,974,137 B from 37,601,384,793 B (32.9%); kept frames identical to the originals, all labelled test frames present. The six thinned sessions keep 46-50% of their frames (the test's frames are about every 2nd there); p4 g14 with all frames is 1,238,097,975 B. The NAS copy is being made; originals still there.**
What this makes impossible for the 6 thinned sessions: tracking, smoothing, jitter or latency analysis from consecutive pictures, relabelling at another frame step, new bench box sets on removed frames. frames.csv stays whole, so timing survives. p4 g14 stays complete for tracking tests.
The originals on the NAS are NOT deleted: that needs Trolli's explicit go after the check above.
Future test sessions: same format (label at the bench's step, keep those frames plus every 3rd as FFV1; one session per round with all frames). Not built into the recording app.

## 4. Does more compressed data make up for the loss?
Nothing measured shows it yet. A test that can be done with what exists (whole-take subsets, raw and twin arms with the same pictures):
- Arms: raw and twin, each trained on the SAME 50% of the takes (chosen by session/take name hash, sessions kept whole), plus the full-data runs that exist (A1, A2, B1, B2, N1; seed 3 running).
- Reading: if twin at 100% is not better than raw at 50%, the loss costs more than half the data; the slope raw 50% -> 100% says how much a doubling is worth. We have no more than 100% of today's recordings, so this measures the SLOPE inside the range, not an extrapolation to 50x.
- Seeds: B1 and B2 differ by 0.084 f1, so 2 seeds per point cannot separate small effects; 3 per point at least. Report f1 and false boxes together.
- Cost: each full run took 1 h 46 min (r4_third_s1); half-data runs are shorter, not measured.
- The real answer needs new recordings: record a defined extra amount, compressed, and score the same raw test room. Also open: false boxes depend on a few rare distractors (a blown-out lamp), so more recordings in the same rooms may not help, but more rooms might. Plan the extra recordings by rooms and lights, not by minutes.
