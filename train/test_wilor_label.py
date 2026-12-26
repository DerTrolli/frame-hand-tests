import json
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


class FakeTV:
    SKIP_TAKES = {"20261219_143536_A_p1_livingroom_g10_sweep": ("both_sweep_beyond_1",)}
    WINDOW = {}

    @staticmethod
    def tv_blobs(gray, window=None):
        return [(0, 50, 60, 90)]

    @staticmethod
    def box_on_tv(gray, box, blobs, sat=235, frac=1.0):
        cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        return "blob" if any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in blobs) else None


def test_keep_rules():
    d = dict(box=[0, 0, 100, 100], score=0.9)
    r = dict(node=9, frame=0, role="slam_left")
    k = wl.make_keep("20261217_x", "t", exclude={"20261217_x": {"t": [[2.0, 4.0]]}})
    assert k(r, d, 1.0, None) and not k(r, d, 3.0, None) and k(r, d, 4.5, None)
    lr = "20261219_142007_A_p1_livingroom_g1_sweep"
    img = np.zeros((100, 100), np.uint8)
    k = wl.make_keep(lr, "t", tv=FakeTV)
    assert not k(r, dict(box=[10, 55, 30, 85]), 0, img)      # centred on the TV blob
    assert k(r, dict(box=[70, 0, 90, 20]), 0, img)
    assert wl.make_keep("20261217_x", "t", tv=FakeTV)(r, dict(box=[10, 55, 30, 85]), 0, img)  # other rooms: no TV rule
    assert not wl.make_keep("20261219_143536_A_p1_livingroom_g10_sweep", "both_sweep_beyond_1", tv=FakeTV)(r, d, 0, img)  # whole take skipped
    assert wl.make_keep("20261219_143536_A_p1_livingroom_g10_sweep", "other", tv=FakeTV)(r, dict(box=[70, 0, 90, 20]), 0, img)


def test_box_scale():
    assert wl.box_scale("20261219_145102_A_p1_livingroom_g3_sweep", "cross_right_first_2") == 1.6
    assert wl.box_scale("20261219_145102_A_p1_livingroom_g3_sweep", "cross_right_first_1") == 1.0
    assert wl.box_scale("20261217_x", "cross_right_first_2") == 1.0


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

    def fake(root, s, t, bf, wilor, rtm, out, per_take, touch=lambda: None, keep=None, scale=1.0, skip_dir=None):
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


def test_done_keys(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text(json.dumps(dict(node=9, track=0, frame=5)) + "\n\n" + json.dumps(dict(node="13", track="1", frame=7)) + "\n")
    assert wl.done_keys(str(p)) == {("9", "0", 5), ("13", "1", 7)}
    assert wl.done_keys(str(tmp_path / "none.jsonl")) == set()


def _oserr(n=112):
    return OSError(n, "Host is down")


def test_retry_transient_only():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise _oserr()
        return "ok"
    waits = []
    assert wl.retry(flaky, sleep=waits.append, log=lambda *_: None) == "ok" and waits == [2.0, 4.0]
    import pytest
    with pytest.raises(FileNotFoundError):
        wl.retry(lambda: (_ for _ in ()).throw(FileNotFoundError(2, "no")), sleep=waits.append, log=lambda *_: None)  # not retried
    with pytest.raises(OSError):
        wl.retry(lambda: (_ for _ in ()).throw(_oserr()), tries=3, sleep=lambda s: None, log=lambda *_: None)


def test_work_survives_nas_errors_and_writes_heartbeat(tmp_path, monkeypatch):
    q = [("S", f"t{i}", f"/b/S/t{i}.jsonl") for i in range(3)]
    boom = {"t1": 2}   # t1 fails twice with 'Host is down', then works

    def fake(root, s, t, bf, wilor, rtm, out, per_take, touch=lambda: None, keep=None, scale=1.0, skip_dir=None):
        touch()
        if boom.get(t, 0) > 0:
            boom[t] -= 1
            raise _oserr()
        os.makedirs(os.path.join(out, s), exist_ok=True)
        open(os.path.join(out, s, t + ".jsonl"), "w").write("{}\n")
        return 1
    monkeypatch.setattr(wl, "label_take", fake)
    c = wl.Claims(str(tmp_path / "c"))
    logs = []
    n = wl.work("r", q, str(tmp_path / "o"), c, None, None, 5, log=logs.append, sleep=lambda s: None)
    assert n == 3 and all(c.done("S", f"t{i}") for i in range(3))    # nobody died, t1 came back in a later pass
    assert not os.path.exists(c.path("S", "t1", "claim"))             # failed attempts released their claim
    rep = wl.status(str(tmp_path / "c"))
    assert len(rep) == 1 and "finished" in rep[0] and "done 3" in rep[0]


def test_status_flags_dead_worker(tmp_path):
    c = wl.Claims(str(tmp_path))
    c.heartbeat(state="working", take="S/t", done=5, failed=0)
    assert "OK" in wl.status(str(tmp_path))[0]
    assert "DEAD?" in wl.status(str(tmp_path), now=time.time() + 1000)[0]


def test_work_gives_up_after_max_failures(tmp_path, monkeypatch):
    def always(*a, **k):
        raise _oserr()
    monkeypatch.setattr(wl, "label_take", always)
    c = wl.Claims(str(tmp_path / "c"))
    logs = []
    n = wl.work("r", [("S", "t0", "/b")], str(tmp_path / "o"), c, None, None, 5, log=logs.append, sleep=lambda s: None, max_failures=2, passes=3)
    assert n == 0 and any("gave up" in l for l in logs) and not c.done("S", "t0")
