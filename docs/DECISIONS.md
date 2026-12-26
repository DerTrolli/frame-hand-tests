# Trolli Tools: decisions

Package-level decisions. Each piece keeps its own detailed list: [gaze and touch](../gaze/STATUS.md),
[hand tracking fork](https://github.com/DerTrolli/trolli-hand-tracking), [recording app](../recorder/handrec/README.md),
[Frame Cord](https://github.com/DerTrolli/frame-cord/blob/main/docs/DECISIONS.md),
[Babble fork](https://github.com/DerTrolli/Babble-Frame-Runtime). Newest first.

| Date | Decision | Why |
|---|---|---|
| 2026-12-26 | Repository cleanup. Merged to `main`: docs, tools and research PRs 50, 41, 52, 54, 45, 53 (nothing that changes what the headset runs). Closed as superseded: test repo 35 (rule moved into PROMOTION-RULES), 51 (inside 28), 37 (copy without a LAN address replaces it); fork 1-4, 6, 7, 9, 10 (carried by PR 12, branches kept as the source for the 1.3 port). Kept open on purpose: app stack 28/56/48, hardware encoder 39/47, scoring 42/43, training 32 and shrink 55 (conflict on `train/finder.py`), fork 5/12/13/14, Babble 1-3. | Trolli asked for a cleanup (Dec 26); the open ones need a headset test, a decision, or are in use. |
| 2026-12-26 | Public repositories: no recordings or personal data found in any open branch. One private LAN address was in PR 37; fixed in the replacement. Test repo `main` holds 15 CSVs of fingertip positions from touch tests (no pictures). Fork PR 12/13 branch carried 7.5 MB of build output (`build2/`); removal is fork PR 14. | Privacy rule: public repos never hold recordings, serials or personal data. |
| 2026-12-21 | Reports carry only verified numbers and states; anything not read from its source is "not verified yet", with no guess. Work is delegated and checked by [GUIDEBOOK](GUIDEBOOK.md). | Trolli, after repeated corrections of reported numbers (Dec 20). |
| 2026-12-21 | Only better versions ship. No switch brings back an older version (3D hands, finder, models); the old one is removed instead of installed. | Trolli: no install bloat for worse versions. |
| 2026-12-20 | Recording, game modes and storage sit behind the opt-in "Help improve hand tracking" in the tab; Home is for everyday users. | Trolli, menu redesign (PR 49). |
| 2026-12-20 | No headset delivery of the recording app before the [DELIVERY-CHECKS](https://github.com/DerTrolli/frame-hand-tests/blob/claude/project-thread-lpgvfl/docs/DELIVERY-CHECKS.md) workflow walk passes; a new group, take, move or window rule adds its line to that test. | Trolli, after misses found only in the headset on Dec 20. |
| 2026-12-20 | Live hardware-encode recording is built as a test branch (PR 47, 48), off by default; recordings stay raw and the PC encodes AV1. | Trolli; measurements in [state/hw-encoder](state/hw-encoder.md). |
| 2026-12-20 | Finger teacher: WiLoR, with RTMPose and MediaPipe as second opinions; raw crops, not straightened ones. | Trolli's ratings (147 items) and the Dec 20 straightening test ([state/finger-teacher](state/finger-teacher.md)). |
| 2026-12-19 | NPU backbone and the hand finder (model r3_full_shards2, replace mode) are the new everyday base on Trolli's headset, set by config lines; code defaults stay off. | Trolli's choice after the Dec 19 A/B and replace test ([STATUS](STATUS.md#headset-test-log-fork-features)). |
| 2026-12-19 | Promotion rules: tools stay here; tracker code lives as fork branches; `trolli/integrated` is the test build; fork `main` only with Trolli's go. | [PROMOTION-RULES](PROMOTION-RULES.md). Trolli kept the current branch layout. |
| 2026-12-19 | The old `umeframe/` patch copies and their two CI workflows are deleted from this repository; the fork branches are the only source. Git history keeps them. | Two drifting copies were found in the Dec 19 consistency review; Trolli: delete. |
| 2026-12-19 | Default-off applies to functional features (finder, menu gesture, gaze, touch, NPU, recording); visual-only changes such as the 3D hands fix may default on. | Trolli; written into PROMOTION-RULES rule 2. |
| 2026-12-19 | One eye calibration per output: Babble's own Eye calibration page owns Babble's settings; `gazecal.py` no longer writes them (it still calibrates Gaze select). | The two stacked (Dec 19 review). Trolli: keep Babble's. |
| 2026-12-19 | One settings home and one prefix for our tools: `~/.config/trolli-tools/`, `TT_` variables; old names still read. See [SETTINGS](SETTINGS.md). | Six prefixes and three folders found in the Dec 19 review. Trolli: yes. |
| 2026-12-19 | Style sheet section 15: delete and switch-off buttons use the warn look, never red; toggle, calibration overlay and developer-output rules added. | Dec 19 consistency review found red off/delete buttons and one-off looks. |
| 2026-12-18 | One product name, **Trolli Tools**; tools keep short plain names (Frame Cord, Touch, Gaze select, 3D hands fix, Hand Recording). Names are fixed in [STYLE.md](STYLE.md) section 13. | The audit found four names for the UmeFrame stack and three for the recorder. |
| 2026-12-18 | Three repositories stay separate; this one is the hub. Frame Cord and the Babble fork are GPL-3.0 and must not be merged into an MIT repository. | Licence audit, [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md). "All bases are MIT" was checked and is not true. |
| 2026-12-18 | The installer aggregates: it downloads and runs each tool's own installer; it never links or copies code across licences. | Keeps GPL and MIT parts legally separate programs. |
| 2026-12-18 | Credits: a "Credits and licences" section in every README naming upstream, authors and licence, plus `THIRD-PARTY-NOTICES.md` and full texts in `LICENSES/`. Layout modelled on UmeFrame's own README. | Rebranding must not hide whose work this is. Licence texts must travel with the binaries in `payloads/`. |
| 2026-12-18 | Every installer and script prints through `trolli-tools/lib/style.sh` (ACCENT for problems, GREEN for done, never red, every state has a word). | One style rule from the style sheet, extended to the terminal. |
| 2026-12-18 | Tools that need UmeFrame check for it first and stop with a link before changing anything. The hand driver is only swapped when the installed one is a known version (`known-drivers.txt`). | A friend's headset may have no UmeFrame or a newer one; a blind swap can break SteamVR hands. |
| 2026-12-18 | A backup is recorded as "original" only if its hash is a known UmeFrame original. | Review finding U6-1: a stale beta backup could be saved as the original. |
| 2026-12-18 | Each tool has `status=stable/beta/soon` in its `component.conf`; the menu shows it. | Friends must see what is finished. |
| 2026-12-18 | Old top-level README (the tracking test kit) moved to `docs/TEST-KIT.md`; the top-level README is the product page. | README order used by WayVR, OpenVR Advanced Settings and UmeFrame: pitch, install, parts, troubleshooting, credits. |
| 2026-12-15 | The UmeFrame fork is presented as "Trolli Tools hand tracking"; only visible strings change, internal ids (`fht`, `frame-hand-tracking`) stay. | Keeps bindings, settings and upstream merges working (Trolli's OK, Dec 15). |
| 2026-12-14 | Installs never switch a feature on. `try` runs are time-boxed and switch themselves off. | Device testing rule after the touch beta broke the laser. |
| 2026-12-14 | Payloads are checked by sha256 and an inner `SHA256SUMS` before anything is touched. | No half or wrong installs. |

## Open, for Trolli

1. **Rename this repository to `trolli-tools`.** GitHub redirects old links. Recommended, after the merge to main.
2. **Release channel.** Today the menu follows `main` on every start. Recommended: a `stable` branch that only moves
   after the checks pass and a headset smoke test, with `main` as the pre-release channel (Decky does the same with
   Release and Pre-Release).
3. **Public tab kit.** GitHub now builds a public kit (stand-in pictures, a robotic offline voice, no German voice,
   about 105 MB). Decide: publish it as a release so friends can install the tab, and with which voice. Kokoro and the
   Thorsten voice may be shipped (Apache-2.0 and CC0), but they are rendered on the PC today.
4. **One program.** Hand tracking as our own fork inside Trolli Tools, one menu: see
   [ONE-PROGRAM-PLAN](ONE-PROGRAM-PLAN.md) (the fork exists since Dec 18). Correction of an earlier note here: UmeFrame can
   build its models on the headset itself, no PC needed; we still never ship the models (CC BY-NC).
5. **Old branches.** The squash merge happened (Dec 18); 8 merged branches were deleted on Dec 20 (restore list in the project files). Still to check: delete the old branches so the guest's first name and the 47 MB folder
   leave the public repository.
6. **Babble fork extras.** The licence of the four models and of the VRCFaceTracking module zip in the Babble fork
   is not stated anywhere upstream. Fine for personal use; ask Project Babble before advertising the fork widely.
7. **Fork `main` and its two docs commits** (Dec 20): upstream sync cannot fast-forward while fork `main` carries the
   promotion-rules docs. Move them to a branch (recommended) or allow merge commits. See
   [state/driver-fork-npu](state/driver-fork-npu.md).
8. **Consent v5 wording** for the recording app (Dec 20): everyone agrees once more after it ships.
