import json
import os

import numpy as np
import finger_codec_compare as fcc


def row(frame, shift, tier="keep"):
    base = np.tile([100.0, 100.0], (21, 1))
    return dict(session="S", take="t", node=0, track="1", frame=frame, s=200.0, tier=tier,
                wilor=(base + [shift, 0]).tolist(), rtm=base.tolist())


def write(d, rows):
    os.makedirs(os.path.join(d, "S"))
    with open(os.path.join(d, "S", "t.jsonl"), "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def test_compare(tmp_path):
    write(str(tmp_path / "a"), [row(0, 0), row(3, 0), row(6, 0, "weak")])
    write(str(tmp_path / "b"), [row(0, 2), row(3, 4, "drop"), row(9, 0)])
    res = fcc.compare(fcc.load(str(tmp_path / "a")), fcc.load(str(tmp_path / "b")))
    assert res["matched"] == 2
    assert abs(res["shift_all_points"]["wilor"]["mean"] - 0.015) < 1e-9   # 2/200 and 4/200
    assert res["shift_all_points"]["rtm"]["mean"] == 0
    assert res["tier_changed"] == 0.5 and res["keep_still_keep"] == 0.5 and res["keep_became_drop"] == 0.5


def test_by_session(tmp_path, capsys):
    write(str(tmp_path / "a"), [row(0, 0)])
    write(str(tmp_path / "b"), [row(0, 2)])
    assert fcc.main([str(tmp_path / "a"), str(tmp_path / "b"), "--by-session"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["by_session"]["S"]["matched"] == 1
