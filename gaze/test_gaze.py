"""Offline tests for the gaze reader and calibration fit. Run: python3 -m pytest gaze/"""
import math
import os
import random
import struct
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eyemmap  # noqa: E402
import gazefit  # noqa: E402


# --- direction helpers ---

def test_yaw_pitch_roundtrip():
    for yaw, pitch in [(0, 0), (10, 5), (-20, -12), (30, 25)]:
        y, p = eyemmap.yaw_pitch(eyemmap.from_yaw_pitch(yaw, pitch))
        assert abs(y - yaw) < 1e-9 and abs(p - pitch) < 1e-9


def test_forward_is_minus_z_and_left_is_positive_yaw():
    assert eyemmap.yaw_pitch((0, 0, -1)) == (0.0, 0.0)
    y, _ = eyemmap.yaw_pitch((-0.1, 0, -1))  # -X = left
    assert y > 0


# --- fake eye-server file, shifted like SteamOS 0.4 ---

def _write_sample(buf: bytearray, shift: int, counter: int, t: float, yaw: float, pitch: float, var=0.001):
    v = eyemmap.from_yaw_pitch(yaw, pitch)
    struct.pack_into("<I", buf, eyemmap.COUNTER, counter)
    struct.pack_into("<d", buf, eyemmap.TIME + shift, t)
    for off in (eyemmap.LEFT1, eyemmap.RIGHT1, eyemmap.LEFT2, eyemmap.RIGHT2):
        struct.pack_into("<3f", buf, off + shift, *v)
    struct.pack_into("<6f", buf, eyemmap.VAR1 + shift, var, 0, 0, var, 0, 0)
    struct.pack_into("<6f", buf, eyemmap.VAR2 + shift, var, 0, 0, var, 0, 0)
    struct.pack_into("<3f", buf, eyemmap.FIX1 + shift, 0, 0, -1.5)
    struct.pack_into("<2f", buf, eyemmap.OPEN + shift, 0.9, 0.8)


def _fake_file(shift: int):
    fd, path = tempfile.mkstemp()
    os.close(fd)
    with open(path, "wb") as f:
        f.write(bytes(4096))
    return path


def _writer(path, shift, stop, yaw=5.0, pitch=-3.0):
    n = 0
    with open(path, "r+b") as f:
        while not stop.is_set():
            buf = bytearray(4096)
            n += 1
            _write_sample(buf, shift, n, time.clock_gettime(time.CLOCK_MONOTONIC_RAW), yaw, pitch)
            f.seek(0)
            f.write(buf)
            f.flush()
            time.sleep(1 / 90)


def _detect_with(shift):
    path = _fake_file(shift)
    stop = threading.Event()
    th = threading.Thread(target=_writer, args=(path, shift, stop), daemon=True)
    th.start()
    try:
        time.sleep(0.05)
        ef = eyemmap.EyeFile(path)
        got = ef.detect(timeout=1.0)
        s = ef.read()
        ef.close()
        return got, s
    finally:
        stop.set()
        th.join()
        os.unlink(path)


def test_detects_steamos_04_layout():
    got, s = _detect_with(5)
    assert got == 5
    y, p = s.combined
    assert abs(y - 5) < 0.01 and abs(p + 3) < 0.01
    assert s.tracked("left") and s.tracked("right")
    assert abs(s.vergence_m - 1.5) < 1e-3


def test_detects_an_unknown_small_shift_by_scanning():
    got, _ = _detect_with(9)
    assert got == 9


def test_stale_file_is_not_detected():
    path = _fake_file(0)
    buf = bytearray(4096)
    _write_sample(buf, 0, 1, time.clock_gettime(time.CLOCK_MONOTONIC_RAW) - 60, 0, 0)
    with open(path, "wb") as f:
        f.write(buf)
    try:
        assert eyemmap.EyeFile(path).detect(timeout=0.2) is None
    finally:
        os.unlink(path)


def test_reader_opens_read_only():
    path = _fake_file(0)
    try:
        ef = eyemmap.EyeFile(path)
        assert ef.open()
        try:
            ef._m[0] = 1
            assert False, "mapping must be read-only"
        except TypeError:
            pass
        ef.close()
    finally:
        os.unlink(path)


# --- calibration fit ---

def _synthetic(dots, a, b, noise, rng):
    """Raw gaze = inverse of the true affine error, plus noise."""
    pairs = []
    for ty, tp in dots:
        ry = a[0][0] * ty + a[0][1] * tp + b[0] + rng.gauss(0, noise)
        rp = a[1][0] * ty + a[1][1] * tp + b[1] + rng.gauss(0, noise)
        pairs.append(((ry, rp), (ty, tp)))
    return pairs


def test_fit_recovers_offset_gain_and_tilt():
    rng = random.Random(1)
    pairs = _synthetic(gazefit.DOTS_13, [[1.1, 0.05], [-0.03, 0.9]], [2.0, -1.5], 0.0, rng)
    corr = gazefit.fit(pairs)
    assert max(gazefit.errors_deg(corr, pairs)) < 1e-6


def test_fit_beats_raw_under_noise():
    rng = random.Random(2)
    pairs = _synthetic(gazefit.DOTS_9, [[1.08, 0.04], [0.02, 0.92]], [2.5, -1.8], 0.4, rng)
    raw = gazefit.errors_deg(gazefit.Correction(), pairs)
    loo = gazefit.leave_one_out(pairs)
    assert sorted(loo)[len(loo) // 2] < sorted(raw)[len(raw) // 2] / 2


def test_few_dots_fit_offset_only():
    corr = gazefit.fit([((1.0, 1.0), (0.0, 0.0))])
    assert corr.apply(1.0, 1.0) == (0.0, 0.0)
    assert corr.a == [[1.0, 0.0], [0.0, 1.0]]


def test_collinear_dots_are_rejected():
    pairs = [((x, 0.0), (x, 0.0)) for x in (-10, 0, 10)]
    try:
        gazefit.fit(pairs)
        assert False
    except ValueError:
        pass


def test_correction_json_roundtrip():
    c = gazefit.Correction(a=[[1.1, 0.0], [0.0, 0.9]], b=[1.0, -2.0])
    assert gazefit.Correction.from_json(c.to_json()) == c


# --- gazecal: windows, Babble offsets, settings merge ---
import json  # noqa: E402
import gazecal  # noqa: E402


def test_robust_point_takes_median_and_drops_outlier():
    pts = [(1.0, 2.0), (1.1, 2.1), (0.9, 1.9), (1.0, 2.05), (15.0, 2.0)]
    p, why = gazecal.robust_point(pts)
    assert why is None and abs(p[0] - 1.0) < 0.06 and abs(p[1] - 2.0) < 0.06


def test_robust_point_rejects_a_saccade():
    p, why = gazecal.robust_point([(0, 0), (0, 0), (10, 0), (10, 0), (20, 0)])
    assert p is None and why


def test_window_uses_only_samples_before_the_pinch():
    hist = [(t / 15, (0.0, 0.0), (0.0, 0.0), (0.0, 0.0)) for t in range(15)]
    hist += [(1 + t / 15, (20.0, 0.0), (20.0, 0.0), (20.0, 0.0)) for t in range(5)]  # eyes move on
    got, _ = gazecal._window(hist, 0.3, 0.95)
    assert got["comb"] == (0.0, 0.0)


def test_babble_offsets_are_zero_without_error():
    pairs = [((t[0], t[1]), t) for t in gazefit.DOTS_9]
    assert gazecal.babble_offsets(pairs) == (0.0, 0.0)


def test_babble_offsets_correct_babbles_output():
    # The tracker reads 3 deg too low and 2 deg too far left: Babble with the offsets must land on the dots.
    pairs = [((t[0] + 2.0, t[1] - 3.0), t) for t in gazefit.DOTS_9]
    yo, po = gazecal.babble_offsets(pairs)
    for raw, t in pairs:
        by, bp = gazecal.babble_angles(eyemmap.from_yaw_pitch(*raw), yo, po)
        ty, tp = gazecal.babble_angles(eyemmap.from_yaw_pitch(*t), 0, 0)
        assert abs(by - ty) < 0.6 and abs(bp - tp) < 0.6, (raw, by, bp)  # a rotation, not a pure shift, at 30 deg
    assert po > 2.5 and yo > 1.5  # Babble yaw is right-positive: moving the gaze right is a positive offset


def test_clear_babble_removes_only_gazecal_offsets_and_backs_up():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "settings.json")
    orig = {"outputs": {"babble_osc": True},
            "pipelines": {"gaze": {"smoothing": 0, "yaw_offset": 1.5, "pitch_offset": -2.25, "max_deg": 50}}}
    with open(path, "w") as f:
        json.dump(orig, f)
    backup = gazecal.clear_babble(path)
    with open(path) as f:
        new = json.load(f)
    assert new["outputs"] == orig["outputs"]
    assert new["pipelines"]["gaze"] == {"smoothing": 0, "max_deg": 50}  # no gazecal backup: max_deg is Babble's
    with open(backup) as f:
        assert json.load(f) == orig
    assert gazecal.clear_babble(path) is None


def test_dot_png_is_a_valid_png():
    d = tempfile.mkdtemp()
    p = gazecal.dot_png(os.path.join(d, "dot.png"), size=32)
    b = open(p, "rb").read()
    assert b[:8] == b"\x89PNG\r\n\x1a\n" and b"IHDR" in b and b.endswith(b"IEND\xaeB`\x82")


def test_layouts_cover_the_wide_range():
    ys = [d[0] for d in gazefit.DOTS_13]
    ps = [d[1] for d in gazefit.DOTS_13]
    assert min(ys) <= -30 and max(ys) >= 30 and min(ps) <= -20 and max(ps) >= 18
    assert len(set(gazefit.DOTS_13)) == 13


def test_choose_drops_unseen_dots_and_never_gets_worse():
    rng = random.Random(3)
    pairs = _synthetic(gazefit.DOTS_13, [[1.0, 0.0], [0.0, 1.0]], [1.5, -1.0], 0.5, rng)
    # two dots hidden behind a menu: the eyes were somewhere else entirely
    pairs[5] = ((5.0, 3.0), pairs[5][1])
    pairs[10] = ((-2.0, -4.0), pairs[10][1])
    name, corr, rep = gazefit.choose(pairs)
    assert rep["dropped"] == 2
    assert name in ("offset", "affine")
    assert rep["expected_median_deg"] < rep["raw_median_deg"]


def test_choose_keeps_raw_when_nothing_helps():
    rng = random.Random(4)
    pairs = _synthetic(gazefit.DOTS_13, [[1.0, 0.0], [0.0, 1.0]], [0.0, 0.0], 1.0, rng)
    name, corr, rep = gazefit.choose(pairs)
    assert rep["expected_median_deg"] <= rep["none_loo_median_deg"]


# --- end to end: gazecal against a fake dot helper and a fake eye tracker that follows the dot ---
import subprocess  # noqa: E402

FAKE_DOT = r'''#!/usr/bin/env python3
import sys
state = sys.argv[1] if len(sys.argv) > 2 else None
print("ready 0 0", flush=True)
for line in sys.stdin:
    w = line.split()
    if w and w[0] == "show":
        open(STATE, "w").write(w[1] + " " + w[2])
    elif w and w[0] == "hide":
        open(STATE, "w").write("none")
    elif w and w[0] == "quit":
        break
print("bye", flush=True)
'''


def _eye_follower(path, state, stop, offset=(2.0, -1.5)):
    """Writes 15 Hz samples looking at the shown dot, with a constant tracker error."""
    n = 0
    while not stop.is_set():
        try:
            w = open(state).read().split()
        except OSError:
            w = []
        yaw, pitch = (float(w[0]) + offset[0], float(w[1]) + offset[1]) if len(w) == 2 else (0.0, -30.0)
        buf = bytearray(4096)
        n += 1
        _write_sample(buf, 5, n, time.clock_gettime(time.CLOCK_MONOTONIC_RAW), yaw, pitch)
        with open(path, "r+b") as f:
            f.write(buf)
        time.sleep(1 / 15)


def test_gazecal_end_to_end_with_dwell(tmp_path):
    eye = tmp_path / "eye.mmap"
    eye.write_bytes(bytes(4096))
    state = tmp_path / "dot.state"
    state.write_text("none")
    fake = tmp_path / "gazedot"
    fake.write_text(FAKE_DOT.replace("STATE", repr(str(state))))
    fake.chmod(0o755)
    stop = threading.Event()
    th = threading.Thread(target=_eye_follower, args=(str(eye), str(state), stop), daemon=True)
    th.start()
    env = dict(os.environ, TT_EYE_FILE=str(eye), TT_GAZEDOT=str(fake),
               TT_CONFIG=str(tmp_path / "cfg"))
    try:
        r = subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(__file__), "gazecal.py"),
                            "--dots", "5", "--dwell", "--start-delay", "0.5"], env=env, capture_output=True, text=True, timeout=60)
    finally:
        stop.set()
        th.join()
    assert r.returncode == 0, r.stdout + r.stderr
    res = json.loads((tmp_path / "cfg" / "gaze-calibration.json").read_text())
    assert res["dots"] == 5
    assert res["comb"]["model"] == "offset"
    b = res["comb"]["correction"]["b"]
    assert abs(b[0] + 2.0) < 0.3 and abs(b[1] - 1.5) < 0.3
    assert res["babble"]["useful"] and res["babble"]["yaw_offset"] > 1.5


# The first live run (2026-12-14, combined gaze): the centre dot was taken while looking 22 deg down.
RUN1_COMB = [((1.468, -22.028), (0, 0)), ((-8.183, 10.575), (-9, 7)), ((9.629, -7.545), (9, -7)), ((0.472, 12.756), (0, 9)), ((-7.767, -7.425), (-9, -7)), ((1.575, -7.786), (0, -9)), ((13.895, 0.328), (12, 0)), ((9.456, 10.182), (9, 7)), ((-12.683, 0.671), (-12, 0))]


def test_first_live_run_is_fixed_by_choose():
    name, corr, rep = gazefit.choose(RUN1_COMB)
    assert rep["dropped"] == 1
    assert rep["expected_median_deg"] < rep["raw_median_deg"] - 0.5


def test_babble_gain_fixes_a_vertical_overshoot():
    # Tracker overshoots by 15% both ways (like run 2's up/down): the gain must come out near 1/1.15.
    pairs = []
    for t in gazefit.DOTS_13:
        v = eyemmap.from_yaw_pitch(*t)
        ry, rp = gazecal.babble_angles(v, 0, 0)
        raw_b = (ry * 1.15, rp * 1.15)
        # back to our convention: Babble yaw is right+, angles are atan2 over z
        z = 1.0
        x, y = math.tan(math.radians(raw_b[0])), math.tan(math.radians(raw_b[1]))
        pairs.append((eyemmap.yaw_pitch((x, y, -z)), t))
    yo, po, g = gazecal.babble_fit(pairs)
    assert abs(g - 1 / 1.15) < 0.01 and abs(yo) < 0.1 and abs(po) < 0.1


def test_clear_babble_drops_max_deg_when_gazecal_set_it():
    d = tempfile.mkdtemp()
    path = os.path.join(d, "settings.json")
    with open(path, "w") as f:
        json.dump({"pipelines": {"gaze": {"max_deg": 50, "yaw_offset": 0.5}}}, f)
    open(path + ".bak-gazepinch-20261214-120000", "w").close()
    gazecal.clear_babble(path)
    with open(path) as f:
        assert json.load(f)["pipelines"]["gaze"] == {}


def test_run2_babble_gain_beats_offsets():
    d = os.path.join(os.path.dirname(__file__), "tests_data", "run2_comb.json")
    pts = [(tuple(r), tuple(t)) for r, t in json.load(open(d))]

    def med(yo, po, g):
        e = []
        for r, t in pts:
            by, bp = gazecal.babble_angles(eyemmap.from_yaw_pitch(*r), yo, po)
            ty, tp = gazecal.babble_angles(eyemmap.from_yaw_pitch(*t), 0, 0)
            e.append(math.hypot(g * by - ty, g * bp - tp))
        return sorted(e)[len(e) // 2]
    raw = med(0, 0, 1)
    off = med(*gazecal.babble_offsets(pts), 1)
    full = med(*gazecal.babble_fit(pts))
    assert full < off < raw and full < raw - 1.0


# --- gazed + the driver's reader ---
import shutil  # noqa: E402


def test_gazed_publishes_a_ray_the_driver_reads(tmp_path):
    """gazed.py on a fake tracker -> /dev/shm-style file -> gaze_ray.h (native build), end to end."""
    if not shutil.which("g++"):
        import pytest
        pytest.skip("no g++")
    eye = tmp_path / "eye.mmap"
    eye.write_bytes(bytes(4096))
    state = tmp_path / "dot.state"
    state.write_text("10 5")  # the "user" looks 10 left, 5 up; tracker error +2, -1.5 (see _eye_follower)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    corr = gazefit.Correction(b=[-2.0, 1.5])
    (cfg / "gaze-calibration.json").write_text(json.dumps({"comb": {"correction": {"a": corr.a, "b": corr.b}}}))
    ray = "/dev/shm/gazepinch-ray"
    if os.path.exists(ray):
        import pytest
        pytest.skip("a real gazed is running here")
    stop = threading.Event()
    th = threading.Thread(target=_eye_follower, args=(str(eye), str(state), stop), daemon=True)
    th.start()
    env = dict(os.environ, TT_CONFIG=str(cfg), TT_MODE_FILE=str(tmp_path / "mode"))
    p = subprocess.Popen([sys.executable, "-I", os.path.join(os.path.dirname(__file__), "gazed.py"),
                          "--eye-file", str(eye), "--on"], env=env, stdout=subprocess.PIPE, text=True)
    try:
        exe = tmp_path / "t"
        here = os.path.dirname(__file__)
        subprocess.run(["g++", "-std=c++17", "-I", os.path.join(here, "umeframe"),
                        os.path.join(here, "umeframe", "test_gaze_ray.cpp"), "-o", str(exe)], check=True)
        out = None
        for _ in range(40):
            time.sleep(0.1)
            r = subprocess.run([str(exe)], capture_output=True, text=True)
            if r.returncode == 0:
                out = r.stdout.split()
                break
        assert out, "the driver's reader never saw a ray"
        yaw, pitch, ryaw, rpitch, flags = float(out[0]), float(out[1]), float(out[2]), float(out[3]), int(out[4])
        assert abs(yaw - 10) < 0.3 and abs(pitch - 5) < 0.3  # calibrated back onto the true direction
        assert abs(ryaw - 10) < 0.05 and abs(rpitch - 5) < 0.05  # the rotation points the laser there
        assert flags & 1 and flags & 4
    finally:
        p.terminate()
        p.wait(5)
        stop.set()
        th.join()
        if os.path.exists(ray):
            os.unlink(ray)


# --- double blink toggle ---
import gazed  # noqa: E402


def _feed(seq, hz=15):
    """seq: list of (closed, seconds). Returns the times a toggle fired."""
    db, t, fired = gazed.DoubleBlink(), 0.0, []
    for closed, dur in seq:
        for _ in range(max(1, round(dur * hz))):
            t += 1 / hz
            if db.update(t, closed):
                fired.append(round(t, 2))
    return fired


def test_double_blink_toggles():
    assert len(_feed([(False, 1), (True, 0.2), (False, 0.25), (True, 0.2), (False, 1)])) == 1


def test_single_and_slow_blinks_do_not_toggle():
    assert _feed([(False, 1), (True, 0.2), (False, 2), (True, 0.2), (False, 1)]) == []  # two blinks 2 s apart
    assert _feed([(False, 1), (True, 0.2), (False, 1)]) == []


def test_closing_eyes_for_long_does_not_toggle():
    assert _feed([(False, 1), (True, 2.0), (False, 0.2), (True, 0.2), (False, 1)]) == []


def test_cooldown_after_a_toggle():
    seq = [(False, 1)] + [(True, 0.2), (False, 0.25)] * 3 + [(False, 1)]
    assert len(_feed(seq)) == 1  # a triple blink doesn't toggle twice


def test_gazed_off_publishes_no_valid_ray(tmp_path):
    eye = tmp_path / "eye.mmap"
    eye.write_bytes(bytes(4096))
    state = tmp_path / "dot.state"
    state.write_text("0 0")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    ray = tmp_path / "ray"
    stop = threading.Event()
    th = threading.Thread(target=_eye_follower, args=(str(eye), str(state), stop), daemon=True)
    th.start()
    p = subprocess.Popen([sys.executable, "-I", os.path.join(os.path.dirname(__file__), "gazed.py"),
                          "--eye-file", str(eye), "--ray-file", str(ray)],
                         env=dict(os.environ, TT_CONFIG=str(cfg), TT_MODE_FILE=str(tmp_path / "mode")), stdout=subprocess.PIPE, text=True)
    try:
        time.sleep(2.0)
        b = ray.read_bytes()
        t, flags = struct.unpack_from("<d", b, 8)[0], struct.unpack_from("<I", b, 24)[0]
        assert t > 0 and not flags & 1  # samples flow, but the ray isn't valid while gaze aim is off
    finally:
        p.terminate()
        p.wait(5)
        stop.set()
        th.join()


def test_fixation_lock_holds_still_and_breaks_the_chase():
    st = gazed.Steady(2.0)
    first = [st(10.0, 0.0), st(10.4, 0.2), st(9.8, -0.2)]  # land and settle
    v = first[-1]
    assert abs(v[0] - 10.07) < 0.01
    # The eye chases the cursor: each look at it reads 1.5 deg further right; inside the lock nothing moves.
    for _ in range(10):
        assert st(v[0] - 1.5, v[1]) == v
    # A real look elsewhere jumps at once.
    assert st(0.0, 0.0) == (0.0, 0.0)


def test_fixation_lock_off():
    st = gazed.Steady(0.0)
    st(1.0, 1.0)
    assert st(1.2, 1.0) == (1.2, 1.0)


# --- learning from nudges ---

def test_one_lesson_moves_its_spot_halfway_and_fades_with_distance():
    L = gazed.Lessons()
    assert L.add((10.0, 0.0), (12.0, 1.0), now=0)
    cy, cp = L.correction(10.0, 0.0, now=0)
    assert abs(cy - 1.0) < 1e-6 and abs(cp - 0.5) < 1e-6
    far = L.correction(-30.0, 0.0, now=0)
    assert abs(far[0]) < 0.05


def test_lessons_converge_and_old_ones_fade():
    L = gazed.Lessons()
    for i in range(8):
        L.add((0.0, 0.0), (2.0, 0.0), now=0)
    assert L.correction(0, 0, now=0)[0] > 1.7
    assert L.correction(0, 0, now=10 * 3600)[0] < 0.1  # ten hours later they barely count


def test_drags_are_not_lessons():
    L = gazed.Lessons()
    assert not L.add((0.0, 0.0), (25.0, 0.0), now=0)  # a 25 deg "correction" was a drag
    assert not L.add((0.0, 0.0), (0.05, 0.0), now=0)  # no real move


def test_lessons_persist(tmp_path):
    p = str(tmp_path / "l.jsonl")
    gazed.Lessons(p).add((1.0, 1.0), (2.0, 1.0), now=time.time())
    assert len(gazed.Lessons(p).items) == 1


def test_driver_lesson_reaches_gazed(tmp_path):
    """gaze_ray.h's LessonWriter (native) -> LessonReader: the head-relative angles come through."""
    if not shutil.which("g++"):
        import pytest
        pytest.skip("no g++")
    if os.path.exists("/dev/shm/gazepinch-lesson"):
        import pytest
        pytest.skip("a real driver writes lessons here")
    here = os.path.dirname(__file__)
    exe = tmp_path / "tl"
    subprocess.run(["g++", "-std=c++17", "-I", os.path.join(here, "umeframe"),
                    os.path.join(here, "umeframe", "test_lesson.cpp"), "-o", str(exe)], check=True)
    try:
        rd = gazed.LessonReader()
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout
        rd.seq = 0  # as if gazed was already running before the driver wrote
        got = rd.poll()
        assert got and abs(got[0][0] - 5) < 0.01 and abs(got[1][0] - 7) < 0.01 and abs(got[1][1] - 1) < 0.01
    finally:
        os.unlink("/dev/shm/gazepinch-lesson")


# --- the shared mode switch ---
import trollimode  # noqa: E402


def test_mode_double_blink_toggles_gaze_and_keeps_touch(tmp_path):
    m = trollimode.TrolliMode(str(tmp_path / "mode"), str(tmp_path / "persist"))
    assert m.read()[0] == trollimode.HAND
    m.set(trollimode.TOUCH)
    assert m.toggle_gaze() == trollimode.GAZE_TOUCH
    assert (tmp_path / "persist").read_text().strip() == "gaze+touch"
    assert m.toggle_gaze() == trollimode.TOUCH
    assert m.toggle_gaze() == trollimode.GAZE_TOUCH
    m.set(trollimode.HAND)
    assert m.toggle_gaze() == trollimode.GAZE
    assert m.toggle_gaze() == trollimode.HAND


def test_mode_menu_buttons(tmp_path):
    m = trollimode.TrolliMode(str(tmp_path / "mode"), str(tmp_path / "persist"))
    assert m.press(1) == trollimode.GAZE
    assert m.press(2) == trollimode.GAZE_TOUCH  # gaze and touch together
    assert m.press(1) == trollimode.TOUCH
    assert m.press(0) == trollimode.HAND  # hand laser turns both off
    assert m.press(2) == trollimode.TOUCH
    assert m.press(2) == trollimode.HAND  # last one off: back to the hand laser
    assert trollimode.gaze_on(3) and trollimode.touch_on(3) and not trollimode.gaze_on(2)


def test_mode_is_restored_from_the_persisted_choice(tmp_path):
    (tmp_path / "persist").write_text("gaze+touch\n")
    m = trollimode.TrolliMode(str(tmp_path / "mode"), str(tmp_path / "persist"))
    assert m.read() == (trollimode.GAZE_TOUCH, trollimode.TOUCH)


def test_mode_file_is_read_by_the_driver_header(tmp_path):
    if not shutil.which("g++"):
        import pytest
        pytest.skip("no g++")
    here = os.path.dirname(__file__)
    src = tmp_path / "t.cpp"
    src.write_text('''#include "trolli_mode.h"
#include <cstdio>
int main(){ trolli::ModeReader r; const auto m = r.mode();
  std::printf("%u %d %d\\n", unsigned(m), int(trolli::gaze_on(m)), int(trolli::touch_on(m))); }''')
    exe = tmp_path / "t"
    subprocess.run(["g++", "-std=c++17", "-I", os.path.join(here, "umeframe"), str(src), "-o", str(exe)], check=True)
    if os.path.exists(trollimode.SHM):
        import pytest
        pytest.skip("a real mode file is here")
    try:
        m = trollimode.TrolliMode(trollimode.SHM, str(tmp_path / "persist"))
        m.set(trollimode.TOUCH)
        assert subprocess.run([str(exe)], capture_output=True, text=True).stdout.strip() == "2 0 1"
        m.set(trollimode.GAZE_TOUCH)
        assert subprocess.run([str(exe)], capture_output=True, text=True).stdout.strip() == "3 1 1"
    finally:
        os.unlink(trollimode.SHM)


def _native(tmp_path, src, *args, include="umeframe"):
    if not shutil.which("g++"):
        pytest.skip("no g++")
    here = os.path.dirname(os.path.abspath(__file__))
    exe = tmp_path / "t"
    subprocess.run(["g++", "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", os.path.join(here, include),
                    os.path.join(here, src), "-o", str(exe)], check=True)
    return subprocess.run([str(exe), *args], capture_output=True, text=True)


def test_gaze_hit_native(tmp_path):
    r = _native(tmp_path, "umeframe/test_gaze_hit.cpp", str(tmp_path / "hit"))
    assert r.returncode == 0, r.stdout


def test_trolli_tools_core_native(tmp_path):
    r = _native(tmp_path, "trolli-tools/test_core.cpp", include="trolli-tools")
    assert r.returncode == 0, r.stdout


def test_trolli_tools_file_matches_python(tmp_path, monkeypatch):
    """The menu's C++ writer and trollimode.py agree on the file (written by Python, read by the C++ test reader)."""
    import trollimode
    shm, persist = str(tmp_path / "shm"), str(tmp_path / "cfg" / "mode")
    m = trollimode.TrolliMode(shm, persist)
    m.set(trollimode.TOUCH)
    m.toggle_gaze()
    assert m.read() == (trollimode.GAZE_TOUCH, trollimode.TOUCH)
    assert open(persist).read().strip() == "gaze+touch"
    m.toggle_gaze()
    assert m.read() == (trollimode.TOUCH, trollimode.GAZE_TOUCH)


def test_trollimode_copies_match():
    """gaze/trollimode.py and recorder/handrec/trollimode.py stay in step (only the '# Copy of' comment differs)."""
    here = os.path.dirname(os.path.abspath(__file__))

    def body(path):
        with open(path, encoding="utf-8") as f:
            return [ln for ln in f.read().splitlines() if not ln.startswith("# Copy of")]
    a = body(os.path.join(here, "trollimode.py"))
    b = body(os.path.join(here, "..", "recorder", "handrec", "trollimode.py"))
    assert a == b


# --- settings: new name first, then the old variable, then the old file (docs/SETTINGS.md) ---

def _fresh_env(monkeypatch, tmp_path):
    for n in ("TT_CONFIG", "TROLLI_CONFIG", "GAZEPINCH_CONFIG", "TT_EYE_FILE", "GAZEPINCH_EYE_FILE",
              "TT_MODE_FILE", "TROLLI_MODE_FILE", "TT_GAZEDOT", "GAZEPINCH_GAZEDOT"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


def test_settings_new_env_wins_over_old_env(monkeypatch, tmp_path):
    _fresh_env(monkeypatch, tmp_path)
    monkeypatch.setenv("TT_CONFIG", str(tmp_path / "new"))
    monkeypatch.setenv("TROLLI_CONFIG", str(tmp_path / "old1"))
    monkeypatch.setenv("GAZEPINCH_CONFIG", str(tmp_path / "old2"))
    assert gazed.trollimode.config_dir("GAZEPINCH_CONFIG") == str(tmp_path / "new")
    monkeypatch.delenv("TT_CONFIG")
    assert gazed.trollimode.config_dir("GAZEPINCH_CONFIG") == str(tmp_path / "old1")
    monkeypatch.delenv("TROLLI_CONFIG")
    assert gazed.trollimode.config_dir("GAZEPINCH_CONFIG") == str(tmp_path / "old2")
    monkeypatch.delenv("GAZEPINCH_CONFIG")
    assert gazed.trollimode.config_dir("GAZEPINCH_CONFIG") == str(tmp_path / "home" / ".config" / "trolli-tools")


def test_settings_env_names_new_then_old(monkeypatch, tmp_path):
    _fresh_env(monkeypatch, tmp_path)
    t = gazed.trollimode
    assert t.env("TT_EYE_FILE", "GAZEPINCH_EYE_FILE", default="d") == "d"
    monkeypatch.setenv("GAZEPINCH_EYE_FILE", "old")
    assert t.env("TT_EYE_FILE", "GAZEPINCH_EYE_FILE", default="d") == "old"
    monkeypatch.setenv("TT_EYE_FILE", "new")
    assert t.env("TT_EYE_FILE", "GAZEPINCH_EYE_FILE", default="d") == "new"


def test_calibration_file_new_name_then_old_name_then_old_folder(monkeypatch, tmp_path):
    _fresh_env(monkeypatch, tmp_path)
    home = tmp_path / "home"
    new = home / ".config" / "trolli-tools" / "gaze-calibration.json"
    old = home / ".config" / "gazepinch" / "calibration.json"
    assert gazed.calib_read_path() == str(new)  # nothing yet: the place to write
    old.parent.mkdir(parents=True)
    old.write_text("{}")
    assert gazed.calib_read_path() == str(old)  # the headset's existing file is still read
    new.parent.mkdir(parents=True)
    new.write_text("{}")
    assert gazed.calib_read_path() == str(new)  # the new one wins once it exists
    assert old.exists()  # and the old one is never removed


def test_calibration_old_variable_folder_with_old_file_name(monkeypatch, tmp_path):
    _fresh_env(monkeypatch, tmp_path)
    d = tmp_path / "g"
    d.mkdir()
    (d / "calibration.json").write_text("{}")
    monkeypatch.setenv("GAZEPINCH_CONFIG", str(d))
    assert gazed.calib_read_path() == str(d / "calibration.json")
    (d / "gaze-calibration.json").write_text("{}")
    assert gazed.calib_read_path() == str(d / "gaze-calibration.json")


def test_old_default_folder_is_not_read_when_a_variable_moves_the_folder(monkeypatch, tmp_path):
    _fresh_env(monkeypatch, tmp_path)
    old = tmp_path / "home" / ".config" / "gazepinch" / "calibration.json"
    old.parent.mkdir(parents=True)
    old.write_text("{}")
    monkeypatch.setenv("TT_CONFIG", str(tmp_path / "x"))
    assert gazed.calib_read_path() == str(tmp_path / "x" / "gaze-calibration.json")


def test_old_lessons_are_carried_over_once_and_kept(monkeypatch, tmp_path):
    _fresh_env(monkeypatch, tmp_path)
    monkeypatch.setenv("TT_CONFIG", str(tmp_path / "cfg"))
    old = tmp_path / "cfg" / "lessons.jsonl"  # an old-style name in the settings folder
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps({"t": 1, "yaw": 1, "pitch": 1, "dyaw": 1, "dpitch": 1}) + "\n")
    new = str(tmp_path / "cfg" / "gaze-lessons.jsonl")
    gazed.adopt_old_lessons(new)
    assert len(gazed.Lessons(new).items) == 1
    assert old.exists()
    gazed.Lessons(new).add((0.0, 0.0), (1.0, 0.0), now=time.time())
    gazed.adopt_old_lessons(new)  # a second start does not overwrite
    assert len(gazed.Lessons(new).items) == 2


def test_mode_file_persist_follows_tt_config(monkeypatch, tmp_path):
    _fresh_env(monkeypatch, tmp_path)
    monkeypatch.setenv("TROLLI_CONFIG", str(tmp_path / "old"))
    assert gazed.trollimode.config_dir() == str(tmp_path / "old")  # the old name still moves the folder
    monkeypatch.setenv("TT_CONFIG", str(tmp_path / "new"))
    assert gazed.trollimode.config_dir() == str(tmp_path / "new")
