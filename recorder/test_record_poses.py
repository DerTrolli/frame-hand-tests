#!/usr/bin/env python3
"""End-to-end test: fake XRService feeds record_poses.py over a SEQPACKET socket."""
import csv, json, mmap, os, socket, struct, subprocess, sys, tempfile, threading, time, unittest, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
