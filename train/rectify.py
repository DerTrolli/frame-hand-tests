#!/usr/bin/env python3
"""Straighten (undistort) a crop around one hand from the Frame's Kannala-Brandt (KB4) fisheye picture.

A virtual pinhole camera, sharing the real camera's centre, is aimed at the hand box centre and given a field of view that just holds the
box plus padding; its picture is sampled from the fisheye picture. Same idea as UmeTrack's per-hand crops
(UmeFrame src/backends/umetrack/ume_geometry.cpp warp_crop, called from umetrack_backend.cpp:639), but 256 px and wider. Points found in the
straight crop map back to PICTURE pixels with `Rectified.to_source` (the same KB4 projection as src/common/camera_model.h).

Calibration: the session's xrservice.json (cameras[].intrinsics kb: fx fy cx cy k1..k4; camera name = the box files' "role", e.g. slam_left).
Factory data: never commit a real one (tests use recorder/handrec/testdata/fake_frame_calib.json)."""
import json
import math

import numpy as np


def load_kb(xrservice_json):
    """{camera name: dict(width, height, kb=(fx, fy, cx, cy, k1, k2, k3, k4))}."""
    with open(xrservice_json) as f:
        root = json.load(f)
    out = {}
    for i, c in enumerate(root.get("cameras") or []):
        kb = next((k for k in c.get("intrinsics") or () if k.get("cameraModel") == "kb"), None)
        if kb:
            out[c.get("sourceCamera") or f"cam{i}"] = dict(width=int(c["width"]), height=int(c["height"]),
                                                          kb=tuple(float(kb[k]) for k in ("fx", "fy", "cx", "cy", "k1", "k2", "k3", "k4")))
    return out


def project(kb, p):
    """KB4 projection of camera-frame points p (N,3) -> pixels (N,2) and a validity mask (angle < 1.75 rad and in front of the rim)."""
    fx, fy, cx, cy, k1, k2, k3, k4 = kb
    p = np.asarray(p, np.float64)
    x, y, z = p[:, 0], p[:, 1], p[:, 2]
    r = np.hypot(x, y)
    th = np.arctan2(r, z)
    t2 = th * th
    d = th * (1 + t2 * (k1 + t2 * (k2 + t2 * (k3 + t2 * k4))))
    s = np.where(r > 1e-12, d / np.maximum(r, 1e-12), 1.0 / np.maximum(z, 1e-12))
    return np.stack([fx * x * s + cx, fy * y * s + cy], 1), th < 1.75


def unproject(kb, uv):
    """Pixels (N,2) -> unit rays (N,3) (Newton on theta, as camera_model.h)."""
    fx, fy, cx, cy, k1, k2, k3, k4 = kb
    uv = np.asarray(uv, np.float64)
    mx, my = (uv[:, 0] - cx) / fx, (uv[:, 1] - cy) / fy
    rd = np.hypot(mx, my)
    th = rd.copy()
    for _ in range(12):
        t2 = th * th
        f = th * (1 + t2 * (k1 + t2 * (k2 + t2 * (k3 + t2 * k4)))) - rd
        df = 1 + t2 * (3 * k1 + t2 * (5 * k2 + t2 * (7 * k3 + t2 * 9 * k4)))
        th = th - f / np.where(np.abs(df) < 1e-12, 1e-12, df)
    s = np.where(rd > 1e-12, np.sin(th) / np.maximum(rd, 1e-12), 0.0)
    return np.stack([mx * s, my * s, np.cos(th)], 1)


def look_at(d):
    """Rotation columns (right, down, forward) with forward = d and 'down' as close to the picture's down as possible."""
    f = d / np.linalg.norm(d)
    down = np.array([0.0, 1.0, 0.0])
    if abs(f @ down) > 0.98:
        down = np.array([0.0, 0.0, 1.0]) if abs(f[2]) < 0.98 else np.array([1.0, 0.0, 0.0])
    right = np.cross(down, f)
    right /= np.linalg.norm(right)
    down = np.cross(f, right)
    return np.stack([right, down, f], 1)


class Rectified:
    """Straight crop of `img` (grey, KB4 camera `kb`) around `box` (x0, y0, x1, y1 in picture pixels)."""

    def __init__(self, img, kb, box, size=256, pad=0.35, max_half_fov=1.2):
        h, w = img.shape
        bx = np.array([[box[0], box[1]], [box[2], box[1]], [box[0], box[3]], [box[2], box[3]],
                       [(box[0] + box[2]) / 2, box[1]], [(box[0] + box[2]) / 2, box[3]], [box[0], (box[1] + box[3]) / 2], [box[2], (box[1] + box[3]) / 2]])
        c = unproject(kb, [[(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]])[0]
        self.kb, self.size, self.R = kb, size, look_at(c)
        rays = unproject(kb, bx) @ self.R                      # box points in the virtual camera
        t = float(np.max(np.abs(rays[:, :2] / np.maximum(rays[:, 2:3], 1e-6))))   # widest box extent in pinhole units (tan)
        # the box fills 1 / (1 + 2 pad) of the crop width, exactly like the raw crop (the earlier corner-angle rule made hands ~30% smaller)
        half = min(max_half_fov, math.atan(t * (1 + 2 * pad)))
        self.f = (size / 2) / math.tan(max(half, 0.05))
        self.c = (size - 1) / 2.0
        u, v = np.meshgrid(np.arange(size), np.arange(size))
        pr = np.stack([(u.ravel() - self.c) / self.f, (v.ravel() - self.c) / self.f, np.ones(u.size)], 1) @ self.R.T
        uv, ok = project(kb, pr)
        ok = ok & (uv[:, 0] >= 0) & (uv[:, 1] >= 0) & (uv[:, 0] <= w - 1) & (uv[:, 1] <= h - 1)   # outside the picture = black, like the raw crop's pad
        self.valid = ok.reshape(size, size)
        self.mapx = uv[:, 0].reshape(size, size).astype(np.float32)
        self.mapy = uv[:, 1].reshape(size, size).astype(np.float32)
        import cv2
        self.crop = cv2.remap(img, self.mapx, self.mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        self.crop[~self.valid] = 0
        self.box_in_crop = self.from_source(np.array([[box[0], box[1]], [box[2], box[1]], [box[0], box[3]], [box[2], box[3]],
                                                      [(box[0] + box[2]) / 2, box[1]], [(box[0] + box[2]) / 2, box[3]],
                                                      [box[0], (box[1] + box[3]) / 2], [box[2], (box[1] + box[3]) / 2]]))
        self.width, self.height = w, h

    def to_source(self, pts):
        """Crop points (N,2) -> picture pixels (N,2) (exact KB4 projection of the crop ray)."""
        pts = np.asarray(pts, np.float64)
        r = np.stack([(pts[:, 0] - self.c) / self.f, (pts[:, 1] - self.c) / self.f, np.ones(len(pts))], 1) @ self.R.T
        return project(self.kb, r)[0]

    def from_source(self, uv):
        """Picture pixels (N,2) -> crop points (N,2)."""
        r = unproject(self.kb, uv) @ self.R
        return np.stack([r[:, 0] / r[:, 2] * self.f + self.c, r[:, 1] / r[:, 2] * self.f + self.c], 1)

    def box(self):
        """Hand box in crop pixels (x0, y0, x1, y1), clipped to the crop."""
        p = self.box_in_crop
        return [float(max(0, p[:, 0].min())), float(max(0, p[:, 1].min())), float(min(self.size - 1, p[:, 0].max())), float(min(self.size - 1, p[:, 1].max()))]


def edge_distance(kb, width, height, box):
    """Distance of the box centre from the picture's optical centre as a share of the largest centre-to-corner distance (0 = middle, 1 = corner)."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    far = max(math.hypot(x - kb[2], y - kb[3]) for x in (0, width) for y in (0, height))
    return math.hypot(cx - kb[2], cy - kb[3]) / far
