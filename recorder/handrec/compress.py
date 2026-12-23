"""Compress finished sessions on the headset right after recording (Trolli, B7), with encode_session.py, and offer
them to the PC through an outbox that the PC's puller (pc_pull.sh) reads over SSH.

How hard it works depends on the headset (compositor crashes Dec 14/15 came from heavy jobs while worn):
  hold   a run or the review screen is on: the encoder is paused (SIGSTOP), nothing is sent
  light  the headset may be worn: the encoder does not start, a running one is paused (SIGSTOP); the PC does not
         pull. Dec 17 17:44-18:02: one AV1 thread still took 112-134% CPU and 20 s after it started while Trolli
         wore the headset, SteamVR head tracking fell back to IMU only (passthrough black when turning)
  full   set down (not worn and no head motion for handrec.App.SET_DOWN_S): CPUs 0-3, nice 19, idle IO; the PC may pull.
         Until Dec 22 the wait was 10 minutes (software AV1, 4 threads). Dec 23 the headset slept about 6 minutes
         after it was set down, before the 10 minutes were up, so nothing was ever compressed: the hardware encoder
         needs little CPU, the wait is now 60 s (counted from the app start too). Raising SteamVR's screen-off
         timeout did not stop Steam's system suspend (Dec 23) and was removed; a cut-off encode resumes at the next chance
Training takes from Dec 22 are thinned while recording (every 3rd recorded frame in cam<n>.kept.raw, thinned.json;
Trolli: one data set, every 3rd frame, compressed) and go through the headset's hardware HEVC encoder (hevc_hw_qp26:
almost no CPU). Every kept frame is checked against its raw frame before kept.raw is deleted; a take that fails keeps
kept.raw and is tried again at the next start (the PC can also encode it: encode_session.py --codec hevc_sw_crf22).
Takes with all their frames (older sessions, the test set) are not touched here: they stay raw for the PC.

Outbox: ~/.local/state/trolli-tools/handrec/outbox/ (until Dec 19 ~/.local/state/handrec/outbox/, moved once)  state.json {"mode", "t"}  and  <session>.json per compressed session
({"path", "ok"}); the PC marks a pulled session with <session>.sent. A session enters the outbox only once its
visit is over ("Save and finish", or found from an earlier run): "Delete my recording" must still be able to
remove it before anything leaves the headset.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
THREADS = {"full": 4}           # only set down: never encode while the headset may be worn


def outbox_dir():
    """TT_HANDREC_OUTBOX (old HANDREC_OUTBOX), else ~/.local/state/trolli-tools/handrec/outbox. An outbox in the old
    place (~/.local/state/handrec/outbox) is moved there once; if that fails, the old one stays in use."""
    v = os.environ.get("TT_HANDREC_OUTBOX") or os.environ.get("HANDREC_OUTBOX")
    if v:
        return v
    state = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    new, old = os.path.join(state, "trolli-tools", "handrec", "outbox"), os.path.join(state, "handrec", "outbox")
    if os.path.isdir(old) and not os.path.exists(new):
        try:
            os.makedirs(os.path.dirname(new), exist_ok=True)
            os.rename(old, new)
        except OSError:
            return old
    return new


def encoder_path():
    for d in (HERE, os.path.dirname(HERE)):         # the kit puts it next to handrec/, the repo one level up
        p = os.path.join(d, "encode_session.py")
        if os.path.isfile(p):
            return p
    return None


CODEC = "hevc_hw_qp26"
KEPT = re.compile(r"cam(\d+)\.kept\.raw")


def needs_compress(session):
    """True while a thinned take in the session still has a kept.raw file: not encoded yet, cut off half way, failed,
    or encoded with the raw file still there (power went between compressed.json and the delete). encode_session
    skips the cameras that are done and removes what is left."""
    for r, _, fs in os.walk(session):
        if "frames.csv" in fs and any(KEPT.fullmatch(f) for f in fs):
            return True
    return False


def write_json(path, data):
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


class Compressor(threading.Thread):
    def __init__(self, mode=lambda: "full", codec=CODEC, delete_raw=True, encoder=None, outbox=None,
                 popen=subprocess.Popen, poll_s=1.0):
        super().__init__(daemon=True)
        self.mode, self.codec, self.delete_raw = mode, codec, delete_raw
        self.encoder = encoder or encoder_path()
        self.outbox = outbox or outbox_dir()
        self.popen, self.poll_s = popen, poll_s
        self.queue, self.lock, self.stop = [], threading.Lock(), False
        self.proc, self.paused, self.cancelled = None, False, None
        self.current, self.done, self.total = None, 0, 0     # progress of the session being compressed
        self.finished, self.failed = [], []
        self.released, self.results = set(), {}            # visit over / session -> ok
        self.tries, self.retry_at = {}, {}                 # session -> failed runs in this app run / when to try again
        self.last_out = time.monotonic()                   # the encoder's last line (watchdog)
        self.last_mode = None
        os.makedirs(self.outbox, exist_ok=True)

    # ---- queue
    def add(self, session, released=False):
        if os.path.isdir(session) and not any("frames.csv" in fs for _, _, fs in os.walk(session)):
            return          # nothing was recorded (stopped before the first take): nothing to compress (C7)
        if os.path.isdir(session) and not needs_compress(session):
            return          # no thinned take: an older raw session or the test set, left for the PC
        try:
            if json.load(open(os.path.join(session, "manifest.json"))).get("purpose") == "test":
                return      # the benchmark set stays raw: no codec effect in the test numbers (contract, Dec 18)
        except (OSError, ValueError):
            pass
        with self.lock:
            if released:
                self.released.add(session)
            if session not in self.queue and session != self.current:
                self.queue.append(session)

    def release(self, sessions):
        """The visit is over: its compressed sessions may go to the PC."""
        with self.lock:
            self.released.update(sessions)
            done = [s for s in sessions if s in self.results]
        for s in done:
            self._to_outbox(s)

    def cancel(self, session):
        """Before "Delete my recording": drop it from the queue, stop its encoder, take it out of the outbox."""
        with self.lock:
            if session in self.queue:
                self.queue.remove(session)
            self.released.discard(session)
            self.results.pop(session, None)
            if session == self.current and self.proc:
                self.cancelled = session
                self._signal(signal.SIGCONT)
                self._signal(signal.SIGTERM)
        try:
            os.remove(os.path.join(self.outbox, os.path.basename(session.rstrip("/")) + ".json"))
        except OSError:
            pass

    def _to_outbox(self, session):
        if not self.results.get(session) or not os.path.isdir(session):
            return
        write_json(os.path.join(self.outbox, os.path.basename(session.rstrip("/")) + ".json"),
                   dict(path=session, ok=True, codec=self.codec, t=time.time()))

    def add_pending(self, root):
        """Sessions recorded earlier and not compressed yet (app restart, stopped run)."""
        if os.path.isdir(root):
            for name in sorted(os.listdir(root)):
                p = os.path.join(root, name)
                if not os.path.isdir(p):
                    continue
                if needs_compress(p):
                    self.add(p, released=True)       # an earlier visit: over
                elif (any("compressed.json" in fs for _, _, fs in os.walk(p))
                      and not os.path.exists(os.path.join(self.outbox, name + ".json"))):
                    with self.lock:                  # compressed in an earlier run, never offered to the PC
                        self.released.add(p)
                        self.results[p] = True
                    self._to_outbox(p)

    @property
    def busy(self):
        return self.current is not None or bool(self.queue)

    def text(self):
        """One short line for the card or the done screen; None when idle."""
        n = len(self.queue) + (1 if self.current else 0)
        if not n:
            return None
        if self.paused or not self.current:
            return "Compressing · waits until the headset is set down"
        part = f" · take {min(self.done + 1, self.total)} of {self.total}" if self.total else ""
        return f"Compressing{part}" + (f" · {n} sessions" if n > 1 else "")

    def wants_awake(self):
        """The headset should not go to standby now: an encode is running (not paused) or waits only for its turn."""
        if self.mode() != "full":
            return False
        return (self.current is not None and not self.paused) or bool(self.queue)

    # ---- the worker
    MAX_TRIES = 3       # failed runs of one session per app run; the next app start tries again (add_pending)
    RETRY_S = 60.0
    STUCK_S = 600.0     # no line from the encoder for this long while it ran (not paused, not asleep): stopped, retried
    PUBLISH_S = 10.0    # state.json counts as fresh for 30 s (outbox_list): rewrite it this often, or on a change

    def publish(self):
        """Write state.json on a change, else every PUBLISH_S (it was rewritten every second, all day: review P1)."""
        now, st = time.time(), (self.mode(), self.busy)
        if st == getattr(self, "_published", None) and now - getattr(self, "_published_t", 0.0) < self.PUBLISH_S:
            return
        write_json(os.path.join(self.outbox, "state.json"), dict(mode=st[0], t=now, busy=st[1]))
        self._published, self._published_t = st, now

    def _retry_due(self):
        now = time.monotonic()
        with self.lock:
            for s, t in list(self.retry_at.items()):
                if now >= t and s not in self.queue and s != self.current:
                    del self.retry_at[s]
                    if os.path.isdir(s) and needs_compress(s):
                        self.queue.append(s)

    def run(self):
        while not self.stop:
            self.publish()
            mode = self.mode()
            if mode != self.last_mode:
                if self.busy or self.last_mode is not None:
                    print(f"compress: mode {mode}" + (f" ({len(self.queue) + (1 if self.current else 0)} sessions"
                                                      " waiting)" if self.busy else ""), file=sys.stderr)
                self.last_mode = mode
            self._retry_due()
            with self.lock:
                nxt = self.queue.pop(0) if self.queue and self.mode() == "full" else None
                self.current = nxt
            if nxt is None:
                time.sleep(self.poll_s)
                continue
            self.cancelled = None
            ok = self.compress(nxt)
            with self.lock:
                if self.cancelled != nxt:
                    self.results[nxt] = ok
                    (self.finished if ok else self.failed).append(nxt)
                    if not ok and not self.stop:
                        self.tries[nxt] = self.tries.get(nxt, 0) + 1
                        if self.tries[nxt] < self.MAX_TRIES:
                            self.retry_at[nxt] = time.monotonic() + self.RETRY_S
                            print(f"compress: {os.path.basename(nxt)} failed, again in {int(self.RETRY_S)} s "
                                  f"(try {self.tries[nxt] + 1} of {self.MAX_TRIES})", file=sys.stderr)
                        else:
                            print(f"compress: {os.path.basename(nxt)} failed {self.MAX_TRIES} times; its kept frames "
                                  "stay (next app start, or the PC: encode_session.py --codec hevc_sw_crf22)",
                                  file=sys.stderr)
                released = nxt in self.released
                self.current, self.done, self.total = None, 0, 0
            if ok and released:
                self._to_outbox(nxt)
        self.publish()

    def compress(self, session):
        if not self.encoder:
            print("compress: encode_session.py not found", file=sys.stderr)
            return False
        threads = THREADS["full"]
        gentle = (["nice", "-n", "19"] if shutil.which("nice") else []) + (["ionice", "-c", "3"] if shutil.which("ionice")
                                                                           else [])
        # The encoder is the hardware block; the CPU only pads the frames and decodes them once for the check: all of
        # it on cpus 0-3, niced, idle IO. No wall-clock kill: we SIGSTOP it while a take records.
        gentle = (["taskset", "-c", "0-3"] if shutil.which("taskset") else []) + gentle
        cmd = gentle + [sys.executable, self.encoder, session, "--codec", self.codec,
               "--threads", str(threads), "--cpus", "0-3", "--timeout-per-frame", "0"]
        cmd += [] if self.delete_raw else ["--keep-raw"]  # kept.raw goes once every frame passed (Trolli, Dec 22)
        print("compress: " + " ".join(cmd), file=sys.stderr)
        self.proc = self.popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               start_new_session=True)
        self.last_out = time.monotonic()
        reader = threading.Thread(target=self._read, args=(self.proc,), daemon=True)
        reader.start()
        quiet, t_prev, stuck = 0.0, time.monotonic(), False
        while self.proc.poll() is None:
            self._pace()
            time.sleep(min(self.poll_s, 0.25))
            now = time.monotonic()      # CLOCK_MONOTONIC: a suspended headset does not count
            if self.paused or self.last_out > t_prev:
                quiet = 0.0 if self.last_out > t_prev else quiet
            else:
                quiet += min(now - t_prev, 5.0)
            t_prev = now
            if self.stop or (quiet > self.STUCK_S and not stuck):
                if not self.stop:
                    stuck = True
                    print(f"compress: no word from the encoder for {int(quiet)} s: stopped, its take keeps its "
                          "frames", file=sys.stderr)
                self._signal(signal.SIGCONT)
                self._signal(signal.SIGTERM)
        reader.join(2)
        rc, self.proc, self.paused = self.proc.returncode, None, False
        return rc == 0

    def _read(self, proc):
        for line in proc.stdout:
            line = line.strip()
            self.last_out = time.monotonic()
            m = re.match(r"PROGRESS (\d+) (\d+)", line)
            if line.startswith("ALIVE "):
                continue
            if m:
                self.done, self.total = int(m.group(1)), int(m.group(2))
            elif line:
                print("compress: " + line, file=sys.stderr)

    def _pace(self):
        """Pause the encoder unless the headset is set down (worn again = paused within a poll)."""
        hold = self.mode() != "full"
        if hold and not self.paused:
            self._signal(signal.SIGSTOP)
            self.paused = True
        elif not hold and self.paused:
            self._signal(signal.SIGCONT)
            self.paused = False

    def _signal(self, sig):
        try:
            os.killpg(self.proc.pid, sig)
        except (OSError, AttributeError):
            pass

    def close(self):
        self.stop = True


# ---- keeping the processor awake while it encodes (screens stay off)
HOLD_UNIT = "handrec-encode-hold"
HOLD_MAX_S = 1800       # one hold at most (also the unit's RuntimeMaxSec: it ends even if the app dies)
HOLD_TOTAL_S = 3600     # all holds of one app run together
BATTERY_MIN = 30        # on battery below this percentage the headset is not held awake
HOLD_RETRY_S = 300.0    # after a refused hold


def _read(d, name):
    try:
        with open(os.path.join(d, name)) as f:
            return f.read().strip()
    except OSError:
        return ""


def battery(root="/sys/class/power_supply"):
    """(percent or None, on power): the battery's capacity, and whether a charger is in (online, or the battery says
    Charging/Full)."""
    pct, power = None, False
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return None, False
    for n in names:
        d = os.path.join(root, n)
        t = _read(d, "type")
        if t in ("Mains", "USB", "USB_PD", "USB_C") and _read(d, "online") == "1":
            power = True
        elif t == "Battery":
            c = _read(d, "capacity")
            if c.isdigit():
                pct = int(c)
            if _read(d, "status") in ("Charging", "Full"):
                power = True
    return pct, power


class SleepHold:
    """A logind sleep inhibitor (block) while the encoder works, so the headset does not suspend half way. The screens
    stay off: SteamVR's standby is not touched (be59881 raised its screen-off timeout instead: that woke SteamVR and did
    not stop the suspend). Started with systemd-run --user like the Dec 23 headset test (logind refuses it from an SSH
    session, accepts it from the user manager; Steam's suspend at its 300 s idle timer was then refused and the
    headset stayed in standby). RuntimeMaxSec caps every hold even if the app dies; the app stops a leftover at start."""

    def __init__(self, run=subprocess.run, clock=time.monotonic, battery=battery, log=None):
        self.run, self.clock, self.battery = run, clock, battery
        self.log = log or (lambda m: print("compress: " + m, file=sys.stderr))
        self.held_since, self.total, self.refused_t = None, 0.0, None
        self.held_wall = None           # time.time() of the hold's start: Steam's suspend lines since then

    @property
    def held(self):
        return self.held_since is not None

    def _cmd(self, cmd):
        try:
            return self.run(cmd, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError) as e:
            return subprocess.CompletedProcess(cmd, 1, "", str(e))

    def why_not(self):
        pct, power = self.battery()
        if not power and pct is not None and pct < BATTERY_MIN:
            return f"battery {pct}% (below {BATTERY_MIN}%, not charging)"
        if self.total >= HOLD_TOTAL_S:
            return f"held {int(self.total)} s in this app run already"
        if self.refused_t is not None and self.clock() - self.refused_t < HOLD_RETRY_S:
            return "refused a moment ago"
        return None

    def cleanup(self):
        self._cmd(["systemctl", "--user", "stop", HOLD_UNIT])

    def update(self, want):
        """want: the encoder works or waits for its turn, set down. Returns "on"/"off" on a change, else None."""
        now = self.clock()
        if self.held:
            used = now - self.held_since
            why = None if want else "done"
            if want and used >= min(HOLD_MAX_S, HOLD_TOTAL_S - self.total):
                why = f"time cap ({int(used)} s)"
            if want and not why:
                pct, power = self.battery()
                if not power and pct is not None and pct < BATTERY_MIN:
                    why = f"battery {pct}%"
            if why:
                self._cmd(["systemctl", "--user", "stop", HOLD_UNIT])
                self.total += used
                self.held_since = None
                self.log(f"sleep allowed again ({why}; held {int(used)} s)")
                return "off"
            return None
        if not want:
            return None
        why = self.why_not()
        if why:
            if getattr(self, "_last_why", None) != why:
                self.log(f"not holding the headset awake: {why}; an encode cut off by sleep resumes later")
                self._last_why = why
            return None
        cap = int(min(HOLD_MAX_S, HOLD_TOTAL_S - self.total))
        self._cmd(["systemctl", "--user", "stop", HOLD_UNIT])        # a leftover from a crash
        r = self._cmd(["systemd-run", "--user", "--collect", "--quiet", f"--unit={HOLD_UNIT}", "-p", f"RuntimeMaxSec={cap}",
                       "systemd-inhibit", "--what=sleep", "--mode=block", "--who=Trolli Tools hand recording",
                       "--why=compressing recordings", "sleep", str(cap)])
        if r.returncode:
            self.refused_t = now
            self.log(f"sleep hold refused ({(r.stderr or r.stdout).strip()[-160:]}); an encode cut off by sleep "
                     "resumes later")
            return None
        self.held_since, self._last_why, self.held_wall = now, None, time.time()
        self.log(f"holding the headset awake while it encodes (screens stay off; at most {cap} s)")
        return "on"


STEAM_SUSPEND = re.compile(r"CSleepController.*suspend", re.I)


def steam_suspend_refused(since, run=subprocess.run):
    """Did Steam try to suspend the headset since `since` (epoch s)? Dec 23 journal: CSleepController "suspend
    imminent in 30s", then it issues the suspend; logind refused it under our block and Steam did not try again. None
    when no journal can be read (the caller then decides without it)."""
    seen, read = False, False
    for extra in (["--user"], []):
        try:
            r = run(["journalctl", *extra, "--since", f"@{int(since)}", "--no-pager", "-o", "cat", "-g", "CSleepController"],
                    capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if r.returncode in (0, 1):          # 1: no match
            read = True
            seen = seen or any(STEAM_SUSPEND.search(line) for line in r.stdout.splitlines())
    return seen if read else None


# ---- the outbox, for the PC (handrec.py outbox, over SSH)
def outbox_list(outbox=None, stale_s=30.0):
    """{"may_send": bool, "ready": [{"name", "path"}]}: sessions compressed and not yet pulled. may_send is False
    while the headset may be worn or a take records (state "light"/"hold", fresh within stale_s)."""
    ob = outbox or outbox_dir()
    try:
        st = json.load(open(os.path.join(ob, "state.json")))
    except (OSError, ValueError):
        st = {}
    fresh = time.time() - st.get("t", 0) < stale_s
    may = not fresh or st.get("mode") == "full"       # no app running (stale state) = nobody records
    ready = []
    if os.path.isdir(ob):
        for f in sorted(os.listdir(ob)):
            if f.endswith(".json") and f != "state.json" and not os.path.exists(os.path.join(ob, f[:-5] + ".sent")):
                try:
                    d = json.load(open(os.path.join(ob, f)))
                except (OSError, ValueError):
                    continue
                if d.get("ok") and os.path.isdir(d.get("path", "")):
                    ready.append(dict(name=f[:-5], path=d["path"]))
    return dict(may_send=may, ready=ready)


def outbox_mark_sent(name, outbox=None):
    ob = outbox or outbox_dir()
    if "/" in name or not os.path.isfile(os.path.join(ob, name + ".json")):
        raise ValueError(f"not in the outbox: {name}")
    open(os.path.join(ob, name + ".sent"), "w").write(str(time.time()))
