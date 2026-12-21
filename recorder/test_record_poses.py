#!/usr/bin/env python3
"""End-to-end test: fake XRService feeds record_poses.py over a SEQPACKET socket."""
import csv, gzip, io, json, mmap, os, signal, socket, struct, subprocess, sys, tempfile, threading, time, unittest, zlib
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fht_wire, scoring  # noqa: E402
import record_poses  # noqa: E402
MAGIC, NV12 = 0x50415443, 0x3231564E
W, H, STRIDE, NODES, NBUF = 1056, 1024, 1152, (0, 1, 2, 3), 3
PLANE = STRIDE * H * 3 // 2
CYC = bytes(range(256)) * 8


def row_bytes(node, seq, y):
    s = (node * 7 + seq + y) % 256
    return CYC[s:s + W]


def expected_luma(node, seq):
    return b"".join(row_bytes(node, seq, y) for y in range(H))


class FakeXR(threading.Thread):
    def __init__(self, path):
        super().__init__(daemon=True)
        self.path, self.stop, self.sent = path, False, 0

    def run(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        for _ in range(100):
            try:
                s.connect(self.path)
                break
            except OSError:
                time.sleep(0.05)
        else:
            return
        mms = {}
        for n in NODES:
            for i in range(NBUF):
                fd = os.memfd_create(f"n{n}b{i}")
                os.ftruncate(fd, PLANE)
                mms[(n, i)] = mmap.mmap(fd, PLANE)
                msg = struct.pack("=8I4I4I4I", MAGIC, 1, n, i, 1, W, H, NV12,
                                  W, 0, 0, 0, PLANE, 0, 0, 0, 0, 0, 0, 0)
                socket.send_fds(s, [msg], [fd])
                os.close(fd)
        seq, nxt = 0, time.monotonic()
        pad = b"\xee" * (STRIDE - W)
        try:
            while not self.stop:
                for n in NODES:
                    i = seq % NBUF
                    mm = mms[(n, i)]
                    for y in range(H):
                        mm[y * STRIDE:y * STRIDE + STRIDE] = row_bytes(n, seq, y) + pad
                    s.send(struct.pack("=6Iq4I", MAGIC, 2, n, i, seq, 0, 1_000_000_000 + seq * 16_666_667, PLANE, 0, 0, 0))
                seq += 1
                self.sent = seq
                nxt += 1 / 60
                time.sleep(max(0, nxt - time.monotonic()))
        except OSError:
            pass


class T(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as td:
            sock = os.path.join(td, "camtap.sock")
            out = os.path.join(td, "session")
            fake = FakeXR(sock)
            fake.start()
            env = dict(os.environ, FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1")
            r = subprocess.run([sys.executable, os.path.join(HERE, "record_poses.py"), "--out", out, "--auto",
                                "--seconds", "1", "--only", "r_toward_fist,l_point_forward"],
                               env=env, capture_output=True, text=True, timeout=60)
            fake.stop = True
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            man = json.load(open(os.path.join(out, "manifest.json")))
            self.assertEqual([p["id"] for p in man["poses"]], ["r_toward_fist", "l_point_forward"])
            self.assertEqual(man["poses"][0]["hand"], "right")
            self.assertEqual(man["poses"][0]["fingers"]["index"], "down")
            self.assertIn("version", man)
            self.assertEqual(sorted(man["cameras"]), ["0", "1", "2", "3"])
            c = man["cameras"]["0"]
            self.assertEqual((c["width"], c["height"], c["stride"], c["pixelformat"]), (W, H, STRIDE, "NV12"))
            for p in man["poses"]:
                self.assertTrue(p["start_timestamp_ns"] <= p["end_timestamp_ns"])
                d = os.path.join(out, p["id"])
                self.assertFalse([f for f in os.listdir(d) if f.endswith(".raw")], "raw not deleted")
                rows = list(csv.DictReader(open(os.path.join(d, "frames.csv"))))
                for n in NODES:
                    nr = [x for x in rows if x["node"] == str(n)]
                    self.assertEqual(len(nr), p["frames"][str(n)])
                    self.assertTrue(40 <= len(nr) <= 75, len(nr))
                    data = zlib.decompress(open(os.path.join(d, f"cam{n}.raw.z"), "rb").read())
                    self.assertEqual(len(data), len(nr) * W * H)
                    for k, x in enumerate(nr):
                        self.assertEqual(int(x["file_offset"]), k * W * H)
                        self.assertEqual((int(x["width"]), int(x["height"])), (W, H))
                        if k % 10 == 0 or k == len(nr) - 1:
                            off = int(x["file_offset"])
                            self.assertEqual(data[off:off + W * H], expected_luma(n, int(x["seq"])))


# ==========================================================================
# --live: decoder, scoring, conf handling, fake tracker over UDP
# ==========================================================================
def load_fixtures(name="fixtures.bin"):
    """tests/fixtures.bin (tests/gen_fixtures.cpp, UmeFrame's own encoder): [(raw v2, compact v3, read_packet(compact))];
    tests/fixtures_v5.bin: the same from UmeFrame 1.2 (struct, compact v5, read_packet(compact)), plus a 4th set with
    motion samples."""
    d = open(os.path.join(HERE, "tests", name), "rb").read()
    out, o = [], 0
    while o < len(d):
        trip = []
        for _ in range(3):
            n = struct.unpack_from("<I", d, o)[0]
            trip.append(d[o + 4:o + 4 + n])
            o += 4 + n
        out.append(tuple(trip))
    return out


FIX = load_fixtures()    # 0: L open, R fist | 1: L untracked, R only-middle-up | 2: both open
FIX5 = load_fixtures("fixtures_v5.bin")    # the same three, from UmeFrame 1.2, and 3: both upsampled (right one held)
CONF = (b"# my settings\r\nbackend = umetrack   # inline\r\numetrack_model = int8\n\tpc_host = 192.168.1.77\n"
        b"pc_driver_port=27870\nlocal_driver = 1\numetrack_backbone = ncnn_int8\nodd = \xff\xfe no trailing newline")
BASE_TS = 5_000_000_000
STEP = 16_666_667


def patch(compact, seq, ts, flags=0, right_tracked=None):
    b = bytearray(compact)
    struct.pack_into("<I", b, 8, seq)
    struct.pack_into("<I", b, 12, flags)
    struct.pack_into("<q", b, 16, ts)
    if right_tracked is not None:
        b[24 + 453] = right_tracked
    return bytes(b)


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class FakeTracker(threading.Thread):
    """Plays fht-trackerd: once handtracking.conf points at us it sends packets (each twice, plus a look-ahead copy)."""

    def __init__(self, conf_path, port, fixture, hz=60):
        super().__init__(daemon=True)
        self.conf_path, self.port, self.fix, self.hz = conf_path, port, fixture, hz
        self.stop = False
        self.saw_conf = None

    def run(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        while not self.stop:
            try:
                txt = open(self.conf_path, "rb").read()
            except OSError:
                txt = b""
            if b"pc_host = 127.0.0.1" in txt and b"local_driver = 0" in txt:
                self.saw_conf = txt
                break
            time.sleep(0.01)
        n, nxt = 0, time.monotonic()
        while not self.stop:
            pk = patch(self.fix, 100 + n, BASE_TS + n * STEP)
            for data in (pk, pk, patch(self.fix, 100 + n, BASE_TS + (n + 1) * STEP, flags=4)):
                s.sendto(data, ("127.0.0.1", self.port))
            n += 1
            nxt += 1 / self.hz
            time.sleep(max(0, nxt - time.monotonic()))


def run_live(td, fixture_idx, only, extra=(), conf=CONF, seconds="1", tag=None, wait=True, port=None):
    """Runs record_poses.py --live against a FakeTracker. -> (CompletedProcess, session dir, conf path, fake)."""
    cdir = os.path.join(td, "conf")
    os.makedirs(cdir, exist_ok=True)
    cpath = os.path.join(cdir, "handtracking.conf")
    if conf is not None:
        open(cpath, "wb").write(conf)
    open(os.path.join(cdir, "fast_hands"), "w").write("60\n")
    open(os.path.join(cdir, "driver.txt"), "w").write("smooth = 1\nmeta_filter_preset = vr\ninterp_delay_ms = 0\nfoo = 1\n")
    port = port or free_port()
    out = os.path.join(td, "session")
    fake = FakeTracker(cpath, port, FIX[fixture_idx][1])
    fake.start()
    env = dict(os.environ, FHT_CONF_DIR=cdir, FHT_NO_SYSTEMCTL="1")
    cmd = [sys.executable, os.path.join(HERE, "record_poses.py"), "--live", "--live-port", str(port), "--out", out,
           "--auto", "--seconds", seconds, "--only", only, "--connect-timeout", "10"] + list(extra)
    if tag:
        cmd += ["--tag", tag]
    if not wait:
        return subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True), out, cpath, fake
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    fake.stop = True
    return r, out, cpath, fake


class Decoder(unittest.TestCase):
    def test_sizes(self):
        self.assertEqual([(len(a), len(b), len(c)) for a, b, c in FIX], [(1802, 930, 1802)] * 3)

    def test_raw_matches_cpp_struct(self):
        raw, _, back = FIX[0]
        d = fht_wire.decode(raw)
        self.assertEqual((d["sequence"], d["flags"]), (1000, 1))
        L, R = d["hands"]
        self.assertTrue(L["tracked"] and R["tracked"])
        self.assertEqual((L["side"], R["side"]), (0, 1))
        self.assertAlmostEqual(L["confidence"], 0.93, places=6)
        self.assertEqual(L["buttons"], 1 | 32)
        self.assertEqual((R["buttons"], R["gestures"]), (64, 1 | 32))
        self.assertAlmostEqual(R["pinch"][1], 0.5, places=6)
        self.assertAlmostEqual(R["grip"], 1.0, places=6)
        self.assertAlmostEqual(L["joints"][0][2], -0.40 - 0.04, places=5)
        self.assertEqual(len(L["joints"]), 26)
        self.assertEqual(scoring.classify_fingers(L["joints"]), {f: "up" for f in scoring.FINGERS})
        self.assertEqual(scoring.classify_fingers(R["joints"]), {f: "down" for f in scoring.FINGERS})

    def test_compact_equals_cpp_read_packet(self):
        for raw, comp, back in FIX:
            a, b = fht_wire.decode(comp), fht_wire.decode(back)    # compact -> ours; compact -> UmeFrame's, as raw
            self.assertEqual((a["sequence"], a["flags"], a["timestamp_ns"]), (b["sequence"], b["flags"], b["timestamp_ns"]))
            for ha, hb in zip(a["hands"], b["hands"]):
                for k in ("tracked", "side", "buttons", "flags", "gestures"):
                    self.assertEqual(ha[k], hb[k], k)
                self.assertAlmostEqual(ha["confidence"], hb["confidence"], places=6)
                self.assertAlmostEqual(ha["grip"], hb["grip"], places=6)
                for x, y in zip(ha["pinch"], hb["pinch"]):
                    self.assertAlmostEqual(x, y, places=6)
                for x, y in zip(ha["aim"], hb["aim"]):
                    self.assertAlmostEqual(x, y, places=5)
                for ja, jb in zip(ha["joints"], hb["joints"]):
                    for x, y in zip(ja, jb):
                        self.assertAlmostEqual(x, y, places=6)
                for qa, qb in zip(ha["jquats"], hb["jquats"]):
                    for x, y in zip(qa, qb):
                        self.assertAlmostEqual(x, y, places=5)
                for x, y in zip(ha["jradius"], hb["jradius"]):
                    self.assertAlmostEqual(x, y, places=6)

    def test_compact_close_to_raw_original(self):
        raw, comp, _ = FIX[0]
        a, b = fht_wire.decode(raw), fht_wire.decode(comp)
        for ha, hb in zip(a["hands"], b["hands"]):
            for ja, jb in zip(ha["joints"], hb["joints"]):
                for x, y in zip(ja, jb):
                    self.assertAlmostEqual(x, y, delta=2e-5)       # 0.02 mm steps
            self.assertAlmostEqual(ha["confidence"], hb["confidence"], delta=1 / 255)

    def test_untracked_and_garbage(self):
        d = fht_wire.decode(FIX[1][1])
        self.assertFalse(d["hands"][0]["tracked"])
        self.assertTrue(d["hands"][1]["tracked"])
        self.assertIsNone(fht_wire.decode(b""))
        self.assertIsNone(fht_wire.decode(b"\0" * 930))
        self.assertIsNone(fht_wire.decode(FIX[0][1][:-1]))
        bad = bytearray(FIX[0][1])
        bad[4] = 9                                                # unknown version
        self.assertIsNone(fht_wire.decode(bytes(bad)))


class DecoderV5(unittest.TestCase):
    """UmeFrame 1.2's compact v5 packet (1400 bytes), against bytes its own encoder made."""

    def test_sizes(self):
        self.assertEqual([(len(a), len(b), len(c)) for a, b, c in FIX5], [(1802, 1400, 1802)] * 4)

    def test_equals_cpp_read_packet(self):
        for struct_, comp, back in FIX5:
            a, b = fht_wire.decode(comp), fht_wire.decode_struct(back)
            self.assertEqual((a["version"], b["version"]), (5, 5))
            self.assertEqual((a["sequence"], a["flags"], a["timestamp_ns"]), (b["sequence"], b["flags"], b["timestamp_ns"]))
            for ha, hb in zip(a["hands"], b["hands"]):
                for k in ("tracked", "side", "buttons", "flags", "gestures"):
                    self.assertEqual(ha[k], hb[k], k)
                self.assertAlmostEqual(ha["confidence"], hb["confidence"], places=6)
                for x, y in zip(list(ha["pinch"]) + list(ha["aim"]) + [ha["grip"]], list(hb["pinch"]) + list(hb["aim"]) + [hb["grip"]]):
                    self.assertAlmostEqual(x, y, places=5)
                for ja, jb in zip(ha["joints"], hb["joints"]):
                    for x, y in zip(ja, jb):
                        self.assertAlmostEqual(x, y, places=6)
                for qa, qb in zip(ha["jquats"], hb["jquats"]):
                    for x, y in zip(qa, qb):
                        self.assertAlmostEqual(x, y, places=5)

    def test_close_to_the_encoded_packet(self):
        struct_, comp, _ = FIX5[0]
        a, b = fht_wire.decode(comp), fht_wire.decode_struct(struct_)
        for ha, hb in zip(a["hands"], b["hands"]):
            for ja, jb in zip(ha["joints"], hb["joints"]):
                for x, y in zip(ja, jb):
                    self.assertAlmostEqual(x, y, delta=2e-5)       # 0.02 mm steps
            self.assertAlmostEqual(ha["confidence"], hb["confidence"], delta=1 / 255)

    def test_same_hand_as_v3(self):
        # the hand layout did not change between v3 and v5: the same made-up hands decode to the same joints
        for (_, c3, _b), (_s, c5, _b5) in zip(FIX[:3], FIX5[:3]):
            a, b = fht_wire.decode(c3), fht_wire.decode(c5)
            for ha, hb in zip(a["hands"], b["hands"]):
                self.assertEqual((ha["tracked"], ha["buttons"], ha["gestures"]), (hb["tracked"], hb["buttons"], hb["gestures"]))
                for ja, jb in zip(ha["joints"], hb["joints"]):
                    for x, y in zip(ja, jb):
                        self.assertAlmostEqual(x, y, places=6)

    def test_motion_samples_and_flags(self):
        d = fht_wire.decode(FIX5[3][1], upsampler=True)
        self.assertEqual(d["send_ns"], 987654321098)
        self.assertEqual(d["flags"], 1 | 8)                         # room space, PC streaming
        L, R = d["hands"]
        self.assertTrue(L["upsampled"] and R["upsampled"])
        self.assertFalse(L["held_sample"])
        self.assertTrue(R["held_sample"])
        self.assertEqual(L["flags"] & 1, 1)                         # a controller is in this hand
        for s, h in enumerate((L, R)):
            u = h["upsampler"]
            self.assertAlmostEqual(u["velocity"][0], 0.5 * (s + 1), places=6)
            self.assertAlmostEqual(u["velocity"][2], 1.5, places=6)
            self.assertAlmostEqual(u["angular_velocity"][2], -0.3 * (s + 1), places=6)
            self.assertAlmostEqual(u["root"][0], 0.1 * (s + 1), places=6)
            self.assertAlmostEqual(u["root"][2], -0.4, places=6)
            for j in (0, 5, 25):
                for got, want in zip(u["joint_rates"][j], (0.001 * j, -0.002 * j, 0.5 - 0.01 * j)):
                    self.assertAlmostEqual(got, want, delta=6e-4)  # 0.001 rad/s steps
            self.assertEqual(u["time_to_limit_ms"][:4], [0, 9, 18, 27])
        self.assertNotIn("upsampler", fht_wire.decode(FIX5[3][1])["hands"][0])    # only when asked for

    def test_without_room_space_no_sample_flags(self):
        bad = bytearray(FIX5[3][1])
        bad[12:16] = struct.pack("<I", 0)                           # packet flags: not room space
        d = fht_wire.decode(bytes(bad))
        self.assertFalse(d["hands"][0]["upsampled"])

    def test_garbage_and_old_sizes(self):
        self.assertIsNone(fht_wire.decode(FIX5[0][1][:-1]))
        self.assertIsNone(fht_wire.decode(b"\0" * 1400))
        bad = bytearray(FIX5[0][1])
        bad[4] = 3                                                  # a v3 header on a v5 body
        self.assertIsNone(fht_wire.decode(bytes(bad)))


class LiveScoring(unittest.TestCase):
    def frames(self, fix, n, ts0=0, untracked_first=0):
        out = []
        for i in range(n):
            d = fht_wire.decode(patch(FIX[fix][1], i, ts0 + i * STEP, right_tracked=0 if i < untracked_first else None), quats=False)
            out.append(d)
        return out

    def test_numbers_via_csv_roundtrip(self):
        pk = self.frames(0, 30, untracked_first=6)       # right hand: fist from packet 6 on
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(scoring.LIVE_HEAD)
        for p in pk:
            for k, side in enumerate(("left", "right")):
                w.writerow(scoring.live_row("r_toward_fist", p["timestamp_ns"], side, p["hands"][k], p["sequence"], p["flags"]))
        path = os.path.join(tempfile.mkdtemp(), "x.csv.gz")
        with gzip.open(path, "wt", newline="") as f:
            f.write(buf.getvalue())
        res = scoring.read_live_csv(path)
        poses = [dict(id="r_toward_fist", hand="right", palm="cameras", fingers={f: "down" for f in scoring.FINGERS})]
        m = scoring.score_session(dict(poses=poses), res)["r_toward_fist"]["sides"]["right"]
        self.assertEqual(m["sets"], 30)
        self.assertAlmostEqual(m["tracked_pct"], 100 * 24 / 30)
        self.assertAlmostEqual(m["time_to_first_track_s"], 6 * STEP * 1e-9, places=9)
        self.assertEqual(m["finger_acc_pct"], {f: 100.0 for f in scoring.FINGERS})
        self.assertAlmostEqual(m["jitter_mm"], 0.0, places=6)     # a frozen hand
        left = scoring.score_session(dict(poses=poses), res)["r_toward_fist"]["sides"]["left"]
        self.assertFalse(left["labelled"])
        self.assertEqual(left["tracked_pct"], 100.0)
        # same frames, same numbers as scoring them directly (CSV quantisation is 0.01 mm)
        direct = scoring.score_side([dict(ts=p["timestamp_ns"], tracked=p["hands"][1]["tracked"],
                                          joints=p["hands"][1]["joints"]) for p in
                                     self.frames(0, 30, untracked_first=6)], poses[0]["fingers"])
        self.assertEqual(direct["finger_acc_pct"], m["finger_acc_pct"])

    def test_straight_vs_curled_labels(self):
        pk = self.frames(2, 10)                          # both hands open
        fr = [dict(ts=p["timestamp_ns"], tracked=True, joints=p["hands"][1]["joints"]) for p in pk]
        up = {f: "up" for f in scoring.FINGERS}
        self.assertEqual(scoring.score_side(fr, up)["all_fingers_ok_pct"], 100.0)
        self.assertEqual(scoring.score_side(fr, {f: "down" for f in scoring.FINGERS})["all_fingers_ok_pct"], 0.0)

    def test_jitter(self):
        pk = self.frames(0, 8)
        fr = []
        for i, p in enumerate(pk):
            dx = 0.001 if i % 2 else 0.0                  # 1 mm flip-flop in x
            fr.append(dict(ts=p["timestamp_ns"], tracked=True,
                           joints=[(x + dx, y, z) for x, y, z in p["hands"][1]["joints"]]))
        self.assertAlmostEqual(scoring.score_side(fr, None)["jitter_mm"], 1.0, places=6)


class LiveConfTests(unittest.TestCase):
    def test_restore_byte_for_byte_and_failure_message(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "handtracking.conf")
            open(p, "wb").write(CONF)
            os.chmod(p, 0o640)
            lc = record_poses.LiveConf(td, 27999)
            lc.apply()
            txt = open(p, "rb").read()
            self.assertIn(b"pc_host = 127.0.0.1\npc_driver_port = 27999\nlocal_driver = 0\npause_when_controllers_active = 0\n", txt)
            self.assertNotIn(b"192.168.1.77", txt)
            self.assertIn(b"umetrack_backbone = ncnn_int8", txt)
            self.assertEqual(open(lc.backup, "rb").read(), CONF)
            self.assertTrue(lc.restore())
            self.assertEqual(open(p, "rb").read(), CONF)
            self.assertEqual(os.stat(p).st_mode & 0o7777, 0o640)
            self.assertFalse(os.path.exists(lc.backup))
            # restore fails -> clear command printed, backup kept
            lc2 = record_poses.LiveConf(td, 27999)
            lc2.apply()

            def boom(_):
                raise OSError("disk says no")
            lc2._write = boom
            err = io.StringIO()
            with redirect_stderr(err), redirect_stdout(io.StringIO()):
                self.assertFalse(lc2.restore())
            self.assertIn("COULD NOT RESTORE", err.getvalue())
            self.assertIn(f"cp -p '{lc2.backup}' '{p}' && systemctl --user restart fht-trackerd", err.getvalue())
            self.assertEqual(open(lc2.backup, "rb").read(), CONF)

    def test_exception_in_run_still_restores(self):
        with tempfile.TemporaryDirectory() as td:
            cdir = os.path.join(td, "c")
            os.makedirs(cdir)
            p = os.path.join(cdir, "handtracking.conf")
            open(p, "wb").write(CONF)
            old, oldenv = record_poses.systemctl, dict(os.environ)

            def bad(action):
                raise ValueError("tracker restart exploded")
            record_poses.systemctl = bad
            os.environ["FHT_CONF_DIR"] = cdir
            try:
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    with self.assertRaises(ValueError):
                        record_poses.main(["--live", "--live-port", str(free_port()), "--out", os.path.join(td, "s"),
                                           "--auto", "--seconds", "0.2", "--only", "r_toward_fist"])
            finally:
                record_poses.systemctl = old
                os.environ.clear()
                os.environ.update(oldenv)
            self.assertEqual(open(p, "rb").read(), CONF)
            self.assertFalse(os.path.exists(p + ".live-backup"))

    def test_stale_backup_refused(self):
        with tempfile.TemporaryDirectory() as td:
            cdir = os.path.join(td, "conf")
            os.makedirs(cdir)
            open(os.path.join(cdir, "handtracking.conf"), "wb").write(b"pc_host = 127.0.0.1\n")
            open(os.path.join(cdir, "handtracking.conf.live-backup"), "wb").write(CONF)
            env = dict(os.environ, FHT_CONF_DIR=cdir, FHT_NO_SYSTEMCTL="1")
            r = subprocess.run([sys.executable, os.path.join(HERE, "record_poses.py"), "--live", "--live-port",
                                str(free_port()), "--out", os.path.join(td, "s"), "--auto", "--only", "r_toward_fist"],
                               env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("did not restore", r.stderr)
            self.assertEqual(open(os.path.join(cdir, "handtracking.conf"), "rb").read(), b"pc_host = 127.0.0.1\n")
            self.assertEqual(open(os.path.join(cdir, "handtracking.conf.live-backup"), "rb").read(), CONF)


class LiveEndToEnd(unittest.TestCase):
    def rows(self, out):
        return scoring.read_live_csv(os.path.join(out, "live_results.csv.gz"))

    def test_fist_matches_label(self):
        with tempfile.TemporaryDirectory() as td:
            r, out, cpath, fake = run_live(td, 0, "r_toward_fist", tag="fist run")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(open(cpath, "rb").read(), CONF)                 # restored byte for byte
            self.assertFalse(os.path.exists(cpath + ".live-backup"))
            self.assertIsNotNone(fake.saw_conf, "tracker never saw the redirected conf")
            res = self.rows(out)["r_toward_fist"]
            n = len(res["right"])
            self.assertTrue(40 <= n <= 75, n)                                # duplicates and look-aheads dropped
            self.assertEqual(len(res["left"]), n)
            seqs = [f["seq"] for f in res["right"]]
            self.assertEqual(seqs, sorted(set(seqs)))
            self.assertTrue(all(f["tracked"] for f in res["right"]))
            meta = json.load(open(os.path.join(out, "live_meta.json")))
            self.assertGreater(meta["packets_dup"], 20)
            self.assertGreater(meta["packets_ahead"], 20)
            self.assertEqual(meta["tag"], "fist run")
            # conf used: no pc_host (the PC's address stays out), the rest kept
            used = open(os.path.join(out, "conf_used.conf")).read()
            self.assertNotIn("pc_host", used)
            self.assertNotIn("192.168.1.77", used)
            self.assertIn("umetrack_model = int8", used)
            rep = open(os.path.join(out, "report.md")).read()
            self.assertIn("fist run", rep)
            self.assertIn("backend: umetrack", rep)
            self.assertIn("umetrack_model: int8", rep)
            self.assertIn("umetrack_backbone: ncnn_int8", rep)
            self.assertIn("fast_hands: 60", rep)
            self.assertIn("smooth = 1", rep)
            self.assertIn("meta_filter_preset = vr", rep)
            self.assertNotIn("foo", rep)
            line = [ln for ln in rep.splitlines() if ln.startswith("| r_toward_fist | right |")][0].split("|")
            self.assertEqual(line[4].strip(), "100")                          # tracked %
            self.assertEqual(line[5].strip(), "0")                            # first track ms: first packet is tracked
            self.assertEqual(line[6].strip(), "100")                          # finger acc %
            self.assertIn("other hand also tracked", line[8])                 # left hand is open in the packets
            self.assertIn("r_toward_fist", r.stdout)                          # report printed
            self.assertLess(os.path.getsize(os.path.join(out, "report.md")), 8000)

    def test_middle_vs_fist_label_accuracy(self):
        """Fixture 1 (only middle up) scored against the label fist: only the middle finger is wrong."""
        with tempfile.TemporaryDirectory() as td:
            r, out, cpath, _ = run_live(td, 1, "r_toward_fist")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(open(cpath, "rb").read(), CONF)
            m = scoring.score_session(
                dict(poses=json.load(open(os.path.join(out, "live_meta.json")))["poses"]), self.rows(out))
            s = m["r_toward_fist"]["sides"]["right"]
            self.assertEqual(s["finger_acc_pct"], dict(thumb=100.0, index=100.0, middle=0.0, ring=100.0, pinky=100.0))
            self.assertAlmostEqual(s["finger_acc_mean_pct"], 80.0)
            self.assertEqual(s["all_fingers_ok_pct"], 0.0)

    def test_only_middle_label_and_straight_fingers(self):
        with tempfile.TemporaryDirectory() as td:
            r, out, cpath, _ = run_live(td, 1, "r_toward_only_middle")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            s = scoring.score_session(dict(poses=json.load(open(os.path.join(out, "live_meta.json")))["poses"]),
                                      self.rows(out))["r_toward_only_middle"]["sides"]["right"]
            self.assertEqual(s["all_fingers_ok_pct"], 100.0)
            self.assertIsNone(s["note"])
            self.assertIn("100", open(os.path.join(out, "report.md")).read())

    def test_open_hand_both_open(self):
        with tempfile.TemporaryDirectory() as td:
            r, out, cpath, _ = run_live(td, 2, "r_toward_open")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            s = scoring.score_session(dict(poses=json.load(open(os.path.join(out, "live_meta.json")))["poses"]),
                                      self.rows(out))["r_toward_open"]["sides"]["right"]
            self.assertEqual(s["finger_acc_pct"], {f: 100.0 for f in scoring.FINGERS})

    def test_no_conf_originally(self):
        with tempfile.TemporaryDirectory() as td:
            r, out, cpath, fake = run_live(td, 0, "r_toward_fist", conf=None)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertFalse(os.path.exists(cpath))
            self.assertIsNotNone(fake.saw_conf)

    def test_signals_restore_conf(self):
        for sig, rc in ((signal.SIGTERM, 143), (signal.SIGINT, 130)):
            with tempfile.TemporaryDirectory() as td:
                proc, out, cpath, fake = run_live(td, 0, "r_toward_fist", seconds="60", wait=False)
                t0 = time.time()
                while fake.saw_conf is None and time.time() - t0 < 10:
                    time.sleep(0.05)
                time.sleep(1.0)          # inside the recording window
                self.assertIsNone(proc.poll())
                self.assertNotEqual(open(cpath, "rb").read(), CONF)           # redirected while running
                proc.send_signal(sig)
                o, e = proc.communicate(timeout=20)
                fake.stop = True
                self.assertEqual(proc.returncode, rc, o + e)
                self.assertEqual(open(cpath, "rb").read(), CONF, sig)
                self.assertFalse(os.path.exists(cpath + ".live-backup"))

    def test_no_packets_restores_and_fails(self):
        with tempfile.TemporaryDirectory() as td:
            cdir = os.path.join(td, "conf")
            os.makedirs(cdir)
            p = os.path.join(cdir, "handtracking.conf")
            open(p, "wb").write(CONF)
            env = dict(os.environ, FHT_CONF_DIR=cdir, FHT_NO_SYSTEMCTL="1")
            r = subprocess.run([sys.executable, os.path.join(HERE, "record_poses.py"), "--live", "--live-port",
                                str(free_port()), "--out", os.path.join(td, "s"), "--auto", "--only", "r_toward_fist",
                                "--connect-timeout", "1"], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 1)
            self.assertIn("no hand packets", r.stderr)
            self.assertEqual(open(p, "rb").read(), CONF)

    def test_compare(self):
        with tempfile.TemporaryDirectory() as td:
            outs = []
            for i, (fx, tag) in enumerate(((0, "baseline"), (1, "tuned"))):
                sub = os.path.join(td, f"run{i}")
                os.makedirs(sub)
                r, out, _, _ = run_live(sub, fx, "r_toward_fist", tag=tag)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                outs.append(out)
            r = subprocess.run([sys.executable, os.path.join(HERE, "record_poses.py"), "--compare", *outs],
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("| pose | side | baseline | tuned |", r.stdout)
            row = [ln for ln in r.stdout.splitlines() if ln.startswith("| r_toward_fist | right")][0]
            self.assertIn("100% / 0 ms / 100% /", row)           # baseline: fist = label
            self.assertIn("100% / 0 ms / 80% /", row)            # tuned: middle finger wrong



class HandsFree(unittest.TestCase):
    def test_keeps_pose_without_input(self):
        from types import SimpleNamespace
        from unittest import mock
        args = SimpleNamespace(auto=False, hands_free=True)
        with mock.patch("builtins.input", side_effect=AssertionError("asked for a key")), \
                mock.patch.object(record_poses.time, "sleep"), redirect_stdout(io.StringIO()):
            self.assertEqual(record_poses.after_pose(args), "")

    def test_flag_parses(self):
        self.assertIn("--hands-free", subprocess.run([sys.executable, record_poses.__file__, "--help"],
                                                      capture_output=True, text=True).stdout)


class PromptsV12(unittest.TestCase):
    def test_hand_break_only_on_switch(self):
        from unittest import mock
        P = [dict(hand="right"), dict(hand="right"), dict(hand="left"), dict(hand="both")]
        with mock.patch.object(record_poses, "speak") as sp, mock.patch.object(record_poses.time, "sleep") as sl, \
                redirect_stdout(io.StringIO()):
            for i in range(len(P)):
                record_poses.hand_break(P, i)
        self.assertEqual(sp.call_count, 2)
        self.assertTrue(all(c.args[0] >= 2.5 for c in sl.call_args_list))  # longer than UmeFrame's 2 s window

    def test_speak_waits_until_done(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(record_poses.shutil, "which", side_effect=lambda c: c == "spd-say"), \
                mock.patch.object(record_poses.subprocess, "run") as run:
            os.environ.pop("FHT_NO_SYSTEMCTL", None)
            self.assertTrue(record_poses.speak("hello"))
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[0], "spd-say")
        self.assertIn("--wait", cmd)

    def test_pose_list_balanced_and_described(self):
        from collections import Counter
        c = Counter(p["hand"] for p in record_poses.POSES)
        self.assertEqual(c["right"], c["left"])
        for p in record_poses.POSES:
            self.assertIn(p.get("distance"), ("near", "far"), p["id"])

    def test_hand_filter(self):
        r = subprocess.run([sys.executable, record_poses.__file__, "--help"], capture_output=True, text=True).stdout
        self.assertIn("--hand", r)


class Phase0(unittest.TestCase):
    def test_list(self):
        P = record_poses.PHASE0
        ids = [p["id"] for p in P]
        self.assertEqual(len(ids), len(set(ids)))
        for p in P:
            self.assertIn("hands", p, p["id"])
            self.assertTrue(set(p["hands"]) <= {"left", "right"}, p["id"])
            self.assertGreaterEqual(p["seconds"], 5, p["id"])
        one = [p for p in P if len(p["hands"]) == 1]
        self.assertEqual(sum(1 for p in one if "left" in p["hands"]), sum(1 for p in one if "right" in p["hands"]))
        self.assertEqual(sum(p.get("menu_expect", 0) for p in P), 2)
        self.assertTrue(any(not p["hands"] for p in P))
        self.assertLess(sum(p["seconds"] for p in P), 300)

    def test_wav_voice_first(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            os.environ["FHT_VOICE_DIR"] = td
            try:
                open(record_poses.voice_file("hello"), "wb").close()
                with mock.patch.object(record_poses.shutil, "which", side_effect=lambda c: c in ("pw-play", "spd-say")), \
                        mock.patch.object(record_poses.subprocess, "run") as run, \
                        mock.patch.object(record_poses.subprocess, "Popen") as popen:     # WAVs play via Popen (stop can kill them)
                    saved = os.environ.pop("FHT_NO_SYSTEMCTL", None)
                    try:
                        self.assertTrue(record_poses.speak("hello"))
                    finally:
                        if saved is not None:
                            os.environ["FHT_NO_SYSTEMCTL"] = saved
                self.assertEqual(popen.call_args.args[0][0], "pw-play")
                run.assert_not_called()
            finally:
                os.environ.pop("FHT_VOICE_DIR")

    def test_end_to_end_phase0(self):
        with tempfile.TemporaryDirectory() as td:
            sock = os.path.join(td, "camtap.sock")
            out = os.path.join(td, "session")
            fake = FakeXR(sock)
            fake.start()
            env = dict(os.environ, FHT_CAMTAP_SOCK=sock, FHT_NO_SYSTEMCTL="1")
            r = subprocess.run([sys.executable, os.path.join(HERE, "record_poses.py"), "--set", "phase0", "--out", out,
                                "--auto", "--only", "none,l_joins"], env=env, capture_output=True, text=True, timeout=90)
            fake.stop = True
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            man = json.load(open(os.path.join(out, "manifest.json")))
            self.assertEqual([p["id"] for p in man["poses"]], ["l_joins", "none"])
            j = man["poses"][0]
            self.assertEqual(j["hand"], "both")
            self.assertEqual(j["extra"]["hands"], {"right": "cameras", "left": "cameras"})
            self.assertEqual(j["pose_set"], "phase0")
            n = sum(j["frames"].values())
            self.assertGreater(n, 4 * 60 * 8)  # 10 s pose, 4 cameras ~60 Hz

if __name__ == "__main__":
    unittest.main(verbosity=2)
