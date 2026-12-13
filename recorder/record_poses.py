#!/usr/bin/env python3
"""Record labelled raw camera (luma) clips of hand poses from the camtap socket.

Usage: python3 record_poses.py [--out DIR] [--seconds 5] [--only id,id] [--auto]
Env:   FHT_CAMTAP_SOCK   override socket path
       FHT_NO_SYSTEMCTL=1  do not stop/start fht-trackerd
"""
import argparse, csv, json, mmap, os, queue, shutil, signal, socket, struct
import subprocess, sys, threading, time, zlib
from datetime import datetime

VERSION = "1.0"
MAGIC = 0x50415443
K_BUFFER, K_FRAME = 1, 2
BUF_FMT = struct.Struct("=8I4I4I4I")      # BufferMsg, 80 bytes
FRM_FMT = struct.Struct("=6Iq4I")         # FrameMsg, 48 bytes
FOURCC_NV12, FOURCC_NV21 = 0x3231564E, 0x3132564E
EST_BYTES_PER_FRAME = 1.1e6
EST_FPS_PER_NODE, EST_NODES = 60, 4
CALIB = "/persist/xrservice.json"

# --------------------------------------------------------------------------
# Pose list: edit here. (id, instruction, hand, palm, fingers, extra labels)
# --------------------------------------------------------------------------
FINGERS = ("thumb", "index", "middle", "ring", "pinky")


def _f(up=(), **kw):
    d = {n: ("up" if n in up else "down") for n in FINGERS}
    d.update(kw)
    return d


ALL = FINGERS
_SET = [  # (suffix, instruction, fingers up)
    ("open", "OPEN hand, fingers spread", ALL),
    ("index_down", "Open hand, fold only the INDEX finger down", ("thumb", "middle", "ring", "pinky")),
    ("middle_down", "Open hand, fold only the MIDDLE finger down", ("thumb", "index", "ring", "pinky")),
    ("ring_down", "Open hand, fold only the RING finger down", ("thumb", "index", "middle", "pinky")),
    ("pinky_down", "Open hand, fold only the PINKY down", ("thumb", "index", "middle", "ring")),
    ("only_index", "Only the INDEX finger up", ("index",)),
    ("only_middle", "Only the MIDDLE finger up", ("middle",)),
    ("fist", "FIST", ()),
    ("pinch", "PINCH thumb and index together, other fingers up", ("middle", "ring", "pinky")),
]


def _build():
    P = []

    def add(pid, text, hand, palm, fingers, **extra):
        P.append(dict(id=pid, text=text, hand=hand, palm=palm, fingers=fingers, **extra))

    for palm, key, txt in (("cameras", "toward", "RIGHT hand, palm TOWARDS the cameras"),
                           ("away", "away", "RIGHT hand, palm AWAY (back of hand to the cameras)")):
        for suf, t, up in _SET:
            add(f"r_{key}_{suf}", f"{txt}: {t}", "right", palm, _f(up))
    add("both_palms_facing", "BOTH hands, palms facing each other, fingertips forward",
        "both", "sideways", _f(ALL), fingertips="forward")
    add("r_point_forward", "RIGHT hand, arm extended: point straight ahead with INDEX, fingertips away from cameras",
        "right", "sideways", _f(("index",)), fingertips="away")
    add("r_open_fingers_away", "RIGHT hand open, fingertips pointing AWAY from the cameras",
        "right", "sideways", _f(ALL), fingertips="away")
    add("r_wave", "RIGHT hand open: slow WAVE across the view",
        "right", "cameras", _f(ALL), motion="wave")
    for suf, t, up in (("open", "open palm", ALL), ("only_index", "only INDEX up", ("index",)),
                       ("only_middle", "only MIDDLE up", ("middle",)), ("fist", "FIST", ())):
        add(f"l_toward_{suf}", f"LEFT hand, palm TOWARDS the cameras: {t}", "left", "cameras", _f(up))
    add("l_point_forward", "LEFT hand, arm extended: point straight ahead with INDEX, fingertips away from cameras",
        "left", "sideways", _f(("index",)), fingertips="away")
    return P


POSES = _build()


# --------------------------------------------------------------------------
def luma_stride(width, height, pixelformat, num_planes, bytesperline0, length0):
    """Exact port of camtap_protocol.h luma_stride()."""
    bpl = bytesperline0 or width
    nv = pixelformat in (FOURCC_NV12, FOURCC_NV21)
    if nv and num_planes >= 1 and height and length0:
        rows = height * 3 // 2
        if length0 % rows == 0 and length0 // rows > bpl:
            bpl = length0 // rows
    return bpl


def fourcc(v):
    return struct.pack("<I", v).decode("ascii", "replace")


class Buf:
    def __init__(self, node, width, height, pf, stride, data_off, mm):
        self.node, self.width, self.height, self.pf = node, width, height, pf
        self.stride, self.data_off, self.mm = stride, data_off, mm


class Receiver(threading.Thread):
    """Accepts one camtap connection, tracks buffers, copies luma on FrameMsg while recording."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.path = path
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        self.srv.bind(path)
        self.srv.listen(1)
        self.conn = None
        self.connected = threading.Event()
        self.closed = threading.Event()
        self.bufs = {}
        self.nodes = {}       # node -> dict(width,height,stride,pixelformat,num_planes)
        self.lock = threading.Lock()
        self.rec = None       # active recording: dict(files, csv rows, counts)
        self.stop_flag = False

    def wait_connection(self, timeout):
        self.srv.settimeout(timeout)
        try:
            self.conn, _ = self.srv.accept()
        except (socket.timeout, TimeoutError):
            return False
        self.connected.set()
        return True

    def run(self):
        conn = self.conn
        fdsz = socket.CMSG_SPACE(4 * 4)
        try:
            while not self.stop_flag:
                try:
                    data, anc, flags, _ = conn.recvmsg(4096, fdsz)
                except OSError:
                    break
                if not data:
                    break
                fds = []
                for lvl, typ, cd in anc:
                    if lvl == socket.SOL_SOCKET and typ == socket.SCM_RIGHTS:
                        n = len(cd) // 4
                        fds += list(struct.unpack("=%di" % n, cd[:n * 4]))
                try:
                    if len(data) >= 8:
                        magic, typ = struct.unpack_from("=II", data)
                        if magic == MAGIC and typ == K_BUFFER and len(data) >= BUF_FMT.size:
                            self._on_buffer(BUF_FMT.unpack_from(data), fds)
                            fds = []
                        elif magic == MAGIC and typ == K_FRAME and len(data) >= FRM_FMT.size:
                            self._on_frame(FRM_FMT.unpack_from(data))
                finally:
                    for fd in fds:
                        os.close(fd)
        finally:
            self.closed.set()

    def _on_buffer(self, m, fds):
        node, index, nplanes, w, h, pf = m[2:8]
        bpl, length, doff = m[8:12], m[12:16], m[16:20]
        if not fds:
            return
        fd = fds[0]
        for extra in fds[1:]:
            os.close(extra)
        try:
            size = os.lseek(fd, 0, os.SEEK_END)
            ln = doff[0] + length[0] if length[0] else size
            if size and size < ln:
                ln = size
            mm = mmap.mmap(fd, ln, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ)
        finally:
            os.close(fd)
        stride = luma_stride(w, h, pf, nplanes, bpl[0], length[0])
        with self.lock:
            self.bufs[(node, index)] = Buf(node, w, h, pf, stride, doff[0], mm)
            self.nodes[node] = dict(width=w, height=h, stride=stride, pixelformat=fourcc(pf),
                                    pixelformat_u32=pf, num_planes=nplanes)

    def _on_frame(self, m):
        node, index, seq, ts = m[2], m[3], m[4], m[6]
        rec = self.rec
        if rec is None:
            return
        b = self.bufs.get((node, index))
        if b is None:
            return
        w, h, st, o = b.width, b.height, b.stride, b.data_off
        mm = b.mm
        if o + (h - 1) * st + w > len(mm):
            return
        if st == w:
            img = mm[o:o + w * h]
        else:
            img = b"".join([mm[o + y * st:o + y * st + w] for y in range(h)])
        with self.lock:
            rec_now = self.rec
            if rec_now is None:
                return
            f = rec_now["files"].get(node)
            if f is None:
                f = open(os.path.join(rec_now["dir"], f"cam{node}.raw"), "wb")
                rec_now["files"][node] = f
                rec_now["off"][node] = 0
            off = rec_now["off"][node]
            f.write(img)
            rec_now["off"][node] = off + len(img)
            rec_now["rows"].append((node, seq, ts, w, h, off))
            c = rec_now["counts"]
            c[node] = c.get(node, 0) + 1
            tr = rec_now["ts"]
            tr[0] = ts if tr[0] is None else min(tr[0], ts)
            tr[1] = ts if tr[1] is None else max(tr[1], ts)

    def start_recording(self, d):
        os.makedirs(d, exist_ok=True)
        with self.lock:
            self.rec = dict(dir=d, files={}, off={}, rows=[], counts={}, ts=[None, None])

    def stop_recording(self):
        with self.lock:
            r, self.rec = self.rec, None
        if r is None:
            return None
        for f in r["files"].values():
            f.close()
        with open(os.path.join(r["dir"], "frames.csv"), "w", newline="") as f:
            wr = csv.writer(f)
            wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset"])
            wr.writerows(r["rows"])
        return dict(counts={str(k): v for k, v in sorted(r["counts"].items())},
                    start_ts_ns=r["ts"][0], end_ts_ns=r["ts"][1])

    def close(self):
        self.stop_flag = True
        for s in (self.conn, self.srv):
            try:
                if s:
                    s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                if s:
                    s.close()
            except OSError:
                pass
        try:
            os.unlink(self.path)
        except OSError:
            pass


class Compressor(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()

    def run(self):
        while True:
            d = self.q.get()
            if d is None:
                return
            for name in sorted(os.listdir(d)):
                if name.endswith(".raw"):
                    p = os.path.join(d, name)
                    try:
                        co = zlib.compressobj(1)
                        with open(p, "rb") as src, open(p + ".z", "wb") as dst:
                            while True:
                                chunk = src.read(4 << 20)
                                if not chunk:
                                    break
                                dst.write(co.compress(chunk))
                            dst.write(co.flush())
                        os.remove(p)
                    except Exception as e:  # keep raw if anything fails
                        print(f"warning: compressing {p} failed: {e}", file=sys.stderr)

    def finish(self):
        self.q.put(None)
        self.join()


# --------------------------------------------------------------------------
def camera_roles():
    """video node -> camera role, from the tracker's last 'cameras: video4=slam_left ...' log line."""
    if os.environ.get("FHT_NO_SYSTEMCTL"):
        return {}
    try:
        out = subprocess.run(["journalctl", "--user", "-u", "fht-trackerd", "-n", "20000", "--no-pager", "-o", "cat"],
                             capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return {}
    roles = {}
    for line in out.splitlines():
        i = line.find("cameras:")
        if i >= 0 and "video" in line[i:]:
            cur = {}
            for tok in line[i + 8:].split():
                if tok.startswith("video") and "=" in tok:
                    n, r = tok[5:].split("=", 1)
                    if n.isdigit():
                        cur[n] = "ignore" if r == "(ignored)" else r
            if cur:
                roles = cur
    return roles


def copy_device_files(sdir):
    """The user's tracker settings and the model files the tracker runs, so the bench replays with the same ones.
    They stay in the session folder (private; UmeTrack-derived models are CC BY-NC and never go in a repo)."""
    home = os.path.expanduser("~")
    dev = os.path.join(sdir, "device")
    os.makedirs(dev, exist_ok=True)
    for f in ("handtracking.conf", "driver.txt"):
        src = os.path.join(home, ".config/frame-hand-tracking", f)
        if os.path.isfile(src):
            shutil.copy(src, dev)
    msrc = os.path.join(home, ".local/share/frame-hand-tracking/models")
    if os.path.isdir(msrc) and not os.environ.get("FHT_NO_SYSTEMCTL"):
        shutil.copytree(msrc, os.path.join(dev, "models"), dirs_exist_ok=True)


def systemctl(action):
    if os.environ.get("FHT_NO_SYSTEMCTL") == "1":
        return
    try:
        subprocess.run(["systemctl", "--user", action, "fht-trackerd"], check=False, timeout=30)
    except Exception as e:
        print(f"warning: systemctl {action} fht-trackerd failed: {e}", file=sys.stderr)


def speak(text):
    if shutil.which("spd-say"):
        try:
            subprocess.Popen(["spd-say", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass


def write_manifest(sdir, manifest):
    tmp = os.path.join(sdir, "manifest.json.tmp")
    with open(tmp, "w") as f:
        json.dump(manifest, f, indent=2)
    os.replace(tmp, os.path.join(sdir, "manifest.json"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="session dir (default ~/hand-poses/<timestamp>)")
    ap.add_argument("--seconds", type=float, default=5)
    ap.add_argument("--only", help="comma separated pose ids")
    ap.add_argument("--auto", action="store_true", help="no prompts/countdown, keep every pose (tests)")
    ap.add_argument("--min-free-gb", type=float, default=3.0)
    ap.add_argument("--connect-timeout", type=float, default=5.0)
    args = ap.parse_args(argv)

    poses = POSES
    if args.only:
        want = [s.strip() for s in args.only.split(",") if s.strip()]
        known = {p["id"] for p in POSES}
        bad = [w for w in want if w not in known]
        if bad:
            print("unknown pose ids: " + ", ".join(bad) + "\nknown: " + ", ".join(sorted(known)), file=sys.stderr)
            return 2
        poses = [p for p in POSES if p["id"] in want]

    sdir = args.out or os.path.join(os.path.expanduser("~/hand-poses"), datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(sdir, exist_ok=True)
    est = len(poses) * args.seconds * EST_FPS_PER_NODE * EST_NODES * EST_BYTES_PER_FRAME
    free = shutil.disk_usage(sdir).free
    print(f"{len(poses)} poses x {args.seconds:g}s. Estimated {est / 1e9:.1f} GB uncompressed in total "
          f"(~{est / max(len(poses), 1) / 1e9:.2f} GB per pose before compression; "
          f"assumes {EST_NODES} cameras @ {EST_FPS_PER_NODE} Hz, ~1.1 MB/frame). Free: {free / 1e9:.1f} GB.")
    if free < args.min_free_gb * 1e9:
        print(f"ERROR: less than {args.min_free_gb:g} GB free in {sdir}; aborting.", file=sys.stderr)
        return 3

    if os.access(CALIB, os.R_OK):
        try:
            shutil.copy(CALIB, os.path.join(sdir, "xrservice.json"))
        except OSError as e:
            print(f"warning: could not copy {CALIB}: {e}", file=sys.stderr)
    else:
        print(f"warning: {CALIB} not readable; calibration NOT saved (try sudo or copy it manually).", file=sys.stderr)

    roles = camera_roles()
    if not roles:
        print("warning: camera roles not found in the tracker's log; the bench will guess them.", file=sys.stderr)
    try:
        copy_device_files(sdir)
    except OSError as e:
        print(f"warning: could not copy settings/models: {e}", file=sys.stderr)

    sock_path = os.environ.get("FHT_CAMTAP_SOCK") or f"/run/user/{os.getuid()}/fht-camtap.sock"
    manifest = dict(tool="record_poses.py", version=VERSION, started=datetime.now().isoformat(timespec="seconds"),
                    seconds_per_pose=args.seconds, cameras={}, poses=[])
    comp = Compressor()
    comp.start()
    recv = None
    rc = 0
    old_term = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit(143)))
    stopped = False
    try:
        systemctl("stop")
        stopped = True
        recv = Receiver(sock_path)
        print(f"Waiting for camtap connection on {sock_path} ...")
        if not recv.wait_connection(args.connect_timeout):
            print(f"ERROR: no camtap connection within {args.connect_timeout:g} s.\n"
                  "Hint: the camtap shim is probably not enabled for XRService (it must be loaded into "
                  "XRService and connect to this socket). Enable the shim, restart XRService, then retry.",
                  file=sys.stderr)
            return 1
        recv.start()
        print("Connected.")
        time.sleep(0.5)  # let BufferMsgs arrive
        for i, pose in enumerate(poses):
            if recv.closed.is_set():
                print("Camera connection lost.", file=sys.stderr)
                rc = 1
                break
            pdir = os.path.join(sdir, pose["id"])
            while True:
                print("\n" + "=" * 70 + f"\n  [{i + 1}/{len(poses)}]  {pose['text'].upper()}\n" + "=" * 70)
                print(f"  labels: hand={pose['hand']} palm={pose['palm']} fingers={pose['fingers']}")
                if not args.auto:
                    speak(pose["text"])
                    for n in (3, 2, 1):
                        print(f"   {n} ...\a", flush=True)
                        time.sleep(1)
                    print("   RECORDING\a", flush=True)
                recv.start_recording(pdir)
                t0 = time.time()
                try:
                    while time.time() - t0 < args.seconds and not recv.closed.is_set():
                        time.sleep(0.02)
                finally:
                    res = recv.stop_recording()
                total = sum(res["counts"].values())
                print(f"   recorded {total} frames {res['counts']}")
                if total == 0:
                    print("   warning: no frames received!", file=sys.stderr)
                if args.auto:
                    ans = ""
                else:
                    ans = input("   Enter=keep  r=redo  s=skip  q=quit > ").strip().lower()
                if ans == "r":
                    shutil.rmtree(pdir, ignore_errors=True)
                    continue
                break
            if ans == "s":
                shutil.rmtree(pdir, ignore_errors=True)
                continue
            manifest["poses"].append(dict(
                id=pose["id"], instruction=pose["text"], hand=pose["hand"], palm=pose["palm"],
                fingers=pose["fingers"],
                extra={k: v for k, v in pose.items() if k not in ("id", "text", "hand", "palm", "fingers")},
                frames=res["counts"], total_frames=total,
                start_timestamp_ns=res["start_ts_ns"], end_timestamp_ns=res["end_ts_ns"]))
            manifest["cameras"] = {str(k): dict(v, role=roles.get(str(k), "")) for k, v in sorted(recv.nodes.items())}
            write_manifest(sdir, manifest)
            comp.q.put(pdir)
            if ans == "q":
                break
    except KeyboardInterrupt:
        print("\nInterrupted.")
        rc = 130
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        if recv is not None:
            try:
                res = recv.stop_recording()
            except Exception:
                res = None
            recv.close()
            manifest["cameras"] = {str(k): dict(v, role=roles.get(str(k), "")) for k, v in sorted(recv.nodes.items())}
        if stopped:
            systemctl("start")
        print("Finishing compression ...")
        comp.finish()
        manifest["finished"] = datetime.now().isoformat(timespec="seconds")
        try:
            write_manifest(sdir, manifest)
        except OSError:
            pass
        signal.signal(signal.SIGTERM, old_term)
    print(f"Session saved in {sdir}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
