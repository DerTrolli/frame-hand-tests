#!/usr/bin/env python3
"""Record labelled raw camera (luma) clips of hand poses from the camtap socket.

Usage: python3 record_poses.py [--out DIR] [--seconds 5] [--only id,id] [--auto]
       python3 record_poses.py --live [--tag NAME] [--seconds 5] [--only id,id]   score tracking on the headset, no images
       python3 record_poses.py --compare RUN1 RUN2                               two live runs side by side
Env:   FHT_CAMTAP_SOCK   override socket path
       FHT_NO_SYSTEMCTL=1  do not stop/start/restart fht-trackerd
       FHT_CONF_DIR      settings folder (default ~/.config/frame-hand-tracking), --live only

--live: temporarily points the tracker's UDP output at 127.0.0.1:<--live-port> (handtracking.conf: pc_host,
pc_driver_port, local_driver; the original file is restored byte for byte and the tracker restarted on exit), decodes
the hand packets and scores them like bench/score.py. Needs scoring.py and fht_wire.py next to this file.
"""
import argparse, csv, gzip, json, mmap, os, queue, re, shutil, signal, socket, struct
import subprocess, sys, threading, time, zlib
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang  # noqa: E402  (languages: voice/<lang>/, lang_<lang>.json)
VERSION = "1.3"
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
NEAR = "about 40 centimetres in front of your face, at chest height, elbow bent"
FAR = "with your arm stretched all the way out"
_SET = [  # (suffix, spoken/printed instruction, fingers up)
    ("open", "open hand, fingers spread", ALL),
    ("index_down", "open hand, fold only the index finger down", ("thumb", "middle", "ring", "pinky")),
    ("middle_down", "open hand, fold only the middle finger down", ("thumb", "index", "ring", "pinky")),
    ("ring_down", "open hand, fold only the ring finger down", ("thumb", "index", "middle", "pinky")),
    ("pinky_down", "open hand, fold only the little finger down", ("thumb", "index", "middle", "ring")),
    ("only_index", "only the index finger up, thumb tucked in", ("index",)),
    ("only_middle", "only the middle finger up, thumb tucked in", ("middle",)),
    ("fist", "make a fist, thumb outside", ()),
    ("pinch", "pinch thumb and index together, other fingers up", ("middle", "ring", "pinky")),
]


def _build():
    """Every one-hand pose for both hands (right first, then left), then the two-hand poses."""
    P = []

    def add(pid, text, hand, palm, fingers, **extra):
        P.append(dict(id=pid, text=text, hand=hand, palm=palm, fingers=fingers, **extra))

    for side, k in (("right", "r"), ("left", "l")):
        H = side.capitalize() + " hand"
        # Keep each hand on its own side: a single new hand near the middle gets its side from MediaPipe's
        # left/right guess, which is unreliable on these cameras (the baseline's left hand came out as the right).
        NEAR = f"about 40 centimetres in front of you, at chest height, a little to the {side} of your nose, elbow bent"
        for palm, key, txt in (("cameras", "toward", "palm facing you"),
                               ("away", "away", "back of the hand facing you")):
            for suf, t, up in _SET:
                add(f"{k}_{key}_{suf}", f"{H}, {txt}, {NEAR}: {t}.", side, palm, _f(up), distance="near")
        add(f"{k}_toward_open_far", f"{H}, palm facing you, {FAR}: open hand, fingers spread.",
            side, "cameras", _f(ALL), distance="far")
        add(f"{k}_toward_only_index_far", f"{H}, palm facing you, {FAR}: only the index finger up.",
            side, "cameras", _f(("index",)), distance="far")
        add(f"{k}_point_forward", f"{H}, {FAR}: point straight ahead with the index finger, "
            "like pointing at something across the room.", side, "sideways", _f(("index",)),
            fingertips="away", distance="far")
        add(f"{k}_open_fingers_away", f"{H}, {NEAR}: open hand, fingertips pointing straight ahead, away from you.",
            side, "sideways", _f(ALL), fingertips="away", distance="near")
        add(f"{k}_wave", f"{H}, open: wave slowly from side to side in front of you.",
            side, "cameras", _f(ALL), motion="wave", distance="near")
        add(f"{k}_bring_in", f"{H}: keep it in your lap during the countdown. At the long beep, raise it in front of "
            "you, open, palm facing you, and hold it there.", side, "cameras", _f(ALL), motion="bring_in",
            distance="near")
        add(f"{k}_turn_over", f"{H}, {NEAR}, open: slowly turn it over and back, palm facing you, then the back of "
            "the hand, again and again.", side, "turning", _f(ALL), motion="turn_over", distance="near")
        add(f"{k}_point_sweep", f"{H}, {FAR}: point with the index finger and slowly sweep from left to right, "
            "as if pointing at things around the room.", side, "sideways", _f(("index",)), fingertips="away",
            motion="sweep", distance="far")
    add("both_palms_facing", f"Both hands, {NEAR}: palms facing each other, fingertips pointing ahead.",
        "both", "sideways", _f(ALL), fingertips="forward", distance="near")
    return P


POSES = _build()


def _build_phase0():
    """Phase 0 bench session (about 15 minutes): pickup, left/right, two hands, re-finds and the Steam menu gesture.
    Every pose says which hands are up (hands: side -> palm), so the replay can score sides and pickups."""
    P = []
    NEAR = "about 40 centimetres in front of you, at chest height, elbow bent"

    def add(pid, text, hands, seconds, **extra):
        hand = "both" if len(hands) == 2 else (next(iter(hands)) if hands else "none")
        palm = next(iter(hands.values())) if len(set(hands.values())) == 1 else "mixed" if hands else "none"
        P.append(dict(id=pid, text=text, hand=hand, palm=palm, fingers=_f(ALL), hands=hands, seconds=seconds,
                      **extra))

    for side in ("right", "left"):
        H = side.capitalize()
        add(f"{side[0]}_alone_palm", f"{H} hand only, {NEAR}, a little to the {side}. Open, palm facing you.",
            {side: "cameras"}, 6)
        add(f"{side[0]}_alone_back", f"{H} hand only, same place. Open, back of the hand facing you.",
            {side: "away"}, 6)
        add(f"{side[0]}_center", f"{H} hand only, right in front of your nose. Open, palm facing you.",
            {side: "cameras"}, 6, where="center")
        add(f"{side[0]}_crossed", f"{H} hand only, reach across to the other side of your body. Open, palm facing you.",
            {side: "cameras"}, 6, where="crossed")
    for first, second in (("right", "left"), ("left", "right")):
        add(f"{second[0]}_joins", f"Raise your {first} hand and keep it up. At the long beep, raise your {second} "
            f"hand next to it, about a hand's width apart, palms facing you.",
            {first: "cameras", second: "cameras"}, 10, motion="join", first=first)
    add("both_close", f"Both hands up, side by side, a hand's width apart, palms facing you.",
        {"left": "cameras", "right": "cameras"}, 8)
    add("both_back", "Both hands up, side by side, backs of the hands facing you.",
        {"left": "away", "right": "away"}, 8)
    add("both_wide", "Both hands up, far apart, arms open wide, palms facing you.",
        {"left": "cameras", "right": "cameras"}, 8)
    for side, other in (("left", "right"), ("right", "left")):
        add(f"{side[0]}_refind", f"Both hands up. Keep the {other} hand up. Slowly put the {side} hand in your lap "
            f"and raise it again, twice.", {"left": "cameras", "right": "cameras"}, 14, motion="refind", moving=side)
    add("both_refind", "Both hands up. Slowly lower both hands into your lap, and raise them again, twice.",
        {"left": "cameras", "right": "cameras"}, 14, motion="refind", moving="both")
    for side in ("right", "left"):
        H = side.capitalize()
        add(f"{side[0]}_menu_back_pinch", f"{H} hand, back of the hand facing you. Pinch and let go, slowly, three "
            "times. The Steam menu should not open.", {side: "away"}, 10, motion="pinch", menu_expect=0)
        add(f"{side[0]}_menu_back_grab", f"{H} hand, back of the hand facing you. Pinch and hold, like grabbing "
            "something, until the next beep. The menu should not open.", {side: "away"}, 8, motion="grab",
            menu_expect=0)
        add(f"{side[0]}_menu_palm", f"{H} hand, palm towards your face. Wait one second, then pinch once and let "
            "go. The Steam menu should open. Close it afterwards.", {side: "cameras"}, 8, motion="pinch",
            menu_expect=1)
        add(f"{side[0]}_turn_over", f"{H} hand, {NEAR}, open. Slowly turn it over and back, again and again.",
            {side: "turning"}, 10, motion="turn_over")
        add(f"{side[0]}_point_sweep", f"{H} hand, arm stretched out. Point with the index finger and slowly sweep "
            "from left to right.", {side: "sideways"}, 10, motion="sweep")
        add(f"{side[0]}_only_middle", f"{H} hand, palm facing you. Only the middle finger up.",
            {side: "cameras"}, 5, fingers_up="middle")
    add("none", "Both hands in your lap, out of view. Keep still.", {}, 6)
    return P


PHASE0 = _build_phase0()
SETS = {"poses": POSES, "phase0": PHASE0}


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
        self.last_frame_t = None
        self.bufs = {}
        self.nodes = {}       # node -> dict(width,height,stride,pixelformat,num_planes)
        self.lock = threading.Lock()
        self.rec = None       # active recording: dict(files, csv rows, counts)
        self.stop_flag = False
        # Guest mode (record_shots.py --guest): only these nodes, and at most one lit frame per `lit_every_ns`.
        # The cameras alternate lit and black exposures (slam: two lit, one black; the phase differs between takes),
        # so a frame counts as lit by its brightness against the camera's recent brightest frame, never by position.
        self.keep_nodes = None   # set of node numbers, or None for all
        self.lit_every_ns = 0    # 0 = keep every frame
        self.peak = {}           # node -> recent brightest sampled level
        self.last_kept = {}      # node -> timestamp of the last kept frame
        self.recent = {}         # node -> buffer indexes of the last 3 frames (live view between clips)
        # Live hardware encode (livehw.py, record_shots --live-hw): frames go to the encoder instead of cam<node>.raw.
        self.live_cfg = None     # dict(bitrate="16M") or None = raw
        self.live_disabled = False   # set after two failed live takes: the rest of the run records raw
        self.live_failures = 0

    def set_filter(self, nodes=None, lit_every_ns=0):
        with self.lock:
            self.keep_nodes = set(nodes) if nodes is not None else None
            self.lit_every_ns = int(lit_every_ns)
            self.peak, self.last_kept = {}, {}

    def _keep_frame(self, node, ts, mm, o, w, h, st):
        """Guest-mode frame filter; returns (keep, reason). Cheap: about 260 sampled bytes per frame."""
        if self.keep_nodes is not None and node not in self.keep_nodes:
            return False, "camera"
        if not self.lit_every_ns:
            return True, ""
        end = o + (h - 1) * st + w
        sample = mm[o:end:4099]
        lvl = sum(sample) / max(len(sample), 1)
        pk = max(lvl, self.peak.get(node, 0.0) * 0.98)
        self.peak[node] = pk
        if lvl < max(3.0, 0.4 * pk):
            return False, "dark"
        last = self.last_kept.get(node)
        if last is not None and 0 <= ts - last < self.lit_every_ns:
            return False, "rate"
        self.last_kept[node] = ts
        return True, ""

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
        extra = (m[5],) + tuple(m[7:11])    # the camtap FrameMsg fields we don't use yet, saved for the IR-light
        # question (Trolli, Dec 19: the headset's IR lights switch on and off by themselves in dim window light)
        self.last_frame_t = time.monotonic()      # camera-loss check (record_shots Session.cams_problem)
        r3 = self.recent.setdefault(node, [])
        r3.append(index)
        del r3[:-3]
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
        if self.keep_nodes is not None or self.lit_every_ns:
            keep, why = self._keep_frame(node, ts, mm, o, w, h, st)
            if not keep:
                d = rec.setdefault("dropped", {})
                k = f"{node}:{why}"
                d[k] = d.get(k, 0) + 1
                return
        live = rec.get("live")
        tee = bool(rec.get("tee"))                         # headset test only (FHT_LIVE_TEE_RAW): ALSO write the raw file, to compare frame by frame
        if live is not None and tee:
            try:
                with self.lock:
                    if self.rec is rec:
                        live.submit(node, w, h, st, o, mm)
            except Exception:
                pass                                         # never lets the receiver thread die
            live = None                                      # the raw path below writes the rows and counts
        if live is not None:
            try:
                with self.lock:           # submit and row together: stop_recording must never see a frame without its row
                    rec_now = self.rec
                    if rec_now is None or rec_now.get("live") is not live:
                        return
                    if not live.submit(node, w, h, st, o, mm):    # not accepted (encoder behind or failed): no row, counted in finish
                        return
                    off = rec_now["off"].get(node, 0)
                    rec_now["off"][node] = off + w * h              # virtual offset: same layout rule as a raw file (readers check it)
                    rec_now["rows"].append((node, seq, ts, w, h, off) + extra)   # same columns as raw
                    c = rec_now["counts"]
                    c[node] = c.get(node, 0) + 1
                    tr = rec_now["ts"]
                    tr[0] = ts if tr[0] is None else min(tr[0], ts)
                    tr[1] = ts if tr[1] is None else max(tr[1], ts)
            except Exception as e:               # a bug in the live path must not kill the camera thread: the take fails at its end
                live.errors.append(f"receiver: {type(e).__name__}: {e}")
            return
        if st == w:
            img = mm[o:o + w * h]
        else:
            img = b"".join([mm[o + y * st:o + y * st + w] for y in range(h)])
        with self.lock:
            rec_now = self.rec
            if rec_now is None:
                return
            if os.environ.get("FHT_DISCARD_FRAMES"):   # load test: everything up to the disk write, then nothing is written
                c = rec_now["counts"]
                c[node] = c.get(node, 0) + 1
                tr = rec_now["ts"]
                tr[0] = ts if tr[0] is None else min(tr[0], ts)
                tr[1] = ts if tr[1] is None else max(tr[1], ts)
                return
            f = rec_now["files"].get(node)
            if f is None:
                f = open(os.path.join(rec_now["dir"], f"cam{node}.raw"), "wb")
                rec_now["files"][node] = f
                rec_now["off"][node] = 0
            off = rec_now["off"][node]
            f.write(img)
            rec_now["off"][node] = off + len(img)
            rec_now["rows"].append((node, seq, ts, w, h, off) + extra)
            c = rec_now["counts"]
            c[node] = c.get(node, 0) + 1
            tr = rec_now["ts"]
            tr[0] = ts if tr[0] is None else min(tr[0], ts)
            tr[1] = ts if tr[1] is None else max(tr[1], ts)

    def snapshot(self, node):
        """(width, height, luma bytes) of the brightest of the node's last three frames, or None. A live look
        between clips (the cameras alternate lit and black frames); the buffer may be refilled while it is read,
        which only blurs a picture used for "is a hand there and still"."""
        best = None
        for idx in list(self.recent.get(node, ())):
            b = self.bufs.get((node, idx))
            if b is None:
                continue
            w, h, st, o, mm = b.width, b.height, b.stride, b.data_off, b.mm
            if o + (h - 1) * st + w > len(mm):
                continue
            lvl = sum(mm[o:o + (h - 1) * st + w:4099])
            if best is None or lvl > best[0]:
                best = (lvl, b)
        if best is None:
            return None
        b = best[1]
        w, h, st, o, mm = b.width, b.height, b.stride, b.data_off, b.mm
        img = mm[o:o + w * h] if st == w else b"".join(mm[o + y * st:o + y * st + w] for y in range(h))
        return w, h, img

    FLUSH_S = 0.5   # written frames leave the page cache every half second (see _flusher)

    def _flusher(self, rec):
        """Writes the recording to disk in small steps and drops it from the page cache, so dirty pages never pile up.
        Dec 15: with gigabytes of dirty pages building up (dirty_ratio 20) SteamVR's realtime compositor thread was
        killed by SIGXCPU (RLIMIT_RTTIME) while the recorder wrote ~50 MB/s."""
        done = {}
        while True:
            last = rec.get("stopped")
            with self.lock:
                files = list(rec["files"].items())
                for _, f in files:
                    try:
                        f.flush()
                    except (OSError, ValueError):
                        pass
            for node, f in files:
                try:
                    fd = f.fileno()
                    os.fdatasync(fd)
                    end = rec["off"].get(node, 0)
                    os.posix_fadvise(fd, 0, end, os.POSIX_FADV_DONTNEED)
                    done[node] = end
                except (OSError, ValueError, AttributeError):
                    pass
            if last:
                return
            rec["wake"].wait(self.FLUSH_S)

    def start_recording(self, d):
        os.makedirs(d, exist_ok=True)
        live, tee, note = None, False, None
        if self.live_cfg and not self.live_disabled:
            try:
                import livehw
                cams = {n: (v["width"], v["height"]) for n, v in self.nodes.items()
                        if self.keep_nodes is None or n in self.keep_nodes}
                live = livehw.LiveTake(d, bitrate=self.live_cfg.get("bitrate", "16M"), cameras=cams)
            except Exception as e:                     # cannot even set up: this take records raw, the failure counts
                note = f"live encode could not start ({e}); this take is recorded raw"
                print("WARNING: " + note, flush=True)
                self.live_failures += 1
                if self.live_failures >= 2:
                    self.live_disabled = True
                live = None
            if live is not None and os.environ.get("FHT_LIVE_TEE_RAW"):
                tee = True
                print("WARNING: FHT_LIVE_TEE_RAW is set: raw AND live are written (test mode, uses a lot of disk)", flush=True)
        with self.lock:
            self.rec = dict(dir=d, files={}, off={}, rows=[], counts={}, ts=[None, None], dropped={},
                            wake=threading.Event(), live=live, tee=tee, note=note)
            rec = self.rec
            self.last_kept = {}
        if live is None or tee:                        # live takes write nothing while they run: nothing to flush
            rec["flusher"] = threading.Thread(target=self._flusher, args=(rec,), daemon=True)
            rec["flusher"].start()

    def live_dead(self):
        """Reason (str) once the running live take has a dead encoder, else None. Callers may stop the take early."""
        r = self.rec
        lt = r.get("live") if r else None
        try:
            return lt.dead() if lt is not None else None
        except Exception as e:
            return f"live check failed ({e})"

    def stop_recording(self):
        with self.lock:
            r, self.rec = self.rec, None
        if r is None:
            return None
        if r.get("flusher"):
            r["stopped"] = True
            r["wake"].set()
            r["flusher"].join(timeout=30)
        for f in r["files"].values():
            f.close()
        with open(os.path.join(r["dir"], "frames.csv"), "w", newline="") as f:
            wr = csv.writer(f)
            wr.writerow(["node", "seq", "timestamp_ns", "width", "height", "file_offset", "f5", "f7", "f8", "f9", "f10"])
            wr.writerows(r["rows"])
        out = dict(counts={str(k): v for k, v in sorted(r["counts"].items())},
                   start_ts_ns=r["ts"][0], end_ts_ns=r["ts"][1], dropped=dict(sorted(r.get("dropped", {}).items())))
        if r.get("note"):
            out["live_note"] = r["note"]
        if r.get("tee"):
            out["tee"] = True
        if r.get("live") is not None:
            try:
                res = r["live"].finish(r["counts"])
            except Exception as e:
                res = dict(ok=False, reason=f"finish failed ({type(e).__name__}: {e})", codec="", bytes=0, dropped={},
                           startup_dropped={}, samples={})
            out["live"] = dict(ok=res["ok"], reason=res["reason"], codec=res["codec"], bytes=res["bytes"],
                               dropped=res["dropped"], startup_dropped=res.get("startup_dropped", {}))
            out["samples"] = res["samples"]
            if res["ok"]:
                self.live_failures = 0                    # consecutive failures only
            else:
                self.live_failures += 1
                if self.live_failures >= 2:
                    self.live_disabled = True        # two bad takes in a row: the rest of the run records raw
                    out["live_switched_off"] = "live encode switched off after 2 failed takes in a row: recording raw from now on"
                    print("WARNING: " + out["live_switched_off"], flush=True)
        return out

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
        try:                     # low priority: never compete with the cameras or the hand tracker
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 15)
        except (AttributeError, OSError):
            pass
        while True:
            d = self.q.get()
            if d is None:
                return
            for name in sorted(os.listdir(d)):
                if name.endswith(".raw"):
                    p = os.path.join(d, name)
                    try:
                        co = zlib.compressobj(1)
                        with open(p, "rb") as src, open(p + ".z.part", "wb") as dst:
                            while True:
                                chunk = src.read(4 << 20)
                                if not chunk:
                                    break
                                dst.write(co.compress(chunk))
                            dst.write(co.flush())
                        os.replace(p + ".z.part", p + ".z")   # a stopped run leaves only .part, never a cut .z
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
    """The user's tracker settings, and a list (name, size, sha256) of the model files the tracker runs, so the bench
    replays with the same ones. Private: UmeTrack-derived models are CC BY-NC and never go in a repo."""
    home = os.path.expanduser("~")
    dev = os.path.join(sdir, "device")
    os.makedirs(dev, exist_ok=True)
    for f in ("handtracking.conf", "driver.txt"):
        src = os.path.join(home, ".config/frame-hand-tracking", f)
        if os.path.isfile(src):
            shutil.copy(src, dev)
    msrc = os.path.join(home, ".local/share/frame-hand-tracking/models")
    if os.path.isdir(msrc) and not os.environ.get("FHT_NO_SYSTEMCTL"):
        write_model_list(msrc, os.path.join(dev, "models.json"))


def write_model_list(msrc, path):
    """Which tracker models ran, by name, size and sha256, instead of a copy of them: the copy was ~115 MB in every
    session next to 9-15 MB of compressed video (PC check, Dec 16). The same hashes find the files again later."""
    import hashlib
    out = {}
    for root, _, files in os.walk(msrc):
        for f in sorted(files):
            fp = os.path.join(root, f)
            h = hashlib.sha256()
            with open(fp, "rb") as fh:
                for b in iter(lambda: fh.read(1 << 20), b""):
                    h.update(b)
            out[os.path.relpath(fp, msrc)] = dict(bytes=os.path.getsize(fp), sha256=h.hexdigest())
    with open(path, "w") as f:
        json.dump(dict(folder=msrc, files=out), f, indent=1, sort_keys=True)


def save_tracker_log(sdir, since):
    """The tracker's log during the run (controller-in-hand, cameras, hand finds) next to the report."""
    if not since or os.environ.get("FHT_NO_SYSTEMCTL"):
        return
    try:
        out = subprocess.run(["journalctl", "--user", "-u", "fht-trackerd", "--since", since, "--no-pager", "-o",
                              "short-monotonic"], capture_output=True, text=True, timeout=30).stdout
        with open(os.path.join(sdir, "tracker.log"), "w") as f:
            f.write(out)
    except Exception as e:  # the report matters more than the log
        print(f"warning: could not save the tracker's log: {e}", file=sys.stderr)


def systemctl(action):
    if os.environ.get("FHT_NO_SYSTEMCTL") == "1":
        return
    try:
        subprocess.run(["systemctl", "--user", action, "fht-trackerd"], check=False, timeout=30)
    except Exception as e:
        print(f"warning: systemctl {action} fht-trackerd failed: {e}", file=sys.stderr)


def after_pose(args):
    """What to do after a pose: keep it ("" ), redo ("r"), skip ("s") or quit ("q")."""
    if args.auto:
        return ""
    if args.hands_free:
        tone(990, 100), time.sleep(0.15), tone(990, 100)
        speak("Done. Next pose.")
        print("   kept (hands-free); next pose in 3 s. Ctrl-C stops and keeps what was recorded.", flush=True)
        time.sleep(3)
        return ""
    return input("   Enter=keep  r=redo  s=skip  q=quit > ").strip().lower()


_TONES = {}


def tone(freq=880, ms=150):
    """A short beep through PipeWire/PulseAudio (heard in the headset), if a player is there."""
    if _PLAYING["muted"]:
        return
    player = shutil.which("pw-play") or shutil.which("paplay")
    if not player or os.environ.get("FHT_NO_SYSTEMCTL"):
        print("\a", end="", flush=True)
        return
    key = (freq, ms)
    if key not in _TONES:
        import math, tempfile, wave
        path = os.path.join(tempfile.gettempdir(), f"fht_tone_{freq}_{ms}.wav")
        rate, n = 48000, int(48000 * ms / 1000)
        frames = bytearray()
        for i in range(n):
            env = min(1.0, i / 480, (n - i) / 480)  # 10 ms fade in/out, no clicks
            frames += struct.pack("<h", int(12000 * env * math.sin(2 * math.pi * freq * i / rate)))
        with wave.open(path, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(bytes(frames))
        _TONES[key] = path
    try:   # waits until played, plus a short gap: two beeps in a row must never sound on top of each other (user)
        subprocess.run([player, _TONES[key]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        pass
    time.sleep(0.12)


HAND_BREAK_S = 4.0


def hand_break(poses, i):
    """Before the first pose of the other hand: both hands out of view for longer than UmeFrame's 2 s window in which
    a hand found where the other side's hand was just lost is taken for that other hand (umetrack_backend.cpp,
    "MediaPipe sometimes calls a hand the wrong side"). Without the break the left hand was tracked as the right."""
    if i == 0 or poses[i - 1]["hand"] == poses[i]["hand"]:
        return
    print("\n   >>> Lower BOTH hands out of view (into your lap) ...", flush=True)
    speak("Switching hands. Lower both hands into your lap.")
    time.sleep(HAND_BREAK_S)


FIXED_PHRASES = ("Done. Next pose.", "Switching hands. Lower both hands into your lap.", "3, 2, 1.")


def voice_file(text):
    """Pre-recorded prompt for this text (make_voice.py), in $FHT_VOICE_DIR or voice/ next to this script."""
    import hashlib
    d = os.environ.get("FHT_VOICE_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice")
    name = hashlib.sha1(text.encode()).hexdigest()[:16] + ".wav"      # always the English text (lang.py)
    sub = lang.voice_subdir()
    if sub and (os.path.exists(os.path.join(d, sub, name)) or not os.path.exists(os.path.join(d, name))):
        return os.path.join(d, sub, name)
    return os.path.join(d, name)    # a line the language has no recording of yet: English rather than espeak


_PLAYING = {"proc": None, "muted": False}


def stop_audio():
    """"stop" was said: cut the sentence being played and say nothing more (B5: the voice went on for 10 s)."""
    _PLAYING["muted"] = True
    p = _PLAYING["proc"]
    if p is not None:
        try:
            p.kill()
        except OSError:
            pass


def cut_audio():
    """Cut the sentence being played, but keep speaking after it ("next" skips the intro, Dec 17; stop_audio's mute
    left the whole run silent)."""
    p = _PLAYING["proc"]
    if p is not None:
        try:
            p.kill()
        except OSError:
            pass


def unmute():
    _PLAYING["muted"] = False


def speak(text):
    """Spoken prompt, waiting until it has been said (so beeps never talk over it). A pre-recorded WAV first (the Frame
    has no speech tool), then spd-say, espeak-ng or espeak, slowed down and at full volume. Without any of them the
    printed text is all there is."""
    if (text or "").strip():   # every spoken line in the log (recorder.log, the app's journal): desk checks read it
        print("say: " + text.strip() + (" (muted)" if _PLAYING["muted"] else ""), file=sys.stderr, flush=True)
    if os.environ.get("FHT_NO_SYSTEMCTL") or not (text or "").strip():
        return False
    if _PLAYING["muted"]:
        return True
    wav = voice_file(text)
    if os.path.exists(wav):
        for player in ("pw-play", "paplay", "aplay"):
            if shutil.which(player):
                try:
                    p = subprocess.Popen([player, wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    _PLAYING["proc"] = p
                    try:
                        p.wait(timeout=60)
                    finally:
                        _PLAYING["proc"] = None
                    return True
                except (OSError, subprocess.TimeoutExpired):
                    pass
    print(f"voice missing: {text}", file=sys.stderr, flush=True)     # the dry run checks for these
    variants = (["spd-say", "--wait", "--rate", "-25", "--volume", "100", "--voice-type", "female1"],
                ["espeak-ng", "-s", "135", "-a", "200", "-g", "4", "-v", "en-us+f3"],
                ["espeak", "-s", "135", "-a", "200", "-g", "4", "-v", "en-us+f3"])
    for cmd in variants:
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd + [text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
                return True
            except (OSError, subprocess.TimeoutExpired):
                pass
    return False


def write_manifest(sdir, manifest):
    tmp = os.path.join(sdir, "manifest.json.tmp")
    with open(tmp, "w") as f:
        json.dump(manifest, f, indent=2)
    os.replace(tmp, os.path.join(sdir, "manifest.json"))


# --------------------------------------------------------------------------
# --live: score the tracker's own output (hand packets) on the headset, no camera images saved
# --------------------------------------------------------------------------
LIVE_PORT = 27880
LIVE_KEYS = ("pc_host", "pc_driver_port", "local_driver", "pause_when_controllers_active")
# What live mode takes over in handtracking.conf. pause_when_controllers_active = 0: with local_driver = 0 the Frame's
# driver sees no hands, so a controller that is merely on can be reported as "in hand"; the tracker then pauses that
# side and a hand it finds there can land on the other side (the first baseline run had no left hand at all).
SMOOTH_RE = re.compile(r"^(smooth|smoothing|meta_|aim_|interp_|max_hand_speed)")


def conf_dir():
    return os.environ.get("FHT_CONF_DIR") or os.path.join(os.path.expanduser("~"), ".config/frame-hand-tracking")


def conf_key(line):
    """Key of a 'key = value' line, parsed like UmeFrame's Config (inline ' #' comments), else None."""
    m = re.search(r"(^|\s)#", line)
    if m:
        line = line[:m.start()]
    if "=" not in line:
        return None
    return line.split("=", 1)[0].strip() or None


def parse_conf(text):
    """key -> value; later lines win, like UmeFrame's Config."""
    out = {}
    for line in text.splitlines():
        k = conf_key(line)
        if k:
            m = re.search(r"(^|\s)#", line)
            out[k] = (line[:m.start()] if m else line).split("=", 1)[1].strip()
    return out


def strip_keys(text, keys):
    return "".join(ln for ln in text.splitlines(keepends=True) if conf_key(ln) not in keys)


def live_settings(cdir, conf_text):
    c = parse_conf(conf_text or "")
    st = dict(backend=c.get("backend", "auto (default)"), umetrack_model=c.get("umetrack_model", "(default)"),
              umetrack_backbone=c.get("umetrack_backbone", "(default)"), fast_hands=None, driver_smoothing={})
    try:
        with open(os.path.join(cdir, "fast_hands")) as f:
            st["fast_hands"] = f.read().strip()
    except OSError:
        pass
    try:
        with open(os.path.join(cdir, "driver.txt")) as f:
            st["driver_smoothing"] = {k: v for k, v in parse_conf(f.read()).items() if SMOOTH_RE.match(k)}
    except OSError:
        pass
    return st


class LiveConf:
    """Points the tracker's output at us for the run and puts handtracking.conf back byte for byte afterwards."""

    def __init__(self, cdir, port):
        self.path = os.path.realpath(os.path.join(cdir, "handtracking.conf"))
        self.backup = self.path + ".live-backup"
        self.port = port
        self.original = None      # bytes, or None when there was no conf
        self.mode = None
        self.applied = False
        self.restored = False

    def restore_command(self):
        if self.original is None:
            return f"rm -f '{self.path}' '{self.backup}' && systemctl --user restart fht-trackerd"
        return f"cp -p '{self.backup}' '{self.path}' && systemctl --user restart fht-trackerd"

    def _write(self, data):
        d = os.path.dirname(self.path)
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, ".handtracking.conf.live-tmp")
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if self.mode is not None:
            os.chmod(tmp, self.mode)
        os.replace(tmp, self.path)

    def apply(self):
        if os.path.exists(self.backup):
            raise RuntimeError(f"{self.backup} exists: an earlier --live run did not restore your settings. Put them "
                               f"back first:\n    {self.restore_command()}")
        try:
            with open(self.path, "rb") as f:
                self.original = f.read()
            self.mode = os.stat(self.path).st_mode & 0o7777
        except FileNotFoundError:
            self.original = None
        if self.original is not None:   # the backup is on disk before anything is changed
            with open(self.backup, "wb") as f:
                f.write(self.original)
                f.flush()
                os.fsync(f.fileno())
        text = strip_keys((self.original or b"").decode("utf-8", "replace"), LIVE_KEYS)
        if text and not text.endswith("\n"):
            text += "\n"
        text += (f"# --- record_poses.py --live (temporary; the original is in {os.path.basename(self.backup)}) ---\n"
                 f"pc_host = 127.0.0.1\npc_driver_port = {self.port}\nlocal_driver = 0\n"
                 f"pause_when_controllers_active = 0\n")
        self.applied = True     # from here on restore() must run
        self._write(text.encode())

    def restore(self):
        """Idempotent. True when the conf is back exactly as it was."""
        if not self.applied or self.restored:
            return True
        try:
            if self.original is None:
                try:
                    os.unlink(self.path)
                except FileNotFoundError:
                    pass
                ok = not os.path.exists(self.path)
            else:
                self._write(self.original)
                with open(self.path, "rb") as f:
                    ok = f.read() == self.original
        except OSError as e:
            print(f"ERROR restoring {self.path}: {e}", file=sys.stderr)
            ok = False
        if ok:
            self.restored = True
            try:
                os.unlink(self.backup)
            except OSError:
                pass
            print(f"Restored {self.path} (byte for byte).")
        else:
            print(f"\n!!! COULD NOT RESTORE {self.path}. Run this to fix it:\n    {self.restore_command()}\n",
                  file=sys.stderr)
        return ok


class LiveReceiver(threading.Thread):
    """Reads the tracker's hand packets from UDP; while a pose is being recorded keeps the decoded hands."""

    def __init__(self, port):
        super().__init__(daemon=True)
        import fht_wire
        self.wire = fht_wire
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        except OSError:
            pass
        self.sock.bind(("127.0.0.1", port))
        self.sock.settimeout(0.2)
        self.lock = threading.Lock()
        self.rec = None
        self.stop_flag = False
        self.first = threading.Event()
        self.ok = self.ahead = self.dup = self.bad = 0

    def run(self):
        while not self.stop_flag:
            try:
                data = self.sock.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            pk = self.wire.decode(data, quats=False)
            with self.lock:
                if pk is None:
                    self.bad += 1
                    continue
                self.first.set()
                if pk["flags"] & self.wire.FLAG_AHEAD:     # look-ahead prediction of the next frame, not a measurement
                    self.ahead += 1
                    continue
                rec = self.rec
                if rec is None:
                    continue
                if pk["sequence"] in rec["seen"]:          # same packet twice (e.g. local + PC output both on)
                    self.dup += 1
                    continue
                rec["seen"].add(pk["sequence"])
                rec["packets"].append(pk)
                self.ok += 1

    def start_recording(self):
        with self.lock:
            self.rec = dict(seen=set(), packets=[])

    def stop_recording(self):
        with self.lock:
            r, self.rec = self.rec, None
        return r["packets"] if r else []

    def close(self):
        self.stop_flag = True
        try:
            self.sock.close()
        except OSError:
            pass


def frames_of(packets, k):
    return [dict(ts=p["timestamp_ns"], tracked=p["hands"][k]["tracked"], conf=p["hands"][k]["confidence"],
                 joints=p["hands"][k]["joints"] if p["hands"][k]["tracked"] else None) for p in packets]


def pose_summary(pose, packets):
    import scoring
    parts = []
    for k, side in enumerate(("left", "right")):
        if pose["hand"] in ("both", side):
            m = scoring.score_side(frames_of(packets, k), pose["fingers"])
            ttf = m["time_to_first_track_s"]
            parts.append(f"{side}: tracked {m['tracked_pct']:.0f}%, first {scoring.fmt(None if ttf is None else ttf * 1000)} ms, "
                         f"fingers {scoring.fmt(m.get('finger_acc_mean_pct'))}%")
    return "; ".join(parts)


def resolve_run(name):
    if os.path.isfile(os.path.join(name, "live_meta.json")):
        return name
    root = os.path.expanduser("~/hand-poses")
    hits = []
    for d in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        try:
            with open(os.path.join(root, d, "live_meta.json")) as f:
                if json.load(f).get("tag") == name:
                    hits.append(os.path.join(root, d))
        except (OSError, ValueError):
            pass
    if not hits:
        raise SystemExit(f"no live run '{name}': not a session dir with live_meta.json, and no run with that tag in {root}")
    return hits[-1]     # newest with that tag


def load_run(name):
    import scoring
    d = resolve_run(name)
    with open(os.path.join(d, "live_meta.json")) as f:
        meta = json.load(f)
    res = scoring.read_live_csv(os.path.join(d, "live_results.csv.gz"))
    scored = scoring.score_session(dict(poses=meta["poses"]), res)
    return d, meta, scored


def compare_runs(a, b):
    import scoring
    runs = []
    for n in (a, b):
        d, meta, scored = load_run(n)
        label = meta.get("tag") or os.path.basename(os.path.normpath(d))
        if any(label == r[0] for r in runs):
            label += " (" + os.path.basename(os.path.normpath(d)) + ")"
        runs.append((label, meta, scored))
    print(scoring.compare_report(runs))
    return 0


def run_live(args, poses, sdir):
    import scoring
    port = args.live_port
    wait = args.connect_timeout if args.connect_timeout is not None else 45.0
    cdir = conf_dir()
    os.makedirs(sdir, exist_ok=True)
    try:
        recv = LiveReceiver(port)           # bind first: nothing is touched if the port is taken
    except OSError as e:
        print(f"ERROR: cannot listen on 127.0.0.1:{port}: {e}", file=sys.stderr)
        return 1
    lc = LiveConf(cdir, port)
    meta = dict(tool="record_poses.py --live", version=VERSION, tag=args.tag, port=port, seconds=args.seconds,
                started=datetime.now().isoformat(timespec="seconds"), settings={}, poses=[])
    gz = None
    rc = 0
    restarted = False
    old_term = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(SystemExit(143)))
    old_hup = signal.signal(signal.SIGHUP, lambda *_: (_ for _ in ()).throw(SystemExit(129)))
    signal.signal(signal.SIGINT, signal.default_int_handler)   # also when started with SIGINT ignored (nohup, &)
    try:
        lc.apply()
        orig_text = (lc.original or b"").decode("utf-8", "replace")
        meta["settings"] = live_settings(cdir, orig_text)
        with open(os.path.join(sdir, "conf_used.conf"), "w") as f:   # no pc_host: that is the user's PC address
            f.write(strip_keys(orig_text, ("pc_host",)))
        print(f"{len(poses)} poses x {args.seconds:g}s. handtracking.conf now sends the tracker's hands to "
              f"127.0.0.1:{port} (original saved as {lc.backup}; restored when this ends).")
        restarted = True
        log_since = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        systemctl("restart")
        gz = gzip.open(os.path.join(sdir, "live_results.csv.gz"), "wt", newline="")
        wr = csv.writer(gz)
        wr.writerow(scoring.LIVE_HEAD)
        recv.start()
        print(f"Waiting for the tracker's first packet (up to {wait:g} s) ...")
        if not recv.first.wait(wait):
            print("ERROR: no hand packets from the tracker. Is SteamVR / XRService running (the tracker only sends "
                  "while camera frames arrive)? Check: journalctl --user -u fht-trackerd -n 30", file=sys.stderr)
            return 1
        print("Receiving.")
        for i, pose in enumerate(poses):
            while True:
                print("\n" + "=" * 70 + f"\n  [{i + 1}/{len(poses)}]  {pose['text'].upper()}\n" + "=" * 70)
                print(f"  labels: hand={pose['hand']} palm={pose['palm']} fingers={pose['fingers']}")
                if not args.auto:
                    hand_break(poses, i)
                    speak(pose["text"])
                    print("   get into position ...", flush=True)
                    time.sleep(args.prep)
                    if args.set == "phase0":
                        print("   3, 2, 1 ...", flush=True)
                        if not speak("3, 2, 1."):
                            time.sleep(3)
                    else:
                        for n in (3, 2, 1):
                            print(f"   {n} ...", flush=True)
                            tone(660, 120)
                            time.sleep(1)
                    print("   RECORDING", flush=True)
                    tone(990, 300)
                recv.start_recording()
                t0 = time.time()
                try:
                    while time.time() - t0 < pose.get("seconds", args.seconds):
                        time.sleep(0.02)
                finally:
                    pk = recv.stop_recording()
                print(f"   {len(pk)} packets. " + (pose_summary(pose, pk) if pk else ""))
                if not pk:
                    print("   warning: no packets received!", file=sys.stderr)
                ans = after_pose(args)
                if ans == "r":
                    continue
                break
            if ans == "s":
                continue
            for p in pk:
                for k, side in enumerate(("left", "right")):
                    wr.writerow(scoring.live_row(pose["id"], p["timestamp_ns"], side, p["hands"][k], p["sequence"], p["flags"]))
            meta["poses"].append(dict(
                id=pose["id"], instruction=pose["text"], hand=pose["hand"], palm=pose["palm"], fingers=pose["fingers"],
                extra={k: v for k, v in pose.items() if k not in ("id", "text", "hand", "palm", "fingers")},
                pose_set=args.set,
                packets=len(pk)))
            if ans == "q":
                break
    except KeyboardInterrupt:
        print("\nInterrupted.")
        rc = 130
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    except (RuntimeError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        rc = 1
    finally:
        old_int = signal.signal(signal.SIGINT, signal.SIG_IGN)   # nothing may interrupt the restore
        recv.close()
        ok = lc.restore()
        if restarted and ok:
            systemctl("restart")        # back to the user's own settings
        elif restarted:
            print("The tracker was NOT restarted with your settings; run the command above.", file=sys.stderr)
            rc = rc or 5
        if gz is not None:
            gz.close()
        signal.signal(signal.SIGTERM, old_term)
        signal.signal(signal.SIGHUP, old_hup)
        signal.signal(signal.SIGINT, old_int)
    save_tracker_log(sdir, locals().get("log_since"))
    meta.update(finished=datetime.now().isoformat(timespec="seconds"), packets_ok=recv.ok, packets_ahead=recv.ahead,
                packets_dup=recv.dup, packets_bad=recv.bad)
    if meta["poses"]:
        res = scoring.read_live_csv(os.path.join(sdir, "live_results.csv.gz"))
        scored = scoring.score_session(dict(poses=meta["poses"]), res)
        report = scoring.live_report(meta, scored)
        with open(os.path.join(sdir, "report.md"), "w") as f:
            f.write(report)
        print("\n" + report)
        kb = os.path.getsize(os.path.join(sdir, "live_results.csv.gz")) / 1024
        print(f"Session saved in {sdir} (live_results.csv.gz {kb:.0f} KB, report.md, conf_used.conf, live_meta.json); "
              "no camera images.")
    with open(os.path.join(sdir, "live_meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", help="session dir (default ~/hand-poses/<timestamp>)")
    ap.add_argument("--seconds", type=float, default=5, help="seconds per pose (a pose's own length wins)")
    ap.add_argument("--set", choices=sorted(SETS), default="poses",
                    help="pose list: poses (the finger kit) or phase0 (the ~15 min bench session)")
    ap.add_argument("--prep", type=float, default=None,
                    help="seconds to get into position after the prompt (default 2; 10 for --set phase0)")
    ap.add_argument("--only", help="comma separated pose ids")
    ap.add_argument("--hand", choices=("both", "right", "left"), default="both",
                    help="only the poses for this hand (two-hand poses are in every choice)")
    ap.add_argument("--auto", action="store_true", help="no prompts/countdown, keep every pose (tests)")
    ap.add_argument("--hands-free", action="store_true",
                    help="spoken prompts and countdown, no key presses: every pose is kept and the next one follows")
    ap.add_argument("--min-free-gb", type=float, default=3.0)
    ap.add_argument("--connect-timeout", type=float, default=None,
                    help="seconds to wait for the camtap connection (5) or, with --live, the first packet (45)")
    ap.add_argument("--live", action="store_true", help="score the tracker's own output on the headset; saves no images")
    ap.add_argument("--tag", help="name for this run (--live), e.g. the setting you are testing")
    ap.add_argument("--live-port", type=int, default=LIVE_PORT, help="UDP port the tracker is pointed at (--live)")
    ap.add_argument("--compare", nargs=2, metavar=("RUN1", "RUN2"),
                    help="print two live runs side by side: session dirs, or tags found under ~/hand-poses")
    args = ap.parse_args(argv)
    if args.compare:
        return compare_runs(*args.compare)

    POSE_LIST = SETS[args.set]
    poses = POSE_LIST
    if args.prep is None:
        args.prep = 10.0 if args.set == "phase0" else 2.0
    if args.only:
        want = [s.strip() for s in args.only.split(",") if s.strip()]
        known = {p["id"] for p in POSE_LIST}
        bad = [w for w in want if w not in known]
        if bad:
            print("unknown pose ids: " + ", ".join(bad) + "\nknown: " + ", ".join(sorted(known)), file=sys.stderr)
            return 2
        poses = [p for p in POSE_LIST if p["id"] in want]
    if args.hand != "both":
        poses = [p for p in poses if p["hand"] in (args.hand, "both")]

    sdir = args.out or os.path.join(os.path.expanduser("~/hand-poses"), datetime.now().strftime("%Y%m%d_%H%M%S") +
                                    ("_" + re.sub(r"[^A-Za-z0-9._-]+", "_", args.tag) if args.tag else ""))
    if args.live:
        return run_live(args, poses, sdir)
    if args.connect_timeout is None:
        args.connect_timeout = 5.0
    os.makedirs(sdir, exist_ok=True)
    est = sum(p.get("seconds", args.seconds) for p in poses) * EST_FPS_PER_NODE * EST_NODES * EST_BYTES_PER_FRAME
    free = shutil.disk_usage(sdir).free
    print(f"{len(poses)} poses, {sum(p.get('seconds', args.seconds) for p in poses):g} s recorded. Estimated {est / 1e9:.1f} GB uncompressed in total "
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
                    hand_break(poses, i)
                    speak(pose["text"])
                    print("   get into position ...", flush=True)
                    time.sleep(args.prep)
                    if args.set == "phase0":
                        print("   3, 2, 1 ...", flush=True)
                        if not speak("3, 2, 1."):
                            time.sleep(3)
                    else:
                        for n in (3, 2, 1):
                            print(f"   {n} ...", flush=True)
                            tone(660, 120)
                            time.sleep(1)
                    print("   RECORDING", flush=True)
                    tone(990, 300)
                recv.start_recording(pdir)
                t0 = time.time()
                try:
                    while time.time() - t0 < pose.get("seconds", args.seconds) and not recv.closed.is_set():
                        time.sleep(0.02)
                finally:
                    res = recv.stop_recording()
                total = sum(res["counts"].values())
                print(f"   recorded {total} frames {res['counts']}")
                if total == 0:
                    print("   warning: no frames received!", file=sys.stderr)
                ans = after_pose(args)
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
                pose_set=args.set,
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
