# State: finger teacher (labels for a future finger-correction model)

Written 2026-12-21 (cloud). Sources: `finger-teacher/FINGER-TEACHER.md` and `BULK-NEXT.md` in the project folder,
the finger teacher thread's messages, PR 45.

## What it is

The finder only says where a hand is. To correct fingers we need 21 points per hand on our grey fisheye pictures.
No such labels exist, so a large "teacher" model labels crops of our finder's boxes; a small student is trained
from them later.

## Choice and state

| Item | State | Source |
|---|---|---|
| Teacher | WiLoR (Trolli picked from 147 rated items, Dec 20). Needs the MANO hand model (non-commercial licence); MANO files stay on the PC and are never committed. | project memory |
| Second opinion | RTMPose-m hand (CPU) and MediaPipe; on easy hands they agree to about 2 % of hand size | stage A metrics files |
| Straightened (rectified) crops | Tested Dec 20: no gain for centre hands, worse agreement in the middle ring of the lens; raw crops kept. Edge hands too rare in our data to judge. | thread message Dec 20 14:21 UTC |
| Bulk labelling | PC and laptop workers with shared claims on the NAS. First pass 318 of 319 takes done after restarts (Dec 20 16:14 UTC). Workers now survive NAS drops (retry, release, heartbeat file, `wilor_label.py status`). Dense pass on the laptop: state at shutdown **not verified** (laptop jobs were asked to stop on Dec 21 around 00:33 CET; no confirmation seen). | thread messages |
| Licence question | Whether labels from a CC-BY-NC-ND teacher may train a student we ship under MIT is not settled; labels are not published. | FINGER-TEACHER.md |

## Code

PR 45, branch `claude/project-thread-t9kvfm`, head aa3fb9d (draft, 25 commits ahead of `main`): `finger_probe.py`,
`wilor_label.py`, picker and bulk tools.

## Open decisions (Trolli)

1. The licence question above, before any label set or model leaves the PC.

## Next fixed tasks

1. Read the laptop's claim folder status and resume the dense pass where it stopped (laptop thread, low priority,
   only while Trolli is away or awake and OK with the fans).
2. Bulk stats and a fresh rating batch (`BULK-NEXT.md` steps 2-3) once enough takes have scores.
3. Design the student model (Opus) only after the labels pass a rating batch.
