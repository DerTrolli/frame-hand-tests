import json
import numpy as np
import finger_picker as pk


def make_run(d, n=40):
    rng = np.random.default_rng(0)
    base = np.stack([np.linspace(20, 200, 21), np.linspace(30, 220, 21)], 1).astype(np.float32)
    shift = np.linspace(0, 30, n)[:, None, None]
    np.savez(d / "points.npz", crops=rng.integers(0, 255, (n, 256, 256), dtype=np.uint8), tid=np.array(["t"] * n), frame=np.arange(n),
             pts_wilor=np.repeat(base[None], n, 0), pts_rtmpose=base[None] + shift)


def test_build_and_score(tmp_path):
    r = tmp_path / "run1"
    r.mkdir()
    make_run(r)
    out = tmp_path / "page"
    pk.main(["build", str(out), str(r), "--n", "12"])
    key = json.load(open(out / "key.json"))
    assert 6 <= len(key) <= 12 and (out / "img" / "000_a.jpg").exists() and (out / "index.html").exists()
    assert {k["tier"] for k in key} == {"low", "mid", "high"}
    # answer: always prefer wilor
    ans = {str(k["n"]): ("1" if k["A"] == "wilor" else "2") for k in key}
    json.dump(ans, open(tmp_path / "a.json", "w"))
    pk.main(["score", str(out / "key.json"), str(tmp_path / "a.json")])


def test_batch_names_in_page(tmp_path):
    r = tmp_path / "run1"
    r.mkdir()
    make_run(r)
    out = tmp_path / "page3"
    pk.main(["build", str(out), str(r), "--n", "6"])
    html = (out / "index.html").read_text()
    assert "KEY='fa_'+'page3'" in html and "answers_page3.json" in html and "__BATCH__" not in html and "'fa')" not in html
