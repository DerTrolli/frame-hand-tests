import numpy as np

import rectify as rc
import rectify_probe as rp
from test_rectify import cams


class FakeRtm:
    name = "rtmpose"

    def __call__(self, crop):
        return np.stack([np.linspace(40, 200, 21), np.linspace(40, 210, 21)], 1), 0.9


class FakeWilor:
    def __call__(self, crop, g, ref=None):
        return ref + 1.0, 1.0, 1, False

    def joints(self, img, box, right):
        return np.stack([np.linspace(40, 200, 21), np.linspace(40, 210, 21)], 1) + 2.0


def test_compare_and_summarize():
    c = cams()["slam_left"]
    img = np.random.default_rng(0).integers(0, 255, (c["height"], c["width"]), dtype=np.uint8)
    g = dict(img=img, box=[600.0, 480.0, 700.0, 580.0], x0=560, y0=440, s=180, side="right")
    r = rp.compare_item(np.zeros((256, 256), np.uint8), g, c, FakeRtm(), FakeWilor())
    for k in ("wilor_raw", "rtm_raw", "wilor_rect", "rtm_rect"):
        assert r[k].shape == (21, 2) and np.isfinite(r[k]).all()
    assert r["edge"] < 0.35 and r["box"] == 100.0
    s = rp.summarize([r, dict(r, edge=0.7)])
    assert s["all"]["n"] == 2 and s["centre"]["n"] == 1 and s["edge"]["n"] == 1 and s["all"]["agree_raw"] >= 0
