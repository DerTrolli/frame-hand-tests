import numpy as np
import finger_probe as fp


class Fake:
    def __init__(self, name, dx=0.0, miss=()):
        self.name, self.dx, self.miss, self.n = name, dx, set(miss), 0

    def __call__(self, crop):
        self.n += 1
        if self.n in self.miss:
            return None, 0.0
        base = np.stack([np.linspace(20, 200, 21), np.linspace(30, 220, 21)], 1).astype(np.float32)
        return base + self.dx, 0.9


def items(n=5):
    return [("t", i, np.zeros((fp.CROP, fp.CROP), np.uint8)) for i in range(n)]


def test_metrics():
    m, _ = fp.run([Fake("a"), Fake("b", dx=2.56, miss=(2,))], items())
    assert m["a"]["found"] == 1.0 and m["b"]["found"] == 0.8
    assert m["a"]["jitter"] == 0.0 and m["a"]["bone_spread"] == 0.0
    assert abs(m["agree_a_b"]["mean_dist"] - np.hypot(2.56, 2.56) / fp.CROP) < 1e-4 and m["agree_a_b"]["both"] == 4


def test_crop_edges():
    img = np.full((100, 120), 200, np.uint8)
    c, (x0, y0, s) = fp.square_crop(img, (0, 0, 40, 30))
    assert c.shape == (fp.CROP, fp.CROP) and s > 40 and x0 == 0 and y0 == 0 and c.max() == 200 and c[0, 0] == 200  # shifted inside, no pad
    c2, (x1, y1, s2) = fp.square_crop(img, (0, 0, 40, 30), shift=False)
    assert x1 < 0 and c2[0, 0] == 0  # old behaviour: black pad
    c3, (x2, y2, s3) = fp.square_crop(img, (100, 60, 118, 98))
    assert x2 + s3 <= 120 and y2 + s3 <= 100 and c3.min() == 200


def test_all_takes_skips_rejected(tmp_path):
    d = tmp_path / "S"
    d.mkdir()
    for n in ("both_palms.jsonl", "rejected_l_palm_take1.jsonl", "r_back.jsonl", "notes.txt"):
        (d / n).write_text("")
    assert fp.all_takes(str(tmp_path), "S") == ["both_palms", "r_back"]


def test_take_dir_day_level(tmp_path):
    (tmp_path / "2026-12-17_lightD" / "S" / "t").mkdir(parents=True)
    (tmp_path / "flat" / "t").mkdir(parents=True)
    assert fp.take_dir(str(tmp_path), "S", "t").endswith("2026-12-17_lightD/S/t")
    assert fp.take_dir(str(tmp_path), "flat", "t").endswith("flat/t")
    import pytest
    with pytest.raises(FileNotFoundError):
        fp.take_dir(str(tmp_path), "nope", "t")
