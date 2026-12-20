import json
import os
import time
import numpy as np
import wilor_label as wl
import finger_probe as fp


def test_tier():
    assert [wl.tier(x) for x in (0.01, 0.03, 0.09)] == ["keep", "weak", "drop"]


def test_claims(tmp_path):
    c = wl.Claims(str(tmp_path), stale=1)
    assert c.claim("s", "t") and not c.claim("s", "t")
    p = c.path("s", "t", "claim")
    os.utime(p, (time.time() - 5, time.time() - 5))
    assert c.claim("s", "t")  # stale claim taken over
    c.finish("s", "t")
    assert c.done("s", "t") and not os.path.exists(p)


def test_queue_skips_rejected(tmp_path):
    for s in ("A", "B"):
        d = tmp_path / "b1" / s
        d.mkdir(parents=True)
        for n in ("x.jsonl", "rejected_y.jsonl"):
            (d / n).write_text("")
    d2 = tmp_path / "b2" / "A"
    d2.mkdir(parents=True)
    (d2 / "z.jsonl").write_text("")
    q = wl.queue([str(tmp_path / "b1"), str(tmp_path / "b2")])
    assert [(s, t) for s, t, _ in q] == [("A", "x"), ("B", "x")]  # first dir wins per session


def test_work_resume_and_two_workers(tmp_path, monkeypatch):
    q = [("S", f"t{i}", f"/b/S/t{i}.jsonl") for i in range(4)]
    calls = []

    def fake(root, s, t, bf, wilor, rtm, out, per_take, touch=lambda: None):
        calls.append(t)
        os.makedirs(os.path.join(out, s), exist_ok=True)
        open(os.path.join(out, s, t + ".jsonl"), "w").write("{}\n")
        return 1
    monkeypatch.setattr(wl, "label_take", fake)
    c = wl.Claims(str(tmp_path / "c"))
    out = str(tmp_path / "o")
    assert wl.work("r", q, out, c, None, None, 5, max_takes=2, log=lambda *_: None) == 2     # PC share, then killed
    assert wl.work("r", list(reversed(q)), out, c, None, None, 5, log=lambda *_: None) == 2  # laptop does the rest
    assert sorted(calls) == ["t0", "t1", "t2", "t3"]  # nothing twice, nothing missed
