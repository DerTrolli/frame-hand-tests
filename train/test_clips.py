import clips


def test_windows():
    w = clips.windows(list(range(0, 40)), n=6, step=3)
    assert w[0] == [0, 3, 6, 9, 12, 15] and w[1][0] == 18 and all(len(x) == 6 for x in w)
    assert clips.windows(list(range(10)), n=6, step=3) == []


def test_crop_inside_picture():
    X, Y, s = clips.crop_box([(0, 0, 50, 40), (10, 5, 60, 50)], 640, 480)
    assert X >= 0 and Y >= 0 and X + s <= 640 and Y + s <= 480 and s >= 64
    X, Y, s = clips.crop_box([(600, 440, 640, 480)], 640, 480)
    assert X + s <= 640 and Y + s <= 480


def test_raw_fallback(tmp_path):
    import json
    p = tmp_path / "t.jsonl"
    with open(p, "w") as f:
        for i in range(8):
            f.write(json.dumps(dict(node=1, role="slam_left", frame=i, width=640, height=480, boxes=[],
                                    raw=[[100 + i, 100, 200 + i, 200, 0.6], [5, 5, 20, 20, 0.05]])) + "\n")
    tr = clips.tracks_of(str(p))
    assert len(tr) == 1 and len(next(iter(tr.values()))) == 8
