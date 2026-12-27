#!/usr/bin/env python3
"""Trolli Tools: the one SteamVR dashboard tab for the Frame's hand tools. The home page switches the input mode
(hand laser, gaze select, touch), turns the hand tracker on or off, holds the settings, and opens Hand Recording: an
in-headset recorder of training clips of other people's hands (and the owner's).

A dashboard tab "Hand Recording" walks a person through: their number (no names), room, light and position, the
consent text (spoken), and which shot groups to record. Recording runs hands-free: the hand tracking is off, so a card
floats in front of the head with a picture of the pose, the instruction, and the phase (get ready, 3-2-1, recording,
kept). Every group is its own session (record_shots.py --auto --guest --group N) that starts with a no-hands shot.
Whatever was recorded is kept, even if the person stops after a few groups; they can also delete their recording.
Between people, finished sessions can be moved to the SD card (verified, and only while nobody wears the headset).

    python3 handrec.py run                 start the app (needs SteamVR; handrec-panel next to this file)
    python3 handrec.py mode hand|gaze|touch|gaze+touch   set the shared input mode (no SteamVR needed)
    python3 handrec.py ghost-demo [--seconds 30]   the pose guide hands alone: a timed look, nothing recorded
    python3 handrec.py stop                stop a running recording from SSH (keeps what was recorded)
    python3 handrec.py render OUT          draw every screen and card as PNGs (review on a PC, no SteamVR)
    python3 handrec.py move-to-sd [--yes]  move finished sessions to the SD card from SSH

Files: sessions in ~/hand-shots (HANDREC_ROOT), pictures in $XDG_RUNTIME_DIR/handrec, kit assets in assets/.
"""
import argparse
import collections
import hashlib
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REC = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REC)
import compress  # noqa: E402
import eyecard  # noqa: E402
import eyes  # noqa: E402
import eyes3  # noqa: E402
import headwatch  # noqa: E402
import gamemodes  # noqa: E402
import ghost  # noqa: E402
import handcheck  # noqa: E402
import lang  # noqa: E402
import moves  # noqa: E402
import review  # noqa: E402
import coverage  # noqa: E402
import texts  # noqa: E402
import timeline  # noqa: E402
import theme  # noqa: E402
import trollimode  # noqa: E402
from canvas import Canvas, Font, Image  # noqa: E402
import record_poses as rp  # noqa: E402
import record_shots as rs  # noqa: E402

VERSION = "0.4.1"
PERSONS = [f"p{i}" for i in range(1, 11)]
# User (Dec 15 20:28 CET): no numbered room picker and no window-direction question. The app counts rooms itself
# (same room / new room), and light is two yes/no questions. Training only reads the session name; the measured
# brightness and infrared value of every take are in the manifest.
# Trolli (Dec 17): "natural light" (any daylight through a window, cloudy too) and "artificial light" (lamps), not
# "sunlight": a cloudy winter day is natural light, not sunshine. Same codes as before, so training stays the same.
LIGHTS = [("C", "Artificial light only"), ("A", "Natural light only"), ("S", "Natural and artificial light"),
          ("D", "Dark (headset infrared)"), ("E", "Dim, one lamp"), ("B", "Daylight, back to window")]


def light_key(sun, lamps):
    return ("S" if lamps else "A") if sun else ("C" if lamps else "D")
POSITIONS = ("sitting", "standing")
GROUP_TITLE = {k: t for k, t, _ in rs.GROUPS}
GROUP_IDS = {k: ids for k, _, ids in rs.GROUPS}
# Training takes keep every 3rd recorded frame and are then hardware-HEVC encoded on the headset (Trolli, Dec 22: one
# data set, every 3rd frame, compressed; docs/STORAGE-PLAN.md). No setting: there is no way back to raw for training.
# The test set keeps every frame, raw (its own lossless format is made on the PC).
KEEP_EVERY = 3
APP_FRAMES = "lit15"    # Dec 15: 30 a second plus writing made SteamVR's compositor miss deadlines; 15 is plenty
BYTES_PER_S = 15 * 2 * rp.EST_BYTES_PER_FRAME               # guest capture at lit15, about 32 MB/s


class Settings:
    """The app's settings, in ~/.config/trolli-tools/handrec.json (TT_HANDREC_CONFIG; old HANDREC_CONFIG still read;
    the folder follows TT_CONFIG / TROLLI_CONFIG, docs/SETTINGS.md)."""
    DEFAULTS = dict(version=2, start="voice", pause=2.0, voice=True, room=0, rooms=["Bedroom", "Living room"], keepawake=True, card="near", names={}, heights={}, consented={}, test_rooms=[], room_labels={}, bench_people={}, upper=True, intro=True,
                    ghost=False, lang="en", game="off", sounds=True, check=False, practice=True, help=False, help_home=True, test_option=False)   # game: docs/GAME-MODES.md, off by default   # lang: lang.LANGS (German guests, Dec 17)   # ghost: pose-guide hands (docs/GHOST-HAND.md), off until its first announced headset check passes   # compress/delete_raw: gone Dec 22 (training takes are always thinned + HEVC, KEEP_EVERY)   # keepawake: user OK Dec 15 22:59 CET, runs only   # help: the opt-in "Help improve hand tracking" area (Dec 20): recording, game modes, storage and their options live behind it; per headset, off on a fresh one, on for a headset that already has consents

    def __init__(self, path=None):
        self.path = path or trollimode.env("TT_HANDREC_CONFIG", "HANDREC_CONFIG") or os.path.join(
            trollimode.config_dir(), "handrec.json")
        self.v = dict(self.DEFAULTS)
        self.over = {}        # this run only (command line): read first, never written to the file
        try:
            saved = json.load(open(self.path))
            if saved.get("version", 1) < 2:     # v1 files froze start="hand" (the old default): voice now
                saved.pop("start", None)
            self.v.update({k: v for k, v in saved.items() if k in self.DEFAULTS})
            if "help" not in saved and saved.get("consented"):
                self.v["help"] = True       # already recording here: the flow stays as it was (Trolli, Dec 20)
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self.over[k] if k in self.over else self.v[k]

    def override(self, k, v):
        """A value for this run only, e.g. `record --no-voice`. B2 (Dec 15) saved voice=false this way."""
        self.over[k] = v

    def set(self, k, v):
        self.over.pop(k, None)
        self.v[k] = v
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path + ".tmp", "w") as f:
                json.dump(self.v, f, indent=1)
            os.replace(self.path + ".tmp", self.path)
        except OSError:
            pass


def installed(tool):
    """Whether gaze select or touch is installed (the installer's own status checks)."""
    home = os.path.expanduser("~")
    if tool == "gaze":
        return (os.path.exists(os.path.join(home, ".local/share/trolli-tools/gaze/VERSION")) or
                os.path.exists(os.path.join(home, "gazepinch/gazed.py")))
    return (os.path.exists(os.path.join(home, ".local/bin/touchd")) and
            os.path.exists(os.path.join(home, ".config/systemd/user/touchd.service")))


def tracker_active():
    if os.environ.get("FHT_NO_SYSTEMCTL") == "1":
        return True
    try:
        return subprocess.run(["systemctl", "--user", "is-active", "--quiet", "fht-trackerd"], timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return True


def default_root():
    return os.environ.get("HANDREC_ROOT") or os.path.expanduser("~/hand-shots")


def runtime_dir():
    d = os.environ.get("HANDREC_RUNTIME") or os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "handrec")
    os.makedirs(d, exist_ok=True)
    return d


def load_focus(path=None):
    """group -> reason, from focus.json next to this file: the groups the current model is weakest at."""
    try:
        d = json.load(open(path or os.path.join(HERE, "focus.json")))
        return {str(k): str(v) for k, v in d.get("focus", {}).items() if str(k) in GROUP_TITLE}
    except (OSError, ValueError, AttributeError):
        return {}


def group_seconds(g, posture=None):
    """Seconds recorded (what goes to disk)."""
    ids = rs.group_ids(g, posture=posture)
    return sum(rs.real_seconds(s["script"]) if s.get("script") else s["seconds"] for s in rs.SHOTS if s["id"] in ids)


def group_minutes(g, posture=None):
    """Whole group as it plays: the spoken script, the clips, getting into each pose and answering yes, the recorder
    start (timeline.py; Dec 17 the old count of clips and words said 2-3 minutes where groups 7+8 took over 10)."""
    return timeline.group_seconds(g, posture or "sitting") / 60


def visit_minutes(groups, posture=None, briefed=False):
    """What the Start button promises: the picked groups plus the one-time brief if it is still to come."""
    return timeline.visit_seconds(groups, posture or "sitting", briefed) / 60


def group_gb(g):
    return group_seconds(g) * BYTES_PER_S / 1e9


def room_slug(name):
    """The room in the session folder name: lower case letters and digits only ("Living room" -> "livingroom"), so
    the name's "_" fields stay as they are for training."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())[:20]


min_read_s = timeline.min_read_s


def has_frames(d):
    """True when any take in a session folder recorded frames (a frames.csv somewhere below it)."""
    return any("frames.csv" in files for _, _, files in os.walk(d))


def fmt_min(m):
    return f"{m:.0f} min" if m >= 1.5 else "1 min"


# --------------------------------------------------------------------------
# Storage: sessions on the headset, the SD card, moving between them
# --------------------------------------------------------------------------
def sessions(root):
    """[(name, dir, manifest)] of finished sessions (manifest has "finished"), oldest first."""
    out = []
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        d = os.path.join(root, name)
        if os.path.islink(d) or not os.path.isdir(d):
            continue
        try:
            man = json.load(open(os.path.join(d, "manifest.json")))
        except (OSError, ValueError):
            continue
        if man.get("finished"):
            out.append((name, d, man))
    return out


def dir_bytes(d):
    n = 0
    for base, _, files in os.walk(d):
        for f in files:
            try:
                n += os.path.getsize(os.path.join(base, f))
            except OSError:
                pass
    return n


def find_sd():
    """The SD card's mount point (the largest writable mmcblk mount), or None. HANDREC_SD overrides."""
    if os.environ.get("HANDREC_SD"):
        return os.environ["HANDREC_SD"]
    best = None
    try:
        lines = open("/proc/mounts").read().splitlines()
    except OSError:
        return None
    for line in lines:
        dev, mnt = line.split()[:2]
        mnt = mnt.replace("\\040", " ")
        if dev.startswith("/dev/mmcblk") and os.access(mnt, os.W_OK):
            free = shutil.disk_usage(mnt).free
            if best is None or free > best[0]:
                best = (free, mnt)
    return best[1] if best else None


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fsync_path(path):
    """fsync a file or folder (folders: their entries). Errors are left to the sha256 check."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


class Mover(threading.Thread):
    """Moves finished sessions to <sd>/hand-shots: copy into <name>.part, compare every file's sha256, rename, and
    only then delete the headset's copy. Waits while the headset is worn (worn() True), between files."""

    def __init__(self, root, sd, worn=lambda: False, skip=()):
        super().__init__(daemon=True)
        # skip: session names or paths (the compressor's queue holds paths; the visit's sessions stay so that
        # "Delete my recording" still finds them, review M1)
        self.root, self.sd, self.worn = root, sd, worn
        self.skip = {os.path.basename(os.path.normpath(x)) for x in skip if x}
        self.text, self.done_sessions, self.failed, self.finished, self.stop = "Starting", 0, [], False, False

    def run(self):
        try:
            os.nice(10)
        except OSError:
            pass
        try:
            todo = [s for s in sessions(self.root) if s[0] not in self.skip]
            dest_root = os.path.join(self.sd, "hand-shots")
            os.makedirs(dest_root, exist_ok=True)
            for k, (name, src, _) in enumerate(todo):
                if self.stop:
                    break
                self.text = f"Session {k + 1} of {len(todo)}: {name}"
                dst = os.path.join(dest_root, name)
                if os.path.exists(dst):
                    self.failed.append(f"{name}: already on the SD card, left on the headset")
                    continue
                tmp = dst + ".part"
                shutil.rmtree(tmp, ignore_errors=True)
                ok = True
                for base, _, files in os.walk(src):
                    rel = os.path.relpath(base, src)
                    os.makedirs(os.path.join(tmp, rel), exist_ok=True)
                    for f in sorted(files):
                        while self.worn() and not self.stop:
                            self.text = "Waiting: the headset is worn. The copy goes on when it is taken off."
                            time.sleep(1)
                        if self.stop:
                            ok = False
                            break
                        self.text = f"Session {k + 1} of {len(todo)}: {name}"
                        a, b = os.path.join(base, f), os.path.join(tmp, rel, f)
                        if os.path.islink(a):
                            continue
                        shutil.copyfile(a, b)
                        fsync_path(b)               # on the card for real before the source goes (M1)
                        if sha256(a) != sha256(b):
                            ok = False
                            self.failed.append(f"{name}/{rel}/{f}: copy differs")
                            break
                    if not ok:
                        break
                if not ok:
                    shutil.rmtree(tmp, ignore_errors=True)
                    continue
                for base, dirs, _ in os.walk(tmp):
                    for d in dirs:
                        fsync_path(os.path.join(base, d))
                fsync_path(tmp)
                os.rename(tmp, dst)
                fsync_path(dest_root)
                shutil.rmtree(src)
                self.done_sessions += 1
            self.text = (f"Moved {self.done_sessions} sessions to the SD card." +
                         (f" {len(self.failed)} problems: " + "; ".join(self.failed[:3]) if self.failed else ""))
        except Exception as e:   # shown on the storage screen; the headset copy stays where it is
            self.failed.append(str(e))
            self.text = f"Stopped: {e}"
        self.finished = True


# --------------------------------------------------------------------------
# Pictures
# --------------------------------------------------------------------------
def private_dir():
    """The owner's real pose pictures live outside the installed kit, so reinstalls and updates keep them."""
    return os.environ.get("HANDREC_PRIVATE") or os.path.expanduser("~/.local/share/trolli-tools/handrec-private")


class Assets:
    def __init__(self, folder, private=None):
        self.folder, self.private, self.fonts, self.pics = folder, private, {}, {}

    def font(self, style):
        if style not in self.fonts:
            self.fonts[style] = Font(self.folder, style)
        return self.fonts[style]

    def real_pose(self, shot_id):
        """A picture from a recording (not the kit's drawn stand-in, whose text is unreadable when small), or None."""
        real = self.__dict__.setdefault("real", {})
        if shot_id not in real:
            real[shot_id] = False
            for root in (self.private, self.folder):
                if root and os.path.isfile(os.path.join(root, "poses", shot_id + ".rgb")):
                    if root == self.private:            # Trolli's own hand-picked pictures
                        real[shot_id] = True
                    else:                               # the kit: index.json names the recording, None = stand-in
                        try:
                            with open(os.path.join(root, "poses", "index.json")) as f:
                                real[shot_id] = bool(json.load(f).get(shot_id))
                        except (OSError, ValueError):
                            pass
                    break
        return self.pose(shot_id) if real[shot_id] else None

    def pose(self, shot_id):
        if shot_id not in self.pics:
            self.pics[shot_id] = None
            for root in (self.private, self.folder):           # real pictures first, then the kit's stand-ins
                if not root:
                    continue
                try:
                    self.pics[shot_id] = Image(os.path.join(root, "poses", shot_id + ".rgb"))
                    break
                except (OSError, ValueError):
                    pass
        return self.pics[shot_id]

    def pose_frames(self, shot_id):
        """A moving pose (clap, crossing, ...) as up to 5 pictures, <id>.rgb then <id>.1.rgb .. <id>.4.rgb, played in
        turn on the card like a GIF (Trolli, Dec 16: one still picture of a moving pose was confusing)."""
        key = shot_id + "#frames"
        if key not in self.pics:
            first = self.pose(shot_id)
            frames = [first] if first else []
            for root in (self.private, self.folder):
                if not root or not frames:
                    continue
                more = []
                for k in range(1, 5):
                    try:
                        more.append(Image(os.path.join(root, "poses", f"{shot_id}.{k}.rgb")))
                    except (OSError, ValueError):
                        break
                if more:
                    frames += more
                    break
            self.pics[key] = frames
        return self.pics[key]


class Button:
    KINDS = {"normal": ("btn", "btn_sub", theme.CARD), "on": ("btn_on", "btn_on_sub", theme.ACCENT),
             "done": ("btn_done", "btn_done_sub", theme.GREEN), "red": ("btn_red", "btn_red_sub", theme.RED),
             "warn": ("btn_warn", "btn_warn_sub", theme.CARD),   # delete, switch off: ACCENT outline (review Dec 19)
             "off": ("dim", "dim", theme.BG)}     # can't be picked now (e.g. sitting only): outline, grey text

    def __init__(self, bid, x, y, w, h, label, sub="", kind="normal"):
        self.id, self.x, self.y, self.w, self.h = bid, x, y, w, h
        self.label, self.sub, self.kind = label, sub, kind

    def hit(self, x, y):
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h

    def draw(self, cv, assets):
        st, sub_st, fill = self.KINDS[self.kind]
        if self.kind == "off":
            cv.rect(self.x, self.y, self.w, self.h, theme.LINE, radius=16)     # STYLE.md: buttons 16 (audit Dec 19)
            cv.rect(self.x + 3, self.y + 3, self.w - 6, self.h - 6, fill, radius=13)
        elif self.kind == "warn":
            cv.rect(self.x, self.y, self.w, self.h, theme.ACCENT, radius=16)   # 4 px ACCENT outline on CARD
            cv.rect(self.x + 4, self.y + 4, self.w - 8, self.h - 8, fill, radius=12)
        else:
            cv.rect(self.x, self.y, self.w, self.h, fill, radius=16)
        f, fs = assets.font(st), assets.font(sub_st)
        if self.sub:
            top = self.y + (self.h - f.h - fs.h - 4) // 2
            cv.text(f, self.x + self.w // 2, top, self.label, anchor="c", max_w=self.w - 24)
            cv.text(fs, self.x + self.w // 2, top + f.h + 4, self.sub, anchor="c", max_w=self.w - 24)
        else:
            cv.text(f, self.x + self.w // 2, self.y + (self.h - f.h) // 2, self.label, anchor="c", max_w=self.w - 24)


def row(bids, x, y, w, h, gap=20):
    """Equal buttons in a row: [(id, x, y, w, h)]."""
    bw = (w - gap * (len(bids) - 1)) // len(bids)
    return [(b, x + i * (bw + gap), y, bw, h) for i, b in enumerate(bids)]


# --------------------------------------------------------------------------
# The SteamVR side
# --------------------------------------------------------------------------
class Panel:
    """handrec-panel as a child process: commands on its stdin, events from its stdout into `events`."""

    def __init__(self, exe, icon, w, h, no_tab=False):
        self.events = queue.Queue()
        self.sent = collections.deque(maxlen=64)        # the last commands (the self-test checks pictures with it)
        self.no_tab = no_tab                            # eye runs: no dashboard tab and thumbnail in SteamVR's menu
        self.p = subprocess.Popen([exe, str(w), str(h), icon] + (["--no-tab"] if no_tab else []), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  text=True, bufsize=1, errors="replace")   # a cut UTF-8 name never kills clicks
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.p.stdout:
                self.events.put(line.split())
        except (OSError, ValueError) as e:
            log(f"panel read stopped: {e}")
        self.events.put(["bye"])

    def send(self, line):
        self.sent.append(line)
        try:
            self.p.stdin.write(line + "\n")
            self.p.stdin.flush()
        except (OSError, ValueError):
            pass

    def close(self):
        self.send("quit")
        try:
            self.p.wait(timeout=8)         # the panel fades the grey out over 3 s (at most 4) before it ends
        except subprocess.TimeoutExpired:
            self.p.kill()


class FakeMode:
    """Stands in for /dev/shm/trolli-mode in tests and `render`."""

    def __init__(self, mode=0):
        self.m = mode

    def read(self):
        return self.m, 0

    def press(self, button):
        self.m = 0 if button == 0 else self.m ^ (1 if button == 1 else 2)
        return self.m


class FakePanel:
    """For tests and `render`: remembers the commands."""

    def __init__(self):
        self.events, self.sent = queue.Queue(), []

    def send(self, line):
        self.sent.append(line)
        w = line.split()
        if w and w[0] == "screen" and len(w) == 3:             # answers like handrec-panel, without the timing
            self.__dict__.setdefault("screen_shown", True)
            self.screen_shown = True
            self.events.put(["screen", w[1], "1.000", str(time.monotonic_ns())])
        elif w and w[0] == "screen-quick" and len(w) == 2:      # the panel's quick limits (eyes.QUICK)
            q = self.__dict__.setdefault("quick", eyes.QuickLimit(
                min(1.0, float(os.environ.get("HANDREC_EYE_SCALE") or 1.0))))     # a fake: shortened with the run
            why = q.ask(time.monotonic(), getattr(self, "screen_shown", False))
            self.events.put(["error", "screen-quick", "refused", why] if why else
                            ["screen", w[1], "1.000", str(time.monotonic_ns())])
        elif w and w[0] == "screen-off":
            self.screen_shown = False
            if "quick" in self.__dict__:
                self.quick.reset()
            self.events.put(["screen", "off", "done", str(time.monotonic_ns())])
        elif w and w[0] == "dot-file":
            self.events.put(["dot", "loaded"])
        elif w and w[0] == "dot" and len(w) == 5:
            self.events.put(["dot", w[1], w[2], str(time.monotonic_ns())])
        elif w and w[0] == "dot-hide":
            self.events.put(["dot", "off", "done", str(time.monotonic_ns())])
        elif w and w[0] == "eyecard" and len(w) == 7:
            self.events.put(["eyecard", w[2], w[3], str(time.monotonic_ns())])
        elif w and w[0] == "eyecard-hide":
            self.events.put(["eyecard", "off", "done", str(time.monotonic_ns())])
        elif w and w[0] == "readback":           # SteamVR's view as the real panel reports it, everything as wanted
            for name, sort, dist, width, alpha in (("screen", 30, 6.0, 48.0, 1.0), ("eyecard", 35, 1.3, 0.5, 0.85),
                                                   ("dot", 36, 1.3, 0.03, 1.0)):
                self.events.put(["readback", name, "visible=1", f"alpha={alpha:.3f}", "level=0.500", f"width={width:.3f}",
                                 f"sort={sort}", "device=0", f"dist={dist:.3f}", "x=0.000", "y=0.000",
                                 f"z={-dist:.3f}", "err=None"])
            self.events.put(["readback", "end", str(time.monotonic_ns())])

    def close(self):
        self.sent.append("quit")
        self.events.put(["bye"])        # as the real one: its stdout ends after "quit" (Dec 26 screen-check fault)


# --------------------------------------------------------------------------
# The app
# --------------------------------------------------------------------------
class App:
    def __init__(self, assets, panel, root, recorder_args=(), speak=None, tracker=None, voice=True, settings=None,
                 mode=None, is_installed=None, tracker_on=None):
        self.a, self.panel, self.root = assets, panel, root
        self.settings = settings or Settings()
        if not os.environ.get("HANDREC_LANG"):    # set: a render or test asked for a language (it wins)
            lang.set_current(self.settings["lang"])   # the voice, the panels and the recorder it starts (env)
        self.mode_file = mode
        self.is_installed = is_installed or installed
        self.tracker_on = tracker_on if tracker_on is not None else tracker_active()
        self.focus = load_focus()
        self.recorder_args = list(recorder_args)
        self.speak_fn = speak or rp.speak
        self.tracker = tracker or rp.systemctl
        self.rt = runtime_dir()
        self.ghost = None
        self.setup_ghost()
        self.seq = 0
        for f in os.listdir(self.rt):                    # pictures of an earlier run
            if f.endswith((".png", ".rgba")) and f.split("-")[0] in ("menu", "card", "cams"):
                try:
                    os.remove(os.path.join(self.rt, f))
                except OSError:
                    pass
        self.screen, self.buttons, self.voice_on = "home", [], voice
        self.voice_q = queue.Queue()
        self.speaking = False
        self.worn = None
        self.mover = None
        self.compressor = None            # compresses each session right after it is recorded (Trolli, B7)
        self.confirm = None
        self.games = gamemodes.Store()      # scores, ratings, favourites: this headset only
        self.game = None                    # the game of the run now or last on (None = plain app)
        self.tone_fn = rp.tone
        self.tone_lock = threading.Lock()
        self.new_visit()
        self.run_thread, self.proc, self.stop_requested = None, None, False
        self.card_state, self.card_pos = None, None
        self.standby, self.activity, self.dash_open = False, None, False
        self.lock = threading.RLock()
        if voice:
            threading.Thread(target=self._voice, daemon=True).start()

    # ---- state
    rating = None

    def new_visit(self):
        self.person, self.place, self.light, self.position = None, None, "C", "sitting"
        self.naming = False
        self.turned = False               # facing the usual way unless the person picks Turned
        self.sun = self.lamps = None       # the two light questions, unanswered until pressed
        rooms = self.rooms()
        self.place = room_slug(rooms[0]) if rooms else None     # the room used last, one tap to change
        self.selected = set(rs.SHORT_SET)   # the quick session; focus groups are marked and one tap away
        self._auto_pick = set(rs.SHORT_SET)     # what the app picked itself (replaced when the place changes)
        self.consent = None
        self.briefed = False              # the rules for every take are said once per visit, before the first take
        self.practicing, self.practiced = False, False      # practice run (nothing recorded), once offered per visit
        self.visit_sessions = []          # session folders recorded for this person in this visit
        self.game, self.game_choice = None, None     # one game (one mode, one score) per visit
        self.results = {}                 # group -> (kept, total, outcome)
        self.last_outcome = None

    # ---- game modes (gamemodes.py): the app only forwards the recorder's status and plays the tones asked for
    def play_events(self, events):
        for kind, seq in events or ():
            if kind == "tone" and self.settings["sounds"]:
                threading.Thread(target=self._tones, args=(seq,), daemon=True).start()

    def _tones(self, seq):
        with self.tone_lock:            # one sound at a time: two never play on top of each other
            for freq, ms in seq:
                try:
                    self.tone_fn(freq, ms)
                except Exception as e:      # a sound must never stop a recording
                    log(f"tone failed: {e}")
                    return

    # ---- the frozen test set (Trolli, Dec 18): a room marked "Test set only" records benchmark sessions, never
    # training data. Its sessions carry "bench" in the room slug and name (the trainer refuses them), purpose=test and
    # the person's hand details in the manifest, stay raw, and have no game.
    def is_test(self):
        return bool(self.place) and self.place in (self.settings["test_rooms"] or [])

    def avail(self, g, posture=None):
        return rs.group_available(g, posture or self.position) and (g not in rs.TEST_ONLY_GROUPS or self.is_test())

    def shown(self, g):
        """Every group shows in every build and setting (Trolli, Dec 19: the same groups and families everywhere);
        one that can't run here is greyed out with the reason (rs.group_note)."""
        return True

    def session_place(self):
        p = self.place or ""
        return rs.BENCH_TAG + p if self.is_test() and not p.startswith(rs.BENCH_TAG) else p

    def bench_person(self):
        return dict((self.settings["bench_people"] or {}).get(self.person) or {})

    def person_kind(self):
        """unseen = this person's hands are in no training session we know of (headset + the PC's list)."""
        return "seen" if any(r.get("person") == self.person and not coverage.is_bench(r.get("place", ""))
                             for r in self.coverage_records()) else "unseen"

    def has_recorded(self, person):
        """This person has a session on this headset or in the PC's list (any room, test or training)."""
        return any(r.get("person") == person for r in self.coverage_records())

    def offer_practice(self):
        """Before the first real take of the visit, for someone new: never recorded, or new to VR in the test set.
        Settings "practice": False turns the offer off."""
        if self.practiced or not self.settings["practice"]:
            return False
        return self.first_timer() or not self.has_recorded(self.person)

    def practice_takes(self, groups):
        """(group, shot ids) for the practice run: the no-hands start and the first take with hands of the first
        picked group that has one (free play and no-hands groups are left out), plus its second take if the first is
        short. About a minute, like the real thing."""
        for g in list(groups) + [g for g in rs.SHORT_SET if g not in groups]:
            if g in rs.TEST_ONLY_GROUPS or not rs.group_available(g, self.position):
                continue
            ids, secs = [], 0.0
            for t in rs.group_takes(g, self.position, self.person):
                for sh in (s for i in rs.PARTS.get(t, [t]) for s in rs.SHOTS if s["id"] == i):
                    if not sh["hands"] or sh.get("extra", {}).get("no_hands") or sh.get("extra", {}).get("free"):
                        continue
                    if ids and secs + sh["seconds"] > 75:
                        break
                    ids.append(sh["id"])
                    secs += sh["seconds"]
                if secs >= 40:
                    break
            if ids:
                return g, ["ref"] + ids
        return None, []

    def screen_practice(self, cv):
        if self.practiced:
            y = self.header(cv, "Practice done", "Start the real recording, or practice once more. "
                                                 "Nothing from the practice was saved.")
            return [("practice_go", 60, y + 40, 560, 150, "Practice again", "nothing is recorded"),
                    ("practice_skip", 660, y + 40, 560, 150, "Start recording", "the groups you picked", "on")]
        y = self.header(cv, "First time?", "Try a short practice run first: the same voice, ghost hands and steps as "
                                           "the real recording. Nothing is recorded.")
        return [("practice_go", 60, y + 40, 560, 150, "Practice first", "about a minute, nothing recorded", "on"),
                ("practice_skip", 660, y + 40, 560, 150, "Start recording", "skip the practice")]

    def first_timer(self):
        return self.is_test() and self.bench_person().get("vr_experience") == "none"

    def start_game(self):
        """At the start of a run: resolve the setting (a rotation picks the mode this person played least)."""
        if self.is_test() or self.practicing:       # no game in the test set (benchmark contract) or a practice
            self.game, self.game_choice = None, None
            return
        key = self.person or "p0"
        if self.game and self.game.key == key and self.game_choice == self.settings["game"]:
            self.game.sounds = bool(self.settings["sounds"])    # more groups in the same visit: same game, same score
            return
        if self.is_test():              # the frozen test set never plays a game
            self.game, self.game_choice = None, self.settings["game"]
            return
        mode = gamemodes.resolve(self.settings["game"], self.games, key)
        name = (self.settings["names"] or {}).get(self.person) or f"Person {key[1:]}"
        try:                            # what is already recorded (the PC's list too) is not "new" again
            self.games.import_records(key, self.coverage_records())
        except Exception as e:          # a broken list must never stop a run
            log(f"game: history not read ({type(e).__name__}: {e})")
        self.game = gamemodes.Game(mode, self.games, key, name, sounds=bool(self.settings["sounds"]),
                                   ctx=f"{self.place}+{self.light}") if mode else None
        self.game_choice = self.settings["game"]
        log(f"game: {mode or 'off'} (setting {self.settings['game']})")

    def game_intro(self):
        """Once per visit and mode: what the game is, on the card for a few seconds (no voice line yet: the voice
        files are rendered on the PC). Never before the person has heard the start line."""
        g = self.game
        if not g or g.intro_shown or self.stop_requested:
            return
        g.intro_shown = True
        st = dict(group=None, phase="note", shot="ref", title_meta="Game mode", head=f"{gamemodes.LABEL[g.mode]} mode",
                  text=g.intro_text(), bar=g.intro_bar(), since=time.time(), total=1, index=0, kept=0, hands={}, wide=True)
        self.show_card(st, (1, 1))
        if not os.environ.get("FHT_TEST_SECONDS"):
            time.sleep(min_read_s(g.intro_text()) + 1.5)

    def game_tip(self):
        """Where the next run earns the most points: the room and light this person has recorded least (a room or
        light never recorded first). Rooms marked test-only never count. None when there is no room yet."""
        try:
            places = [room_slug(r) for r in self.rooms() if not coverage.is_bench(room_slug(r))]
            best = gamemodes.best_setting(self.coverage_records(), self.person or "", places, [c for c, _ in LIGHTS],
                                          self.position or "sitting")
        except Exception as e:
            log(f"game: tip not made ({type(e).__name__}: {e})")
            return None
        if not best:
            return None
        return f"Most points next time · {self.room_label(best[0])} · {dict(LIGHTS)[best[1]]}"

    def game_chip(self, st):
        return self.game.chip(st) if self.game and self.screen == "running" else None

    def game_bar(self, st):
        return self.game.bar_text(st) if self.game and self.screen == "running" else None

    # ---- voice: one sentence at a time; a new screen drops what has not been said yet
    def say(self, text):
        log("say: " + (text or "") + ("" if self.voice_on and self.settings["voice"] else " (voice off)"))
        if not self.voice_on or not self.settings["voice"]:
            return
        while True:
            try:
                self.voice_q.get_nowait()
            except queue.Empty:
                break
        self.voice_q.put(text)

    def _voice(self):
        while True:
            t = self.voice_q.get()
            self.speaking = True
            lis = getattr(self, "pre_lis", None)
            guard = rs.spoken_commands(t)
            if lis:             # our own voice is not the person: only a clear "stop" counts meanwhile
                lis.speaking(True, guard=guard)
            try:
                self.speak_fn(t)
            except Exception:
                pass
            finally:
                self.speaking = self.voice_q.qsize() > 0
                if lis:
                    lis.speaking(False)

    # ---- drawing
    def _png(self, cv, kind):
        """Every picture gets a new file name: SteamVR's SetOverlayFromFile keeps showing the picture it once loaded
        for a path, so reusing names (menu-0/menu-1) froze the tab on two old pictures. Keeps the last few."""
        self.seq += 1
        ext = "rgba" if getattr(self, "gl", False) else "png"     # the panel's GL path: updated in place, no blink
        made = self.__dict__.setdefault("_made", {}).setdefault(kind, [])
        while len(made) >= 6:       # per kind: with the camera window at 3/s a shared counter left cards behind
            old = made.pop(0)
            if not os.environ.get("HANDREC_KEEP_CARDS"):     # dry run: keep all for review
                try:
                    os.remove(old)
                except OSError:
                    pass
        path = os.path.join(self.rt, f"{kind}-{self.seq}.{ext}")
        made.append(path)
        radius = self.CARD_RADIUS if kind in ("card", "cams") else 0     # the camera window is a card too (Dec 19)
        return cv.rgba(path, radius) if ext == "rgba" else cv.png(path, radius=radius)

    def show(self):
        with self.lock:
            cv = self.draw_screen()
            self.panel.send("menu " + self._png(cv, "menu"))

    def draw_screen(self):
        cv = Canvas(theme.MENU_W, theme.MENU_H, theme.BG)
        specs = list(getattr(self, "screen_" + self.screen)(cv))
        specs += self.nav()
        cv.text(self.a.font("dim"), theme.MENU_W - 60, theme.MENU_H - 30, "Trolli Tools " + VERSION, anchor="r")
        self.buttons = [Button(*s) for s in specs]
        for b in self.buttons:
            b.draw(cv, self.a)
        return cv

    def header(self, cv, title, sub=None):
        big = self.a.font("title")
        small = self.a.font("h2")       # a long title (German is longer) shrinks instead of ending in "..."
        long_ = big.width(lang.tr(title)) > 790
        cv.text(small if long_ else big, 60, 44 + (big.h - small.h) // 2 if long_ else 44, title, max_w=790)
        y = 44 + self.a.font("title").h + 14
        if sub:
            y = cv.paragraph(self.a.font("body"), 60, y, sub, theme.MENU_W - 120)
        return y + 10

    def who(self):
        bits = [self.person and ((self.settings["names"] or {}).get(self.person) or
                                 f"Person {self.person[1:]}"), self.place and self.room_label(self.place),
                dict(LIGHTS).get(self.light), self.position]
        return " · ".join(b for b in bits if b)

    # Trolli (Dec 16): with clicks broken there was no way back or out. Every screen has Back (one step up) and
    # Close (closes the tab's app) in the top right; a running recording has Stop there instead.
    BACK = {"review": "done", "tracker_off": "home", "settings": "home", "help": "settings", "options": "more", "more": "help", "open": "help", "person": "home", "place": "person", "consent": "place",
            "about": "place", "groups": "place", "height": "person", "done": "home", "confirm_delete": "done", "storage": "more", "games": "help", "rate": "done", "practice": "groups"}

    def nav(self):
        if self.screen == "running":
            return [("stop_run", 940, 28, 280, 76, "Stop recording", "", "red")]
        out = [("quit_app", 1050, 28, 170, 76, "Close")]
        if self.screen != "home":
            out.insert(0, ("back", 860, 28, 170, 76, "Back"))
        else:       # where Back sits elsewhere: the other language, named in itself, so a guest can find it
            out.insert(0, ("lang", 860, 28, 170, 76, self.other_lang()[1]))
        return out

    def other_lang(self):
        codes = [c for c, _ in lang.LANGS]
        code = codes[(codes.index(lang.current()) + 1) % len(codes)]
        return code, dict(lang.LANGS)[code]

    # ---- screens: each draws its text and returns its buttons
    def mode(self):
        if self.mode_file is None:
            try:
                self.mode_file = trollimode.TrolliMode(trollimode.env("TT_MODE_FILE", "TROLLI_MODE_FILE", default=trollimode.SHM))
            except OSError:
                return None
        m, _ = self.mode_file.read()
        return m if 0 <= m <= 3 else 0

    def screen_home(self, cv):
        self.header(cv, "Trolli Tools")
        f = self.a.font("dim")
        m = self.mode()
        self.shown_mode = m
        out = []
        cv.text(f, 60, 130, "How you point")
        tiles = [("mode:hand", "Hand laser", "point and pinch", m == 0, True),
                 ("mode:gaze", "Gaze select", "look and pinch", m is not None and bool(m & 1), self.is_installed("gaze")),
                 ("mode:touch", "Touch", "poke the panels", m is not None and bool(m & 2), self.is_installed("touch"))]
        for (bid, x, y, w, h), (_, title, sub, on, inst) in zip(row([t[0] for t in tiles], 60, 164, 1160, 130), tiles):
            out.append((bid, x, y, w, h, title, ("on · " if on else "") + sub if inst else "not installed",
                        "on" if on and inst else "normal"))
        cv.text(f, 60, 318, "Hand tracking")
        short = self.settings["help"] and self.settings["help_home"]    # a small Record shortcut once helping is on
        tw = 560 if short else 740
        out.append(("tracker", 60, 352, tw, 150, "Hand tracking is on" if self.tracker_on else "Hand tracking is off",
                    "tap to switch off" if self.tracker_on else "tap to switch on", "done" if self.tracker_on else "warn"))
        if short:
            out.append(("settings", 640, 352, 290, 150, "Settings", "help us improve"))
            out.append(("start", 950, 352, 270, 150, "Record", "help improve", "normal"))
        else:
            out.append(("settings", 800, 352, 420, 150, "Settings", "language, helping"))
        y = cv.paragraph(self.a.font("body"), 60, 540, "Your hands work as controllers while tracking is on. A double "
                                                       "blink changes how you point.", theme.MENU_W - 120)
        return out

    def screen_tracker_off(self, cv):
        self.header(cv, "Switch hand tracking off?", "Your hands stop working as controllers until it is switched on "
                                                     "again: then press the button with a controller, or restart "
                                                     "SteamVR. Recording switches it off and on by itself.")
        return [("home", 60, 560, 560, 140, "Keep it on", "", "done"),
                ("tracker_off", 660, 560, 560, 140, "Switch off", "hands stop working", "warn")]

    def screen_settings(self, cv):
        y = self.header(cv, "Settings")
        f = self.a.font("dim")
        out = []
        cv.text(f, 60, y, "Language")
        for (bid, x, yy, w, h), (code, name) in zip(row([f"set:lang:{c}" for c, _ in lang.LANGS], 60, y + 34, 560, 100),
                                                    lang.LANGS):
            out.append((bid, x, yy, w, h, name, "", "on" if lang.current() == code else "normal"))
        cv.text(f, 60, 520, "Help improve hand tracking")
        out.append(("help", 60, 554, 1160, 150, "Help improve hand tracking",
                    "On. Recording, game modes and storage are in here." if self.settings["help"] else
                    "Optional. Tap to see what it involves."))
        return out

    def dot_list(self, cv, y, items):
        """One sentence per bullet, a 12 px DIM dot (STYLE section 6: never orange); returns the y below."""
        body = self.a.font("body")
        for t in items:
            cv.rect(66, y + body.h // 2 - 6, 12, 12, theme.DIM)
            y = cv.paragraph(body, 96, y, t, theme.MENU_W - 156) + 6
        return y

    def screen_help(self, cv):
        if not self.settings["help"]:        # first visit: what it is, what stays private, then a choice
            y = self.header(cv, "Help improve hand tracking", "Our tracking learns from real hands. If you like, "
                                                              "you can record yours: about 12 minutes, in short parts. "
                                                              "You can stop at any time.")
            f = self.a.font("dim")
            cv.text(f, 60, y + 4, "What happens")
            y = self.dot_list(cv, y + 40, ["A voice and a floating card guide you.",
                                          "The cameras record your hands and part of the room.",
                                          "You can try a practice run first. Nothing is recorded."])
            cv.text(f, 60, y + 14, "What stays private")
            self.dot_list(cv, y + 50, ["No sound is recorded. Only a number, never your name.",
                                      "Nothing is sent by itself. You can look through every take first.",
                                      "You can delete your recording at any time."])
            return [("settings", 60, 640, 560, 130, "Not now", ""),
                    ("help_on", 660, 640, 560, 130, "Turn on", "then you can record", "on")]
        y = self.header(cv, "Help improve hand tracking", "Optional. You can stop at any time.")
        f = self.a.font("dim")
        out = [("start", 60, 230, 740, 200, "Record my hands", "new here? A practice run comes first", "on"),
               ("games", 840, 230, 380, 200, "Game mode", gamemodes.LABEL.get(self.settings["game"], "Off")
                + " · tap to choose")]
        out.append(("open", 60, 470, 560, 130, "Still open", "which recordings help most"))
        out.append(("more", 660, 470, 560, 130, "More options", "storage, voice, cameras"))
        return out

    # Trolli (Dec 20): "a 'still open' option that lists what would actually help: living room, dark, standing,
    # groups 1, 3, 5". Computed from every recording the headset knows about (coverage.py), never typed in by hand.
    LIGHT_WORDS = {"A": "natural light", "S": "natural + lamps", "C": "lamps only", "D": "dark"}

    def open_rows(self):
        """(rows, settings open, settings in all, the status line) for the Still open screen."""
        test = set(self.settings["test_rooms"] or [])
        rooms = [room_slug(r) for r in self.rooms() if room_slug(r) not in test]
        pc_path = os.path.join(private_dir(), coverage.FILE)
        pc = coverage.load(pc_path)
        here = [r for r in (coverage.record_of(n, m) for n, _, m in sessions(self.root)) if r]
        recs = coverage.merge(pc, here)
        rows, n_open, n_all = coverage.still_open(recs, rooms, focus=set(self.focus), minutes=group_minutes)
        only_here = len({r["session"] for r in here} - {r["session"] for r in pc})
        if pc:
            status = f"Counted: {len(pc)} group runs from the PC list and {only_here} only on this headset."
        else:
            status = (f"Not verified: the PC has not sent its list yet. Only this headset's recordings are counted "
                      f"({len(here)} group runs), so more may look open than really is.")
        return rows, n_open, n_all, status

    def screen_open(self, cv):
        rows, n_open, n_all, status = self.open_rows()
        y = self.header(cv, "Still open", "Where a new recording helps most: the room, the light, sitting or "
                                          "standing, and the groups nobody has recorded there yet.")
        fb, fd = self.a.font("h2"), self.a.font("dim")
        if not rows:
            cv.text(fd, 60, y + 20, "Every group is recorded in every room, light and posture.")
        for k, r in enumerate(rows[:coverage.SHOW_ROWS]):
            top = y + k * 84
            head = " · ".join(lang.tr(b) for b in (self.room_label(r["place"]), self.LIGHT_WORDS[r["light"]], r["position"]))
            sub = lang.tr("Groups") + " " + ", ".join(r["groups"]) + " · " + ", ".join(lang.tr(GROUP_TITLE[g]) for g in r["groups"])
            lang.mark([head, sub])          # already in this language: Canvas.text must not look them up again
            cv.text(fb, 60, top, head, max_w=theme.MENU_W - 120)
            cv.text(fd, 60, top + fb.h + 6, sub, max_w=theme.MENU_W - 120)
        if n_open > coverage.SHOW_ROWS:
            cv.text(fd, 60, theme.MENU_H - 150, f"{n_open - coverage.SHOW_ROWS} more settings are open too.")
        cv.paragraph(fd, 60, theme.MENU_H - 110, status, theme.MENU_W - 120)
        return []

    def screen_more(self, cv):
        y = self.header(cv, "More options")
        f = self.a.font("dim")
        free = shutil.disk_usage(self.root if os.path.isdir(self.root) else os.path.expanduser("~")).free
        people = int(free / (BYTES_PER_S * sum(group_seconds(g) for g in rs.SHORT_SET)))
        out = [("storage", 60, 150, 560, 130, "Storage", "SD card and free space"),
               ("options", 660, 150, 560, 130, "Recording options", "voice, ghost hands, cameras"),
               ("home_short", 60, 310, 560, 130, "Home shortcut", "shown on Home" if self.settings["help_home"] else "hidden"),
               ("test_option", 660, 310, 560, 130, "Test-set rooms", "shown when picking a room" if self.settings["test_option"]
                else "hidden when picking a room"),
               ("help_off", 60, 500, 560, 130, "Turn off", "hides Recording again")]
        cv.text(f, 60, 680, f"Free on the headset: {free / 1e9:.0f} GB, about {people} quick sessions.")
        return out

    def screen_options(self, cv):
        y = self.header(cv, "Recording options")
        f = self.a.font("dim")
        out = []
        cv.text(f, 60, y, "Each shot starts")
        for (bid, x, yy, w, h), (k, t, sub) in zip(row(["set:start:voice", "set:start:hand", "set:start:timer"], 60,
                                                       y + 34, 1160, 110),
                                                   [("voice", "When you say yes", "also: next, pause, stop"),
                                                    ("hand", "When you hold still", "like the eye calibration"),
                                                    ("timer", "After a short pause", "no waiting")]):
            out.append((bid, x, yy, w, h, t, sub, "on" if self.settings["start"] == k else "normal"))
        y += 170
        cv.text(f, 60, y, "Time to get into position")
        for bid, x, yy, w, h in row([f"set:pause:{v}" for v in (1, 2, 4, 6)], 60, y + 34, 560, 90):
            v = float(bid.rsplit(":", 1)[1])
            out.append((bid, x, yy, w, h, f"{v:.0f} s", "", "on" if self.settings["pause"] == v else "normal"))
        # Trolli (Dec 19): ghost hands and the hand check were only switchable over SSH. One row: the check needs the
        # ghost's places to score (Stars), so "On + check" turns both on.
        cv.text(f, 660, y, "Ghost hands")
        now = "off" if not self.settings["ghost"] else "check" if self.settings["check"] else "on"
        for bid, x, yy, w, h in row(["set:guide:off", "set:guide:on", "set:guide:check"], 660, y + 34, 560, 90):
            k = bid.rsplit(":", 1)[1]
            out.append((bid, x, yy, w, h, {"off": "Off", "on": "On", "check": "Check"}[k],
                        "turns green" if k == "check" else "", "on" if now == k else "normal"))
        y += 150
        cv.text(f, 60, y, "Voice")
        for bid, x, yy, w, h in row(["set:voice:on", "set:voice:off"], 60, y + 34, 560, 90):
            on = bid.endswith("on")
            out.append((bid, x, yy, w, h, "On" if on else "Off", "", "on" if self.settings["voice"] == on else "normal"))
        cv.text(f, 660, y, "Recording card")      # Trolli (B3): farther is nicer, but small rooms would clip walls
        for bid, x, yy, w, h in row(["set:card:near", "set:card:far"], 660, y + 34, 560, 90):
            k = bid.rsplit(":", 1)[1]
            out.append((bid, x, yy, w, h, "Near" if k == "near" else "Far", "1.3 m" if k == "near" else "1.8 m",
                        "on" if self.settings["card"] == k else "normal"))
        y += 150
        cv.text(f, 60, y, "Cameras recorded")     # Trolli (Dec 16): all four by default, for everyone
        for bid, x, yy, w, h in row(["set:upper:on", "set:upper:off"], 60, y + 34, 560, 90):
            on = bid.endswith("on")
            out.append((bid, x, yy, w, h, "All four" if on else "Lower two", "" if on else "none above head",
                        "on" if bool(self.settings["upper"]) == on else "normal"))
        cv.text(f, 660, y, "Intro and practice")   # Trolli (Dec 17): the same every run; "next" also skips it
        for bid, x, yy, w, h in row(["set:intro:on", "set:intro:off"], 660, y + 34, 560, 90):
            on = bid.endswith("on")
            out.append((bid, x, yy, w, h, "Once a visit" if on else "Skip", "" if on else "I know the rules",
                        "on" if bool(self.settings["intro"]) == on else "normal"))
        return out

    def setup_ghost(self):
        """The guide hands for runs, from the "ghost" setting (start, and the Settings row since Dec 19)."""
        gst, self.ghost = self.ghost, None
        if gst:
            gst.off()
        try:
            if self.settings["ghost"] and ghost.viewer_ok():     # the guide hands (Trolli, Dec 17), only where the viewer can show them
                shapes = ghost.write_shapes(os.path.join(self.rt, "ghost-shapes.txt"))
                self.ghost = ghost.Ghost(self.panel.send, lambda: self.position)
                self.panel.send("ghost-shapes " + shapes)
                log("ghost: guide hands on for runs (viewer can draw them)")
            elif self.settings["ghost"]:
                log("ghost: setting on, but the hand viewer can't draw guide hands (driver.txt hand_model off, or "
                    "an unpatched viewer): no guide")
        except Exception as e:      # e.g. a full runtime dir: the app runs on without the guide
            log(f"ghost: off ({type(e).__name__}: {e})")
            self.ghost = None

    def screen_person(self, cv):
        # Trolli (Dec 16): "P" was unclear; names help to tell people apart. Names stay in this headset's settings;
        # recordings only ever get the number (p1, p2, ...).
        naming = getattr(self, "naming", False)
        # Trolli (Dec 16): "Give a name" looked like it did nothing, and the pre-marked first person read as "this one
        # gets the name". So: nothing is marked, and naming says plainly what to do next.
        kb = getattr(self, "kb_for", None)
        saved = getattr(self, "name_saved", None)
        heighting = getattr(self, "heighting", False)
        sub = ("Tap the person whose height to change." if heighting else
               f"Type the name for Person {kb[1:]}, then press Done or Enter." if kb and not naming else
               "Tap the person who gets the name. A keyboard opens." if naming else
               f"Saved: {saved}. Tap your person to go on." if saved else
               "Tap your person to go on. Keep the same one in every room. To add a name, tap Give a name first.")
        y = self.header(cv, "Tap a person" if heighting else "Tap a person to name" if naming else f"Name Person {kb[1:]}" if kb else
                        "Who is recording?", sub)
        names = self.settings["names"] or {}
        counts = {}
        for _, _, man in sessions(self.root):
            counts[man.get("person")] = counts.get(man.get("person"), 0) + 1
        out = []
        for i, p in enumerate(PERSONS):
            x = 60 + (i % 5) * 236
            yy = y + 20 + (i // 5) * 170
            n = counts.get(p, 0)
            label = f"Person {i + 1}"
            name = names.get(p)
            out.append((f"person:{p}", x, yy, 216, 150, name[:12] if name else label,
                        "tap to name" if naming else (label + " · " if name else "") + (f"{n} groups" if n else "new"),
                        "on" if kb == p else "normal"))       # only the person being named is marked
        out.append(("name_person", 820, 660, 400, 90, "Cancel naming" if getattr(self, "naming", False)
                    else "Give a name", "", "on" if getattr(self, "naming", False) else "normal"))
        if not naming and not kb:       # Dec 20: the height is asked once per person; this changes it later
            out.append(("height_person", 400, 660, 400, 90, "Cancel" if getattr(self, "heighting", False)
                        else "Change height", "", "on" if getattr(self, "heighting", False) else "normal"))
        return out

    HEIGHTS = (1.50, 1.60, 1.70, 1.80, 1.90)

    def height_of(self, person=None):
        """The person's height in metres as tapped once (None: not asked yet, 0: "don't know")."""
        return (self.settings["heights"] or {}).get(person or self.person)

    def apply_arm(self):
        """The ghost's arm for this person (ghost thread, Dec 20: the generic arm is a median woman's; Trolli's
        stretched crossing went past it). Also used by the live check (same model)."""
        k = ghost.set_arm_scale(ghost.arm_scale_for_height(self.height_of() or None))
        log(f"ghost arm: scale {k:.2f} for {self.person} (height {self.height_of()})")
        return k

    def screen_height(self, cv):
        y = self.header(cv, "How tall are you?", "Tap the closest. The guide hands then reach as far as your arms. "
                                                 "Asked once.")
        out, now = [], self.height_of()
        for (bid, x, yy, w, h), m in zip(row([f"height:{int(m * 100)}" for m in self.HEIGHTS], 60, y + 40, 1160, 150),
                                         self.HEIGHTS):
            out.append((bid, x, yy, w, h, f"{m:.2f} m", "", "on" if now and abs(now - m) < 0.01 else "normal"))
        out.append(("height:0", 60, y + 230, 400, 90, "Don't know", "the guide keeps a medium arm",
                    "on" if now == 0 else "normal"))
        return out

    def screen_place(self, cv):
        y = self.header(cv, "Where are you?", self.who().split(" · ")[0] + ". A few quick questions about the room.")
        out = []
        typing = getattr(self, "kb_for", None) in ("room", "rename")
        note = getattr(self, "room_note", None)
        cv.text(self.a.font("dim"), 60, y, note if note else "Type the room's name, then press Done or Enter." if typing
                else "Room  ·  tap the room you are in")     # named rooms (Trolli, Dec 17), not numbers
        rooms = self.rooms()[:4]
        picked = self.place and any(room_slug(r) == self.place for r in rooms)
        # Dec 20: New room and Rename sit small on the label line, so the room tiles keep the whole width and a long
        # name ("Eltern-Schlafzimmer") stays readable
        tools = [("room_new", "New room", "room")] + ([("room_rename", "Rename", "rename")] if picked else [])
        for (bid, x, yy, w, h), (_, label, kb) in zip(row([t[0] for t in tools], 1220 - 210 * len(tools) -
                                                          16 * (len(tools) - 1), y - 14, 210 * len(tools) +
                                                          16 * (len(tools) - 1), 44, gap=16), tools):
            out.append((bid, x, yy, w, h, label, "", "on" if getattr(self, "kb_for", None) == kb else "normal"))
        f = self.a.font("btn")
        for (bid, x, yy, w, h), name in zip(row([f"room:{room_slug(r)}" for r in rooms], 60, y + 40, 1160, 84,
                                                gap=16), rooms):
            label = lang.tr(self.room_label(room_slug(name)))     # cut what is shown, after translating
            while f.width(label) > w - 24 and len(label) > 4:     # measured, not guessed
                label = label[:-2].rstrip() + "."
            test = room_slug(name) in (self.settings["test_rooms"] or [])   # Dec 20: a room set to test by mistake
            out.append((bid, x, yy, w, h, label, "test set only" if test else "",   # showed nothing on its tile
                        "on" if self.place == room_slug(name) else "normal"))
        y += 145
        for key, q, val in (("sun", "Natural light in the room? Daylight, also cloudy", self.sun),
                            ("lamps", "Artificial light on? Lamps, ceiling lights", self.lamps)):
            cv.text(self.a.font("dim"), 60, y, q)
            for bid, x, yy, w, h in row([f"{key}:yes", f"{key}:no"], 60, y + 34, 560, 80):
                out.append((bid, x, yy, w, h, bid.split(":")[1].capitalize(), "",
                            "on" if val is not None and val == (bid.endswith("yes")) else "normal"))
            y += 130
        cv.text(self.a.font("dim"), 640, y - 260, "Position")
        for bid, x, yy, w, h in row([f"pos:{p}" for p in POSITIONS], 640, y - 226, 580, 80):
            out.append((bid, x, yy, w, h, bid[4:].capitalize(), "", "on" if bid[4:] == self.position else "normal"))
        # Facing (Trolli, Dec 17): a turned session is the person's own choice for the whole visit, never a cue in
        # the middle; it puts "turned" into the session names (training reads it).
        cv.text(self.a.font("dim"), 640, y - 130, "Facing")
        for bid, x, yy, w, h in row(["facing:usual", "facing:turned"], 640, y - 96, 580, 80):
            out.append((bid, x, yy, w, h, "Usual way" if bid.endswith("usual") else "Turned", "",
                        "on" if getattr(self, "turned", False) == bid.endswith("turned") else "normal"))
        show_use = self.settings["test_option"] or self.is_test() or bool(self.settings["test_rooms"])   # helpers never see it
        if show_use:
            cv.text(self.a.font("dim"), 60, 646, "This room is for")
        for bid, x, yy, w, h in (row(["use:train", "use:test"], 60, 680, 800, 90) if show_use else []):
            out.append((bid, x, yy, w, h, "Training" if bid.endswith("train") else "Test set only",
                        "" if bid.endswith("train") else "never used for training",
                        "on" if self.place and self.is_test() == bid.endswith("test") else "normal"))
        out.append(("consent", 920, 680, 300, 90, "Next", "", "on" if self.place_ready() else "normal"))
        return out

    ABOUT = (("hand", "Your hands", (("slim", "Slim"), ("medium", "Medium"), ("heavy", "Broad")), "hand_build"),
             ("nails", "Nail polish on?", (("polish", "Yes"), ("none", "No")), "nails"),
             ("vr", "Used VR before?", (("none", "First time"), ("some", "Yes, before")), "vr_experience"))

    def screen_about(self, cv):
        """Test set only: three taps about the hands, kept with the test recordings (never in the session name)."""
        y = self.header(cv, "About your hands", "Three quick taps. They help us compare. They are kept with the "
                                                 "test recordings only.")
        me, out = self.bench_person(), []
        for key, q, opts, field in self.ABOUT:
            cv.text(self.a.font("dim"), 60, y, q)
            for (bid, x, yy, w, h), (val, label) in zip(row([f"{key}:{v}" for v, _ in opts], 60, y + 34, 1160, 80),
                                                        opts):
                out.append((bid, x, yy, w, h, label, "", "on" if me.get(field) == val else "normal"))
            y += 140
        ready = all(me.get(f) for _, _, _, f in self.ABOUT)
        out.append(("about_next", 920, 680, 300, 90, "Next", "", "on" if ready else "normal"))
        return out

    def rooms(self):
        """Room names, the one used last first. Old settings counted rooms ("room": 1): everything recorded so far
        was in the bedroom (Trolli, Dec 17), so room1 is the Bedroom."""
        out, seen = [], set()
        for r in self.settings["rooms"] or []:     # one entry per room, also for lists saved by 177b2c1 (Trolli, Dec 17:
            k = room_slug(r)                       # "Bedroom" twice, both picked together)
            if k and k not in seen:
                seen.add(k)
                out.append(r)
        return out

    def room_name(self, slug):
        if slug == "room1":
            return "Bedroom"
        return next((r for r in self.rooms() if room_slug(r) == slug), slug)

    def room_label(self, slug):
        """What a room is called on screen. Dec 20 (Trolli): a room can get a shown name of its own ("room_labels",
        {id: name} or {id: {lang: name}}) while its id, which is in its sessions' folder names, stays. A shown name
        is used as typed, in every language; without one, the room's name is translated as before."""
        lab = (self.settings["room_labels"] or {}).get("bedroom" if slug == "room1" else slug)
        if isinstance(lab, dict):
            lab = lab.get(lang.current() or "en") or lab.get("en") or next(iter(lab.values()), None)
        return lab or self.room_name(slug)

    def room_shown_taken(self, text, slug=None):
        """Another room already shows this name, in this language (Dec 20: a new "Schlafzimmer" next to the
        Bedroom that German shows as Schlafzimmer)."""
        want = re.sub(r"\s+", " ", text.strip().lower())
        for r in self.rooms():
            k = room_slug(r)
            if k == slug:
                continue
            shown = {self.room_label(k), lang.tr(self.room_label(k)), r}
            if want in {re.sub(r"\s+", " ", n.strip().lower()) for n in shown if n}:
                return True
        return False

    def room_has_takes(self, slug):
        """A session on this headset (or in the PC's list) was recorded in this room, test set rooms included."""
        if not slug:
            return False
        return any(r.get("place") in (slug, rs.BENCH_TAG + slug) for r in self.coverage_records())

    def rename_room(self, slug, text):
        """Dec 20 (Trolli): a new test room got the same name as another. A room without recordings gets the new name
        and id (a test room stays a test room). A room with recordings keeps its id, which is in its sessions' folder
        names, and gets the new name as its shown name (room_labels). False if refused."""
        text = text.strip()
        new = room_slug(text)
        self.room_note = None
        if not slug or not new:
            return False
        if (new != slug and any(room_slug(r) == new for r in self.rooms())) or self.room_shown_taken(text, slug):
            self.room_note = "That name is taken. Pick another."
            return False
        labels = dict(self.settings["room_labels"] or {})
        if self.room_has_takes(slug):
            labels[slug] = text
            self.settings.set("room_labels", labels)
            log(f"room {slug}: shown name changed, id kept")
            return True
        self.settings.set("rooms", [text if room_slug(r) == slug else r for r in self.rooms()])
        if slug in (self.settings["test_rooms"] or []):
            self.settings.set("test_rooms", [new if r == slug else r for r in self.settings["test_rooms"]])
        if slug in labels:
            labels.pop(slug)
            self.settings.set("room_labels", labels)
        self.place = new
        log(f"room renamed: {slug} -> {new}")
        return True

    def place_ready(self):
        return bool(self.place) and self.sun is not None and self.lamps is not None

    def screen_consent(self, cv):
        y0 = self.header(cv, "Before we start")
        body, dim = self.a.font("body"), self.a.font("dim")
        # German is longer: when the points would run into the I agree button (y 640), use the smaller font
        lines = sum(len(body._wrap(lang.tr(p), theme.MENU_W - 155)) for p in texts.CONSENT_POINTS)
        f = body if y0 + int(lines * body.h * 1.0) + 8 * len(texts.CONSENT_POINTS) <= 630 else dim
        y = y0
        for point in texts.CONSENT_POINTS:      # one short point per line
            cv.rect(66, y + f.h // 2 - 6, 12, 12, theme.DIM, radius=6)     # the card's bullet: not orange (no hand dot)
            y = cv.paragraph(f, 95, y, point, theme.MENU_W - 155, gap=1.0) + 8
        cv.text(self.a.font("dim"), 60, y + 10, self.who())
        return [("agree", 800, 640, 420, 120, "I agree", "and want to record", "on")]

    def screen_groups(self, cv):
        """Pick by family (Trolli, Dec 16 18:10 CET): first the Quick session or a family, then tick its small groups.
        Ticks stay when going back to the families; Start is on both pages."""
        sel = [g for g, _, _ in rs.GROUPS if g in self.selected]
        mins = visit_minutes(sel, self.position, not any(self.wants_brief(g) for g in sel))
        fam = getattr(self, "family", None)
        note = getattr(self, "group_note", None)
        out = []
        if fam is None:
            quick = [g for g in rs.SHORT_SET if self.avail(g)]
            first = ("Test set room: these recordings are only for testing, never for training. Every finished "
                     "group is kept." if self.is_test() else
                     "Still missing here: what this person has not recorded in this room and light. "
                     "Picks from all families add up. Every finished group is kept.")
            y = self.header(cv, "What to record?", note or first)
            th = min(150, (580 - y - 20) // 2)
            qm = visit_minutes(quick, self.position, not any(self.wants_brief(g) for g in quick))
            miss, _ = self.suggestion()     # Trolli, Dec 18: who, where, which light -> what is still missing
            mm = visit_minutes(miss, self.position, not any(self.wants_brief(g) for g in miss))
            if self.is_test():
                ts = self.test_set()
                tm = visit_minutes(ts, self.position, not any(self.wants_brief(g) for g in ts))
                out.append(("sel:test", 60, y + 10, 560, th, "Test set",
                            f"known poses, free play · {fmt_min(tm)}", "on" if set(sel) == set(ts) else "normal"))
            else:
                out.append(("sel:missing", 60, y + 10, 560, th, "Still missing here",
                            (f"groups {', '.join(miss)} · {fmt_min(mm)}" if miss else "nothing to suggest"),
                            "on" if miss and set(sel) == set(miss) else "normal"))
            out.append(("sel:short", 660, y + 10, 560, th, "Quick session",
                        f"palms, backs, crossing · {fmt_min(qm)}", "on" if set(sel) == set(quick) else "normal"))
            tiles = [(60, y + 20 + th), (460, y + 20 + th), (860, y + 20 + th)]
            for (x, yy), (key, head) in zip(tiles, rs.FAMILIES):
                gs = [g for g, _, _ in rs.GROUPS if rs.GROUP_FAMILY.get(g) == key and self.shown(g)]
                ok = [g for g in gs if self.avail(g)]
                picked = [g for g in gs if g in self.selected]
                sub = f"{len(gs)} groups · {len(picked) or 'none'} picked"      # same form, same count everywhere
                out.append((f"fam:{key}", x, yy, 360, th, head, sub))      # orange = picked groups only
            if sel:
                out.append(("sel:none", 60, 600, 270, 70, "None"))
        else:
            head = dict(rs.FAMILIES).get(fam, "")
            gs = [x for x in rs.GROUPS if rs.GROUP_FAMILY.get(x[0]) == fam and self.shown(x[0])]
            y = self.header(cv, head, note or ("Tap the groups you want. Back keeps your picks." +
                                               (" Needed = the hand model needs these most."
                                                if any(g in self.focus for g, _, _ in gs) else "")))
            rows = [gs[i:i + 4] for i in range(0, len(gs), 4)]
            th = min(145, (588 - y - 10) // len(rows) - 12)
            yy = y + 10
            for row in rows:
                for i, (g, title, ids) in enumerate(row):
                    x = 60 + i * 295
                    res = self.results.get(g)
                    n = len(rs.group_takes(g, self.position))
                    sub = f"{n} {texts.unit(g, self.position, n)} · {fmt_min(group_minutes(g, self.position))}"
                    if g in self.focus:
                        sub = f"Needed · {fmt_min(group_minutes(g, self.position))}"
                    here = self.done_here().get(g, {}).get("here", 0)
                    if here:                            # recorded before by this person in this room and light
                        sub = f"done here {here}× · {fmt_min(group_minutes(g, self.position))}"
                    if res:
                        sub = f"done · {res[0]} of {res[1]} kept"
                    off = not self.avail(g)
                    if off and not res:                 # Trolli, Dec 16: no lap takes while standing
                        sub = rs.group_note(g)
                    kind = "on" if g in self.selected else "done" if res else "off" if off else "normal"
                    label = f"{g}. {title}"
                    if self.a.font("btn").width(label) > 275 - 24:
                        label = title
                    out.append((f"group:{g}", x, yy, 275, th, label, sub, kind))
                yy += th + 12
            ok = {g for g, _, _ in gs if self.avail(g)}
            if not ok <= self.selected:     # only what would change something
                out.append(("sel:fam", 60, 600, 270, 70, "Pick all"))
            if ok & self.selected:
                out.append(("sel:famnone", 350 if out[-1][0] == "sel:fam" else 60, 600, 200, 70, "None"))
        if self.results:            # Back is in the top right; Finish only once something was recorded
            out.append(("done", 60, 690, 300, 80, "Finish"))
        if sel:
            nums = sorted(sel, key=lambda g: int(g) if g.isdigit() else 99)
            what = (f"Group {nums[0]}" if len(nums) == 1 else "Groups " + ", ".join(nums)) if len(nums) <= 4 else f"{len(nums)} groups"
            # Dec 20 (Trolli): "4 groups" hid that the quick set was still picked; the numbers show what will run
            out.append(("go", 800, 600, 420, 170, "Start", f"{what} · about {fmt_min(mins)}", "on"))
        return out

    def screen_running(self, cv):
        self.header(cv, "Recording", "Follow the voice and the card in front of you. Hand tracking is paused "
                                     "while we record, and comes back by itself.")
        cv.text(self.a.font("body"), 60, 600, 'Say "pause" to rest, or "stop" to end, at any time.')
        return []

    def screen_games(self, cv):
        y = self.header(cv, "Game mode", "Scores stay on this headset. Points never depend on the hand finder.")
        f = self.a.font("dim")
        cur = self.settings["game"]
        cv.text(f, 60, y, "Mode")
        out = []
        subs = gamemodes.SHORT
        for (bid, x, yy, w, h), c in zip(row([f"set:game:{c}" for c in gamemodes.CHOICES], 60, y + 34, 1160, 110, gap=16),
                                         gamemodes.CHOICES):
            out.append((bid, x, yy, w, h, gamemodes.LABEL[c], subs[c], "on" if cur == c else "normal"))
        y += 170
        y = cv.paragraph(self.a.font("body"), 60, y, gamemodes.BLURB.get(cur, ""), theme.MENU_W - 120)
        y += 14
        cv.text(f, 60, y, "Sounds")
        for (bid, x, yy, w, h), on in zip(row(["set:sounds:on", "set:sounds:off"], 60, y + 34, 440, 80), (True, False)):
            out.append((bid, x, yy, w, h, "On" if on else "Off", "", "on" if bool(self.settings["sounds"]) == on else "normal"))
        y2 = y + 128
        cv.text(f, 60, y2, "Ratings (all people)")
        for k, (m, (avg, n)) in enumerate(self.games.averages().items()):
            cv.text(f, 60, y2 + 34 + k * 32, f"{gamemodes.LABEL[m]} · " + (f"{avg:.1f} of 5 from {n}" if n else "not rated yet"))
        rated = len(self.games.averages())      # below the ratings, never on top of them (German render, Dec 18)
        cv.paragraph(self.a.font("dim"), 60, max(theme.MENU_H - 98, y2 + 34 + rated * 32 + 12),
                     "How points work · " + gamemodes.HOWTO, theme.MENU_W - 120)
        cv.text(f, 640, y, "Leaderboard (best run)")
        board = self.games.board()
        for k, (name, pts, mode) in enumerate(board):
            cv.text(f, 640, y + 34 + k * 32, f"{k + 1}. {name} · {pts} · {gamemodes.LABEL.get(mode, mode)}", max_w=580)
        if not board:
            cv.text(f, 640, y + 34, "No runs yet.")
        return out

    def screen_rate(self, cv):
        g = self.game
        mode = g.mode if g else "score"
        y = self.header(cv, f"How did you like {lang.tr(gamemodes.LABEL[mode])}?", "Tap a number. 5 is best.")
        out = [(f"rate:{n}", x, yy, w, 130, str(n), "", "on" if self.rating == n else "normal")
               for (bid, x, yy, w, h), n in zip(row([f"r{n}" for n in range(1, 6)], 60, y, 1160, 130), range(1, 6))]
        y += 170
        cv.text(self.a.font("dim"), 60, y, "My favourite so far")
        fav = self.games.d["favourite"].get(g.key if g else "")
        for (bid, x, yy, w, h), m in zip(row([f"fav:{m}" for m in gamemodes.MODES], 60, y + 34, 1160, 110), gamemodes.MODES):
            out.append((f"fav:{m}", x, yy, w, h, gamemodes.LABEL[m], gamemodes.SHORT[m],
                        "on" if fav == m else "normal"))
        if g:
            cv.text(self.a.font("body"), 60, y + 190, f"{g.points} points in {g.takes} takes. Best before: {g.personal_best()}.")
        return out

    def screen_done(self, cv):
        kept = sum(r[0] for r in self.results.values())
        why = {"no hands": "Paused: no hands were seen in two shots in a row.",
               "standby": "Stopped: the headset went to sleep, so the cameras were off. Put it on and try again.",
               "cameras off": "Stopped: the cameras did not start. Put the headset on, look around, and try again.",
               "stopped": "Stopped.", "disk full": "Stopped: the headset is full. Move recordings to the SD card.",
               "camera lost": "Stopped: the cameras went away. Try again.",
               "head tracking": "Stopped: SteamVR's head tracking stopped working. Restart SteamVR, then try again.",
               "failed": "Stopped: the recorder did not start. Try again."}.get(self.last_outcome, "")
        if not kept:
            y = self.header(cv, "Nothing recorded" if self.last_outcome != "stopped" else "Stopped",
                            f"{self.who()}. Nothing was saved. {why}")
            return [("groups", 60, 420, 560, 130, "Try again", "same person and room"),
                    ("finish", 660, 420, 560, 130, "Finish", "next person or room", "on")]
        y = self.header(cv, "Saved", f"{self.who()}. {kept} shots in {len(self.results)} group{'s' if len(self.results) != 1 else ''} are saved. {why}")
        line = ", ".join(f"group {g}: {r[0]} of {r[1]}" for g, r in sorted(self.results.items()))
        ct = self.compressor.text() if self.compressor else None
        if ct:
            line += f". {ct}. You can take the headset off."
        y = cv.paragraph(self.a.font("dim"), 60, y, line, theme.MENU_W - 120)
        if self.game and self.game.takes:        # the game's lines, and a way to rate it (Trolli, Dec 18)
            for ln in self.game.summary(tip=self.game_tip())[:4]:
                y = cv.paragraph(self.a.font("body"), 60, y + 4, ln, theme.MENU_W - 120)
            bid = [("groups", 60, 490, 560, 110, "Record more groups", "same person and room"),
                   ("finish", 660, 490, 560, 110, "Save and finish", "sent once the headset is set down", "on")]
            bid += [(b, x, yy, w, 100, t, sub, k) for (b, x, yy, w, _), (t, sub, k) in zip(
                row(["review", "rate", "delete"], 60, 630, 1160, 100),
                [("Check the takes", "look through them", "normal"),
                 ("Rate the game", "and pick a favourite", "normal"), ("Delete mine", "this visit", "warn")])]
            return bid
        return [("groups", 60, 420, 560, 130, "Record more groups", "same person and room"),
                ("finish", 660, 420, 560, 130, "Save and finish", "sent once the headset is set down", "on"),
                ("review", 660, 640, 560, 110, "Check the takes", "look through them, delete any"),
                ("delete", 60, 640, 560, 110, "Delete my recording", "everything recorded in this visit", "warn")]

    REVIEW_TILE_H = 250

    def screen_review(self, cv):
        """One take at a time: each camera's picture with its own Delete, and Delete whole take (two taps each)."""
        lst = getattr(self, "review_list", None) or []
        if not lst:
            self.header(cv, "Nothing to check", "No takes are left from this visit.")
            return [("rv:done", 60, 640, 560, 110, "Done", "", "on")]
        i = min(self.review_i, len(lst) - 1)
        t = lst[i]
        self.header(cv, f"Check take {i + 1} of {len(lst)}",
                    f"{t['title']}{' (set aside, still sent)' if t['kind'] != 'kept' else ''}. "
                    "Delete anything you don't want to send, for example someone walking in. "
                    "Each Delete asks for a second tap.")
        pics = self.review_pics.get(t["dir"])
        if pics is None:
            pics = self.review_pics[t["dir"]] = review.pictures(t["dir"])
        cams = t["cameras"]
        gap, top = 20, 225
        tw = (theme.MENU_W - 120 - gap * 3) // 4
        out = []
        armed = getattr(self, "review_armed", None)
        for k, node in enumerate(cams[:4]):
            x = 60 + k * (tw + gap)
            p = pics.get(node)
            if p:
                w, h, g = p
                th = min(self.REVIEW_TILE_H, tw * h // w)
                cv.image(Image.from_gray(w, h, g, tw, th, flip=True), x, top)
            else:
                cv.rect(x, top, tw, self.REVIEW_TILE_H, theme.PANEL, radius=12)
                cv.text(self.a.font("pic"), x + tw // 2, top + self.REVIEW_TILE_H // 2 - 12, "no picture", anchor="c")
            bid = f"rv:cam:{node}"
            out.append((bid, x, top + self.REVIEW_TILE_H + 16, tw, 90, "Tap again" if armed == bid else "Delete",
                        f"camera {k + 1}", "warn" if armed == bid else "normal"))
        bid = "rv:take"
        out.append((bid, 60, 640, 420, 110, "Tap again to delete" if armed == bid else "Delete whole take", "",
                    "warn"))
        out.append(("rv:prev", 520, 640, 220, 110, "Previous", "", "normal"))
        out.append(("rv:next", 760, 640, 220, 110, "Next", "", "normal"))
        out.append(("rv:done", 1000, 640, 220, 110, "Done", "", "on"))
        return out

    def screen_confirm_delete(self, cv):
        self.header(cv, "Delete this recording?", f"All {len(self.visit_sessions)} sessions of {self.who()} recorded "
                                                  "just now are deleted from the headset. This cannot be undone.")
        return [("done", 60, 560, 560, 140, "Keep it"),
                ("delete_yes", 660, 560, 560, 140, "Delete", "cannot be undone", "warn")]

    def screen_storage(self, cv):
        y = self.header(cv, "Storage")
        ss = sessions(self.root)
        size = sum(dir_bytes(d) for _, d, _ in ss) if len(ss) < 200 else 0
        free = shutil.disk_usage(self.root if os.path.isdir(self.root) else os.path.expanduser("~")).free
        sd = find_sd()
        lines = [f"On the headset: {len(ss)} sessions, {size / 1e9:.1f} GB. Free: {free / 1e9:.0f} GB.",
                 f"SD card: {sd} ({shutil.disk_usage(sd).free / 1e9:.0f} GB free)." if sd else "No SD card found.",
                 "Moving copies every session to the SD card, checks every file, and only then deletes it here. "
                 "It runs while nobody wears the headset: press Move, then take the headset off."]
        if self.mover:
            lines.append(self.mover.text)
        for t in lines:
            y = cv.paragraph(self.a.font("body"), 60, y, t, theme.MENU_W - 120) + 12
        out = []
        if sd and ss and not (self.mover and not self.mover.finished):
            out.append(("move", 800, 640, 420, 120, "Move to SD card", f"{len(ss)} sessions", "on"))
        elif self.mover and not self.mover.finished:
            out.append(("move_stop", 800, 640, 420, 120, "Stop moving", "after the current file"))
        return out

    # ---- the card while recording
    DOT = 54          # hand dot size at half arm's length
    ANIM_S = 1.2      # hand dots glide to their next place this long (Trolli, B6: show the move, don't jump)

    def anim_targets(self, targets, now):
        """Where each dot is drawn at `now`: it glides from where it was to its new target (eased). Sets
        self.animating while any dot is still moving, so the card is redrawn a few times a second."""
        dots = getattr(self, "_dots", {})
        out, moving = {}, False
        for hand, to in targets.items():
            to = (float(to[0]), float(to[1]), float(to[2]) if len(to) > 2 else 1.0)   # x, y, size (distance)
            d = dots.get(hand)
            if d is None or now is None:
                d = dots[hand] = (to, to, now or 0.0)
            elif d[1] != to:
                cur = self._dot_at(d, now)
                d = dots[hand] = (cur, to, now)
            out[hand] = self._dot_at(d, now)
            moving = moving or out[hand] != to
        for hand in list(dots):
            if hand not in targets:
                del dots[hand]
        self._dots, self.animating = dots, moving
        return out

    def _dot_at(self, d, now):
        fr, to, t0 = d
        if now is None:
            return to
        k = min(1.0, max(0.0, (now - t0) / self.ANIM_S))
        k = k * k * (3 - 2 * k)                 # smoothstep
        return to if k >= 1.0 else tuple(a + (b - a) * k for a, b in zip(fr, to))

    def is_down(self, st):
        return (st.get("phase") in ("saving", "recorded", "kept", "stopped", "paused", "stopask", "finished", "ended")
                and not st.get("more"))

    def view_targets(self, st):
        """Where the hands should be, as the dots show it (no gliding): none after a take, "Saved. Hands down." must not
        show dots still up at the top edge (review, Dec 16). The ghost hands use this too, so they never disagree."""
        return {} if self.is_down(st) else (st.get("targets") or {})

    def guide_state(self, st, now=None):
        """The state the card's dots are drawn from: nothing while stopped, paused, lost or with an alert, and during the
        preview (GL) the dots walk the take's route. Shared by the card and the ghost hands (Trolli, Dec 17)."""
        phase = st.get("phase")
        if phase in self.ENDINGS + ("paused", "head_lost") or phase == "camera_lost" or st.get("alert"):   # no guide
            st = dict(st, targets=None, start_targets=None, hands={}, cues=None, cue=None)
        if self.previewing(st):     # before the take: its route, and with GL the dots walk it (Trolli, Dec 16: show it first)
            sh = next((x for x in rs.SHOTS if x["id"] == (st.get("shot") or "ref")), {})
            route = sh.get("targets") or []
            if route:
                st = dict(st, route=route)
                if getattr(self, "gl", False):
                    k = self.walk_step(st.get("shot"), len(route), now)
                    if k < 0:       # the empty start: no hands, then hand 1 comes in (never a glide from the end)
                        st["targets"], st["walk"] = {}, -1
                    else:
                        st["targets"], st["walk"] = route[k], k
        return st

    def walk_step(self, shot, n, now):
        """The preview's step at `now`: -1 (empty) first, then 0 .. n-1 in order, the last held one step longer, then
        empty again (Trolli, Dec 18: it started at step 3 and morphed the last step back into the first)."""
        t0s = self.__dict__.setdefault("_walk_t0", {})
        if shot not in t0s:
            t0s.clear()                 # one preview at a time
            t0s[shot] = now or 0.0
        k = int(max(0.0, (now or 0.0) - t0s[shot]) / self.PREVIEW_STEP_S) % (n + 2)
        return -1 if k == 0 else min(k - 1, n - 1)

    def draw_view(self, cv, st, x, y, size, now=None):
        """The view as a box, with a dot where each hand should be now (blue L, orange R), like the eye calibration.
        A hand the step does not name stays behind the back. Dots past the edge sit on the edge, half outside."""
        cv.rect(x, y, size, size, theme.PANEL, radius=12)
        m = 30
        fx, fy, fs = x + m, y + m, size - 2 * m
        for (rx, ry, rw, rh) in ((fx, fy, fs, 3), (fx, fy + fs - 3, fs, 3), (fx, fy, 3, fs), (fx + fs - 3, fy, 3, fs)):
            cv.rect(rx, ry, rw, rh, theme.FRAME)
        cv.rect(fx + fs // 2 - 1, fy + fs // 2 - 14, 2, 28, theme.LINE)
        cv.rect(fx + fs // 2 - 14, fy + fs // 2 - 1, 28, 2, theme.LINE)
        # Gliding dots only with GL pictures: with files every in-between position reloads the whole card (Trolli,
        # Dec 16: "every position the circles take is one flicker").
        raw = self.view_targets(st)
        route = st.get("route")
        if route:       # the preview: the whole take's path as small dots, so the moves are seen before they start
            self.draw_route(cv, route, fx, fy, fs)
        down = self.is_down(st)
        targets = self.anim_targets(raw, now) if getattr(self, "gl", False) else raw
        moving = bool(st.get("move")) and not down      # fast moves: the ghost hands carry the step, no dots
        hidden = [] if moving else [h for h in ("left", "right") if h not in targets and h in (st.get("hands") or {})]
        pts, dd = {}, {}
        for hand, t in targets.items():
            tx, ty = t[0], t[1]
            # the dot's size is the distance (Trolli, B7): 54 px at half arm's length, up to 2x close to the face,
            # smaller with the arms stretched out
            d = dd[hand] = int(min(max(self.DOT * (t[2] if len(t) > 2 else 1.0), 30), 2.2 * self.DOT)) // 2 * 2
            px = fx + min(max(tx, -0.02), 1.02) * fs
            py = fy + min(max(ty, -0.02), 1.02) * fs
            pts[hand] = [min(max(px, x + d // 2), x + size - d // 2), min(max(py, y + d // 2), y + size - d // 2)]
        if len(pts) == 2:       # never one dot hiding the other (crossing, uncrossing): push them apart
            (ax, ay), (bx, by) = pts["left"], pts["right"]
            dx, dy = bx - ax, by - ay
            dist = (dx * dx + dy * dy) ** 0.5
            gap = (dd["left"] + dd["right"]) / 2 + 8
            if dist < gap:
                ux, uy = (dx / dist, dy / dist) if dist > 1 else (0.0, 1.0 if by >= ay else -1.0)
                push = (gap - dist) / 2
                pts["left"] = [ax - ux * push, ay - uy * push]
                pts["right"] = [bx + ux * push, by + uy * push]
        below = [h for h, t in targets.items() if t[1] > 1.0]       # lap, thighs, arms hanging: under the view
        above = [h for h, t in targets.items() if t[1] < 0.0]       # above the head: over the view
        hc = getattr(self, "hc", None)
        ok = (hc.ok if hc is not None else None) or st.get("in_place") or {}    # in_place: renders and tests
        for hand in sorted(pts):
            px, py, d = int(pts[hand][0]), int(pts[hand][1]), dd[hand]
            col, style = (theme.BLUE, "dot_l") if hand == "left" else (theme.ACCENT, "dot_r")
            if hand in below or hand in above:      # outside the view: the dot is dimmed (review: lap looked like edge)
                col = tuple((c * 2 + p) // 3 for c, p in zip(col, theme.PANEL))
            if ok.get(hand):        # the hand is there: a thick green ring (never red when not yet: first-timers)
                cv.rect(px - d // 2 - 8, py - d // 2 - 8, d + 16, d + 16, theme.GREEN, radius=d // 2 + 8)
            cv.rect(px - d // 2 - 3, py - d // 2 - 3, d + 6, d + 6, theme.PANEL, radius=d // 2 + 3)   # ring
            cv.rect(px - d // 2, py - d // 2, d, d, col, radius=d // 2)
            f = self.a.font(style if d >= 46 else style + "_s")    # the letter's box always fits inside the dot
            cv.text(f, px, py - f.h // 2, "L" if hand == "left" else "R", anchor="c")
        pf = self.a.font("pic")
        if below:       # the words go inside the box, above the dots on the bottom edge (never under a dot)
            cv.text(pf, x + size // 2, fy + fs - pf.h - max(dd[h] for h in below) // 2 - 14,
                    "Below your view", anchor="c")
        if above:
            cv.text(pf, x + size // 2, fy + max(dd[h] for h in above) // 2 + 14, "Above your view", anchor="c")
        zs = [t[2] for t in targets.values() if len(t) > 2]
        dist = ("Arms stretched out" if zs and max(zs) < 0.9 else "Close to your face" if zs and min(zs) > 1.5 else None)
        if dist and not above:  # the dot size in words too (Alex, Dec 16: big dots alone did not say "bend")
            cv.text(pf, x + size // 2, fy + 12, dist, anchor="c")
        cap = (("Follow the ghost hands" if getattr(self, "ghost", None) else "Follow the voice") if moving else
               "Hands down and rest" if down and st.get("hands") else
               "Both hands behind your back" if len(hidden) == 2 else
               f"{hidden[0].capitalize()} hand behind your back" if hidden else
               "No hands in view" if st.get("shot") == "ref" or not st.get("hands") else None)
        if cap:         # in the top margin: the bottom edge is where the lap dots sit (review: caption hid a dot)
            cv.text(pf, x + size // 2, y + (m - pf.h) // 2 - 2 if not above else y + size - 26, cap, anchor="c")

    CAMS_W, CAMS_H = 1120, 530         # the camera window under or over the card (Trolli, Dec 18)
    CAMS_TILE = (500, 380)             # STYLE.md: 40 px card margin, 40 px between the two pictures

    def draw_cams(self, views, ok):
        """Both cameras side by side, each turned so the wearer's up is up and cut to what the display does not
        show, with a dot where each hand goes (green ring once it is there) and, below the view, the hands the
        finder sees (white frame = counted)."""
        cv = Canvas(self.CAMS_W, self.CAMS_H, theme.BG)
        f = self.a.font("card_small")          # read while moving: 28 px (STYLE.md, audit Dec 19)
        head = {"above": "Cameras above you. The top of each picture is up.",
                "below": "Cameras below your view. The top of each picture is up.",
                "left": "Cameras on your left. The top of each picture is up.",
                "right": "Cameras on your right. The top of each picture is up.",
                "sides": "Left camera left, right camera right. Top is up."}[views["where"]]
        cv.text(f, self.CAMS_W // 2, 18, head, anchor="c", max_w=self.CAMS_W - 40)
        tw, th = self.CAMS_TILE
        cache = self.__dict__.setdefault("_turn_cache", {})
        side_view = views["where"] in ("left", "right")
        for i, tile in enumerate(views["tiles"]):
            left = tile["cam"].endswith("left")
            first = i == 0 if side_view else left       # side views: the upper camera on the left, the lower right
            x0, y0 = (40 if first else self.CAMS_W - 40 - tw), 110
            part = tile.get("part") or views["where"]       # "sides": each picture cut towards its own side
            key = (tile["cam"], tile["w"], tile["h"], round(tile["angle"], 3), part, "calib" in tile)
            if key not in cache:    # only what the display does not show (Trolli's pick, Dec 18), fitted whole
                drop = (handcheck.seen_part(tile["calib"], tile["w"], tile["h"], part)
                        if tile.get("calib") else None)
                cache[key] = handcheck.Turn(tile["w"], tile["h"], tile["angle"], tw, th, drop)
            turn = cache[key]
            idx = turn.table
            lift = bytes([1]) + bytes(range(1, 256))      # real black -> 1: 0 marks "not shown" (PANEL below)
            src = bytes(tile["grey"][:tile["w"] * tile["h"]]).translate(lift) + b"\x00"
            g = bytes(map(src.__getitem__, idx))
            if not hasattr(turn, "sample"):   # every 16th tile pixel that shows the camera: for the brightness
                turn.sample = [j for j in range(0, len(idx), 16) if idx[j] < tile["w"] * tile["h"]]
            if turn.sample:     # brighten what is shown (the picture was brightened whole; the cut part is often dark)
                vals = sorted(g[j] for j in turn.sample)
                top = max(vals[int(len(vals) * 0.98) - 1 if len(vals) > 1 else 0], 150)   # at most 1.7x: noise
                g = g.translate(bytes(min(255, v * 255 // top) for v in range(256)))   # 0 stays 0, 1+ stays 1+
            # The picture sits in a PANEL frame like the card's view box: what the camera doesn't show is PANEL, not
            # black (the table's "outside" reads the 0 after the picture; real pixels are 1 or more).
            rgb = bytearray(tw * th * 3)
            for ch in range(3):
                rgb[ch::3] = g.translate(bytes([theme.PANEL[ch]]) + bytes(range(1, 256)))
            img = Image.__new__(Image)
            img.w, img.h, img.data = tw, th, bytes(rgb)
            cv.rect(x0 - 6, y0 - 6, tw + 12, th + 12, theme.PANEL, radius=12)
            cv.image(img, x0, y0)
            name = (self.CAM_NAMES.get(tile["cam"], tile["cam"]) if side_view or views["where"] == "sides" else
                    "Left camera" if left else "Right camera")
            cv.text(self.a.font("card_meta"), x0 + tw // 2, y0 - 44, name, anchor="c")

            def at(px, py):
                u, v = turn.point(px, py)
                return x0 + int(u), y0 + int(v)
            for b in tile.get("boxes") or ():
                pts = [at(b[0], b[1]), at(b[2], b[1]), at(b[2], b[3]), at(b[0], b[3])]
                xs, ys = [q[0] for q in pts], [q[1] for q in pts]
                col = theme.GREEN if b[4] else theme.FRAME      # counted / not (STYLE.md: finder boxes)
                bx0, by0, bx1, by1 = max(min(xs), x0), max(min(ys), y0), min(max(xs), x0 + tw), min(max(ys), y0 + th)
                for rx, ry, rw, rh in ((bx0, by0, bx1 - bx0, 3), (bx0, by1 - 3, bx1 - bx0, 3), (bx0, by0, 3, by1 - by0),
                                       (bx1 - 3, by0, 3, by1 - by0)):
                    if rw > 0 and rh > 0:
                        cv.rect(rx, ry, rw, rh, col)
            for hand, pts in (tile.get("tracks") or {}).items():    # a fast move's loop: small dots along it
                col = theme.BLUE if hand == "left" else theme.ACCENT
                q = [at(u, v) for u, v in pts]
                n = len(q)
                for i in range(n if n > 2 else n - 1):           # closed loop; two keys = a swing back and forth
                    (ax, ay), (bx, by) = q[i], q[(i + 1) % n]
                    for k in range(9 if n == 2 else 8):
                        tx, ty = ax + (bx - ax) * k / 8.0, ay + (by - ay) * k / 8.0
                        if x0 + 5 <= tx <= x0 + tw - 5 and y0 + 5 <= ty <= y0 + th - 5:
                            cv.rect(int(tx) - 5, int(ty) - 5, 10, 10, col, radius=5)
            for hand, (u, v) in tile["dots"].items():
                px, py = at(u, v)
                d = 40                                  # a small hand dot with its letter (STYLE.md §5, audit Dec 19)
                px, py = min(max(px, x0 + d // 2), x0 + tw - d // 2), min(max(py, y0 + d // 2), y0 + th - d // 2)
                col, style = (theme.BLUE, "dot_l_s") if hand == "left" else (theme.ACCENT, "dot_r_s")
                if ok.get(hand):                        # the same 8 px green ring as on the card
                    cv.rect(px - d // 2 - 8, py - d // 2 - 8, d + 16, d + 16, theme.GREEN, radius=d // 2 + 8)
                cv.rect(px - d // 2 - 3, py - d // 2 - 3, d + 6, d + 6, theme.PANEL, radius=d // 2 + 3)
                cv.rect(px - d // 2, py - d // 2, d, d, col, radius=d // 2)
                lf = self.a.font(style)
                cv.text(lf, px, py - lf.h // 2, "L" if hand == "left" else "R", anchor="c")
        return cv

    CAM_NAMES = {"upper_left": "Upper left camera", "slam_left": "Lower left camera",
                 "upper_right": "Upper right camera", "slam_right": "Lower right camera"}

    def cams_offset(self, where):
        """(up, right) metres from the card's centre to the camera window's centre, both 1 m wide: above or below
        the card, or beside it for hands out of view to the left or right (Dec 19)."""
        card_h, cams_h = theme.CARD_H / theme.CARD_W, self.CAMS_H / self.CAMS_W
        d = card_h / 2 + cams_h / 2 + 0.03
        return {"above": (d, 0.0), "below": (-d, 0.0), "left": (0.0, -1.03), "right": (0.0, 1.03),
                "sides": (-d, 0.0)}[where]      # one picture per side, under the card (Dec 20)

    def take_pos(self, g, shot):
        """(k, n): the shot's take is the k-th of the group's n takes for this person and posture; (0, n) if none."""
        try:
            takes = rs.group_takes(g, getattr(self, "position", None), getattr(self, "person", None))
        except KeyError:
            return 0, 0
        sh = next((x for x in rs.SHOTS if x["id"] == shot), {})
        tid = sh.get("extra", {}).get("take") or shot
        return (takes.index(tid) + 1 if tid in takes else 0), len(takes)

    PREVIEW_STEP_S = 1.6
    THUMB = 170

    def draw_route(self, cv, route, fx, fy, fs):
        """Each hand's path through the take as a dotted line in its colour, dimmed (a preview, not a target)."""
        for hand, col in (("left", theme.BLUE), ("right", theme.ACCENT)):
            dim = tuple((c + p) // 2 for c, p in zip(col, theme.PANEL))
            pts = [(fx + min(max(t[hand][0], -0.02), 1.02) * fs, fy + min(max(t[hand][1], -0.02), 1.02) * fs)
                   for t in route if hand in t]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                n = max(1, int(((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 // 16))
                for k in range(n + 1):
                    px, py = ax + (bx - ax) * k / n, ay + (by - ay) * k / n
                    cv.rect(int(px) - 3, int(py) - 3, 6, 6, dim, radius=3)
            for px, py in pts:
                cv.rect(int(px) - 7, int(py) - 7, 14, 14, dim, radius=7)

    def previewing(self, st):
        """Before a take starts (its instructions and the "yes" question): show what is coming."""
        st = st or {}
        return (st.get("phase") in ("ready", "asking") and bool(st.get("staged")) and not st.get("piece")
                and (st.get("shot") or "ref") != "ref" and not st.get("alert"))

    SHAPE_POSES = {"PALMS": "both_palms", "BACKS": "both_backs", "FISTS": "both_fists", "PALMS DOWN": "both_sweep_beyond",
                   "PALM": "{s}_palm", "BACK": "{s}_back", "FIST": "{s}_fist_back", "PINCH": "{s}_pinch",
                   "POINT": "{s}_point", "THUMB UP": "{s}_thumb_up"}

    def shape_picture(self, st, badge):
        """The hand shape for the preview: the take's own picture, else one for its badge (stand-ins are fine)."""
        shot = st.get("shot") or ""
        take = re.sub(r"_\d+$", "", shot)
        img = self.a.real_pose(take) if take != shot else None
        if img is None and badge in self.SHAPE_POSES:
            side = "l" if set((st.get("hands") or {})) == {"left"} else "r"
            img = self.a.real_pose(self.SHAPE_POSES[badge].format(s=side))
        return img or self.a.real_pose(shot)

    @staticmethod
    def progress(st):
        """(whole run 0..1, this take 0..1 or None): the top bar and the thin bar under the status."""
        total, i = max(st.get("total") or 1, 1), max((st.get("index") or 1) - 1, 0)
        take = None
        says, cue = st.get("says") or 0, st.get("cue")
        if st.get("phase") == "recording" and says and cue is not None:
            take = min(1.0, (cue + 1) / says)
        elif st.get("phase") in ("saving", "recorded", "kept"):
            take = 1.0
        done = i + (take or 0.0)
        if st.get("phase") in ("finished", "ended"):
            done = total
        return min(1.0, done / total), take

    def draw_card(self, st, group_pos, now=None):
        cv = Canvas(theme.CARD_W, theme.CARD_H, theme.BG)
        W, H, pic = theme.CARD_W, theme.CARD_H, theme.PICTURE
        total = st.get("total") or 1
        run_p, take_p = self.progress(st)
        cv.rect(0, 0, W, 16, theme.CARD)                        # progress of the whole group
        cv.rect(0, 0, int(W * run_p), 16, theme.ACCENT)
        shot = st.get("shot") or "ref"
        phase = st.get("phase")
        alert = st.get("alert")
        st = self.guide_state(st, now)
        if phase == "camera_lost" and not alert:
            alert = ("Cameras stopped", rs.CAMERA_LOST, "Waiting for the cameras")
        if phase == "head_lost" and not alert:     # Dec 17: SteamVR's head tracking broke (headwatch.py)
            alert = ("Head tracking stopped", rs.HEAD_LOST, "Restart SteamVR first")
        piece = st.get("piece") and phase in ("ready", "recording", "saving")
        more = st.get("more") and phase in ("saving", "recorded", "kept")      # another piece follows at once
        preview = self.previewing(st)
        frames = [] if (st.get("targets") or st.get("staged") or shot == "ref") else self.a.pose_frames(shot)
        if frames and not getattr(self, "gl", False):
            frames = frames[:1]         # files: one still picture (each change reloads the card: flicker)
        img = frames[int((now or 0) / self.FRAME_S) % len(frames)] if frames else None
        wide = (phase == "brief" or (phase == "note" and st.get("wide"))) and not alert      # the rules: no hands to show, the words get the whole card
        if img:
            cv.image(img, 40, 46)
        elif not wide:
            self.draw_view(cv, st, 40, 60, pic - 30, now=now)
        g = st.get("group") or ""
        meta = f"Group {g} · {GROUP_TITLE.get(g, '')}" if g in GROUP_TITLE else (st.get("title_meta") or "Recording")
        x, mw = 40 + pic + 40, W - (40 + pic + 40) - 40
        if wide and not img:
            x, mw = 40, W - 80
        mf = self.a.font("card_meta")
        if phase not in ("intro", "brief", "note", "starting", "practice", "stopask") and not alert:
            # one unit everywhere (Trolli, Dec 16: "it says 4 shots, but it's 10 steps"): takes, as in the menu and
            # the group's intro; the bar below counts the parts of the take
            k, n = self.take_pos(g, shot)
            word = texts.unit(g, getattr(self, "position", None), 1).capitalize() if k else ""
            meta += f" · {word} {k} of {n}" if k else " · Getting ready" if shot == "ref" else ""
        chip = self.game_chip(st) if not alert and phase not in self.ENDINGS + ("note",) else None
        if chip:                        # the game's one short word, right of the meta line (Trolli Tools style 12)
            cf_ = self.a.font("card_small")
            cv.text(cf_, x + mw, 32, chip, anchor="r")
            mw_ = mw - cf_.width(chip) - 24
        else:
            mw_ = mw
        cv.text(mf, x, 34, meta, max_w=mw_)
        hands = st.get("hands") or {}
        head = st.get("title") or next((s["title"] for s in rs.SHOTS if s["id"] == shot and s.get("title")), None) or (
                                   "Both hands" if len(hands) == 2 else
                                   f"{next(iter(hands)).capitalize()} hand" if hands else "No hands")
        head = re.sub(r" \(\d+/\d+\)$", "", head).split(",")[0]   # the take's name only: parts and order are below
        if shot == "ref":
            head = "No hands"
        if phase == "intro":
            head = GROUP_TITLE.get(g, "")
        elif phase == "starting":
            head = "Starting the cameras"
        elif phase == "brief":
            head = "Before we start"
        elif phase == "practice":
            head = "Practice"
        elif phase == "stopask":
            head = "Stop the recording?"
        elif phase == "note":
            head = st.get("head") or "Please wait"
        elif phase == "stopped":
            head = "Stopped"
        elif phase == "paused":
            head = "Paused"
        elif phase in ("finished", "ended"):
            head = "Group done"
        if alert:
            head = alert[0]
        hy = 34 + (mf.h + 4) + 20
        badge = (self.badge(hands, self.said(st)) if phase not in ("intro", "brief", "note", "starting", "paused")
                 + self.ENDINGS
                 and shot != "ref" else None)
        if badge and not alert:    # PALM / BACK at a glance (Trolli, B6)
            bf = self.a.font("dot_r" if badge.startswith("PALM") else "dot_l")   # text drawn on the pill's colour
            bw_ = bf.width(badge) + 36
            cv.rect(x + mw - bw_, hy - 4, bw_, bf.h + 16, theme.ACCENT if badge.startswith("PALM") else theme.BLUE,
                    radius=(bf.h + 16) // 2)
            cv.text(bf, x + mw - bw_ // 2, hy + 4, badge, anchor="c")
            hf = self.a.font("card_head")
            if hf.width(head) > mw - bw_ - 16:
                hf = self.a.font("card_head_s")
            cv.text(hf, x, hy + (self.a.font("card_head").h - hf.h) // 2, head, max_w=mw - bw_ - 16)
        else:
            cv.text(self.a.font("card_head"), x, hy, head, max_w=mw)
        text = alert[1] if alert else st.get("instruction") or ""
        if not text and st.get("cues"):         # a later part has no intro: show its first move ("Stretch ...")
            text = st["cues"][0]
        if phase == "recording" and st.get("cues") and st.get("cue") is not None and not alert:
            text = st["cues"][st["cue"]] if st["cue"] < len(st["cues"]) else text   # the subtitle of what was said
        elif (piece and phase == "ready" or more) and not alert:
            text = "Hold still. The next part starts soon."
        elif phase == "kept" and not more and not alert and self.game and self.game.last \
                and self.screen == "running":
            text = self.game.breakdown()        # the points and the reasons, at once (every mode, Dec 18)
        elif phase in ("saving", "kept") and st.get("staged") and not alert:
            text = "Saved. Hands down."
        elif phase == "stopped" and not alert:
            text = "That take was not saved. Earlier takes are kept."
        elif phase == "paused" and not alert:
            text = "Hands down and rest. We do this part again."
        elif phase in ("finished", "ended") and not alert:
            text = "Hands down. Well done." + ((" " + self.game.group_text()) if self.game and self.screen == "running"
                                              and self.game.group_text() else "")
        elif phase == "starting" and not alert:
            text = "Hand tracking switches off while we record. Tuck long hair behind your ears. It can cover the top cameras."
        if phase in ("brief", "note", "practice", "stopask") and not alert:
            text = st.get("text") or text
        for p in ("Right hand, ", "Left hand, ", "Both hands, "):
            if text.startswith(p):
                text = text[len(p)].upper() + text[len(p) + 1:]
        ty = hy + self.a.font("card_head").h + 20
        bx, by, bw, bh = 40, H - 120, W - 80, 80
        thumb = None
        if preview and not alert:       # the hand shape next to the words (stand-in until a picture exists)
            thumb = (self.shape_picture(st, badge), ty + 4)     # right of the words, under the badge
        room = by - 16 - ty
        tw = mw - (self.THUMB + 24 if thumb else 0)          # the words' width
        bullets = self.bullets(text, most=7 if phase == "brief" else 4) if phase != "note" else None
        name = re.sub(r" \(\d+/\d+\)$", "", st.get("title") or "").split(",")[0].lower()
        if bullets and len(bullets) > 1 and bullets[0].lower() in (head.lower(), name):
            bullets = bullets[1:]               # the title already says it (design review, full takes)
        if bullets and len(bullets) > 1 and bullets[0].lower() == "next part":
            bullets = bullets[1:]               # said, but the card has no room for it next to "Rest your arms first"
        if st.get("rest") and phase == "asking" and not alert:      # after arms out / crossing (Trolli, Dec 16)
            bullets = ["Rest your arms first"] + (bullets or self.bullets(text) or [])[:2]
        for style in ("card_text", "body", "card_small"):                   # long texts (setup, brief): smaller
            font = self.a.font(style)
            if bullets:
                n = sum(len(font.wrap(b, tw - 40)) for b in bullets)
            else:
                n = len(font.wrap(text, tw))
            if n * font.h * 1.25 <= room:
                break
        self.card_cut = False
        if bullets:     # short points instead of a wall of text (Trolli, B6): one dot per sentence
            yy = ty
            for b in bullets:
                wl = font.wrap(b, tw - 40)
                if yy + font.h > by - 16:       # no room left: the rest is spoken anyway (render checks flag it)
                    self.card_cut = True
                    break
                cv.rect(x + 6, yy + font.h // 2 - 6, 12, 12, theme.DIM, radius=6)    # not orange: not a hand dot
                for ln in wl:
                    if yy + font.h > by - 16:
                        self.card_cut = True
                        break
                    cv.text(font, x + 40, yy, ln, max_w=tw - 40)
                    yy += int(font.h * 1.25)
            lines = []
        else:
            lines = font.wrap(text, tw)
        fit = max(1, int(room // (font.h * 1.25)))
        if len(lines) > fit:                    # never into the bar: the rest is spoken anyway
            self.card_cut = True
            lines = lines[:fit - 1] + [lines[fit - 1].rstrip(" .,") + " …"]
        for k, ln in enumerate(lines):
            cv.text(font, x, ty + int(k * font.h * 1.25), ln, max_w=mw)
        if thumb:
            tx_, ty_ = x + mw - self.THUMB, thumb[1]
            if thumb[0] is not None:
                cv.image(thumb[0].scaled(self.THUMB), tx_, ty_)
            else:
                cv.rect(tx_, ty_, self.THUMB, self.THUMB, theme.PANEL, radius=12)     # no picture yet: the shape
                pf = self.a.font("pic")      # drawn on the panel colour
                words = (pf.wrap(badge, self.THUMB - 16) if badge else []) + ["picture soon"]
                y0 = ty_ + (self.THUMB - len(words) * (pf.h + 4)) // 2
                for k, wd in enumerate(words):
                    cv.text(pf, tx_ + self.THUMB // 2, y0 + k * (pf.h + 4), wd, anchor="c", max_w=self.THUMB - 16)
            cv.text(self.a.font("card_meta"), tx_ + self.THUMB // 2, ty_ + self.THUMB + 8, "Hand shape", anchor="c")
        step = st.get("step")
        bar = {"ready": ("bar_wait", theme.CARD, "Hold still · next part" if piece else
                         "Hands down, look ahead" if shot == "ref" else "Listen, then get ready"),
               "starting": ("bar_wait", theme.CARD, "Please wait"),
               "stopped": ("bar_wait", theme.CARD, "Stopped · saving"),
               "asking": ("bar_count", theme.ACCENT, "Say \"yes\" · next · pause · stop"),
               "paused": ("bar_wait", theme.CARD, "Paused · rest your arms"),
               "intro": ("bar_wait", theme.CARD, "Listen"),
               "brief": ("bar_wait", theme.CARD, "Listen, or say next to skip"),
               "practice": ("bar_wait", theme.CARD, "Practice · not recorded"),
               "stopask": ("bar_count", theme.ACCENT, "Say \"stop\" or \"yes\""),
               "note": ("bar_wait", theme.CARD, st.get("bar") or "Working…"),
               "waiting": {"show": ("bar_wait", theme.CARD, "Hands down, out of view" if shot == "ref"
                                    else "Copy the picture"),
                           }.get(st.get("hint"), ("bar_count", theme.ACCENT, "Hold still…")),
               "countdown": ("bar_count", theme.ACCENT, "3 · 2 · 1"),
               "recording": (("bar_wait", theme.CARD, "Practice · 3 · 2 · 1") if step == "count" else
                             ("bar_wait", theme.CARD, self.cue_text(st))) if st.get("practice") else    # grey, never red
               ("bar_rec", theme.RED, "Recording · 3 · 2 · 1") if step == "count"
               else ("bar_rec", theme.RED, self.cue_text(st)),
               "saving": ("bar_wait", theme.CARD, "Hold still · saving" if more else "Saving…"),
               "recorded": ("bar_ok", theme.GREEN, "Looks good") if st.get("ok") else ("bar_wait", theme.CARD, "Checking…"),
               "again": ("bar_count", theme.ACCENT, "Once more, please"),
               "kept": ("bar_wait", theme.CARD, "Hold still · next part") if more else
               ("bar_ok", theme.GREEN, "Done · practice" if st.get("practice") else "Saved ✓"),
               "finished": ("bar_ok", theme.GREEN, "Group done"),
               "ended": ("bar_ok", theme.GREEN, "Group done"),
               }.get(phase, ("bar_wait", theme.CARD, "Please wait"))
        gb = self.game_bar(st) if not alert else None
        if gb:
            bar = (bar[0], bar[1], gb)
        if alert:       # a problem: orange outline on grey, never red (red means recording)
            bar = ("bar_warn", theme.CARD, alert[2] if len(alert) > 2 else "Paused")
            cv.rect(bx, by, bw, bh, theme.ACCENT, radius=16)
            cv.rect(bx + 4, by + 4, bw - 8, bh - 8, theme.CARD, radius=12)
        else:
            cv.rect(bx, by, bw, bh, bar[1], radius=16)
        f = self.a.font(bar[0])
        clock = None
        if now is not None and st.get("since"):
            el = max(0, int(now - st["since"]))
            clock = f"{el // 60}:{el % 60:02d}"
        cf = self.a.font("clock_" + bar[0][4:])
        cv.text(f, bx + (bw - (cf.width(clock) + 30 if clock else 0)) // 2, by + (bh - f.h) // 2, bar[2], anchor="c",
                max_w=bw - 60 - (2 * cf.width(clock) + 40 if clock else 0))
        if clock:   # a running clock: something is happening, nothing hangs
            cv.text(cf, bx + bw - 24, by + (bh - cf.h) // 2, clock, anchor="r")
        if take_p is not None:                                   # how far this take is
            cv.rect(bx, by + bh + 12, bw, 10, theme.CARD, radius=5)
            cv.rect(bx, by + bh + 12, max(10, int(bw * take_p)), 10, theme.RED if phase == "recording"
                    else theme.GREEN, radius=5)
        return cv

    ENDINGS = ("stopped", "finished", "ended")
    # the shape a text names last wins; "" = a shape with no badge (middle fingers, open hands with no side named)
    SHAPES = ((r"palms? (?:facing|towards?) you\b", "PALM"), (r"backs?(?: of your hands?)? (?:facing|towards?) you\b", "BACK"),
              (r"palms? down", "PALM DOWN"), (r"palms? facing your legs", "PALM IN"), (r"palms? up", "PALM UP"), (r"\bfists?\b", "FIST"),
              (r"pinch|tap thumb|thumb and index", "PINCH"), (r"\bpoint", "POINT"), (r"thumbs? up", "THUMB UP"),
              (r"middle fingers?|open your hands|palms? together|interlock|clap", ""))

    @staticmethod
    def said(st):
        """What the person has been told so far in this take, oldest first: the earlier pieces' words, the take's text,
        then the cues said (the badge and the ghost hands both read this)."""
        out = ghost.earlier_words(st.get("shot")) + [st.get("instruction") or ""]
        cues, cue = st.get("cues") or [], st.get("cue")
        if st.get("phase") == "recording" and cue is not None:
            out += cues[:cue + 1]
        elif st.get("phase") in ("saving", "recorded", "kept"):
            out += cues
        return out

    @classmethod
    def badge(cls, hands, said=()):
        """The hand shape in a word or two, from the WORDS said so far (the last named shape wins), so the badge never
        contradicts the text (design review: PALMS on a fist cue). Falls back to the take's hands when no shape
        is named. None = no badge."""
        best = None
        for t in said:
            # one text: a hand shape (fist, pinch...) beats where the palm faces ("Make a fist. Backs facing you.")
            hits = [(w not in ("PALM", "BACK", "PALM IN"), m.start(), w) for rx, w in cls.SHAPES
                    for m in re.finditer(rx, (t or "").lower())]
            if hits:
                best = max(hits)[2]
        if best is None:
            kinds = set((hands or {}).values())
            names = {"cameras": "PALM", "away": "BACK"}
            if len(kinds) != 1 or next(iter(kinds)) not in names:
                return None
            best = names[next(iter(kinds))]
        if not best:
            return None
        two = len(hands or {}) == 2
        return {"PALM": "PALMS", "BACK": "BACKS", "FIST": "FISTS", "PALM DOWN": "PALMS DOWN",
                "PALM UP": "PALMS UP", "PALM IN": "PALMS IN"}.get(best, best) if two else best

    @staticmethod
    def bullets(text, most=4):
        """Sentences as bullet points, also a single one (one form for every step: design review); None = plain text
        (long sentences)."""
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if p.strip()]
        if not 1 <= len(parts) <= most or any(len(p) > 70 for p in parts):
            return None
        return [p.rstrip(".") for p in parts]

    @staticmethod
    def cue_text(st):
        """The recording bar. The spoken words are the big text above it, so the bar only says that it records."""
        if st.get("cues") or st.get("staged"):
            p = st.get("part"), st.get("parts")
            return "Recording" + (f" · part {p[0]} of {p[1]}" if p[0] and p[1] else "")
        return f"Recording · {st.get('seconds')} s"



    INSET_S = 0.3

    HEAD_FRESH_S = 1.0

    @staticmethod
    def window_state(eff):
        """The state the camera window is worked out from: a fast move has no dots (nothing to judge), so where its
        hands mostly are stands in (moves.spots), only for picking and drawing the cameras (Dec 20)."""
        if eff.get("targets") or not eff.get("move") or not eff.get("hands"):     # no hands: guide is off
            return eff
        sp = moves.spots(eff["move"])
        return dict(eff, targets=sp) if sp else eff

    def live_tick(self, now=None):
        """The live hand check (handcheck.py): True when the card must be drawn again (a dot turned green or back, a
        new top-camera picture). Errors switch the check off for the run, never the run itself."""
        hc = getattr(self, "hc", None)
        if hc is None:
            return False
        now = time.time() if now is None else now
        try:
            hn = getattr(self, "head_now", None)      # dots and checks follow the head (Trolli, Dec 19)
            hc.head = hn[1] if hn and now - hn[0] < self.HEAD_FRESH_S else None
            gs = self.guide_state(self.card_state or {}, now)
            eff = dict(gs, targets=self.view_targets(gs))
            said = self.said(gs)
            changed = hc.feed(eff, hc.read_seen(), said, now)
            self.ghost_ok(hc.ok)
            if now - getattr(self, "live_pic_t", 0.0) >= self.INSET_S:
                self.live_pic_t = now
                self.show_cams(hc.views(self.window_state(eff), said), hc.ok)
            return changed
        except Exception as e:      # noqa: BLE001 (a check is never worth the recording)
            log(f"hand check: off ({type(e).__name__}: {e})")
            self.hc = None
            self.show_cams(None, {})
            return True

    def show_cams(self, views, ok):
        """The camera window: sent when its picture changes, hidden when no dot is outside the view."""
        if not views:
            if getattr(self, "cams_shown", False):
                self.panel.send("cams-hide")
                self.cams_shown, self._cams_digest = False, None
            return
        cv = self.draw_cams(views, ok)
        digest = hashlib.sha1(cv.px).digest()
        if digest == getattr(self, "_cams_digest", None):
            return
        self._cams_digest = digest
        up, right = self.cams_offset(views["where"])
        self.panel.send(f"cams {self._png(cv, 'cams')} {up:.3f} {right:.3f}")
        self.cams_shown = True

    def ghost_ok(self, ok):
        """The ghost hand turns green too ("ghost L ok 1|0", patch 0006): sent only on a change, while it shows."""
        gst = self.ghost
        sent = self.__dict__.setdefault("ghost_ok_sent", {})
        if not gst or not gst.active:
            sent.clear()
            return
        for side, k in (("left", "L"), ("right", "R")):
            v = bool(ok.get(side))
            if v != sent.get(side, False):
                self.panel.send(f"ghost {k} ok {int(v)}")
                sent[side] = v

    def show_card(self, st, group_pos=None):
        with self.lock:
            now = time.time()
            gst = self.ghost      # read once: handle() may drop it from the panel's thread (review G1, Dec 18)
            if gst:               # before the digest check: the hands move even when the card picture is the same
                try:
                    gs = self.guide_state(st, now)
                    said = self.said(gs) + ((gs.get("cues") or [])[:gs["walk"] + 1] if "walk" in gs else [])   # preview walk
                    gst.update(dict(gs, targets=self.view_targets(gs)), now, said)
                except Exception as e:      # a guide is never worth the card or the recording
                    log(f"ghost: off ({type(e).__name__}: {e})")
                    gst.off()
                    self.ghost = None
            cv = self.draw_card(st, group_pos, now=now)
            digest = hashlib.sha1(cv.px).digest()
            if digest == getattr(self, "_card_digest", None):
                return False                    # the same picture: nothing sent (each send used to blink, B2)
            self._card_digest = digest
            p = self._png(cv, "card")
            self.panel.send("card " + p)
            if self.dash_open:
                self.panel.send("menu " + p)    # an open dashboard shows the same card
            return True

    # ---- input
    def hush(self):
        """Any press cuts what the voice is saying (Trolli, Dec 16: after "I agree" the consent text went on talking
        on the next page). Queued lines are dropped too; the new page says its own line."""
        while True:
            try:
                self.voice_q.get_nowait()
            except queue.Empty:
                break
        if getattr(self, "speaking", False):
            log("say: (cut)")
            rp.stop_audio()
            rp.unmute()

    def click(self, x, y):
        self.name_saved = None          # "Saved: <name>" shows until the next click
        for b in self.buttons:
            if b.hit(x, y):
                self.hush()
                log(f"click {x} {y} on {self.screen}: {b.id}")
                self.act(b.id)
                log(f"  -> screen {self.screen}, mode {self.mode()}, tracker {'on' if self.tracker_on else 'off'}")
                return b.id
        log(f"click {x} {y} on {self.screen}: no control there")
        return None

    def go(self, screen, voice=None):
        if screen == "groups" and self.screen != "groups":
            self.family = None              # the group screen always opens on the families
        self.screen = screen
        self.show()
        if voice:
            self.say(voice)

    def act(self, bid):
        kind, _, arg = bid.partition(":")
        if bid == "stop_run":
            self.stop_requested = True      # the recorder ends after its current step; the run saves what it has
            return
        if self.screen == "running":
            return
        if bid == "back" and self.screen == "review":
            self.review_act("done")
            return
        if bid == "back" and self.screen == "groups" and getattr(self, "family", None):
            self.family, self.group_note = None, None       # a family's list goes back to the families
            self.show()
            return
        if bid == "lang":
            code = self.other_lang()[0]
            self.settings.set("lang", code)
            lang.set_current(code)
            log(f"language: {code}")
            self.show()
            return
        if bid == "back":
            target = self.BACK.get(self.screen, "home")
            if self.screen == "person":
                self.naming = self.heighting = False
            self.go(target)
            return
        if kind == "mode":
            mf = self.mode() is not None and self.mode_file
            if mf and (arg == "hand" or self.is_installed(arg)):
                mf.press({"hand": 0, "gaze": 1, "touch": 2}[arg])
            self.show()
        elif bid == "tracker":
            if self.tracker_on:
                self.go("tracker_off")
            else:
                self.tracker("start")
                self.tracker_on = True
                self.go("home")
        elif bid == "tracker_off":
            self.tracker("stop")
            self.tracker_on = False
            self.go("home")
        elif bid == "settings":
            self.go("settings")
        elif bid in ("help", "options", "more", "open"):
            self.go(bid)
        elif bid == "help_on" or bid == "help_off":
            self.settings.set("help", bid == "help_on")
            self.go("help" if bid == "help_on" else "settings")
        elif bid == "test_option":
            self.settings.set("test_option", not self.settings["test_option"])
            self.show()
        elif bid == "home_short":
            self.settings.set("help_home", not self.settings["help_home"])
            self.show()
        elif kind == "set":
            key, _, val = arg.partition(":")
            if key == "lang" and val in dict(lang.LANGS):
                self.settings.set("lang", val)
                lang.set_current(val)
                log(f"language: {val}")
            elif key == "guide":      # Ghost hands: off / on / on + hand check
                self.settings.set("ghost", val != "off")
                self.settings.set("check", val == "check")
                self.setup_ghost()
            else:
                self.settings.set(key, {"start": val, "pause": float(val) if key == "pause" else val,
                                        "voice": val == "on", "card": val, "upper": val == "on",
                                        "intro": val == "on", "game": val if val in gamemodes.CHOICES else "off",
                                        "sounds": val == "on"}[key])
            self.show()
        elif bid == "games":
            self.go("games")
        elif bid == "rate":
            self.rating = None
            self.go("rate")
        elif kind == "rate" and arg.isdigit() and self.game:
            self.rating = int(arg)
            self.games.add_rating(self.game.key, self.game.mode, self.rating)
            log(f"game rating: {self.game.mode} {self.rating}")
            self.show()
        elif kind == "fav" and arg in gamemodes.MODES and self.game:
            self.games.set_favourite(self.game.key, arg)
            self.show()
        elif bid == "start":
            self.new_visit()
            self.go("person", texts.WELCOME)
        elif bid == "home":
            self.go("home")
        elif bid == "name_person":
            self.naming = not getattr(self, "naming", False)
            self.show()
        elif kind == "person" and arg and getattr(self, "naming", False):
            self.naming = False
            self.kb_for = arg                   # the keyboard is open for this person (hint until it closes)
            self.panel.send(f"keyboard {arg} " + (self.settings["names"] or {}).get(arg, ""))
            self.show()
        elif kind == "person" and arg and getattr(self, "heighting", False):
            self.heighting, self.person = False, arg
            self.go("height", texts.HEIGHT_ASK)
        elif bid == "height_person":
            self.heighting = not getattr(self, "heighting", False)
            self.show()
        elif kind == "height":
            hs = dict(self.settings["heights"] or {})
            hs[self.person] = int(arg) / 100.0
            self.settings.set("heights", hs)
            self.apply_arm()
            self.go("place")
        elif bid == "person" or kind == "person":
            if arg:
                self.person = arg
                if self.height_of() is None:        # asked once per person (Dec 20, ghost arm length)
                    self.go("height", texts.HEIGHT_ASK)
                else:
                    self.apply_arm()
                    self.go("place")
            else:
                self.go("person")
        elif kind == "facing":
            self.turned = arg == "turned"
            self.show()
        elif kind == "room":
            self.place = "bedroom" if arg == "room1" else arg
            self.room_note = None
            self.show()
        elif bid == "room_rename" and self.place:
            self.room_note = None
            self.kb_for = "rename"
            self.panel.send("keyboard rename " + self.room_label(self.place))
            self.show()
        elif bid == "room_new":
            self.room_note = None
            self.kb_for = "room"                # SteamVR's keyboard; the answer is "name room <text>"
            self.panel.send("keyboard room")
            self.show()
        elif kind in ("sun", "lamps"):
            setattr(self, kind, arg == "yes")
            if self.sun is not None and self.lamps is not None:
                self.light = light_key(self.sun, self.lamps)
            self.show()
        elif bid == "place":
            self.go("place")
        elif kind == "light":
            self.light = arg
            self.show()
        elif kind == "pos":
            self.position, self.group_note = arg, None
            if not self.results:        # the quick session works both ways; drop what the posture can't do
                self.selected = {g for g in rs.SHORT_SET if self.avail(g, arg)}
                self._auto_pick = set(self.selected)
            self.selected = {g for g in self.selected if self.avail(g, arg)}
            self.show()
        elif kind == "use" and self.place:
            rooms = [r for r in (self.settings["test_rooms"] or []) if r != self.place]
            self.settings.set("test_rooms", rooms + ([self.place] if arg == "test" else []))
            self._sugg_key = None
            self.selected = {g for g in self.selected if self.avail(g)}
            log(f"room {self.place}: {'test set only' if arg == 'test' else 'training'}")
            self.show()
        elif kind in ("hand", "nails", "vr") and self.person:
            field = {k: f for k, _, _, f in self.ABOUT}[kind]
            people = dict(self.settings["bench_people"] or {})
            people[self.person] = dict(people.get(self.person) or {}, **{field: arg})
            self.settings.set("bench_people", people)
            self.show()
        elif bid == "about_next":
            if all(self.bench_person().get(f) for _, _, _, f in self.ABOUT):
                self._about_for = (self.person, self.place)
                self.act("consent")
        elif bid == "consent" and self.place_ready() and self.is_test() and \
                getattr(self, "_about_for", None) != (self.person, self.place):
            self.go("about")
        elif bid == "consent":
            if self.place_ready():
                had = (self.settings["consented"] or {}).get(self.person) or {}
                if had.get("version") == texts.CONSENT_VERSION:     # once per person (Trolli, Dec 16)
                    self.consent = dict(version=texts.CONSENT_VERSION, text=texts.CONSENT, person=self.person,
                                        agreed_at=had.get("agreed_at"),
                                        how="agreed earlier in the headset; not asked again")
                    log(f"consent: {self.person} agreed on {had.get('agreed_at')}, not asked again")
                    self.groups_entry()
                else:
                    self.go("consent", texts.CONSENT_ASK + " " + texts.CONSENT)
        elif bid == "agree":
            self.consent = dict(version=texts.CONSENT_VERSION, text=texts.CONSENT, person=self.person,
                                agreed_at=datetime.now().isoformat(timespec="seconds"),
                                how="heard the text and pressed I agree in the headset")
            had = dict(self.settings["consented"] or {})
            had[self.person] = dict(version=texts.CONSENT_VERSION, agreed_at=self.consent["agreed_at"])
            self.settings.set("consented", had)
            self.groups_entry()
        elif kind == "group":
            self.group_note = None
            if self.avail(arg):
                auto = getattr(self, "_auto_pick", None)
                if auto is not None and self.selected == auto:
                    # Trolli, Dec 20: picked only 17 and the preselected quick set ran too. The first own pick
                    # replaces the app's suggestion (also a tap on one of its groups: "only this one"); later picks
                    # add or remove as before; the Start button names the groups.
                    self.selected = {arg}
                else:
                    self.selected ^= {arg}
                self._auto_pick = None
            elif arg in rs.TEST_ONLY_GROUPS and rs.group_available(arg, self.position):
                self.group_note = f'Group {arg} only runs in a test set room (screen "Where are you?": This room is for).'
            else:       # visible too, not only said: "Group 3 needs you to sit down."
                self.group_note = f"Group {arg} {(texts.NEEDS_SIT if rs.GROUP_POSTURE.get(arg) == 'sitting' else texts.NEEDS_STAND)[11:]}"
                self.hush()
                self.say(texts.NEEDS_SIT if rs.GROUP_POSTURE.get(arg) == "sitting" else texts.NEEDS_STAND)
            self.show()
        elif kind == "fam":
            self.group_note, self.family = None, arg
            self.show()
        elif kind == "sel":
            self.group_note = None
            fam = {g for g, _, _ in rs.GROUPS if rs.GROUP_FAMILY.get(g) == getattr(self, "family", None)}
            self.selected = {"short": set(rs.SHORT_SET), "missing": set(self.suggestion()[0]),
                             "test": set(self.test_set()),
                             "all": {g for g, _, _ in rs.GROUPS}, "none": set(),
                             "focus": set(self.focus), "fam": self.selected | fam,
                             "famnone": self.selected - fam}[arg]
            self.selected = {g for g in self.selected if self.avail(g)}
            # the app's own suggestions stay suggestions (a group tap replaces them, a new room suggests again);
            # "all" / "none" of a family is the person's own choice: later group taps add to it
            self._auto_pick = set(self.selected) if arg in ("short", "missing", "test", "focus") else None
            self.show()
        elif bid == "groups":
            self.selected = set()
            self.go("groups")
        elif bid == "go" and self.selected and self.consent:
            if self.offer_practice():       # Dec 20: first time? a practice run first (nothing recorded)
                self.go("practice", texts.PRACTICE_ASK)
            else:
                self.start_run()
        elif bid == "practice_go" and self.selected and self.consent:
            self.practicing = True
            self.start_run()
        elif bid == "practice_skip" and self.selected and self.consent:
            self.practiced = True           # asked once per visit
            self.start_run()
        elif bid == "done":
            self.go("done")
        elif bid == "finish":
            if self.compressor:             # the visit is over: its sessions may go to the PC once compressed
                self.compressor.release(list(self.visit_sessions))
            self.new_visit()
            self.go("home", texts.ALL_DONE)
        elif bid == "review":
            self.review_list, self.review_i, self.review_pics, self.review_armed = (
                review.takes(self.visit_sessions), 0, {}, None)
            log(f"review: {len(self.review_list)} takes")
            self.go("review")
        elif kind == "rv":
            self.review_act(arg)
        elif bid == "delete":
            self.go("confirm_delete")
        elif bid == "delete_yes":
            for d in self.visit_sessions:
                if self.compressor:
                    self.compressor.cancel(d)
                if os.path.dirname(os.path.abspath(d)) == os.path.abspath(self.root):
                    shutil.rmtree(d, ignore_errors=True)
            names = dict(self.settings["names"] or {})
            if self.person in names:            # the consent text promises the name goes with the recording (S1)
                names.pop(self.person)
                self.settings.set("names", names)
            if getattr(self, "games", None):
                self.games.forget_name(self.person)
            self.new_visit()
            self.go("home", texts.DELETED)
        elif bid == "storage":
            self.go("storage")
        elif bid == "move":
            sd = find_sd()
            if sd:
                busy = ([self.compressor.current] + list(self.compressor.queue)) if self.compressor else []
                self.mover = Mover(self.root, sd, worn=lambda: self.worn is not False,
                                   skip=busy + list(self.visit_sessions))
                self.mover.start()
            self.show()
        elif bid == "move_stop" and self.mover:
            self.mover.stop = True
            self.show()
        elif bid == "quit_app":
            self.quit = True

    def review_act(self, arg):
        lst, armed = self.review_list or [], self.review_armed
        self.review_armed = None
        bid = "rv:" + arg
        if arg in ("prev", "next") and lst:
            self.review_i = (self.review_i + (1 if arg == "next" else -1)) % len(lst)
        elif arg == "done":
            for sdir in sorted({t["session"] for t in lst}):
                if self.compressor:             # a take the encoder had open may need doing again
                    self.compressor.add(sdir)
            self.go("done")
            return
        elif lst and (arg == "take" or arg.startswith("cam:")):
            t = lst[min(self.review_i, len(lst) - 1)]
            if armed != bid:                    # first tap arms, the second deletes
                self.review_armed = bid
            elif arg == "take":
                review.delete_take(t)
                log(f"review: deleted take {t['rel']} of {os.path.basename(t['session'])}")
                lst.remove(t)
                self.review_i = min(self.review_i, max(len(lst) - 1, 0))
            else:
                review.delete_camera(t, arg[4:])
                self.review_pics.pop(t["dir"], None)
                log(f"review: deleted camera {arg[4:]} of {t['rel']} in {os.path.basename(t['session'])}")
                if not os.path.isdir(t["dir"]):
                    lst.remove(t)
                    self.review_i = min(self.review_i, max(len(lst) - 1, 0))
        self.show()

    # ---- recording
    def start_run(self):
        groups = [g for g, _, _ in rs.GROUPS if g in self.selected]
        self.stop_requested = False
        self.start_game()
        self.screen = "running"
        self.show()
        self.run_thread = threading.Thread(target=self.run_groups, args=(groups,), daemon=True)
        self.run_thread.start()

    # ---- what is still missing (coverage.py)
    def coverage_records(self):
        """Sessions on this headset plus the PC's list of everything recorded (handrec-private/coverage.json)."""
        here = [r for r in (coverage.record_of(n, m) for n, _, m in sessions(self.root)) if r]
        return coverage.merge(coverage.load(os.path.join(private_dir(), coverage.FILE)), here)

    def suggestion(self):
        """(groups, counts) still missing for this person, room, light and posture; cached per visit choice."""
        key = (self.person, self.session_place(), getattr(self, "light", "C"), self.position, len(self.results))
        if getattr(self, "_sugg_key", None) != key:
            self._sugg_key = key
            self._sugg = coverage.suggest(self.coverage_records(), self.person or "", self.session_place(),
                                          getattr(self, "light", "C") or "C", self.position or "sitting",
                                          focus=set(self.focus), minutes=lambda g: group_minutes(g, self.position))
        return self._sugg

    def done_here(self):
        return self.suggestion()[1]

    def test_set(self):
        """The test set: the quick session's known poses plus free play (what the posture allows)."""
        return [g for g in (*rs.SHORT_SET, *rs.TEST_ONLY_GROUPS) if self.avail(g)]

    def groups_entry(self):
        """Into the group screen: the quick session the first time here, else what is still missing (Dec 18)."""
        if self.is_test():
            if not self.selected or self.selected == getattr(self, "_auto_pick", None):
                self.selected = self._auto_pick = set(self.test_set())
            self.go("groups", texts.GROUPS_ASK_TEST)
            return
        miss, c = self.suggestion()
        quick = [g for g in rs.SHORT_SET if self.avail(g)]
        untouched = not self.selected or self.selected == getattr(self, "_auto_pick", None)   # the person's own picks stay
        if miss and all(c.get(g, {}).get("here", 0) for g in quick):
            if untouched:
                self.selected = self._auto_pick = set(miss)
            self.go("groups", texts.GROUPS_ASK_MISSING if self.selected == set(miss) else texts.GROUPS_ASK)
        else:
            if untouched:
                self.selected = self._auto_pick = set(quick)
            self.go("groups", texts.GROUPS_ASK)

    def wants_brief(self, g):
        """The rules + practice once per visit, before the first group with hands; never for No hands, never with
        the "Intro and practice: Skip" setting (Trolli, Dec 17: the same every run, and useless for no-hands runs)."""
        if self.briefed or not self.settings["intro"]:
            return False
        return not all(s.get("extra", {}).get("no_hands") for s in rs.SHOTS
                       if s["id"] in rs.group_ids(g, self.person, self.position) and s["id"] != "ref")

    def recorder_cmd(self, g, out, consent_file):
        return [sys.executable, os.path.join(REC, "record_shots.py"), "run", "--light", self.light, "--group", g,
                "--auto", "--guest", "--person", self.person, "--place", self.session_place(), "--position", self.position,
                "--consent", consent_file, "--out", out, "--no-stdin", "--no-compress",
                "--connect-timeout", "30", "--start", self.settings["start"],
                "--pause", str(self.settings["pause"]), "--frames", APP_FRAMES] \
            + ([] if self.settings["upper"] else ["--lower-only"]) \
            + (["--live-check"] if self.settings["check"] else []) \
            + ([] if self.is_test() else ["--keep-every", str(KEEP_EVERY)]) \
            + (["--quiet"] + ([] if "--keep-all" in self.recorder_args else ["--read-pace"])
                 if not self.settings["voice"] else []) + (["--brief"] if self.wants_brief(g) else []) \
            + self.test_args() + list(getattr(self, "extra_rec_args", None) or []) + self.recorder_args

    def test_args(self):
        if not self.is_test():
            return []
        me = self.bench_person()
        out = ["--purpose", "test", "--person-kind", self.person_kind(), "--lang", lang.current() or "en"]
        for flag, field in (("--hand-build", "hand_build"), ("--nails", "nails"), ("--vr-experience", "vr_experience")):
            if me.get(field):
                out += [flag, me[field]]
        return out

    def run_groups(self, groups):
        # Everything from here is inside try/finally (overnight review, Dec 18: an error in the setup left the screen
        # on "running" with a dead menu until a restart).
        was_on = self.tracker_on
        self.awake, self.presence_alert = False, None
        self.last_outcome = "finished"
        try:
            os.makedirs(self.root, exist_ok=True)
            self.apply_arm()                        # the ghost's arm for this person (Dec 20)
            consent_file = os.path.join(self.rt, f"consent-{self.person}.json")
            json.dump(self.consent, open(consent_file, "w"), indent=1)
            if self.place == "room1":               # the numbered rooms are gone: room1 was the bedroom
                self.place = "bedroom"
            if self.place:                          # the room used last comes first next time
                name = self.room_name(self.place)
                self.settings.set("rooms", [name] + [r for r in self.rooms() if room_slug(r) != room_slug(name)])
            self.panel.send("hide-dashboard")      # the card floats free (Trolli: the Steam menu stayed open on top)
            self.pre_listen()                       # "stop" counts from now on, also before the recorder runs
            practice = self.practicing
            if practice:
                pg, pids = self.practice_takes(groups)
                groups = [pg] if pg else []
                results_before = dict(self.results)
            if self.practiced:          # the welcome was in the practice: now just start
                lines = (texts.NO_POINTING, texts.START_SIMPLE) if self.first_timer() else texts.START_LINES
            else:
                lines = texts.FIRST_START_LINES if self.first_timer() else texts.START_LINES
            # Plain group intros ("Palms. Two parts.") for the test set and for anyone recording for the first time
            # (walkthrough, Dec 20: "group", "take" mean nothing to a guest)
            plain = self.is_test() or not self.has_recorded(self.person)
            for line in lines + ((texts.PRACTICE_START,) if practice else ()):
                self.say(line)              # one short line at a time (say() replaces what is still queued)
                self.voice_wait()
            self.game_intro()
            # The recorder stops the tracker itself, right before it opens the camera socket, and starts it again when
            # it ends (the Dec 14 path that worked). Dec 15 the app stopped the tracker 20+ s before the recorder
            # listened: the camera connection never came and SteamVR went to standby soon after.
            self.panel.send("distance " + ("1.8" if self.settings["card"] == "far" else "1.3"))
            self.panel.send("place")
            awake = bool(self.settings["keepawake"])    # changes a SteamVR setting for the run: only when switched on
            self.awake, self.off_since, self.presence_alert = awake, None, None
            if awake:
                self.panel.send("keepawake on")
            gst = self.ghost
            if gst:               # the tracker is off during a run: nothing else draws hands (docs/GHOST-HAND.md)
                gst.on()
                log("ghost: on for this run")
            for k, g in enumerate(groups):
                if self.stop_requested:
                    self.last_outcome = "stopped"
                    break
                if eyes.eye_run_active():           # eye and hand recording never at once (eyes.py, Dec 25)
                    log("hand run not started: an eye run is recording")
                    self.last_outcome = "stopped"
                    break
                # No "turn your chair around" between groups any more (Trolli, Dec 17: seats are often fixed, and a
                # turned view is another setting; rooms and directions are separate sessions).
                ids = rs.group_ids(g, self.person, self.position)
                intro = texts.group_intro(g, GROUP_TITLE[g], len(rs.group_takes(g, self.position)),
                                          texts.group_is_sweep(ids), plain=plain)
                if len(groups) > 1 and not practice:    # "Round two of three. About eight minutes left." (Dec 20)
                    for line in (texts.round_line(k + 1, len(groups)),
                                 texts.minutes_line(visit_minutes(groups[k:], self.position, True))):
                        if line:
                            self.say(line)
                            self.voice_wait()
                self.show_card(dict(group=g, phase="intro", shot=ids[1], total=len(ids), index=0, kept=0,
                                    hands={}, staged=True, instruction=intro), (k + 1, len(groups)))
                shown_t = time.time()
                self.say(intro)
                self.voice_wait()
                if not os.environ.get("FHT_TEST_SECONDS"):     # the card stays long enough to read (Trolli, Dec 17)
                    time.sleep(max(0.0, min_read_s(intro) - (time.time() - shown_t)))
                if self.stop_requested:         # "stop" during the start or the group's intro: nothing is recorded
                    self.last_outcome = "stopped"
                    break
                self.pre_unlisten()             # the recorder listens itself
                sweep = any(rs.is_sweep(sh) for sh in rs.SHOTS if sh["id"] in ids)
                name = "_".join((datetime.now().strftime("%Y%m%d_%H%M%S"), self.light, self.person,
                                 self.session_place(), f"g{g}") + (("sweep",) if sweep else ()) +
                                (("turned",) if self.turned else ()) + ((rs.BENCH_TAG,) if self.is_test() else ()))
                out = os.path.join(self.root, name)
                if practice:                                    # nothing is saved: a scratch folder, removed after
                    out = os.path.join(self.rt, "practice-" + name)
                    self.extra_rec_args = ["--practice", "--only", ",".join(pids)]
                try:
                    outcome = self.run_one(g, out, consent_file, (k + 1, len(groups)))
                finally:
                    self.extra_rec_args = []
                self.pre_listen()
                if practice:
                    shutil.rmtree(out, ignore_errors=True)
                    self.results = results_before
                    self.last_outcome = outcome
                    log(f"practice run: {outcome} (group {g}, {len(pids) - 1} pieces, nothing kept)")
                    break
                if os.path.isdir(out) and outcome == "stopped" and not has_frames(out):
                    shutil.rmtree(out, ignore_errors=True)  # stopped before any recording: no empty folder (C8)
                    log(f"stopped before recording: removed empty session {os.path.basename(out)}")
                if os.path.isdir(out):
                    self.visit_sessions.append(out)
                    if self.compressor:
                        self.compressor.add(out)
                self.last_outcome = outcome
                if self.game:
                    self.play_events(self.game.group_done(outcome, self.results.get(g, (0,))[0], g))
                if outcome != "finished":
                    break
                self.selected.discard(g)
        except Exception as e:         # never a dead menu: log it, end the run, show the done screen
            log(f"run error: {type(e).__name__}: {e}")
            self.last_outcome = "error"
        finally:
            if self.game and self.game.finish():       # the run's score goes into the local board (kept takes only)
                log(f"game: {self.game.mode} run saved, {self.game.points} points, {self.game.takes} takes")
            self.pre_unlisten()
            self.end_recorder()             # run_one raised: never restart the tracker under a live recorder (H2)
            gst = self.ghost
            if gst:
                gst.off()                     # also on stop and on errors
                log(f"ghost: off ({gst.lines} hand lines sent this run)")
            if self.awake:
                self.panel.send("keepawake off")
            self.awake, self.presence_alert = False, None
            if was_on and not tracker_active_or_test():
                self.tracker("start")           # the recorder normally did this already
            self.tracker_on = was_on or self.tracker_on
            self.panel.send("card-hide")
            if getattr(self, "practicing", False):             # back to the choice: real recording or once more
                self.practicing, self.practiced = False, True
                self.screen = "practice"
                self.show()
                self.panel.send("open")
                self.say(texts.HEAD_RESTART if self.last_outcome == "head tracking" else texts.PRACTICE_DONE)
            else:
                self.screen = "done"
                self.show()
                self.panel.send("open")
                nothing = not sum(r[0] for r in self.results.values())
                self.say(texts.HEAD_RESTART if self.last_outcome == "head tracking" else
                         texts.STOPPED_EARLY if nothing and self.last_outcome == "stopped" else
                         texts.NOTHING if nothing and self.last_outcome != "finished" else
                         {"finished": texts.ALL_DONE, "no hands": texts.PAUSED,
                          "stopped": texts.STOPPED_DONE}.get(self.last_outcome, texts.BREAK))

    def end_recorder(self):
        """A recorder child still running here was orphaned by an error: ask it to quit, then kill it, so it lets
        go of the cameras before the tracker starts again."""
        proc = getattr(self, "proc", None)
        if proc is None or proc.poll() is not None:
            return
        log("recorder still running after the run: stopping it")
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                log("recorder did not exit after kill")
        except OSError:
            pass

    def pre_listen(self):
        """Before and between the recorder's runs the app listens for "stop" itself (Trolli, Dec 16: "stop" did
        nothing during the start and the brief). Only with voice start; quietly nothing without Vosk."""
        if self.settings["start"] != "voice" or getattr(self, "pre_lis", None) or self.stop_requested:
            return
        try:
            import voicecmd
        except ImportError:
            return
        lis = voicecmd.Listener()       # the full word list: with "stop" alone, every sound decodes as stop

        def on_stop():
            if self.stop_requested:
                return
            log("heard: stop (before recording)")
            self.stop_requested = True
            self.hush()
        lis.on_stop = on_stop
        why = lis.start()
        if why:
            log(f"voice: no stop before recording ({why})")
            return
        self.pre_lis = lis

    def pre_unlisten(self):
        lis, self.pre_lis = getattr(self, "pre_lis", None), None
        if lis:
            lis.stop()

    STOP_AFTER_S, MOVING_S = 300.0, 10.0
    CARD_RADIUS = 36  # rounded card corners (Trolli, B4)
    FRAME_S = 0.8     # a moving pose's pictures change this often on the card
    CLOCK_S = 5.0     # files: each redraw reloads the picture (blinks), so rarely

    def clock_s(self):
        return 1.0 if getattr(self, "gl", False) else self.CLOCK_S      # GL: updated in place, every second     # clock redraw between status changes (B3: one new picture a second was wasteful)

    def desk(self):
        """`record --desk` or HANDREC_DESK=1: no presence stop (unworn checks longer than 5 minutes, C6)."""
        return bool(getattr(self, "desk_check", False) or os.environ.get("HANDREC_DESK") == "1")

    def presence_check(self, now=None):
        """Keep-awake keeps the screens on even when nobody wears the headset. SteamVR's "worn" is unreliable (it
        dropped while Trolli wore the headset, Dec 15) and any card about it was read as a false alarm (B3, B4): so
        nothing is shown. Only after 5 minutes with neither "worn" nor any head movement does the run stop and let
        the headset sleep. Returns True when the card needs redrawing."""
        if not getattr(self, "awake", False):
            return False
        if self.desk():         # a check with the headset on the desk (charger): nobody wears it, by design
            return False
        now = time.time() if now is None else now
        moving = now - getattr(self, "moved_t", -1e9) < self.MOVING_S
        if self.worn is not False or moving:
            self.off_since = None
            return False
        if self.off_since is None:
            self.off_since = now
        gone = now - self.off_since
        if gone >= self.STOP_AFTER_S and not self.stop_requested:
            log(f"no presence and no head movement for {int(gone)} s: keep-awake off, stopping after this take")
            self.panel.send("keepawake off")
            self.awake = False
            self.stop_requested = True
            self.say(texts.TAKEN_OFF)
            return True
        return False

    def _recorder_log(self, proc):
        """The recorder's messages with a time, in recorder.log and in the app's journal."""
        try:
            f = open(os.path.join(self.rt, "recorder.log"), "a")
        except OSError:
            f = None
        try:
            for line in proc.stderr:            # keep draining whatever happens: a full pipe freezes the recorder
                line = line.rstrip()
                try:
                    if f:
                        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
                        f.flush()
                    log("recorder: " + line)
                except Exception:   # disk full, odd text: never stop the drain (review H3)
                    pass
        except (OSError, ValueError):
            pass
        finally:
            if f:
                f.close()

    def voice_wait(self, limit=60):
        """Until the app's voice has finished speaking (not only taken the sentence off the queue: Dec 15 the
        group intro still played when the recorder started speaking)."""
        t0 = time.time()
        while (not self.voice_q.empty() or self.speaking) and time.time() - t0 < limit:
            time.sleep(0.1)

    def run_one(self, g, out, consent_file, pos):
        st_path = os.path.join(out, "status.json")
        cmd = gentle(self.recorder_cmd(g, out, consent_file))
        log("recorder start: " + " ".join(cmd))
        with open(os.path.join(self.rt, "recorder.log"), "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "recorder start: " + " ".join(cmd) + "\n")
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                     errors="replace", preexec_fn=gentle_preexec)
        logger = threading.Thread(target=self._recorder_log, args=(self.proc,), daemon=True)
        logger.start()
        if "--brief" in cmd:
            self.briefed = True
        seq, stop_sent, shown, take = None, False, 0.0, None
        self.card_pos = pos
        self.hc = handcheck.HandCheck(out, self.position, log=log, trace=True) if self.settings["check"] else None
        self.card_state = dict(group=g, phase="starting", shot="ref", total=len(rs.group_ids(g, self.person, self.position)),
                               index=1, since=time.time())
        self.show_card(self.card_state, pos)
        shown = time.time()
        while self.proc.poll() is None:
            if self.stop_requested and not stop_sent and os.path.exists(os.path.join(out, "ctl")):
                try:
                    fd = os.open(os.path.join(out, "ctl"), os.O_WRONLY | os.O_NONBLOCK)
                    os.write(fd, b"quit\n")
                    os.close(fd)
                    stop_sent = True
                except OSError:
                    pass
            try:
                st = json.load(open(st_path))
            except (OSError, ValueError):
                st = None
            if st and st.get("seq") != seq:
                seq = st.get("seq")
                self.card_state = st
                if self.game:
                    self.play_events(self.game.observe(st))
                if st.get("phase") == "ready" and not st.get("piece") and st.get("shot") != take:
                    take = st.get("shot")
                    self.panel.send("place")        # each take's card in front of where the head looks now
                    gst = self.ghost
                    if gst:
                        gst.recenter()                # and the hands in front of where it looks
                self.show_card(st, pos)
                shown = time.time()
            elif (self.presence_check() or time.time() - shown >= self.clock_s() or   # the clock ticks: never frozen
                  (getattr(self, "animating", False) and time.time() - shown >= 0.12) or  # dots glide
                  (getattr(self, "gl", False) and self.previewing(self.card_state) and
                   time.time() - shown >= 0.3) or                                  # the preview walks the route
                  (getattr(self, "gl", False) and len(self.a.pose_frames(self.card_state.get("shot") or "ref")) > 1
                   and time.time() - shown >= self.FRAME_S) or         # a moving pose plays (GL only: no flicker)
                  self.live_tick()):                                   # the live hand check changed (green / inset)
                self.show_card(self.card_state, pos)
                shown = time.time()
            time.sleep(0.1)
        logger.join(timeout=3)
        if self.hc is not None:
            self.hc.summary()
            self.ghost_ok({})
            self.show_cams(None, {})
            self.hc = None
        try:
            man = json.load(open(os.path.join(out, "manifest.json")))
        except (OSError, ValueError):
            try:
                tail = open(os.path.join(self.rt, "recorder.log")).read()[-20000:]
                tail = tail[tail.rfind("recorder start:"):] if "recorder start:" in tail else tail   # this run only
            except OSError:
                tail = ""
            why = ("cameras off" if "no camera connection" in tail else
                   "head tracking" if "ERROR: head tracking" in tail else "failed")   # never "standby": controllers send it too (B5)
            log(f"recorder ended without a manifest: {why}")
            self.results[g] = (0, len(rs.group_ids(g, posture=self.position)), why)
            return why
        kept = len([p for p in man.get("poses", []) if p["id"] != "ref"])
        self.results[g] = (kept, len(rs.group_ids(g, posture=self.position)) - 1, man.get("outcome", "quit"))
        return man.get("outcome", "quit")

    # ---- main loop
    def handle(self, ev):
        if not ev:
            return True
        if ev[0] == "click" and len(ev) == 3:
            self.click(int(ev[1]), int(ev[2]))
        elif ev[0] == "keyboard" and len(ev) >= 3 and ev[1] in ("done", "enter", "closed", "shown"):
            log("panel: " + " ".join(ev))
            if ev[1] != "shown":
                self.kb_for = None
                self.show()
        elif ev[0] == "name" and len(ev) >= 2 and ev[1] == "room":
            self.kb_for = None
            text = " ".join(ev[2:]).strip()[:20]
            self.room_note = None
            old = {room_slug(r): r for r in self.rooms()}
            if text and room_slug(text) and room_slug(text) not in old and self.room_shown_taken(text):
                self.room_note = "That name is taken. Pick another."   # Dec 20: two rooms both shown "Schlafzimmer"
            elif text and room_slug(text):
                self.place = room_slug(text)    # a name typed again (any case or spacing) is the same room
                if self.place not in old:
                    self.settings.set("rooms", [text] + self.rooms())
                log(f"room: {self.place}")
            self.show()
        elif ev[0] == "name" and len(ev) >= 2 and ev[1] == "rename":
            self.kb_for = None
            self.rename_room(self.place, " ".join(ev[2:]).strip()[:20])
            self.show()
        elif ev[0] == "name" and len(ev) >= 2 and ev[1] in PERSONS:
            self.kb_for = None
            names = dict(self.settings["names"] or {})
            text = " ".join(ev[2:]).strip()[:20]
            if text:
                names[ev[1]] = text
            else:
                names.pop(ev[1], None)
            self.settings.set("names", names)
            self.name_saved = text or None
            log(f"name for {ev[1]} set")          # the name itself stays out of the journal
            self.show()
        elif ev[0] == "gl":
            self.gl = ev[1:2] == ["1"]
            log("pictures: " + ("GL textures (no blink)" if self.gl else "files (" + " ".join(ev[2:]) + ")"))
            if self.gl:
                self.show()                     # the tab again, through the new path
        elif ev[0] == "moving":
            self.moved_t = time.time()          # not logged: once a second while the head moves
            # Leaving standby restarts the tracking cameras and the head pose jumps: "moving" without anybody there.
            # Dec 23 (be59881): the app's own keepawake woke SteamVR, the jump paused the encoder, keepawake went
            # back, standby again: a loop every 60 s. Such moves do not pause the encoder; "worn" still does.
            if self.moved_t - getattr(self, "standby_exit_t", -1e9) > self.WAKE_JUMP_S:
                self.compress_moved_t = self.moved_t
        elif ev[0] == "worn" and len(ev) == 2:
            self.worn = ev[1] == "1"
            log(f"worn {ev[1]}")
        elif ev[0] == "standby" and len(ev) == 2:
            # Logged only. Dec 15 run B: SteamVR sent "not worn" and "enter standby" while Trolli wore the headset
            # and used the menu, and the card showed a false alarm. Whether the cameras deliver is decided by the
            # recorder itself (frames and brightness), which puts its own alert on the card.
            self.standby = ev[1] == "1"
            if not self.standby:
                self.standby_exit_t = time.time()
            log(f"standby {ev[1]} (SteamVR event; not shown)")
        elif ev[0] == "dashboard" and len(ev) == 2:
            self.dash_open = ev[1] == "1"
            if self.dash_open and self.screen == "running" and self.card_state is not None:
                self._card_digest = None        # the tab needs the picture even if the card has it already
                self.show_card(self.card_state, self.card_pos)
        elif ev[0] == "activity" and len(ev) == 2:
            self.activity = ev[1]
        elif ev[0] == "head" and len(ev) == 6:      # the head relative to the ghost anchor, ~3 Hz (Dec 19)
            try:
                self.head_now = (time.time(), handcheck.head_pose(float(ev[1]), float(ev[2]),
                                                                  tuple(float(v) for v in ev[3:6])))
            except ValueError:
                pass
        elif ev[0] in ("keepawake", "card", "keyboard"):
            log(" ".join(ev))
        elif ev[0] == "error" and len(ev) > 1 and ev[1] == "ghost":
            log("panel: " + " ".join(ev))       # a guide-hand line the panel refused: never worth ending a recording
            gst = self.ghost
            if gst and "no usable shape" in " ".join(ev):
                self.ghost = None               # first: the card thread reads it once and sees None from here on
                gst.off()                         # without its shapes every hand line would be refused too
        elif ev[0] in ("bye", "error"):
            return False
        return True

    # Never encode while the headset may be worn: Dec 17 one software AV1 thread while worn cost SteamVR head tracking,
    # and "worn" alone is not trusted (it dropped while Trolli wore the headset, Dec 15), so the head must also be
    # still. 10 minutes (Dec 17, software AV1) was longer than the headset stays awake on the desk: Dec 23 it slept
    # about 6 minutes after it was set down and nothing was compressed. The hardware encoder needs little CPU (cpus
    # 0-3, niced); 60 s of a still, unworn headset, paused again within a poll on any movement or "worn". Keeping
    # the headset awake: be59881 raised SteamVR's screen-off timeout (keepawake); Dec 23 that did not stop Steam's
    # system suspend, and the screens must stay off (Trolli): removed.
    SET_DOWN_S = 60.0
    WAKE_JUMP_S = 10.0      # "moving" this soon after leaving standby is the tracking restart, not a person

    def compress_mode(self, now=None):
        """hold while a run is on, full once the headset is set down (not worn, head still 10 minutes) and no run
        is on, light otherwise (it may be worn: the encoder waits, paused)."""
        now = now or time.time()
        running = self.screen == "running"
        if self.screen == "review":     # files may be deleted right now: the encoder waits
            return "hold"
        if running:     # the whole run, also the brief, asks and the gaps between groups (C9: ffmpeg at 111% while
            return "hold"   # group 3 recorded, because only recording/countdown phases held it)
        # still since the last head movement AND since the encoder queue started: at an app start nothing has been
        # seen yet (Dec 23: the waiting session started 1 s after the app, right before Steam suspended the headset)
        still_since = max(getattr(self, "compress_moved_t", -1e9), getattr(self, "compress_t0", -1e9))
        if not running and self.worn is False and now - still_since > self.SET_DOWN_S:
            return "full"
        return "light"

    RESLEEP_AFTER_S = 60.0      # after a hold that refused Steam's suspend: unused this long more -> suspend
    STEAM_IDLE_S = 240.0        # Dec 23: Steam's suspend came about 4 min after standby (fallback without a journal)

    def compress_sleep_tick(self, now=None):
        """Hold the headset awake (logind sleep inhibitor, screens off) while the encoder works; afterwards make sure it
        can sleep again. Dec 23: after its refused suspend Steam counts itself asleep and had not tried again 9 minutes
        later. So once the hold is gone, a headset that is still unworn, still, in SteamVR standby, with no run and no
        review screen for RESLEEP_AFTER_S is suspended by the app (as the user from its user unit: accepted Dec 23;
        never past an inhibitor or a polkit question), but only if Steam really tried to suspend during the hold (its
        CSleepController lines; without a readable journal: the hold lasted longer than Steam's idle wait). A hold that
        ended before Steam's timer just goes: Steam suspends as usual. Any sign of use cancels it."""
        c, h = self.compressor, getattr(self, "sleep_hold", None)
        if c is None or h is None:
            return
        now = time.time() if now is None else now
        since = h.held_wall
        start = h.held_since
        if h.update(c.wants_awake()) == "off":
            refused = compress.steam_suspend_refused(since, run=h.run) if since else None
            if refused is None:
                refused = h.clock() - start >= self.STEAM_IDLE_S if start is not None else False
            if refused:
                self.resleep_from = now
                log("compress: Steam's suspend was held off; suspend once the headset is still unused in "
                    f"{int(self.RESLEEP_AFTER_S)} s")
            else:
                log("compress: Steam's sleep timer had not fired: it suspends the headset as usual")
        r0 = getattr(self, "resleep_from", None)
        if r0 is None or h.held:
            return
        busy = self.screen in ("running", "review") or getattr(self, "awake", False)
        if (self.worn is not False or busy or getattr(self, "standby", None) is not True
                or getattr(self, "compress_moved_t", -1e9) > r0):
            self.resleep_from = None            # somebody is there (or SteamVR woke): Steam's own timer again
            log("compress: no suspend after the hold (headset in use or awake)")
            return
        if now - r0 >= self.RESLEEP_AFTER_S:
            self.resleep_from = None
            r = h._cmd(["systemctl", "--no-ask-password", "suspend"])
            log("compress: headset unused since the hold ended: suspend " +
                ("asked" if not r.returncode else "refused (" + (r.stderr or r.stdout).strip()[-160:] + ")"))

    def start_compressor(self):
        """The headset's encoder queue for thinned training takes (hardware HEVC, Dec 22). Not a setting any more: the
        old "compress" switch (software AV1 of raw takes) is gone. Without ffmpeg/v4l2-ctl the takes keep their kept
        frames and the PC encodes them (encode_session.py --codec hevc_sw_crf22)."""
        if getattr(self, "no_compress", False):
            log("compress: off (--no-compress)")
            return
        missing = [t for t in ("ffmpeg", "ffprobe", "v4l2-ctl") if not shutil.which(t)]
        if not compress.encoder_path() or missing:
            log("compress: off (" + (", ".join(missing) or "encode_session.py") + " missing); kept frames stay for the PC")
            return
        self.compress_t0 = time.time()
        self.sleep_hold = compress.SleepHold(log=lambda m: log("compress: " + m))
        self.sleep_hold.cleanup()                # a hold left by a crashed app
        self.compressor = compress.Compressor(mode=self.compress_mode)
        self.compressor.add_pending(self.root)
        self.compressor.start()
        log(f"compress: on ({compress.CODEC} once the headset is set down; kept frames go after their check)")

    def loop(self, ctl, minutes=0):
        """Until "Close the app", SteamVR quits, or the time box (minutes) runs out. A recording in progress is
        stopped after its current shot; the tracker always comes back on."""
        self.quit = False
        self.start_compressor()
        self.go("home")
        last_refresh, t0 = 0, time.time()
        while not self.quit:
            if minutes and time.time() - t0 > minutes * 60:
                print("time box over: closing", file=sys.stderr)
                break
            try:
                ev = self.panel.events.get(timeout=0.5)
                if not self.handle(ev):
                    break
            except queue.Empty:
                pass
            try:
                cmd = os.read(ctl, 256).decode().strip() if ctl is not None else ""
            except (BlockingIOError, OSError):
                cmd = ""
            if "stop" in cmd:
                self.stop_requested = True
            self.compress_sleep_tick()
            if self.screen in ("storage", "done") and (self.mover or self.compressor) and \
                    time.time() - last_refresh > 2:
                last_refresh = time.time()
                self.show()
            elif self.screen == "home" and time.time() - last_refresh > 1:   # a double blink changes the mode too
                last_refresh = time.time()
                if self.mode() != getattr(self, "shown_mode", None):
                    self.show()
        self.stop_requested = True
        if self.run_thread:
            self.run_thread.join(timeout=60)
        if self.compressor:         # a stopped encode resumes on the next start (encode_session.py reruns)
            self.compressor.close()
            if getattr(self, "sleep_hold", None) and self.sleep_hold.held:
                self.sleep_hold.update(False)
            if self.compressor.proc:
                self.compressor._signal(signal.SIGCONT)
                self.compressor._signal(signal.SIGTERM)


RECORDER_CPUS = {0, 1, 2, 3}


def gentle(cmd):
    """The recorder yields the disk to everything else (Dec 15: its writes starved SteamVR's compositor)."""
    io = shutil.which("ionice")
    return ([io, "-c", "3"] if io else []) + cmd


def gentle_preexec():
    """Lowest CPU priority, off SteamVR's cores (same as the 9e787be command line runs)."""
    try:
        os.nice(19)
    except OSError:
        pass
    try:
        if hasattr(os, "sched_setaffinity") and RECORDER_CPUS & os.sched_getaffinity(0):
            os.sched_setaffinity(0, RECORDER_CPUS & os.sched_getaffinity(0))
    except OSError:
        pass


def tracker_active_or_test():
    return bool(os.environ.get("FHT_NO_SYSTEMCTL")) or tracker_active()


def log(text):
    """One line to stderr: the journal of the handrec unit (journalctl --user -u handrec)."""
    print(time.strftime("%H:%M:%S ") + text, file=sys.stderr, flush=True)


UNSAFE = {"lang", "tracker_off", "go", "delete_yes", "move", "move_stop", "quit_app", "stop_run"}   # self-test: hit only, never pressed


def self_test(app, dwell=0.0, say=print):
    """Presses every control of every screen through the same path a dashboard click takes (handle "click x y"), and
    checks: the click lands on that control, the app reacts, and the dashboard gets a NEW picture file each time.
    Controls that stop the tracker, record, delete or move data are only hit-checked. Returns the failures."""
    fails = []
    screens = ["home", "tracker_off", "settings", "help", "help+on", "more", "options", "person", "height", "place", "about", "consent", "groups",
               *(f"groups:{f}" for f, _ in rs.FAMILIES), "done", "confirm_delete", "storage", "games", "rate", "done:game", "open"]

    def setup(screen):
        with_game = screen == "done:game"                   # the done screen after a game run (scores, rating)
        screen, plus, on = screen.partition("+")           # "help+on" = the Help area after it was turned on
        app.settings.override("help", on == "on")
        screen, _, app.family = screen.partition(":")      # "groups:focus" = the Focus family's tick list
        app.family = (app.family or None) if not with_game else None
        app.games = gamemodes.Store(os.path.join(app.rt, "selftest-games.json"))   # never the real scores
        app.game = gamemodes.Game("score", app.games, "p1", "Test") if with_game or screen == "rate" else None
        if app.game:
            app.game.points, app.game.takes, app.game.clean = 40, 3, 2
        app.results = {"1": (3, 3, "finished")} if with_game else {}
        app.rating = None
        app.screen, app.person, app.place, app.light = screen, "p1", "bedroom", "C"
        app.sun, app.lamps, app.naming, app.kb_for, app.turned = False, True, False, None, False
        app.consent = dict(version=texts.CONSENT_VERSION, text=texts.CONSENT, person="p1", agreed_at="test", how="test")
        app.selected = {"1"}
        app.tracker_on = True
        app.show()

    for screen in screens:
        setup(screen)
        controls = [(b.id, b.x + b.w // 2, b.y + b.h // 2) for b in app.buttons]
        if not controls:
            fails.append(f"{screen}: no controls drawn")
        for bid, cx, cy in controls:
            setup(screen)
            first = next((b.id for b in app.buttons if b.hit(cx, cy)), None)
            if first != bid:
                fails.append(f"{screen}: centre of {bid} hits {first}")
                continue
            if bid in UNSAFE:
                say(f"ok   {screen:15} {bid:22} (hit only)")
                continue
            before_pic = app.panel.sent[-1] if app.panel.sent else ""
            already = next(b.kind for b in app.buttons if b.id == bid) == "on"   # pressing what is already chosen
            before = (app.screen, app.mode(), json.dumps(app.settings.v, sort_keys=True), sorted(app.selected),
                      app.person, app.place, app.light, app.position, app.naming, getattr(app, "heighting", False), getattr(app, "group_note", None),
                      getattr(app, "family", None), getattr(app, "kb_for", None), getattr(app, "turned", False), app.rating,
                      json.dumps(app.games.d, sort_keys=True))
            app.handle(["click", str(cx), str(cy)])
            after = (app.screen, app.mode(), json.dumps(app.settings.v, sort_keys=True), sorted(app.selected),
                     app.person, app.place, app.light, app.position, app.naming, getattr(app, "heighting", False), getattr(app, "group_note", None),
                     getattr(app, "family", None), getattr(app, "kb_for", None), getattr(app, "turned", False), app.rating,
                      json.dumps(app.games.d, sort_keys=True))
            pic = app.panel.sent[-1] if app.panel.sent else ""
            problems = []
            if not pic.startswith("menu ") or pic == before_pic:
                problems.append("no new picture sent")
            elif not os.path.exists(pic[5:]):
                problems.append("picture file missing")
            changes = before != after or bid.startswith(("set:", "mode:")) or already
            if not changes:
                problems.append("nothing changed")
            if problems:
                fails.append(f"{screen}: {bid}: " + ", ".join(problems))
            say(("FAIL " if problems else "ok   ") + f"{screen:15} {bid:22} -> {app.screen}, mode {app.mode()}")
            if dwell:
                time.sleep(dwell)
    say(f"{'FAILED' if fails else 'PASSED'}: {len(fails)} problems")
    for f in fails:
        say("  " + f)
    return fails


def assets_dir():
    return os.environ.get("HANDREC_ASSETS") or os.path.join(HERE, "assets")


def panel_exe():
    exe = os.environ.get("HANDREC_PANEL") or os.path.join(HERE, "handrec-panel")
    if not os.path.exists(exe):
        exe = os.path.join(HERE, "panel", "build", "handrec-panel")
    return exe


def cmd_run(args):
    exe = panel_exe()
    ctl_path = os.path.join(runtime_dir(), "ctl")
    if not os.path.exists(ctl_path):
        os.mkfifo(ctl_path)
    ctl = os.open(ctl_path, os.O_RDONLY | os.O_NONBLOCK)
    panel = Panel(exe, os.path.join(assets_dir(), "icon.png"), theme.MENU_W, theme.MENU_H)
    first = panel.events.get(timeout=30)
    if first[:1] != ["ready"]:
        print("handrec-panel did not start: " + " ".join(first), file=sys.stderr)
        panel.close()
        return 1
    app = App(Assets(assets_dir(), private_dir()), panel, args.root)
    log(f"Trolli Tools {VERSION} started; tab ready")
    signal.signal(signal.SIGTERM, lambda *_: setattr(app, "quit", True))
    try:
        if args.open:
            panel.send("open")
        app.loop(ctl, args.minutes)
    finally:
        panel.close()
        os.close(ctl)
    return 0


def cmd_record(args):
    """A run without the menu, for checks over SSH: the same run path as the Start button, with the floating card,
    voice, tracker off and back on. --keep-all for a dry run with nobody in the headset."""
    exe = panel_exe()
    if args.fake:
        panel = FakePanel()
    else:
        panel = Panel(exe, os.path.join(assets_dir(), "icon.png"), theme.MENU_W, theme.MENU_H, no_tab=True)
        first = panel.events.get(timeout=30)
        if first[:1] != ["ready"]:
            print("handrec-panel did not start: " + " ".join(first), file=sys.stderr)
            panel.close()
            return 1
    extra = (["--keep-all"] if args.keep_all else [])
    app = App(Assets(assets_dir(), private_dir()), panel, args.root, recorder_args=extra, voice=not args.no_voice)
    if args.keepawake:
        app.settings.override("keepawake", True)       # this run only, not saved
    if args.start:
        app.settings.override("start", args.start)
    if args.no_voice:
        app.settings.override("voice", False)          # the recorder too (--quiet), this run only, not saved
    if args.no_compress:
        app.no_compress = True                         # this run only: the takes keep their kept frames
    if args.game:
        app.settings.override("game", args.game)
    if args.desk:
        app.desk_check = True
        log("desk check: no presence stop")
    app.person, app.place, app.light, app.position = args.person, args.place, args.light, "sitting"
    app.consent = dict(spoken=False, how="command line run", time=datetime.now().isoformat(timespec="seconds"))
    app.screen = "running"
    app.start_game()
    log(f"Trolli Tools {VERSION}: record groups {','.join(args.group)} as {args.person}"
        + (" (dry run, keep all)" if args.keep_all else ""))
    done = threading.Event()

    def pump():
        while not done.is_set():
            try:
                ev = panel.events.get(timeout=0.5)
            except queue.Empty:
                continue
            if ev[:1] not in (["moving"], ["name"]):
                log("panel: " + " ".join(ev))
            if not app.handle(ev):
                app.stop_requested = True
    threading.Thread(target=pump, daemon=True).start()
    timer = None
    if args.minutes:          # a daemon timer: the command ends with the run, not when the time box runs out
        timer = threading.Timer(args.minutes * 60, lambda: setattr(app, "stop_requested", True))
        timer.daemon = True
        timer.start()
    def on_term(*_):
        app.stop_requested = app.quit = True        # quit also ends the wait for the compressor
    signal.signal(signal.SIGTERM, on_term)
    app.start_compressor()
    try:
        app.run_groups(list(args.group))
        app.voice_wait()
        if app.compressor:      # a command line run is its own visit: over now
            app.compressor.release(list(app.visit_sessions))
            last = None
            if app.compressor.busy and app.compress_mode() != "full":   # Dec 17: never encode while maybe worn
                log("compress: waits until the headset is set down; the app picks these sessions up later")
            while app.compressor.busy and app.compress_mode() == "full" and not getattr(app, "quit", False):
                app.compress_sleep_tick()
                t = app.compressor.text()
                if t != last:
                    log(f"{t} ({app.compress_mode()})")
                    last = t
                time.sleep(1)
            if app.sleep_hold and app.sleep_hold.held:
                app.sleep_hold.update(False)    # a command line run: no wait for a suspend, Steam's timer runs again
            log(f"compressed: {len(app.compressor.finished)} ok, {len(app.compressor.failed)} failed")
    finally:
        done.set()
        if timer:
            timer.cancel()
        if app.compressor:
            app.compressor.close()
        panel.close()
    log(f"run ended: {app.last_outcome}; results {app.results}")
    return 0 if app.last_outcome == "finished" else 1


def cmd_eyes(args):
    """The eye test run (eyes.py): consent first, three wears with "headset off, on again" between them. Off by
    default: needs the opt-in area (help) and `eyes --switch on`. Never while a hand recording runs."""
    settings = Settings()
    runs = eyes.run_list(args.run) if getattr(args, "run", None) else []
    if "faces" in runs:                             # eye thread, Dec 26: two parts, each at most 6 min
        print("The faces run is in two parts now: eyes --run faces1, then (later, or another day) eyes --run faces2.")
        return 2
    bad = [r for r in runs if r not in eyes3.ROUTINES] + [r for r in set(runs) if runs.count(r) > 1]
    if bad:
        print("eyes --run: unknown or repeated run(s): " + ", ".join(sorted(set(bad))) + " (eyes, faces1, faces2, "
              "pupils, levels)")
        return 2
    if getattr(args, "pause", False) or getattr(args, "go_on", False):     # Trolli, Dec 26: over ssh too
        if not eyes.eye_run_active():
            print("no eye run is active", file=sys.stderr)
            return 1
        pid = int(open(eyes.lock_path()).read().strip())
        os.kill(pid, signal.SIGUSR1 if args.pause else signal.SIGUSR2)
        print("asked the eye run to pause (Babble's part is kept, the interrupted section is done again)"
              if args.pause else "asked the eye run to go on")
        return 0
    if getattr(args, "ipd_target", None) is not None:
        eyes.set_ipd_target(args.person, round(args.ipd_target / 1000.0, 6))
        print(f"lens distance target for {args.person}: {args.ipd_target:.2f} mm (a hint from "
              f"{eyes.IPD_DIFF_M * 1000:.1f} mm off; it never blocks)")
        return 0
    if args.switch:     # kept in eyes.json, not handrec.json: an installed app that doesn't know the key would drop it
        eyes.set_enabled(args.switch == "on")
        log(f"eyes: eye runs {args.switch}")
        return 0
    if args.probe:      # records nothing: works with eye runs off, no panel, headset not worn
        r = eyes.probe(eyes.Client())
        if not r["ok"]:
            print(f"Babble: {r.get('error')}")
            return 1
        eye = r["eye"]
        print(f"Babble capture socket: protocol {r['protocol']}, recording {'yes' if r['recording'] else 'no (no encoder)'}")
        print(f"eye source: {json.dumps(eye) if eye is not None else 'none'}; state {r.get('state') or 'none'}; "
              f"streaming {'yes' if r['streaming'] else 'no'}")
        print(f"status: {json.dumps(r['status'])}")
        return 0
    if args.list:
        for r in eyes.list_runs():
            print(f"{r['session']}  {r['outcome']}  wear {r['wear']}  {r['person']}")
        return 0
    if args.delete:
        gone = eyes.delete(args.delete)
        print("deleted: " + (", ".join(gone) if gone else "nothing (no such eye run)"))
        return 0 if gone else 1
    if args.screen_check or args.card_check or args.look_check:    # records nothing: no consent, no Babble, eye runs may be off
        pass
    elif not (settings["help"] and eyes.enabled()):
        print("eye runs are off: turn on Help improve hand tracking, then `handrec.py eyes --switch on`", file=sys.stderr)
        return 1
    if not args.agree and not args.screen_check and not args.card_check and not args.look_check:
        print("Read the eye consent text to the person first; run again with --agree once they agreed:\n\n  "
              + eyes.CONSENT_TEXT + ("\n\n(draft wording, not approved yet)" if not eyes.CONSENT_APPROVED else ""),
              file=sys.stderr)
        return 1
    if eyes.hand_run_active() or eyes.eye_run_active():
        print(eyes.MESSAGES["hand_busy"], file=sys.stderr)
        return 1
    if args.fake:
        panel = FakePanel()
        gl = (os.environ.get("HANDREC_FAKE_GL") or "1 fake").split()     # tests: "0 eglInitialize failed 0x3001"
    else:
        panel = Panel(panel_exe(), os.path.join(assets_dir(), "icon.png"), theme.MENU_W, theme.MENU_H, no_tab=True)
        first = panel.events.get(timeout=30)
        if first[:1] != ["ready"]:
            print("handrec-panel did not start: " + " ".join(first), file=sys.stderr)
            panel.close()
            return 1
        gl, held = ["0", "no", "answer"], []
        end = time.monotonic() + 5.0       # the panel says "gl 1" or "gl 0 <why>" right after "ready"
        while time.monotonic() < end:
            try:
                ev = panel.events.get(timeout=max(0.05, end - time.monotonic()))
            except queue.Empty:
                break
            if ev[:1] == ["gl"]:
                gl = ev[1:] or gl
                break
            held.append(ev)
        for ev in held:
            panel.events.put(ev)
    gl_ok = gl[:1] == ["1"]
    print(f"GL: {'works' if gl_ok else 'NOT available: ' + ' '.join(gl[1:])}",
          file=sys.stderr if not (args.screen_check or args.card_check or args.look_check) else sys.stdout)
    needs_gl = args.screen_check or args.card_check or args.look_check or args.screen_test or args.check is None   # dots, screen, card
    if needs_gl and not gl_ok:
        # Dec 25 headset: over ssh there is no DISPLAY and eglInitialize fails (0x3001); as a user unit it works.
        print("The headset's graphics (GL) are not available, so the screen and the gaze dots can't be shown: "
              + " ".join(gl[1:]) + ". Nothing was recorded. Start it as a user unit, e.g. systemd-run --user --wait "
              "--pipe --collect ... handrec.py eyes ...", file=sys.stderr)
        panel.close()
        return 1
    app = App(Assets(assets_dir(), private_dir()), panel, default_root(), voice=not args.no_voice)
    if args.no_voice:
        app.settings.override("voice", False)
    screen, dots = eyes.Screen(panel.send), eyes.Dots(panel.send)
    readback = eyes.Readback(panel.send)
    card = eyecard.EyeCard(panel.send, app.a, runtime_dir(),      # the hand card's look, head-fixed (V2 spec 5)
                           layout="v3" if (args.run or args.check is not None or args.look_check) else "v2")   # V3 (and the
    # check, Trolli Dec 26): the drawing in the middle, the text below, the red dot between the eyes
    v3 = {}
    if args.run:                        # V3 (eyes3.py, EYE-RUN-V3-SPEC): the eyes or the faces run
        import eyesound
        v3 = dict(run=args.run, winks=not args.no_winks, hold_view=args.hold_view,
                  sounds=eyesound.Sounds(os.path.join(runtime_dir(), "eye-sounds"), voice_wait=app.voice_wait,
                                         quiet=not app.settings["sounds"]),
                  run_kw={"pupils": dict(flash=not args.no_flash, screen=screen)})   # the screen on, no card
    done = threading.Event()        # SIGTERM / `handrec.py stop`: the run stops Babble's session within ~0.1 s
    panel_gone = threading.Event()  # handrec-panel said "bye" (killed, crashed): every eye command ends at once
    pump_end = threading.Event()    # the panel's events (worn) keep coming until the run has really ended

    def pump():
        while not pump_end.is_set():
            try:
                ev = panel.events.get(timeout=0.5)
            except queue.Empty:
                continue
            if ev[:1] == ["bye"] and pump_end.is_set():
                break                   # its normal end after "quit" (Panel.close): not a lost panel (Dec 26)
            if ev[:1] == ["bye"]:       # the panel is gone (killed, crashed): everything ends at once
                panel_gone.set()
                done.set()
                log("eyes: handrec-panel ended")
                continue
            if ev[:1] in (["eyecard"], ["dot"], ["error"]) or ev[:2] in (["screen", "off"], ["screen", "fading"]):
                log("panel event: " + " ".join(ev))      # Dec 27: the run's log says what the panel showed
            if not screen.on_event(ev) and not dots.on_event(ev) and not card.on_event(ev) and \
                    not readback.on_event(ev):
                app.handle(ev)
    threading.Thread(target=pump, daemon=True).start()

    wait_worn = worn_waiter(lambda: app.worn, done)
    consent = dict(version=eyes.CONSENT_VERSION, text=eyes.CONSENT_TEXT, approved_wording=eyes.CONSENT_APPROVED,
                   how="command line, --agree", time=datetime.now().isoformat(timespec="seconds"), person=args.person)
    open(eyes.lock_path(), "w").write(str(os.getpid()))
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: done.set())
    lis = None
    if args.run and not (args.screen_check or args.card_check or args.look_check or args.screen_test
                         or args.check is not None):
        eyes.PAUSE = eyes.Pause(log=log)     # V3 runs: "Pause" / "weiter", or eyes --pause / --continue
        signal.signal(signal.SIGUSR1, lambda *_: eyes.PAUSE.request("eyes --pause"))
        signal.signal(signal.SIGUSR2, lambda *_: eyes.PAUSE.resume("eyes --continue"))
        # Dec 27 eve: a German video in the room paused a run three times. Spoken pause only with --voice-pause; the
        # pause that needs no speech is the headset off, and back on goes on (eyes.run_parts)
        lis = eye_listener(app, eyes.PAUSE, done) if getattr(args, "voice_pause", False) else None
        if not getattr(args, "voice_pause", False):
            log("eyes: no spoken pause (off unless --voice-pause); headset off pauses, back on goes on; "
                "eyes --pause / --continue work")
        eyes.VOICE_PAUSE = lis is not None      # the pause line names "next" only when it can be heard
    results = []
    scale = float(os.environ.get("HANDREC_EYE_SCALE") or 1.0)       # tests only: shorter holds
    if args.screen_check or args.card_check or args.look_check:
        rc = (eye_screen_check(done, pump_end, panel, screen, scale) if args.screen_check else
              eye_look_check(done, pump_end, panel, screen, card, dots, scale, readback) if args.look_check else
              eye_card_check(done, pump_end, panel, card, dots, scale))
        if panel_gone.is_set():
            print("NOT OK: " + eyes.MESSAGES["panel_gone"])
            return 1
        return rc
    eyes.PANEL_GONE = panel_gone.is_set     # the runs, the check and the screen test read it
    eyes.IPD_NOW = lambda: dots.ipd         # the lens distance (panel: at its start and on every change; Dec 26)
    eyes.IPD_LOG = lambda: list(dots.ipd_log)

    def ipd_changed(was, now):          # the wheel was turned: noted; in a V3 run a pause, so the references repeat
        log(f"eyes: lens distance changed {was * 1000:.2f} -> {now * 1000:.2f} mm")
        if eyes.PAUSE is not None and eyes.ipd_should_pause(eyes.RECORDING, now, lis is not None):
            eyes.PAUSE.request("lens distance changed", why="ipd")
    dots.on_ipd_change = ipd_changed
    if not (args.screen_check or args.card_check or args.look_check):
        t_ipd = time.monotonic()
        while dots.ipd is None and time.monotonic() - t_ipd < 2.0 and not args.fake:   # the panel's first lines
            time.sleep(0.05)
        line, off = eyes.ipd_note(args.person, dots.ipd)
        print(line, flush=True)
        log("eyes: " + line)
        if off:                         # said once, never blocks
            app.say(eyes.LINES["ipd_changed"])
            app.voice_wait()
    head = eye_headwatch()
    if args.screen_test:
        return eye_check(args, app, done, pump_end, panel, consent, scale, head, screen=screen)
    if args.check is not None:          # the same card as the runs, where GL works (it is the first thing seen)
        if gl_ok and not dots.load(eyes.write_dot_rgba(os.path.join(runtime_dir(), "eye-dot.rgba"))):
            log(f"eyes: the panel did not load the dot picture ({'; '.join(dots.errors) or 'no answer'})")
        return eye_check(args, app, done, pump_end, panel, consent, scale, head, card=card if gl_ok else None,
                         dots=dots if (gl_ok and dots.loaded) else None)
    try:
        if not dots.load(eyes.write_dot_rgba(os.path.join(runtime_dir(), "eye-dot.rgba"))):
            log(f"eyes: the panel did not load the dot picture ({'; '.join(dots.errors) or 'no answer'})")
        if runs and gl_ok:              # the grey surround, card in front, the same light in every run (Dec 27)
            eyes.SURROUND = eyes.Surround(screen)
            eyes.SURROUND.up(scale, done.is_set)
            log(f"eyes: grey surround up at {eyes.SURROUND.level}")
        results = eyes.run_wears(eyes.Client, app.say, app.voice_wait, lambda: app.worn, wait_worn, args.person,
                                 args.place, args.light, VERSION, consent, wears=args.wears,
                                 log=log, cancelled=done.is_set, step_scale=scale, head=head, dots=dots,
                                 face_spacer=args.face_spacer or "not given", card=card,
                                 panel_gone=eyes.PANEL_GONE, **v3)
        kept_all = bool(results) and results[-1]["outcome"] == "finished" and \
            (all(eyes.kept_runs(args.person, eyes3.ROUTINES[r]) >= args.wears for r in runs) if runs else
             eyes.kept_runs(args.person, None) >= args.wears)
        if args.then_screen_test and kept_all and not done.is_set():
            # Trolli (Dec 25): the screen test right after the third run, the headset still on; never if the runs
            # ended early; its result does not touch the three kept runs.
            app.say(eyes.LINES["screen_next"])
            app.voice_wait()
            end = time.monotonic() + max(0.5, eyes.SCREEN_PAUSE_S * scale)
            while time.monotonic() < end and app.worn is not False and not done.is_set():
                time.sleep(0.05)
            if app.worn is False:
                log("eyes: screen test not started: the headset came off during the pause")
                print("screen test not started: the headset came off during the pause")
            elif not done.is_set():
                eye_check(args, app, done, pump_end, panel, consent, scale, head, screen=screen, own=False)
        elif not done.is_set():
            app.voice_wait()
    finally:
        dots.hide()
        if eyes.SURROUND is not None:   # every end: finished, stopped, failed... the scene comes back over 3 s
            eyes.SURROUND.down()
            eyes.SURROUND = None
        done.set()
        pump_end.set()
        if lis is not None:
            lis.stop()
        eyes.PAUSE = None
        if head:
            head.stop()
        try:
            os.remove(eyes.lock_path())
        except OSError:
            pass
        panel.close()
    if results and results[-1]["outcome"] in ("head_tracking", "dots", "panel_gone"):
        print(f"eye run: {results[-1]['message']}", file=sys.stderr)
    return 0 if results and results[-1]["outcome"] == "finished" else 1


def worn_waiter(get, done, sleep=time.sleep, clock=time.time):
    """wait_worn(want) for the eye runs: True once the headset is on (want True) or off (False). Back on is waited
    for at most eyes.OFF_LIMIT_S (eye thread, Dec 27 eve: whoever puts it on later must not be recorded); taking it
    off at most 600 s."""
    def wait_worn(want, limit=None):
        limit = limit if limit is not None else (eyes.OFF_LIMIT_S if want else 600)
        t0 = clock()
        while clock() - t0 < limit and not done.is_set():
            if get() is want:
                return True
            sleep(0.2)
        return False
    return wait_worn


def eye_headwatch():
    """SteamVR's head tracking for an eye run (as record_shots does for hand takes): a fault stops the run. If the
    journal can't be read it says so and the run goes on unwatched. None when switched off (FHT_NO_HEADWATCH)."""
    if os.environ.get("FHT_NO_HEADWATCH"):
        return None
    head = headwatch.HeadWatch(journalctl=os.environ.get("FHT_HEADWATCH_JOURNALCTL"),
                               log=lambda m: print(m, file=sys.stderr, flush=True)).start()
    head.ready.wait(rs.HEAD_READY_S)
    if not head.available():
        print("warning: head tracking is not being watched (the journal can't be read); the eye run goes on",
              file=sys.stderr, flush=True)
    return head


VOICE_PAUSE_LANGS = ("en",)     # PC check Dec 26: English 9/9 heard, 1 of 683 lines a lone command; German too eager


def eye_listener(app, pause, done):
    """"Pause" and "weiter" ("pause" / "next" in English) during V3 eye runs, with the hand app's own listener (Vosk,
    offline, no audio kept). Our own voice is not heard: words count only while it is silent (voicecmd's guard).
    None (and a log line) without Vosk, a model or a microphone; eyes --pause / --continue still work."""
    if lang.current() not in VOICE_PAUSE_LANGS:
        log(f"eyes: no spoken pause in {lang.current()} (PC replay with the listener's rule, Dec 26: 25 of the 137 "
            "German eye-run lines were heard as pause or weiter); eyes --pause / --continue work")
        return None
    try:
        import voicecmd
    except ImportError as e:
        log(f"eyes: no spoken pause ({e}); eyes --pause / --continue work")
        return None
    lis = voicecmd.Listener()
    lis.on_pause = lambda: pause.request("heard pause")   # no on_stop: a false "stop" would cost the run (PC, Dec 26)
    lis.on_next = lambda: pause.resume("heard next")     # "weiter" in German
    lis.min_conf = voicecmd.EYE_MIN_CONF                  # finished phrases only, every word this sure (Dec 27 eve)

    def heard(text, words, hit):        # what the recognizer heard, with its confidence (no audio is kept)
        confs = " ".join(f"{w}:{c:.2f}" if isinstance(c, (int, float)) else f"{w}:?" for w, c in words or [])
        log(f"eyes: heard {text!r} [{confs}]" + (f" -> {hit}" if hit else " (not counted)"))
    lis.on_heard = heard
    why = lis.start()
    if why:
        log(f"eyes: no spoken pause ({why}); eyes --pause / --continue work")
        return None

    def guard():                    # the app's voice plays: its words ("Pause. Say next ...") never count
        was = None
        while not done.is_set() and not lis.stop_ev.is_set():
            on = bool(getattr(app, "speaking", False)) or not app.voice_q.empty()
            if on != was:
                lis.speaking(on, guard=True)
                was = on
            time.sleep(0.05)
    threading.Thread(target=guard, daemon=True).start()
    log("eyes: listening for pause / next")
    return lis


def eye_screen_check(done, pump_end, panel, screen, scale):
    """`eyes --screen-check`: the screen overlay alone (black, grey, white, off; about 17 s), recording nothing, for
    the unworn safety test. Prints what the panel reported: largest level step between reports, how it cleared."""
    try:
        out = eyes.screen_check(screen, sleep=lambda s: done.wait(s * scale), log=log)
    finally:
        screen.off()
        screen.wait_off(eyes.SCREEN_OFF_S + 3.0)
        screen.close()
        done.set()
        pump_end.set()
        try:
            os.remove(eyes.lock_path())
        except OSError:
            pass
        panel.close()
    print(f"screen check: {out['reported']} level reports, largest step between two {out['max_step']}, "
          f"cleared {'yes' if out['cleared'] else 'NO'} ({', '.join(o['why'] for o in out['offs']) or 'no off seen'})")
    for e in out["errors"]:
        print(f"  panel: error screen {e}")
    return 0 if out["cleared"] and not out["errors"] else 1


def eye_look_check(done, pump_end, panel, screen, card, dots, scale, readback=None):
    """`eyes --look-check`: the grey, the eye card and the red dot together for 15 s, as a run shows them; records
    nothing. The wearer says what they see. Prints the panel's reports and errors; exit 1 if anything is wrong."""
    try:
        if not dots.load(eyes.write_dot_rgba(os.path.join(runtime_dir(), "eye-dot.rgba"))):
            dots.errors.append("the dot picture was not loaded (" + ("; ".join(dots.errors) or "no answer") + ")")
        out = eyes.look_check(screen, card, dots, sleep=lambda s: done.wait(s * scale), log=log, readback=readback)
    finally:
        card.hide()
        dots.hide()
        screen.close()
        done.set()
        pump_end.set()
        try:
            os.remove(eyes.lock_path())
        except OSError:
            pass
        panel.close()
    for e in out["card_errors"] + out["dot_errors"] + out["screen_errors"]:
        print(f"  panel: error {e}")
    for name, d in (out.get("readback") or {}).items():         # SteamVR's own view, taken while all three show
        print(f"  SteamVR {name}: " + ("no overlay" if d is None else " ".join(f"{k}={v}" for k, v in d.items())))
    for p in out.get("readback_problems") or []:
        print(f"  NOT AS WANTED: {p}")
    print(f"look check: grey {out['screen_reports']} reports, card {len(out['card_reports'])} pictures, dot "
          f"{len(out['dot_reports'])} reports; {'OK' if out['ok'] else 'NOT OK'} (the panel's side only: ask the "
          "wearer whether the card and the red dot were in front of the grey)")
    return 0 if out["ok"] else 1


def eye_card_check(done, pump_end, panel, card, dots, scale):
    """`eyes --card-check`: the eye card ahead / up / down, then three dots, then both hidden (about 15 s); records
    nothing. Prints the panel's reports, errors and whether both were hidden; exit 1 if anything is wrong."""
    try:
        if not dots.load(eyes.write_dot_rgba(os.path.join(runtime_dir(), "eye-dot.rgba"))):
            dots.errors.append("the dot picture was not loaded (" + ("; ".join(dots.errors) or "no answer") + ")")
        out = eyes.card_check(card, dots, sleep=lambda s: done.wait(s * scale), log=log)
    finally:
        card.hide()
        dots.hide()
        done.set()
        pump_end.set()
        try:
            os.remove(eyes.lock_path())
        except OSError:
            pass
        panel.close()
    for y, p, ns in out["card_reports"]:
        print(f"  panel: eyecard {y:.2f} {p:.2f} {ns}")
    for y, p, ns in out["dot_reports"]:
        print(f"  panel: dot {y:.2f} {p:.2f} {ns}")
    for e in out["card_errors"]:
        print(f"  panel: error eyecard {e}")
    for e in out["dot_errors"]:
        print(f"  panel: error dot {e}")
    why = lambda offs: ", ".join(o["why"] for o in offs) or "no off seen"
    print(f"card check: card {len(out['card_reports'])} pictures shown, hidden {'yes' if out['card_hidden'] else 'NO'} "
          f"({why(out['card_offs'])}); dot {len(out['dot_reports'])} shown, hidden "
          f"{'yes' if out['dot_hidden'] else 'NO'} ({why(out['dot_offs'])}); {'OK' if out['ok'] else 'NOT OK'}")
    return 0 if out["ok"] else 1


def eye_check(args, app, done, pump_end, panel, consent, scale, head, screen=None, own=True, card=None, dots=None):
    """`eyes --check [S]`: one worn run that stops by itself once S s (55) of recording are reached (checked between
    spoken lines, so a sentence being spoken can add a few seconds; the last step, eyes wide, may be cut).
    Its own outcome "check": never one of the three runs. Prints and saves frames, dropped, frames per second, folder
    size, CPU busy share before and during, head tracking (headwatch). Files are kept; it says how to delete them."""
    if screen is not None:              # --screen-test: one minute, relaxed eyes, black / white / black
        limit, steps, kind = eyes.SCREEN_LIMIT_S, eyes.SCREEN_STEPS, "screen_test"
    else:
        limit = min(float(args.check or eyes.CHECK_LIMIT_S), eyes.CHECK_LIMIT_S)   # checked between spoken lines too
        steps, kind = eyes.CHECK_STEPS, "check"
    t0 = time.time()
    cpu_before = eyes.cpu_share_now(1.0)
    try:
        run = eyes.EyeRun(eyes.Client(), app.say, app.voice_wait, lambda: app.worn, args.person, args.place, args.light,
                          VERSION, consent, 0, steps=steps, step_scale=scale, log=log,
                          cancelled=done.is_set, kind=kind, max_record_s=limit, head=head, screen=screen,
                          face_spacer=args.face_spacer or "not given", card=card, panel_gone=eyes.PANEL_GONE,
                          dots=dots if card is not None else None)
        out = run.run()
        if screen is not None:          # the scene is back before the panel goes (it would hide it at once)
            screen.off()
            if not screen.wait_off(eyes.SCREEN_OFF_S + 3.0):
                print("warning: the panel did not report the screen off; it hides it when it quits", file=sys.stderr)
        if not done.is_set():
            app.voice_wait()
    finally:
        if screen is not None:
            screen.close()
        if own:                         # own=False: after the three runs (--then-screen-test), the caller cleans up
            done.set()
            pump_end.set()
            try:
                os.remove(eyes.lock_path())
            except OSError:
                pass
            panel.close()
    rep = out.get("check") or {}
    if head:
        rep["head_tracking"] = dict(watched=head.available(), fault=head.tripped_since(t0))
        if own:
            head.stop()
    else:
        rep["head_tracking"] = dict(watched=False, fault=None)
    rep["cpu_before"] = cpu_before
    if screen is not None:              # with the off glide that came after the run
        out["screen"] = rep["screen"] = screen.summary()
    if run.session and out["outcome"] not in ("taken_off",):
        run.write_manifest(out["outcome"], dict(out, check=rep))
    print(f"eye {'screen test' if screen is not None else 'check'}: {out['outcome']}. {out['message']}")
    if run.session:
        pct = lambda v: f"{v * 100:.0f}%" if isinstance(v, float) else "not measured"
        print(f"  session {run.session}, recorded {rep.get('recorded_s')} s (limit {limit:g} s"
              f"{', stopped at the limit' if rep.get('stopped_at_limit') else ''})")
        print(f"  eye frames {rep.get('eye_frames')}, dropped {json.dumps(rep.get('dropped'))}, "
              f"frames per second {rep.get('fps')}")
        print(f"  folder {rep.get('folder_bytes')} bytes: {run.dir}")
        print(f"  CPU busy before {pct(rep.get('cpu_before'))}, while recording {pct(rep.get('cpu_during'))}")
        ht = rep["head_tracking"]
        print("  head tracking: " + ("not watched (journal not readable)" if not ht["watched"]
                                     else f"dropped ({ht['fault']}: {headwatch.MESSAGES.get(ht['fault'], '')})"
                                     if ht["fault"] else "no drop seen"))
        print(f"  saved in {os.path.join(run.manifest_dir(), 'manifest.json')}; files are kept.")
        print(f"  delete it with: handrec.py eyes --delete {run.session}")
    if screen is not None:
        sc = rep["screen"]
        print(f"  screen: {len(sc['asked'])} changes asked, {sc['reported']} level reports, largest step {sc['max_step']}"
              f", cleared: {', '.join(o['why'] for o in sc['offs']) or 'no off seen'}")
    return 0 if out["outcome"] == kind else 1


def cmd_ghost_demo(args):
    """A first look at the pose guide on the headset (docs/GHOST-HAND.md): the panel plays a timed script of ghost lines
    (palms at the centre, the edges, the lap, fists, pinch, point) and hides the hands at the end."""
    rt = runtime_dir()
    shapes = ghost.write_shapes(os.path.join(rt, "ghost-shapes.txt"))
    script = ghost.write_demo(os.path.join(rt, "ghost-demo.txt"), args.position)
    # Trolli stood for the Dec 18 demo, which placed the hands for sitting (higher, further out): say which it is.
    print(f"ghost demo placed for {args.position}" + (" (standing: --position standing)" if args.position == "sitting" else ""),
          file=sys.stderr)
    exe = panel_exe()
    if not os.path.exists(exe):
        print("handrec-panel not found: " + exe, file=sys.stderr)
        return 1
    if not ghost.viewer_ok() and not args.force:
        print("the hand viewer would draw the guide wrongly (driver.txt hand_model); install patch 0006 or use ghost/solid "
              "(--force shows it anyway)", file=sys.stderr)
        return 1
    try:
        busy = subprocess.run(["pgrep", "-f", "record_shots.py"], capture_output=True).returncode == 0
    except OSError:         # no pgrep: nothing to go by (review G5)
        busy = False
    if busy:
        print("a recording is running: its own guide hands would fight the demo's", file=sys.stderr)
        return 1
    # Tracked real hands and guide hands on the same side take turns per packet in the viewer (Trolli, Dec 18 18:50:
    # "it constantly flickered"), so the demo stops hand tracking like a recording does, and starts it again after.
    paused = not getattr(args, "keep_tracker", False) and tracker_active()
    if paused:
        print("hand tracking is off for the demo; it comes back by itself", file=sys.stderr)
        rp.systemctl("stop")
    elif tracker_active():
        print("hand tracking is on: keep your hands down (or out of view) during the demo", file=sys.stderr)
    log(f"ghost demo: {args.seconds:g} s" + (", tracker paused" if paused else ""))
    try:
        return subprocess.run([exe, "--ghost-demo", shapes, script, f"{args.seconds:g}"]).returncode
    except OSError as e:
        print(f"handrec-panel did not start: {e}", file=sys.stderr)
        return 1
    finally:
        if paused:
            rp.systemctl("start")


def build_id():
    """The commit the kit was built from (BUILD, written by package.sh), else the source tree's, else "unknown"."""
    for p in (os.path.join(HERE, "BUILD"), os.path.join(os.path.dirname(HERE), "BUILD")):
        try:
            return open(p).read().strip() or "unknown"
        except OSError:
            pass
    try:
        return subprocess.run(["git", "-C", HERE, "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              timeout=5).stdout.strip() or "unknown"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def cmd_groups(args):
    """Prints the installed build's groups by family as the menu shows them (Trolli, Dec 19: group names were quoted
    from an older build). Same list in every build; the notes say where a group can't run."""
    fams = [dict(family=key, title=head, groups=[dict(number=g, name=title, note=rs.group_note(g) or "")
                                                  for g, title, _ in rs.GROUPS if rs.GROUP_FAMILY.get(g) == key])
            for key, head in rs.FAMILIES]
    if args.json:
        print(json.dumps(dict(build=build_id(), version=VERSION, families=fams), indent=1))
        return 0
    print(f"Hand Recording {VERSION}, build {build_id()}")
    for f in fams:
        print(f"{f['title']}:")
        for g in f["groups"]:
            print(f"  {g['number']:>2}. {g['name']}" + (f"  ({g['note']})" if g["note"] else ""))
    return 0


def cmd_keepawake(args):
    """--restore: puts SteamVR's screen-off timeout back after a run (for ExecStopPost: a hard stop of the app can skip
    it). Safe to call any time: it changes nothing unless a run of ours left it raised.
    --raise N: raises it to N seconds (60-3600) outside a run, e.g. so the cameras stay on during an install on the
    desk. Always follow with --restore; a recording run ending or the app restarting also restores it."""
    exe = panel_exe()
    if not os.path.exists(exe):
        print(f"no panel helper at {exe}", file=sys.stderr)
        return 1
    cmd = [exe, "--keep-awake", str(int(args.raise_s))] if args.raise_s is not None else [exe, "--restore-awake"]
    return subprocess.run(cmd, timeout=60).returncode


def cmd_selftest(args):
    """On the headset: the real dashboard tab, a scratch mode file and scratch settings, no tracker changes."""
    import tempfile
    td = tempfile.mkdtemp(prefix="handrec-selftest-")
    if args.fake:
        panel = FakePanel()
    else:
        panel = Panel(panel_exe(), os.path.join(assets_dir(), "icon.png"), theme.MENU_W, theme.MENU_H)
        first = panel.events.get(timeout=30)
        if first[:1] != ["ready"]:
            print("handrec-panel did not start: " + " ".join(first), file=sys.stderr)
            panel.close()
            return 1
        if args.open:
            panel.send("open")
    app = App(Assets(assets_dir(), private_dir()), panel, os.path.join(td, "shots"), voice=False,
              settings=Settings(os.path.join(td, "settings.json")),
              mode=trollimode.TrolliMode(os.path.join(td, "mode"), os.path.join(td, "mode.persist")), tracker=lambda *_: None, tracker_on=True,
              is_installed=lambda tool: True)
    try:
        fails = self_test(app, dwell=args.dwell)
    finally:
        panel.close()
        shutil.rmtree(td, ignore_errors=True)
    return 1 if fails else 0


def cmd_mode(args):
    names = {v: k for k, v in trollimode.NAMES.items()}
    m = trollimode.TrolliMode(trollimode.env("TT_MODE_FILE", "TROLLI_MODE_FILE", default=trollimode.SHM))
    m.set(names[args.name])
    print("mode " + args.name)
    return 0


def cmd_stop(_):
    if eyes.eye_run_active():       # an eye run (handrec.py eyes) has no menu: it is stopped by its signal
        pid = int(open(eyes.lock_path()).read().strip())
        os.kill(pid, signal.SIGTERM)
        print("asked the eye run to stop; Babble's recording is stopped and the run does not count")
        return 0
    p = os.path.join(runtime_dir(), "ctl")
    try:
        fd = os.open(p, os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        print("the app is not running", file=sys.stderr)
        return 1
    os.write(fd, b"stop\n")
    os.close(fd)
    print("asked the app to stop after the current shot; what was recorded is kept")
    return 0


def cmd_render(args):
    """Every screen and a card per phase as PNGs, with made-up state, for a look on a PC."""
    os.makedirs(args.out, exist_ok=True)
    os.environ["HANDREC_RUNTIME"] = args.out
    app = App(Assets(assets_dir()), FakePanel(), args.root, voice=False,
              settings=Settings(os.path.join(args.out, "settings.json")), mode=FakeMode(), tracker_on=True,
              is_installed=lambda t: t == "gaze")
    app.person, app.place, app.light = "p3", "room2", "C"
    app.results = {"1": (4, 4, "finished")}
    app.visit_sessions = ["x"]
    app.games = gamemodes.Store(os.path.join(args.out, "games.json"))
    for k, (nm, pts, md) in enumerate((("Alex", 142, "stars"), ("Trolli", 118, "score"))):
        app.games.add_run(f"p{k + 2}", nm, dict(ts=f"t{k}", mode=md, points=pts, takes=9, groups=2, week="x"))
    app.games.add_rating("p2", "stars", 5)
    app.games.add_rating("p2", "score", 3)
    app.settings.set("game", "rotate")
    app.game = gamemodes.Game("score", app.games, "p2", "Alex", ctx="living+A")
    for i in range(3):
        app.game.observe(dict(phase="kept", shot=f"t{i}", group="1", ok=True, failed=[], attempt=0))
    app.rating = 4
    for s in ("home", "tracker_off", "settings", "help", "options", "person", "height", "place", "about", "consent", "groups", "running", "done",
              "confirm_delete", "storage", "games", "rate", "open"):
        app.screen = s
        app.draw_screen().png(os.path.join(args.out, f"screen_{s}.png"), level=6)
    st = dict(group="1", shot="r_back", index=3, total=5, kept=2, seconds=5, hands={"right": "away"},
              instruction=next(s["text"] for s in rs.SHOTS if s["id"] == "r_back"))
    for ph in ("ready", "countdown", "recording", "again", "kept"):
        app.draw_card(dict(st, phase=ph), (1, 5)).png(os.path.join(args.out, f"card_{ph}.png"), level=6)
    app.screen = "running"                  # the game's card parts: chip, "Saved" bar and the score text
    for md in gamemodes.MODES:
        app.game = gamemodes.Game(md, app.games, "p2", "Alex", ctx="living+A")
        app.game.observe(dict(phase="kept", shot="t0", group="1", ok=True, failed=[], attempt=0))
        for ph, extra in (("recording", dict(cue=0)), ("kept", {})):
            app.draw_card(dict(st, phase=ph, **extra), (1, 5)).png(os.path.join(args.out, f"card_game_{md}_{ph}.png"), level=6)
    app.game = gamemodes.Game("stars", app.games, "p2", "Alex", ctx="living+A")     # the start and end of a run
    app.game.observe(dict(phase="kept", shot="t0", group="1", ok=True, failed=[], attempt=0))
    app.game.observe(dict(phase="finished", group="1", kept=1))
    app.screen = "running"
    app.draw_card(dict(group=None, phase="note", shot="ref", title_meta="Game mode", head="Stars mode",
                       text=app.game.intro_text(), bar=app.game.intro_bar(), total=1, index=0, kept=0, hands={}, wide=True),
                  (1, 1)).png(os.path.join(args.out, "card_game_intro.png"), level=6)
    app.draw_card(dict(st, phase="finished"), (1, 5)).png(os.path.join(args.out, "card_game_group_done.png"), level=6)
    app.screen = "done"
    app.draw_screen().png(os.path.join(args.out, "screen_done_stars.png"), level=6)
    app.game, app.screen = None, "done"
    for hint in ("show", "still"):
        app.draw_card(dict(st, phase="waiting", hint=hint), (1, 5)).png(
            os.path.join(args.out, f"card_waiting_{hint}.png"), level=6)
    shots = {s["id"]: s for s in rs.SHOTS}
    ids1 = rs.group_ids("1", "p1")

    def staged_state(sid, phase, cue=None, **kw):
        sh = shots[sid]
        g = next(k for k, _, _ in rs.GROUPS if sid in rs.group_ids(k, "p1"))
        ids = rs.group_ids(g, "p1")
        return dict(dict(group=g, phase=phase, shot=sid, total=len(ids), index=ids.index(sid) + 1,
                         kept=ids.index(sid), staged=True, title=sh["title"], hands=sh["hands"],
                         instruction=sh["text"], cue=cue, cues=[c["text"] for c in sh["cues"]],
                         says=len(sh["cues"]), part=sh["extra"].get("part"), parts=sh["extra"].get("parts"),
                         piece=rs.continues(sh), since=now - 7,
                         more=rs.more_follow(sh) and phase in ("saving", "kept"),
                         targets=sh["targets"][cue] if cue is not None else sh.get("start_targets")), **kw)
    now = time.time()
    for name, st in (("take_intro", staged_state("quick_palms_1", "ready")),
                     ("take_first_hand", staged_state("quick_palms_1", "recording", 0)),
                     ("take_count", staged_state("quick_palms_1", "recording", 0, step="count")),
                     ("take_both_hands", staged_state("quick_palms_1", "recording", 1)),
                     ("take_edges", staged_state("quick_palms_1", "recording", 3)),
                     ("take_saving_between", staged_state("quick_palms_1", "saving", 6)),
                     ("take_next_part", staged_state("quick_palms_2", "ready")),
                     ("take_far", staged_state("quick_palms_2", "recording", 2)),
                     ("take_crossed", staged_state("both_cross_right_first_1", "recording", 2)),
                     ("take_asking", dict(staged_state("both_cross_right_first_1", "asking"))),
                     ("take_uncross", staged_state("both_cross_right_first_1", "recording", 4)),
                     ("take_kept", staged_state("quick_palms_2", "kept", 5)),
                     ("take_in_place", staged_state("quick_palms_1", "recording", 1,         # live hand check (Dec 18)
                                                    in_place={"left": True, "right": False})),
                     ("camera_lost", staged_state("quick_backs_1", "camera_lost")),
                     ("starting", dict(group="1", phase="starting", shot="ref", total=len(ids1), index=1,
                                       since=now - 3)),
                     ("brief", dict(group="1", phase="brief", shot="ref", total=len(ids1), index=1, text=rs.BRIEF,
                                    since=now - 20))):
        app._dots = {}          # each preview shows the dots where they end up
        app.draw_card(st, (1, 1), now=now).png(os.path.join(args.out, f"card_{name}.png"), level=6,
                                               radius=App.CARD_RADIUS)
    def fake_tile(cam, w, h, angle, dots, boxes=()):      # a test picture: brighter towards the camera's own top
        return dict(cam=cam, w=w, h=h, angle=angle, dots=dots, boxes=list(boxes),
                    grey=bytes(min(255, 40 + (h - y) * 180 // h + (40 if (x // 40 + y // 40) % 2 else 0))
                               for y in range(h) for x in range(w)))
    for where, cams, (w, h), ang in (("above", ("upper_left", "upper_right"), (320, 240), (0.6, -0.6)),
                                     ("below", ("slam_left", "slam_right"), (352, 341), (0.8, -0.8))):
        views = dict(where=where, tiles=[fake_tile(c, w, h, a, {"left" if c.endswith("left") else "right":
                                                                (w * 0.5, h * 0.3)},
                                                   [(w * 0.35, h * 0.2, w * 0.6, h * 0.45, True)] if where == "below" else ())
                                         for c, a in zip(cams, ang)])
        app.draw_cams(views, {"left": True}).png(os.path.join(args.out, f"cams_{where}.png"), level=6, radius=App.CARD_RADIUS)
    ids = rs.group_ids("2")
    app.draw_card(dict(group="2", phase="intro", shot=ids[1], total=len(ids), index=0, kept=0, hands={},
                       instruction=texts.group_intro("2", GROUP_TITLE["2"], len(GROUP_IDS["2"]), True)), (2, 5)).png(
        os.path.join(args.out, "card_intro.png"), level=6)
    app.draw_card(dict(st, phase="ready", shot="ref", hands={}, index=1, kept=0, instruction=rs.REF["text"]),
                  (1, 5)).png(os.path.join(args.out, "card_ref.png"), level=6)
    for name in os.listdir(args.out):
        if name.startswith(("menu-", "card-")):
            os.remove(os.path.join(args.out, name))
    print(f"pictures in {args.out}")
    return 0


def cmd_outbox(args):
    """For the PC's puller over SSH: compressed sessions it may take, and whether it may take them now."""
    if args.sent:
        try:
            compress.outbox_mark_sent(args.sent)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        print("marked " + args.sent)
        return 0
    print(json.dumps(compress.outbox_list()))
    return 0


def cmd_move(args):
    sd = args.sd or find_sd()
    if not sd:
        print("no SD card found (or pass --sd)", file=sys.stderr)
        return 1
    ss = sessions(args.root)
    print(f"{len(ss)} finished sessions in {args.root} -> {sd}/hand-shots")
    if not args.yes:
        print("dry run: add --yes to move them")
        return 0
    m = Mover(args.root, sd)
    m.run()
    print(m.text)
    return 1 if m.failed else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="what", required=True)
    r = sub.add_parser("run")
    r.add_argument("--open", action="store_true", help="open the dashboard on the app's tab")
    r.add_argument("--minutes", type=float, default=0, help="close the app after this long (first trials)")
    sub.add_parser("stop")
    md = sub.add_parser("mode")
    md.add_argument("name", choices=sorted(trollimode.NAMES.values()))
    ob = sub.add_parser("outbox", help="compressed sessions for the PC (JSON); --sent NAME after a verified copy")
    ob.add_argument("--sent")
    rd = sub.add_parser("render")
    rd.add_argument("out")
    st = sub.add_parser("selftest", help="press every control once (scratch settings and mode file)")
    st.add_argument("--fake", action="store_true", help="no SteamVR: check the app side only")
    st.add_argument("--open", action="store_true", help="open the dashboard on the tab first")
    st.add_argument("--dwell", type=float, default=0.0, help="seconds to show each result in the dashboard")
    rc = sub.add_parser("record", help="run groups with the card, no menu (checks over SSH, dry runs)")
    rc.add_argument("--group", action="append", required=True, choices=[k for k, _, _ in rs.GROUPS])
    rc.add_argument("--person", default="p0")
    rc.add_argument("--place", default="bedroom")
    rc.add_argument("--light", default="C", choices=sorted(rs.LIGHTS))
    rc.add_argument("--desk", action="store_true", help="unworn check on the desk: never stop for no presence")
    rc.add_argument("--keep-all", action="store_true", help="dry run: keep every take, never stop for missing hands")
    rc.add_argument("--keepawake", action="store_true", help="raise SteamVR's standby timeout for this run")
    rc.add_argument("--no-voice", action="store_true")
    rc.add_argument("--no-compress", action="store_true", help="don't compress the sessions after recording")
    rc.add_argument("--start", choices=("voice", "hand", "timer"), help="how takes start, this run only")
    rc.add_argument("--game", choices=gamemodes.CHOICES, help="game mode, this run only (default: the setting)")
    rc.add_argument("--fake", action="store_true", help="no SteamVR panel (tests)")
    rc.add_argument("--minutes", type=float, default=0, help="stop after the current take once this long")
    ey = sub.add_parser("eyes", help="eye expression test run through Babble's capture socket (draft, off by default)")
    ey.add_argument("--ipd-target", type=float, metavar="MM",
                    help="the person's usual lens distance (IPD) in mm; a run says so when it is 0.3 mm or more off")
    ey.add_argument("--pause", action="store_true", help="pause the running eye run (as saying \"Pause\")")
    ey.add_argument("--voice-pause", action="store_true", help="V3 runs: also listen for spoken pause / next (off by "
                    "default: speech in the room paused runs, Dec 27); the headset off always pauses")
    ey.add_argument("--continue", dest="go_on", action="store_true",
                    help="go on after a pause (as saying \"weiter\" / \"next\"): the interrupted section again")
    ey.add_argument("--switch", choices=("on", "off"), help="allow eye runs on this headset (needs the opt-in area)")
    ey.add_argument("--person", default="p1")
    ey.add_argument("--place", default="not given", help="room id; not given if left out (Dec 25: no placeholder)")
    ey.add_argument("--light", default="not given", choices=sorted(rs.LIGHTS) + ["not given"])
    ey.add_argument("--agree", action="store_true", help="the person heard the eye consent text and agreed")
    ey.add_argument("--wears", type=int, default=eyes.WEARS)
    ey.add_argument("--list", action="store_true", help="list the eye runs on this headset")
    ey.add_argument("--delete", metavar="SESSION", help="delete one eye run (Babble's folder and ours)")
    ey.add_argument("--no-voice", action="store_true")
    ey.add_argument("--fake", action="store_true", help="no SteamVR panel (tests)")
    ey.add_argument("--screen-test", action="store_true",
                    help="one worn minute, relaxed eyes: screen black, slowly white, slowly black; never one of the runs")
    ey.add_argument("--face-spacer", choices=("yes", "no"),
                    help="the headset has a face spacer (eye cameras further away); saved in every manifest")
    ey.add_argument("--then-screen-test", action="store_true",
                    help="once all runs are kept, go on with the screen test, the headset still on")
    ey.add_argument("--screen-check", action="store_true",
                    help="the screen overlay alone, about 17 s, records nothing (unworn safety test)")
    ey.add_argument("--card-check", action="store_true",
                    help="the eye card ahead/up/down, then three dots, about 15 s, records nothing (unworn check)")
    ey.add_argument("--look-check", action="store_true",
                    help="the grey, the eye card and the red dot together for 15 s, records nothing (look before a run)")
    ey.add_argument("--run", type=str, default=None, metavar="RUN[,RUN...]",
                    help="version 3: eyes (lids, forehead at rest), faces1 / faces2 (the whole face, two parts; "
                         "faces alone is refused), pupils, levels; each keeps its own three runs. A list "
                         "(levels,faces1) does every listed run at each headset position. Without it: version 2")
    ey.add_argument("--no-winks", action="store_true", help="version 3 eyes run: leave out the winks")
    ey.add_argument("--no-flash", action="store_true", help="pupils run: leave out the quick dark and bright changes")
    ey.add_argument("--hold-view", choices=("small", "none"), default=None,
                    help="version 3: during a hold the drawing small above the dot, or none")
    ey.add_argument("--probe", action="store_true", help="Babble status only (hello + status, never start): records nothing")
    ey.add_argument("--check", nargs="?", type=float, const=eyes.CHECK_LIMIT_S, metavar="S",
                    help="one short worn check, stops by itself after S s (55) of recording; a sentence being spoken can add a few "
                         "seconds; never one of the runs")
    gd = sub.add_parser("ghost-demo", help="30 s look at the pose guide hands on the headset (no recording)")
    gd.add_argument("--seconds", type=float, default=30.0)
    gd.add_argument("--position", choices=POSITIONS, default="sitting")
    gd.add_argument("--force", action="store_true", help="show it even if the viewer cannot draw the guide look")
    gd.add_argument("--keep-tracker", action="store_true", help="leave hand tracking on (hands must stay out of view)")
    gp = sub.add_parser("groups", help="this build's groups by family (quote these, not memory)")
    gp.add_argument("--json", action="store_true")
    ka = sub.add_parser("keepawake", help="SteamVR's screen-off timeout: --restore puts it back, --raise N raises it")
    kg = ka.add_mutually_exclusive_group(required=True)
    kg.add_argument("--restore", action="store_true")
    kg.add_argument("--raise", dest="raise_s", type=int, metavar="SECONDS", help="60 to 3600; undo with --restore")
    mv = sub.add_parser("move-to-sd")
    mv.add_argument("--sd")
    mv.add_argument("--yes", action="store_true")
    for p in (r, rd, mv, rc):
        p.add_argument("--root", default=default_root())
    a = ap.parse_args(argv)
    return {"run": cmd_run, "stop": cmd_stop, "render": cmd_render, "outbox": cmd_outbox, "move-to-sd": cmd_move, "mode": cmd_mode,
            "selftest": cmd_selftest, "record": cmd_record, "eyes": cmd_eyes, "ghost-demo": cmd_ghost_demo,
            "keepawake": cmd_keepawake, "groups": cmd_groups}[a.what](a)


if __name__ == "__main__":
    sys.exit(main())
