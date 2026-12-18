#!/usr/bin/env python3
"""Turns one Meta UmeTrack recording into a fake record_poses.py session (for bench/fht_replay) plus ground truth.

  convert_umetrack.py [--umt /tmp/umt] [--shim /tmp/umebuild/umeshim] [--rec RELPATH] [--out /tmp/ume_session]
                      [--pose-seconds 5]

Writes OUT/xrservice.json, OUT/manifest.json, OUT/<pose>/{cam<N>.raw.z,frames.csv}, OUT/gt.csv.gz, OUT/convert_info.txt.
Run it with the UmeTrack python env (numpy, av, torch, scipy); cwd is switched to --umt (its lib/ needs that).

Conventions (everything here is an assumption worth re-checking if numbers look off):
* Video: 2544x480 gray, the 4 views side by side (636 px each; view k = columns k*636..), as in UmeTrack's
  SyncedImagePoseStream (reshape(480, 4, 636)). camera_angles (0/90/90/180) are NOT applied: the UmeFrame backend rolls
  its crops by "head up", so the raw sensor image is what it should see.
* UmeTrack camera frame = x right, y down, z forward (same as the Frame cameras); camera_to_world_transforms in mm.
* Head frame (OpenXR: +X right, +Y up, -Z forward) is built from the rig itself, constant in the rig: forward = mean
  optical axis, right = (mean of the 2 camera positions that sit further to the right) - (the other 2), up = back x right.
  Origin = mean of the 4 camera positions. (Checked: the 4 cameras are a Quest-like quad, 2 upper + 2 lower, 2 per side.)
* Roles: per side, the higher camera (head +Y) = upper_<side>, the lower one = slam_<side>. slam_left is cameras[0], the
  calibration reference, so extrinsics are relative to it. The CAD block is the head frame itself (__head = identity,
  cad.cameras[0] = slam_left in head, mm), so head_from_cal comes out right with no device config.
* Intrinsics: FishEye62 -> "kb" k1..k4. FishEye62 radial is theta*(1+k1 t^2+..+k6 t^12) = KB4 for k1..k4; k5, k6 and the
  tangential p1, p2 are dropped (|k5| <= 0.023, |p| <= 0.002: sub-pixel to ~1 px at the edge).
* Labels: hand index 0 = left, 1 = right (hand_confidences > 0 = present). Landmarks: lib.tracker.perspective_crop.
  landmarks_from_hand_pose, 21 points (index 5 = wrist), world mm -> head frame of that frame, m.
* Timing: scene frames every 33.333 ms (30 Hz); after each, a near-black frame 8.333 ms later (the Frame's 30+30 Hz
  rhythm: short gap after a scene frame, long gap before the next), so ExposureClassifier locks on.
* Poses: ~pose-seconds each, hand = "both" (both hands are present all the time), fingers = "unknown" (scoring skips
  finger accuracy).
"""
import argparse, csv, gzip, json, os, sys, zlib

import numpy as np

W, H, NVIEWS = 636, 480, 4
SCENE_NS = 33_333_333
DARK_AFTER_NS = 8_333_333
T0_NS = 1_000_000_000_000
NODES = {"slam_left": 0, "slam_right": 1, "upper_left": 2, "upper_right": 3}
LM_WRIST = 5


def axes(T):
    return [float(v) for v in T[:3, 0]], [float(v) for v in T[:3, 2]]


def axes_entry(T, scale=1.0):
    x, z = axes(T)
    return {"plus_x": x, "plus_z": z, "position": [float(v) * scale for v in T[:3, 3]]}


def inv(T):
    return np.linalg.inv(T)


def unit(v):
    return v / np.linalg.norm(v)


def build_rig(c2w):
    """-> roles {role: ume cam idx}, ref_from_head (4x4 in the reference camera's frame), cam_from_ref, info."""
    ok = [i for i in range(len(c2w)) if c2w[i].sum() != 0]
    i0 = ok[0]
    pos = c2w[i0, :, :3, 3]
    z = unit(c2w[i0, :, :3, 2].mean(0))
    # lateral direction from the camera positions: use the principal horizontal-ish axis = the one that splits the
    # cameras 2 + 2 and is perpendicular to the forward axis
    p = pos - pos.mean(0)
    p_perp = p - np.outer(p @ z, z)
    u, s, vt = np.linalg.svd(p_perp)
    lat = vt[0]  # widest spread perpendicular to forward
    proj = p_perp @ lat
    order = np.argsort(proj)
    # make +lat point to the side of larger "right" = z x ... resolved below by handedness check with the up axis
    low2, high2 = order[:2], order[2:]
    # candidate right = lat; up = back x right with back = -z
    up = np.cross(-z, lat)
    # the true up must have the "upper" cameras further up; we only know the rig, so use the camera layout: in a Quest-like
    # quad the cameras tilt outward up/down; pick the sign of lat so that up has positive component on the mean of the
    # cameras whose optical axes tilt toward +up... gravity is unknown, so use the UmeTrack world +Y (gravity-aligned
    # tracking world; confirmed against the wrists' heights) as the tie-break.
    if up[1] < 0:
        lat = -lat
        up = -up
        low2, high2 = high2, low2
    right = lat
    x_h, y_h, z_h = right, np.cross(-z, right), -z
    origin = pos.mean(0)
    world_from_head = np.eye(4)
    world_from_head[:3, 0], world_from_head[:3, 1], world_from_head[:3, 2], world_from_head[:3, 3] = x_h, y_h, z_h, origin
    head_from_world = inv(world_from_head)
    roles = {}
    left, right_c = list(low2), list(high2)
    for side, cams in (("left", left), ("right", right_c)):
        hs = [(head_from_world @ np.append(pos[k], 1))[1] for k in cams]
        hi, lo = (cams[0], cams[1]) if hs[0] > hs[1] else (cams[1], cams[0])
        roles["upper_" + side] = int(hi)
        roles["slam_" + side] = int(lo)
    ref = roles["slam_left"]
    ref_from_head = inv(c2w[i0, ref]) @ world_from_head
    # constancy over the recording
    dev_rel, dev_head = 0.0, 0.0
    rel0 = {k: inv(c2w[i0, ref]) @ c2w[i0, k] for k in range(4)}
    for i in ok:
        for k in range(4):
            dev_rel = max(dev_rel, float(np.abs(inv(c2w[i, ref]) @ c2w[i, k] - rel0[k]).max()))
    info = dict(frames_valid=len(ok), frames=len(c2w), max_cam_to_cam_dev=dev_rel,
                head_axes_in_ref="x=%s y=%s z=%s" % tuple(np.round(ref_from_head[:3, j], 3).tolist() for j in range(3)),
                head_origin_in_ref_mm=np.round(ref_from_head[:3, 3], 1).tolist(), roles=roles)
    return roles, ref_from_head, rel0, info, ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--umt", default="/tmp/umt")
    ap.add_argument("--shim", default="/tmp/umebuild/umeshim")
    ap.add_argument("--rec", default="UmeTrack_data/raw_data/real/separate_hand/testing/user_19/recording_00")
    ap.add_argument("--out", default="/tmp/ume_session")
    ap.add_argument("--pose-seconds", type=float, default=5.0)
    a = ap.parse_args()
    rec = a.rec if os.path.isabs(a.rec) else os.path.join(a.umt, a.rec)
    out = a.out
    if os.path.abspath(out).startswith(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))):
        sys.exit("refusing to write the session inside the repo")
    os.chdir(a.umt)
    sys.path[:0] = [a.shim, a.umt]
    import av
    from lib.tracker.perspective_crop import landmarks_from_hand_pose
    from lib.tracker.tracking_result import SingleHandPose
    from lib.tracker.video_pose_data import _load_hand_pose_labels

    lab = _load_hand_pose_labels(rec + ".json")
    c2w = lab.camera_to_world_transforms
    n = len(lab)
    roles, ref_from_head, rel0, info, ok = build_rig(c2w)
    ref = roles["slam_left"]
    head_from_ref = inv(ref_from_head)
    print("rig:", info)

    # ---------------- xrservice.json
    raw = json.load(open(rec + ".json"))["cameras"]
    cams = []
    for role in ("slam_left", "slam_right", "upper_left", "upper_right"):
        k = roles[role]
        c = raw[k]
        cams.append({
            "sourceCamera": role, "serial": "UME%d" % k, "width": c["ImageSizeX"], "height": c["ImageSizeY"],
            "intrinsics": [{"cameraModel": "kb", "fx": c["fx"], "fy": c["fy"], "cx": c["cx"], "cy": c["cy"],
                            "k1": c["k1"], "k2": c["k2"], "k3": c["k3"], "k4": c["k4"]}],
            "extrinsics": dict(axes_entry(rel0[k], 1.0), __units="mm"),
        })
    ident = np.eye(4)
    xr = {"__note": "Converted from a Meta UmeTrack recording (convert_umetrack.py). CAD block = the head frame.",
          "cad": {"__head": axes_entry(ident), "cameras": [axes_entry(head_from_ref)]},
          "cameras": cams, "metadata": {"device_serial": "UMETRACK"}}
    os.makedirs(out, exist_ok=True)
    json.dump(xr, open(os.path.join(out, "xrservice.json"), "w"), indent=1)

    # ---------------- ground truth (head frame, m)
    gt_rows = []  # (frame, side, wrist..., 21*3)
    gt_all = {}
    for i in range(n):
        if i not in ok:
            continue
        world_from_head = c2w[i, ref] @ ref_from_head
        head_from_world = inv(world_from_head)
        for h in (0, 1):
            if lab.hand_confidences[i, h] <= 0:
                continue
            pose = SingleHandPose(joint_angles=lab.joint_angles[i, h], wrist_xform=lab.wrist_transforms[i, h],
                                  hand_confidence=lab.hand_confidences[i, h])
            lm = np.asarray(landmarks_from_hand_pose(lab.hand_model, pose, h), dtype=np.float64)  # (21,3) world mm
            lh = (lm @ head_from_world[:3, :3].T + head_from_world[:3, 3]) * 0.001
            gt_all[(i, h)] = lh

    # ---------------- images -> poses
    frames_per_pose = max(1, int(round(a.pose_seconds * 30)))
    bounds = list(range(0, n, frames_per_pose))
    if len(bounds) > 1 and n - bounds[-1] < frames_per_pose // 2:
        bounds.pop()
    bounds.append(n)
    cont = av.open(rec + ".mp4")
    stream = cont.streams.video[0]
    dark = np.full((H, W), 2, np.uint8).tobytes()
    manifest_poses, gt_out = [], []
    manifest = {"tool": "convert_umetrack.py", "version": "1.0", "source": os.path.relpath(rec, a.umt),
                "cameras": {str(NODES[r]): {"width": W, "height": H, "stride": W, "pixelformat": "GRAY8",
                                            "role": r, "ume_camera": roles[r]} for r in NODES},
                "poses": manifest_poses}
    cur = 0
    pose_no = 0
    state = None
    frames = iter(cont.decode(stream))
    for idx in range(n):
        img = np.array(next(frames).to_image())[..., 0]
        assert img.shape == (H, W * NVIEWS)
        views = img.reshape(H, NVIEWS, W)
        if idx in bounds[:-1]:
            if state:
                for f in state["files"].values():
                    f.close()
            pid = "ume19_00_p%d" % pose_no
            pdir = os.path.join(out, pid)
            os.makedirs(pdir, exist_ok=True)
            state = dict(id=pid, files={}, comp={}, off={}, rows=[], seq=0, first=None, last=None, count=0,
                         hands=set(), dir=pdir)
            for r, node in NODES.items():
                state["files"][node] = open(os.path.join(pdir, "cam%d.raw.z" % node), "wb")
                state["comp"][node] = zlib.compressobj(1)
                state["off"][node] = 0
            pose_no += 1
        t = T0_NS + idx * SCENE_NS
        for kind, ts in (("scene", t), ("dark", t + DARK_AFTER_NS)):
            for r, node in NODES.items():
                data = views[:, roles[r], :].tobytes() if kind == "scene" else dark
                state["rows"].append((node, state["seq"], ts, W, H, state["off"][node]))
                state["files"][node].write(state["comp"][node].compress(data))
                state["off"][node] += len(data)
            state["seq"] += 1
        state["first"] = state["first"] or t
        state["last"] = t + DARK_AFTER_NS
        state["count"] += 1
        for h in (0, 1):
            if (idx, h) in gt_all:
                state["hands"].add(h)
                gt_out.append((state["id"], t, "left" if h == 0 else "right", gt_all[(idx, h)]))
        if idx + 1 in bounds[1:]:
            close_pose(state, manifest_poses)
            state = None
    assert state is None
    json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"), indent=2)

    with gzip.open(os.path.join(out, "gt.csv.gz"), "wt", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pose_id", "timestamp_ns", "side"] + ["l%d%s" % (j, ax) for j in range(21) for ax in "xyz"])
        for pid, t, side, lh in gt_out:
            w.writerow([pid, t, side] + ["%.6f" % v for v in lh.reshape(-1)])
    w = np.array([g[3][LM_WRIST] for g in gt_out])
    info["gt_wrist_head_m"] = {s: np.round(np.mean([g[3][LM_WRIST] for g in gt_out if g[2] == s], 0), 3).tolist()
                               for s in ("left", "right")}
    info["poses"] = [(p["id"], p["frames"]["scene"]) for p in manifest_poses]
    open(os.path.join(out, "convert_info.txt"), "w").write(json.dumps(info, indent=1, default=str) + "\n")
    print(json.dumps(info, indent=1, default=str))


def close_pose(state, manifest_poses):
    for node, f in state["files"].items():
        f.write(state["comp"][node].flush())
        f.close()
    with open(os.path.join(state["dir"], "frames.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
        w.writerows(state["rows"])
    hands = state["hands"]
    hand = "both" if hands == {0, 1} else "left" if hands == {0} else "right" if hands == {1} else "none"
    manifest_poses.append(dict(
        id=state["id"], instruction="UmeTrack user_19 recording_00 segment", hand=hand, palm="unknown",
        fingers="unknown", extra={}, frames={"scene": state["count"], "dark": state["count"]},
        total_frames=2 * state["count"], start_timestamp_ns=state["first"], end_timestamp_ns=state["last"]))
    state["files"] = {}


if __name__ == "__main__":
    main()
