#!/usr/bin/env python3
"""Head-tracking watchdog for recordings: reads SteamVR's tracking service (XRService) log lines from the journal and
says when head tracking is failing, so a recording stops safely instead of running on into a broken headset.

Why (Dec 17, thread "Stop headset tracking crashes during recording"): twice during recordings (Dec 15 20:11 and
Dec 17 20:33 CET) XRService logged

    [CVP] Timed out after waiting for a response to a packet for more than 500 ms

The CVP (Qualcomm's vision accelerator that XRService's head tracking uses) never answered again: its "[CVPWrapper]
N CVP operations completed" progress lines stopped, "Keyframe processing queue is full" followed once a second, and
about ten minutes later tracking fell to IMU only ("[IMUFallback] Enabled") and stayed there (black passthrough, no
Steam menu) until SteamVR was restarted. The CVP line is the earliest sign, minutes before anyone sees a problem.

Faults (fault() returns one of these, or None):
    "cvp"       the CVP timed out. Stays until XRService starts again (only a SteamVR restart fixes it).
    "backlog"   KF_N "Keyframe processing queue is full" within KF_WIN s (tracking's map stopped keeping up).
                Stays until XRService starts again.
    "lost"      tracking on IMU only for longer than GRACE_S, not right after waking from standby. Clears when
                tracking comes back (the run still stops: the person saw the world freeze).
    "unstable"  BLIP_N short IMU-only drops within BLIP_WIN s. Stays until XRService starts again.

Not faults: the IMU-only moment after the headset wakes from standby (seen at every wake, recovers in ~3 s), and
anything while in standby.

The journal is read with `journalctl -t XRService` (as the SSH checks did). If it can't be read, the watchdog says so
(available() is False) and never blocks a run on its own: the recording works as before.
"""
import collections, os, re, shutil, subprocess, threading, time

PATTERN = (r"\[CVP\] (Timed out|System initialization done)|\[IMUFallback\] (Enabled|Disabled)|"
           r"Keyframe processing queue is full|Received on(Leave|Enter)Standby")

_RULES = (
    ("cvp_timeout", re.compile(r"\[CVP\] Timed out")),
    ("xr_start", re.compile(r"\[CVP\] System initialization done")),
    ("fallback_on", re.compile(r"SLAMConsole: \[IMUFallback\] Enabled")),
    ("fallback_off", re.compile(r"SLAMConsole: \[IMUFallback\] Disabled")),
    ("kf_full", re.compile(r"Keyframe processing queue is full")),
    ("wake", re.compile(r"Received onLeaveStandby")),
    ("sleep", re.compile(r"Received onEnterStandby")),
)

MESSAGES = {
    "cvp": "SteamVR's head tracking stopped working (its vision chip stopped answering). Restart SteamVR.",
    "backlog": "SteamVR's head tracking fell behind and is not catching up. Restart SteamVR.",
    "lost": "SteamVR lost head tracking (IMU only). If it does not come back, restart SteamVR.",
    "unstable": "SteamVR's head tracking keeps dropping out. Restart SteamVR.",
}


def classify(line):
    """The kind of an XRService log line that matters here, or None."""
    for kind, rx in _RULES:
        if rx.search(line):
            return kind
    return None


class Health:
    """The rules, fed with (kind, seconds) events; no I/O, so tests drive it directly."""
    GRACE_S = 4.0       # IMU-only for longer than this = lost (wake-ups recover in ~1-3 s)
    WAKE_S = 20.0       # IMU-only within this long after leaving standby is the normal wake-up
    KF_N, KF_WIN = 3, 10.0
    BLIP_N, BLIP_WIN = 3, 120.0
    LATCHED = ("cvp", "backlog", "unstable")

    def __init__(self):
        self.reset()

    def reset(self):
        self.latched = None            # a fault that only an XRService restart clears
        self.fallback_since = None
        self.asleep = False
        self.wake_t = None
        self.kf = collections.deque()
        self.blips = collections.deque()
        self.tripped = []              # every fault seen: (seconds, fault), first one first

    def _trip(self, t, fault):
        if fault in self.LATCHED and self.latched is None:
            self.latched = fault
        if not self.tripped or self.tripped[-1][1] != fault:
            self.tripped.append((t, fault))

    def feed(self, kind, t):
        if kind == "xr_start":         # a new XRService: a fresh CVP, a fresh start (its first moments are a wake-up)
            self.reset()
            self.wake_t = t
        elif kind == "cvp_timeout":
            self._trip(t, "cvp")
        elif kind == "kf_full":
            if self.asleep:
                return
            self.kf.append(t)
            while self.kf and t - self.kf[0] > self.KF_WIN:
                self.kf.popleft()
            if len(self.kf) >= self.KF_N:
                self._trip(t, "backlog")
        elif kind == "sleep":
            self.asleep, self.fallback_since = True, None
        elif kind == "wake":
            self.asleep, self.wake_t, self.fallback_since = False, t, None
        elif kind == "fallback_on":
            if self.asleep:
                return
            if self.fallback_since is None:
                # XRService logs "Enabled" once: one that starts in the wake-up window is timed from the window's end,
                # so the normal wake-up moment is no fault but a loss that lasts past it still is (review, Dec 18)
                start = t if self.wake_t is None else max(t, self.wake_t + self.WAKE_S)
                self.fallback_since = start
        elif kind == "fallback_off":
            if self.fallback_since is not None and t < self.fallback_since:
                pass                    # the wake-up moment ended inside its window: neither a fault nor a blip
            elif self.fallback_since is not None and t - self.fallback_since <= self.GRACE_S:
                self.blips.append(t)
                while self.blips and t - self.blips[0] > self.BLIP_WIN:
                    self.blips.popleft()
                if len(self.blips) >= self.BLIP_N:
                    self._trip(t, "unstable")
            self.fallback_since = None

    def fault(self, t):
        """The fault now (t = the same clock as the events), or None."""
        if self.latched:
            return self.latched
        if self.fallback_since is not None and not self.asleep and t - self.fallback_since > self.GRACE_S:
            self._trip(t, "lost")
            return "lost"
        return None


def xrservice_start_epoch(proc="/proc"):
    """When the running XRService started (Unix seconds), or None when it isn't running."""
    try:
        btime = None
        for line in open(os.path.join(proc, "stat")):
            if line.startswith("btime "):
                btime = int(line.split()[1])
        hz = os.sysconf("SC_CLK_TCK")
        best = None
        for pid in os.listdir(proc):
            if not pid.isdigit():
                continue
            try:
                if open(os.path.join(proc, pid, "comm")).read().strip() != "XRService":
                    continue
                st = open(os.path.join(proc, pid, "stat")).read()
                start = int(st.rsplit(")", 1)[1].split()[19]) / hz + btime
                best = start if best is None else max(best, start)
            except (OSError, ValueError, IndexError):
                continue
        return best
    except (OSError, ValueError, TypeError):
        return None


def parse_short_unix(line):
    """(epoch seconds, message) from a `journalctl -o short-unix` line, or (None, line)."""
    m = re.match(r"^(\d+\.\d+) \S+ [^:]+: (.*)$", line)
    if not m:
        return None, line
    return float(m.group(1)), m.group(2)


class HeadWatch:
    """Follows XRService's journal lines on a thread and keeps a Health. fault() is safe to call from any thread."""
    BACKLOG_TIMEOUT_S = 15.0
    UNFILTERED_S = 1800.0
    LOOKBACK_S = 86400.0

    def __init__(self, journalctl=None, on_fault=None, clock=time.time, log=None, since=None):
        self.journalctl = journalctl or shutil.which("journalctl")
        self.health = Health()
        self.lock = threading.Lock()
        self.on_fault = on_fault
        self.clock = clock
        self.log = log or (lambda msg: None)
        self.proc = None
        self.ok = False             # the journal could be read
        self.ready = threading.Event()
        self.events = []            # (epoch, kind) seen, for the manifest
        self._told = None
        self.stopping = False
        self.since = since          # read the log back to here (default: when XRService started)

    def available(self):
        return self.ok

    def _cmd(self, extra, grep=True):
        return [self.journalctl, "--no-pager", "-o", "short-unix", "-t", "XRService"] + \
            (["-g", PATTERN] if grep else []) + extra

    def _feed_line(self, line, now=None):
        t, msg = parse_short_unix(line.rstrip("\n"))
        kind = classify(msg)
        if kind is None:
            return
        t = t if t is not None else (now if now is not None else self.clock())
        with self.lock:
            self.health.feed(kind, t)
            self.events.append((round(t, 3), kind))
            del self.events[:-200]
        self._check(t)

    def _check(self, t=None):
        """t: the time to judge at (a backlog line's own time, so an old IMU-only moment that ended a second later
        isn't "lost" an hour on); None = now."""
        with self.lock:
            f = self.health.fault(self.clock() if t is None else t)
            new = bool(f) and f != self._told
            self._told = f
        if new:
            self.log(f"head tracking: {f}: {MESSAGES[f]}")
            if self.on_fault:
                try:
                    self.on_fault(f)
                except Exception as e:      # a callback must never kill the watcher
                    self.log(f"head tracking: callback failed: {e}")

    def fault(self):
        with self.lock:
            return self.health.fault(self.clock())

    def tripped_since(self, t0):
        """The first fault seen at or after t0 (Unix seconds), even if it has cleared since, or None."""
        with self.lock:
            return next((f for t, f in self.health.tripped if t >= t0), None)

    def summary(self):
        with self.lock:
            return dict(available=self.ok, fault=self.health.fault(self.clock()),
                        tripped=[[round(t, 3), f] for t, f in self.health.tripped], events=list(self.events[-50:]))

    def _run_backlog(self, since, until):
        """What XRService said since it started (a CVP timeout an hour ago still matters). Bounded in time."""
        for grep in (True, False):
            if not grep:        # unfiltered: XRService writes ~60 lines a second, so only the last half hour
                since = max(since, until - self.UNFILTERED_S)
            try:
                out = subprocess.run(self._cmd(["--since", f"@{since:.0f}", "--until", f"@{until:.0f}"], grep),
                                     capture_output=True, text=True, timeout=self.BACKLOG_TIMEOUT_S)
            except (OSError, subprocess.TimeoutExpired) as e:
                self.log(f"head tracking: earlier log not read ({e.__class__.__name__})")
                return
            if out.returncode == 0 or out.stdout:
                for line in out.stdout.splitlines():
                    self._feed_line(line)
                return
            if "pattern" not in (out.stderr or "").lower():    # an error other than "built without -g"
                self.log("head tracking: earlier log not read: " + (out.stderr or "").strip()[:200])
                return

    def start(self):
        """Starts following (from now) and reads back to XRService's start. Returns at once; ready is set when the
        backlog is in."""
        if not self.journalctl:
            self.log("head tracking watch off: no journalctl")
            self.ready.set()
            return self
        now = self.clock()
        since = self.since if self.since is not None else xrservice_start_epoch()
        if since is not None and self.since is None:
            since = max(since, now - self.LOOKBACK_S)   # a long-running XRService: the last day is enough
        try:
            self.proc = subprocess.Popen(self._cmd(["-f", "--since", f"@{now:.0f}"]), stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, text=True, bufsize=1)
        except OSError as e:
            self.log(f"head tracking watch off: {e}")
            self.ready.set()
            return self
        self.ok = True

        def follow():
            for line in self.proc.stdout:
                self.ready.wait(self.BACKLOG_TIMEOUT_S + 5)    # old lines first: the rules care about order
                self._feed_line(line)
            err = self.proc.stderr.read() if self.proc.stderr else ""
            if "pattern" in err.lower() and not self.stopping:        # journalctl without -g: follow unfiltered instead
                try:
                    with self.lock:
                        if self.stopping:
                            return
                        self.proc = subprocess.Popen(self._cmd(["-f", "--since", f"@{now:.0f}"], grep=False),
                                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                                     bufsize=1)
                    for line in self.proc.stdout:
                        self.ready.wait(self.BACKLOG_TIMEOUT_S + 5)
                        self._feed_line(line)
                except OSError:
                    pass
            if not self.stopping:
                self.ok = False         # the journal stopped: the watch can't see anything any more
                self.log("head tracking watch stopped: the journal can't be read (" + err.strip()[:160] + ")")

        def backlog():
            if since is not None:
                self._run_backlog(since, now)
            self.ready.set()
            self._check()

        threading.Thread(target=follow, daemon=True).start()
        threading.Thread(target=backlog, daemon=True).start()
        return self

    def tick(self):
        """Call now and then: an IMU-only stretch turns into "lost" by time alone, without a new log line."""
        self._check()

    def stop(self):
        with self.lock:
            self.stopping = True
            proc = self.proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except (OSError, subprocess.TimeoutExpired):
                    pass


def main(argv=None):
    """`headwatch.py [--seconds N]`: prints the head-tracking state now (and follows for N seconds). Read-only."""
    import argparse, json
    ap = argparse.ArgumentParser(description=main.__doc__)
    ap.add_argument("--seconds", type=float, default=0.0)
    a = ap.parse_args(argv)
    hw = HeadWatch(log=lambda m: print(m, flush=True)).start()
    hw.ready.wait(HeadWatch.BACKLOG_TIMEOUT_S + 2)
    end = time.time() + a.seconds
    while time.time() < end:
        hw.tick()
        time.sleep(0.5)
    print(json.dumps(hw.summary(), indent=1))
    hw.stop()
    return 1 if hw.fault() in Health.LATCHED else 0


if __name__ == "__main__":
    raise SystemExit(main())
