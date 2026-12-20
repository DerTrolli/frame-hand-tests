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


def test_keep_rules():
    d = dict(box=[0, 0, 100, 100], score=0.9)
    r = dict(width=1000, height=800)
    k = wl.make_keep("20261217_x", "t", exclude={"20261217_x": {"t": [[2.0, 4.0]]}})
    assert k(r, d, 1.0) and not k(r, d, 3.0) and k(r, d, 4.5)
    tv = (0.0, 0.5, 0.6, 1.0)
    lr = "20261219_142007_A_p1_livingroom_g1_sweep"
    k = wl.make_keep(lr, "t", tv_region=tv)
    assert k(r, dict(box=[700, 0, 800, 100], score=0.9), 0)                 # far from the TV
    assert not k(r, dict(box=[100, 500, 300, 700], score=0.9), 0)           # inside the TV area
    assert not k(r, dict(box=[590, 380, 690, 480], score=0.2), 0)           # grazes it, weak score
    assert k(r, dict(box=[590, 380, 690, 480], score=0.9), 0)               # grazes it, strong: kept
    assert wl.make_keep("20261217_x", "t", tv_region=tv)(r, dict(box=[100, 500, 300, 700], score=0.9), 0)  # other rooms: no TV rule


def test_queue_bench_and_tv(tmp_path):
    for s in ("20261215_a_bench1_x", "20261219_1_A_p1_livingroom_g1", "20261217_ok"):
        d = tmp_path / s
        d.mkdir()
        (d / "t.jsonl").write_text("")
    assert [s for s, _, _ in wl.queue([str(tmp_path)])] == ["20261217_ok"]
    assert [s for s, _, _ in wl.queue([str(tmp_path)], tv_ok=True)] == ["20261217_ok", "20261219_1_A_p1_livingroom_g1"]


def test_collect_keep_filters_spans(tmp_path):
    import cv2
    root, boxes = tmp_path / "shots", tmp_path / "boxes"
    td = root / "S" / "t"
    td.mkdir(parents=True)
    (boxes / "S").mkdir(parents=True)
    w = h = 64
    (td / "frames.csv").write_text("node,seq,timestamp_ns,width,height,file_offset\n" + "\n".join(f"9,{i},{i * 10**9},{w},{h},{i * w * h}" for i in range(6)) + "\n")
    (td / "cam9.raw").write_bytes(bytes(w * h * 6))
    with open(boxes / "S" / "t.jsonl", "w") as f:
        for i in range(6):
            f.write(json.dumps(dict(node=9, role="slam_left", frame=i, seq=i, timestamp_ns=i * 10**9, width=w, height=h,
                                    boxes=[dict(box=[10, 10, 40, 40], score=0.9, role="hand", track=0, side="left")])) + "\n")
    keep = wl.make_keep("S", "t", exclude={"S": {"t": [[1.5, 3.5]]}})
    items = fp.collect(str(root), str(boxes), "S", ["t"], 10, geom=True, keep=keep)
    assert sorted(i[1] for i in items) == [0, 1, 4, 5]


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

    def fake(root, s, t, bf, wilor, rtm, out, per_take, touch=lambda: None, keep=None):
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
