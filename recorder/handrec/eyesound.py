"""Sounds of the eye runs, version 3 (Dec 26, EYE-RUN-V3-SPEC section 7). All made here, 48 kHz mono, no samples from
elsewhere.

- Every sound has one voice since Dec 27: Trolli's pick "Soft organ" (Hum D and Chimes 4 of the storyboard), ported
  from the redesign's recipe (eye-redesign/final-sounds/organ.py): partials 1, 2, 3, 4, 6 (weights .6 .5 .3 .2 .1), two
  copies at -3 and +3 cents, one phase per copy and partial running through.
- The hum for closing and opening (Trolli: "low for close, high for open"): open = 330 Hz, shut = 165 Hz, the pitch on
  the movement's curve (openness()), a slow swell 1 + 0.06 sin(2 pi 0.6 t), 150 ms cosine fade in and out.
  One file per whole movement, so no gap can appear between pieces. The drawing moves with the same curve
  (openness()). The delay until the sound is heard is not known: the curve is what was asked, never the true lid.
- The strength steps: a chime per new zone (G4, then D5; the first zone has none) and a falling release (D5, G4).
- Only the pupils run still uses tick (G4 0.12 s), start (G4 0.35 s) and done (D4 0.35 s): nothing is above D5.
- Loudness: the hum is made at SOUND_RMS_DBFS (RMS), every other sound at its offset in REL_DB (the recipe made them
  equally loud A-weighted; these are the plain RMS differences it measured), no peak above -6 dBFS. The spec asks for half as loud as the voice; the voice files'
  RMS is measured on the PC (voice_rms()), and SOUND_RMS_DBFS is set from it there. Not verified yet.
"""
import hashlib
import math
import os
import shutil
import struct
import subprocess
import threading
import time
import wave

RATE = 48000
HUM_OPEN_HZ, HUM_SHUT_HZ = 330.0, 165.0
HUM_HARMONIC = None             # (before Dec 27: the sine hum's second harmonic); the organ's PARTS replace it
HUM_FADE_S = 0.15
SOUND_RMS_DBFS = -25.4          # the hum as Trolli heard it in the storyboard (final-sounds/MEASURED.json hum_slow)
PARTS = ((1, 0.6), (2, 0.5), (3, 0.3), (4, 0.2), (6, 0.1))     # the organ: (partial, weight)
DETUNE_CENTS = (-3, 3)
SWELL_HZ, SWELL_DEPTH = 0.6, 0.06
PEAK_DBFS = -6.0
REL_DB = {"hum_slow": 0.0, "hum_blink3": -1.0, "chime_2": -2.1, "chime_3": -3.9, "release": -3.1,
          "tick": -2.1, "start": -1.7, "done": -0.4}
CURVES = {   # movement -> [(part, seconds)]: down = closing, low = shut, up = opening, high = open
    "slow": [("down", 2.5), ("low", 1.0), ("up", 2.5)],
    "blink3": [("down", 0.25), ("low", 0.15), ("up", 0.35), ("high", 1.0)] * 3,
}
TONES = {   # name -> (Hz, seconds, attack s, decay /s, tail s): the organ's short notes (pupils run only)
    "tick": (392.0, 0.12, 0.015, 14.0, 0.03),
    "start": (392.0, 0.35, 0.03, 5.0, 0.1),
    "done": (294.0, 0.35, 0.03, 5.0, 0.1),
}


# G5; the first zone gets none), 0.8 s with a natural decay, and a falling two-note release at the end. Trolli picks
# the sounds from options first: any file named <sound>.wav in CHOSEN_DIR replaces the made one (sound_choice()).
# The strength steps (redesign section 11): zone 2 G4, zone 3 D5 (zone 1 none), 1.15 s, attack 30 ms squared, decay
# exp(-2.6 t); the release D5 then G4 0.4 s later. Any file named <sound>.wav in CHOSEN_DIR still replaces a made one.
CHIMES = {"chime_2": 392.0, "chime_3": 587.0}
CHIME_S, CHIME_ATTACK_S, CHIME_DECAY, CHIME_TAIL_S = 1.15, 0.03, 2.6, 0.1
RELEASE = ((0.0, 587.0, 0.9), (0.4, 392.0, 1.4))     # (start s, Hz, seconds): falling D5 -> G4, 1.8 s in all


CHOSEN_DIR = os.environ.get("FHT_EYE_SOUND_DIR") or os.path.expanduser("~/.local/share/handrec/eye-sounds-chosen")


def _organ(freq, n, seed):
    """The organ voice, n samples; freq(i) the pitch of sample i (or a number). One running phase per copy and
    partial, so a glide never jumps; start phases from a fixed seed (the same file every build)."""
    import random
    rng = random.Random(seed)
    fixed = not callable(freq)
    out = [0.0] * n
    for c in DETUNE_CENTS:
        k_c = 2 ** (c / 1200.0) * 2 * math.pi / RATE
        offs = [(k, a, rng.uniform(0, 6.28)) for k, a in PARTS]
        ph = 0.0
        for i in range(n):
            ph += (freq if fixed else freq(i)) * k_c
            out[i] += sum(a * math.sin(k * ph + o) for k, a, o in offs)
    return out


def _fade(x, sec):
    k = int(sec * RATE)
    for i in range(min(k, len(x) // 2)):
        g = 0.5 - 0.5 * math.cos(math.pi * i / k)
        x[i] *= g
        x[-1 - i] *= g
    return x


def _note(hz, sec, attack, decay, tail):
    n = int(sec * RATE)
    x = _organ(hz, n, int(hz))
    nt = int(tail * RATE)
    for i in range(n):
        t = i / RATE
        env = min(1.0, t / attack) ** 2 * math.exp(-decay * t)
        if i >= n - nt:
            env *= (n - 1 - i) / max(1, nt - 1)
        x[i] *= env
    return x


def _level(name, x, rms_dbfs):
    """To rms_dbfs + REL_DB[name] (plain RMS), no peak above PEAK_DBFS; int16."""
    r = math.sqrt(sum(v * v for v in x) / max(1, len(x))) or 1.0
    k = 32767.0 * 10 ** ((rms_dbfs + REL_DB.get(name, 0.0)) / 20.0) / r
    pk = max(abs(v) for v in x) * k
    lim = 32767.0 * 10 ** (PEAK_DBFS / 20.0)
    if pk > lim:
        k *= lim / pk
    return [max(-32767, min(32767, int(round(v * k)))) for v in x]


def chime_samples(name, rms_dbfs=SOUND_RMS_DBFS):
    if name == "release":
        parts = [(t0, _note(hz, sec, CHIME_ATTACK_S, CHIME_DECAY, CHIME_TAIL_S)) for t0, hz, sec in RELEASE]
        x = [0.0] * int(max(t0 * RATE + len(p) for t0, p in parts))
        for t0, p in parts:
            o = int(t0 * RATE)
            for i, v in enumerate(p):
                x[o + i] += v
        return _level(name, _fade(x, 0.02), rms_dbfs)
    return _level(name, _note(CHIMES[name], CHIME_S, CHIME_ATTACK_S, CHIME_DECAY, CHIME_TAIL_S), rms_dbfs)


def ease(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def curve_seconds(kind):
    return round(sum(s for _, s in CURVES[kind]), 6)


def openness(kind, t):
    """How open the eyes are asked to be, t seconds into the movement: 1 open, 0 shut (S-shaped in the glides)."""
    for part, sec in CURVES[kind]:
        if t < sec:
            f = t / sec if sec else 1.0
            return {"down": 1.0 - ease(f), "low": 0.0, "up": ease(f), "high": 1.0}[part]
        t -= sec
    return {"down": 0.0, "low": 0.0, "up": 1.0, "high": 1.0}[CURVES[kind][-1][0]]


def hum_hz(kind, t):
    return HUM_SHUT_HZ + (HUM_OPEN_HZ - HUM_SHUT_HZ) * openness(kind, t)


def hum_samples(kind, rms_dbfs=SOUND_RMS_DBFS):
    """The whole movement as int16 samples: the organ on the curve's pitch, one phase running through, the swell."""
    n = int(round(curve_seconds(kind) * RATE))
    x = _organ(lambda i: hum_hz(kind, i / RATE), n, 1)
    for i in range(n):
        x[i] *= 1 + SWELL_DEPTH * math.sin(2 * math.pi * SWELL_HZ * i / RATE)
    return _level("hum_" + kind, _fade(x, HUM_FADE_S), rms_dbfs)


def tone_samples(name, rms_dbfs=SOUND_RMS_DBFS):
    hz, sec, attack, decay, tail = TONES[name]
    return _level(name, _note(hz, sec, attack, decay, tail), rms_dbfs)


def rms_dbfs(samples):
    if not samples:
        return None
    s = math.sqrt(sum(x * x for x in samples) / len(samples))
    return round(20 * math.log10(s / 32767.0), 2) if s > 0 else -120.0


def write_wav(path, samples):
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    os.replace(tmp, path)
    return path


def read_wav(path):
    with wave.open(path) as w:
        raw = w.readframes(w.getnframes())
        ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
    if width != 2:
        raise ValueError(f"{path}: {8 * width}-bit, only 16-bit is read")
    xs = struct.unpack(f"<{len(raw) // 2}h", raw)
    return list(xs[::ch]), rate


def voice_rms(paths):
    """RMS (dBFS) of the speech in these voice files, silence under -50 dBFS in 20 ms windows left out."""
    total, n = 0.0, 0
    for p in paths:
        xs, rate = read_wav(p)
        w = max(1, rate // 50)
        for k in range(0, len(xs) - w + 1, w):
            win = xs[k:k + w]
            e = sum(x * x for x in win)
            if e / w > (32767 * 10 ** (-50 / 20)) ** 2:
                total, n = total + e, n + w
    return round(20 * math.log10(math.sqrt(total / n) / 32767.0), 2) if n else None


def sound_names():
    return ["hum_" + k for k in CURVES] + list(TONES) + list(CHIMES) + ["release"]


def samples(name, rms_dbfs=SOUND_RMS_DBFS):
    if name.startswith("hum_"):
        return hum_samples(name[4:], rms_dbfs)
    if name in CHIMES or name == "release":
        return chime_samples(name, rms_dbfs)
    return tone_samples(name, rms_dbfs)


def sound_choice(name, chosen_dir=None):
    """The chosen file for this sound (CHOSEN_DIR/<name>.wav), or None: the made one is used."""
    p = os.path.join(chosen_dir or CHOSEN_DIR, name + ".wav")
    return p if os.path.isfile(p) else None


def make_all(folder, rms_dbfs=SOUND_RMS_DBFS):
    """Every sound as a WAV in `folder` (made once: the file name holds the numbers that made it)."""
    os.makedirs(folder, exist_ok=True)
    out = {}
    for name in sound_names():
        spec = repr((name, CURVES.get(name[4:]), TONES.get(name), CHIMES.get(name), CHIME_S, CHIME_ATTACK_S,
                     CHIME_DECAY, CHIME_TAIL_S, RELEASE, HUM_OPEN_HZ, HUM_SHUT_HZ, PARTS, DETUNE_CENTS, SWELL_HZ,
                     SWELL_DEPTH, HUM_FADE_S, REL_DB.get(name), PEAK_DBFS, rms_dbfs, RATE, "organ-1"))
        path = os.path.join(folder, f"eyes-{name}-{hashlib.sha1(spec.encode()).hexdigest()[:10]}.wav")
        if not os.path.exists(path):
            write_wav(path, samples(name, rms_dbfs))
        out[name] = path
    return out


class Sounds:
    """Plays the sounds, one at a time and never over the voice: play() waits for the voice first (voice_wait), starts
    the player and returns at once; busy_until says when it ends. quiet=True (the app's Sounds switch off): ticks and
    tones are left out, the hum stays (it is the instruction). Every play is logged: name, the monotonic time the
    player was given the file (CLOCK_MONOTONIC ns), its length."""

    def __init__(self, folder, voice_wait=lambda: None, quiet=False, clock=time.monotonic_ns, player=None, log=None,
                 chosen_dir=None):
        self.paths = make_all(folder)
        self.chosen = {}                # sound -> sha1 of the chosen file that replaces the made one
        for n in list(self.paths):
            c = sound_choice(n, chosen_dir)
            if c:
                self.paths[n] = c
                with open(c, "rb") as f:
                    self.chosen[n] = hashlib.sha1(f.read()).hexdigest()[:12]
        self.voice_wait, self.quiet, self.clock = voice_wait, quiet, clock
        self.player = player if player is not None else (shutil.which("pw-play") or shutil.which("paplay") or
                                                         shutil.which("aplay"))
        self.log = log if log is not None else []
        self.lock = threading.Lock()
        self.busy_until = 0.0
        self.seconds = {}
        for n, p in self.paths.items():
            if n in self.chosen:        # a chosen file: its own length (the hum's curve must still fit it)
                with wave.open(p) as w:
                    self.seconds[n] = w.getnframes() / float(w.getframerate())
            else:
                self.seconds[n] = curve_seconds(n[4:]) if n.startswith("hum_") else len(samples(n)) / RATE

    def wait(self):
        """Until the last sound has ended."""
        left = self.busy_until - time.monotonic()
        if left > 0:
            time.sleep(left)

    def play(self, name):
        """Returns the play's log entry, or None if left out (quiet)."""
        if self.quiet and not name.startswith("hum_"):
            return None
        self.voice_wait()
        with self.lock:
            self.wait()
            sec = self.seconds[name]
            asked = self.clock()
            if self.player and not os.environ.get("FHT_NO_SYSTEMCTL"):
                try:
                    subprocess.Popen([self.player, self.paths[name]], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
                except OSError:
                    pass
            self.busy_until = time.monotonic() + sec + 0.02
            entry = dict(sound=name, asked_ns=asked, seconds=round(sec, 4))
            if name in self.chosen:
                entry["file_sha1"] = self.chosen[name]
            self.log.append(entry)
            return entry
