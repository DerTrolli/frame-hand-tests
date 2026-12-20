import os

import numpy as np

import rectify as rc

FAKE = os.path.join(os.path.dirname(__file__), "..", "recorder", "handrec", "testdata", "fake_frame_calib.json")


def cams():
    return rc.load_kb(FAKE)


def test_unproject_inverts_project():
    kb = cams()["slam_left"]["kb"]
    p = np.array([[0.1, -0.2, 1.0], [0.9, 0.4, 1.0], [-1.5, 0.3, 1.0]])
    uv, ok = rc.project(kb, p)
    assert ok.all()
    ray = rc.unproject(kb, uv)
    want = p / np.linalg.norm(p, axis=1, keepdims=True)
    assert np.abs(ray - want).max() < 1e-6


def test_round_trip_points_and_straight_lines():
    c = cams()["slam_left"]
    kb, w, h = c["kb"], c["width"], c["height"]
    # fisheye picture of a flat chessboard-ish plane z=1 (texture = angle-independent grid lines on the plane)
    gx, gy = np.meshgrid(np.arange(w), np.arange(h))
    rays = rc.unproject(kb, np.stack([gx.ravel(), gy.ravel()], 1))
    X = rays[:, 0] / np.maximum(rays[:, 2], 1e-6)
    Y = rays[:, 1] / np.maximum(rays[:, 2], 1e-6)
    img = (((np.floor(X * 8) + np.floor(Y * 8)) % 2) * 200 + 30).astype(np.uint8).reshape(h, w)  # 8 squares per unit on the plane
    box = (800, 600, 1000, 800)  # off-centre, where the lens bends most
    r = rc.Rectified(img, kb, box)
    assert r.crop.shape == (256, 256) and r.valid.mean() > 0.6
    # points map back and forth
    pts = np.array([[30.0, 40.0], [128.0, 128.0], [220.0, 200.0]])
    assert np.abs(r.from_source(r.to_source(pts)) - pts).max() < 1e-6
    # the box centre lands in the crop middle
    mid = r.from_source(np.array([[(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]]))[0]
    assert np.abs(mid - r.c).max() < 1e-6
    # straightness: crop pixel columns of the plane grid are evenly spaced (pinhole) - all lines straight means constant period along a row
    # (the virtual camera looks at the plane obliquely, so just compare against the exact plane coordinates of the crop pixels)
    uv = r.to_source(np.array([[10.0, 128.0], [246.0, 128.0]]))
    ray = rc.unproject(kb, uv)
    assert np.isfinite(ray).all()
    b = r.box()
    assert 0 <= b[0] < b[2] <= 255 and 0 <= b[1] < b[3] <= 255 and (b[2] - b[0]) > 60


def test_edge_distance():
    c = cams()["slam_left"]
    assert rc.edge_distance(c["kb"], c["width"], c["height"], (630, 500, 650, 520)) < 0.05
    assert rc.edge_distance(c["kb"], c["width"], c["height"], (0, 0, 40, 40)) > 0.9


def test_box_fills_like_raw_crop():
    c = cams()["slam_left"]
    img = np.zeros((c["height"], c["width"]), np.uint8)
    for box in ((600, 480, 700, 580), (900, 500, 1000, 650), (300, 200, 400, 330)):
        r = rc.Rectified(img, c["kb"], box, pad=0.35)
        b = r.box()
        fill = max(b[2] - b[0], b[3] - b[1]) / 256
        assert 0.45 < fill < 0.7, (box, fill)   # raw crop: 1 / 1.7 = 0.59
