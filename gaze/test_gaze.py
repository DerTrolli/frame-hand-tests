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
    pairs = _synthetic(gazefit.DOTS_9, [[1.1, 0.05], [-0.03, 0.9]], [2.0, -1.5], 0.0, rng)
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
