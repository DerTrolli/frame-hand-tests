"""Sounds of the eye runs, version 3 (Dec 26, EYE-RUN-V3-SPEC section 7). All made here, 48 kHz mono, no samples from
elsewhere.

- The hum for closing and opening (Trolli: "low for close, high for open"): open = 330 Hz, shut = 165 Hz, a sine with a
  little second harmonic, an S-shaped glide in pitch with one phase running through (no steps), 80 ms fade in and out.
  One file per whole movement, so no gap can appear between pieces. The drawing moves with the same curve
  (openness()). The delay until the sound is heard is not known: the curve is what was asked, never the true lid.
- Quiet sounds, in the hand recorder's meaning (record_shots: 990 Hz = start, 660 Hz = done): a short soft tick for the
  count, a soft high tone when a hold starts, a soft low tone when it is done.
- Loudness: every sound is made at SOUND_RMS_DBFS (RMS). The spec asks for half as loud as the voice; the voice files'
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
HUM_HARMONIC = 0.18             # the second harmonic's share: a little body, still soft
HUM_FADE_S = 0.08
SOUND_RMS_DBFS = -24.0          # first guess; set from the measured voice (voice_rms() - 6 dB = half as loud)
CURVES = {   # movement -> [(part, seconds)]: down = closing, low = shut, up = opening, high = open
    "slow": [("down", 2.5), ("low", 1.0), ("up", 2.5)],
    "blink3": [("down", 0.25), ("low", 0.15), ("up", 0.35), ("high", 1.0)] * 3,
}
TONES = {   # name -> (start Hz, end Hz, seconds, fade s)
    "tick": (880.0, 880.0, 0.06, 0.015),
    "start": (990.0, 990.0, 0.2, 0.03),
    "done": (660.0, 660.0, 0.2, 0.03),
}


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


def _amp(rms_dbfs):
    """The peak of a sine with this RMS (dBFS), as int16."""
    return 32767.0 * (10 ** (rms_dbfs / 20.0)) * math.sqrt(2)


def hum_samples(kind, rms_dbfs=SOUND_RMS_DBFS):
    """The whole movement as int16 samples: one phase running through, so the pitch glides with no jump."""
    n = int(round(curve_seconds(kind) * RATE))
    a = _amp(rms_dbfs) / (1 + HUM_HARMONIC)
    fade = int(HUM_FADE_S * RATE)
    out, ph = [], 0.0
    for i in range(n):
        ph += 2 * math.pi * hum_hz(kind, i / RATE) / RATE
        env = min(1.0, i / fade, (n - 1 - i) / fade) if fade else 1.0
        out.append(int(a * env * (math.sin(ph) + HUM_HARMONIC * math.sin(2 * ph))))
    return out


def tone_samples(name, rms_dbfs=SOUND_RMS_DBFS):
    f0, f1, sec, fade_s = TONES[name]
    n, fade = int(round(sec * RATE)), int(round(fade_s * RATE))
    a, out, ph = _amp(rms_dbfs), [], 0.0
    for i in range(n):
        ph += 2 * math.pi * (f0 + (f1 - f0) * i / n) / RATE
        env = min(1.0, i / fade, (n - 1 - i) / fade) if fade else 1.0
        out.append(int(a * env * math.sin(ph)))
    return out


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
    return ["hum_" + k for k in CURVES] + list(TONES)


def samples(name, rms_dbfs=SOUND_RMS_DBFS):
    return hum_samples(name[4:], rms_dbfs) if name.startswith("hum_") else tone_samples(name, rms_dbfs)


def make_all(folder, rms_dbfs=SOUND_RMS_DBFS):
    """Every sound as a WAV in `folder` (made once: the file name holds the numbers that made it)."""
    os.makedirs(folder, exist_ok=True)
    out = {}
    for name in sound_names():
        spec = repr((name, CURVES.get(name[4:]), TONES.get(name), HUM_OPEN_HZ, HUM_SHUT_HZ, HUM_HARMONIC, HUM_FADE_S,
                     rms_dbfs, RATE))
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

    def __init__(self, folder, voice_wait=lambda: None, quiet=False, clock=time.monotonic_ns, player=None, log=None):
        self.paths = make_all(folder)
        self.voice_wait, self.quiet, self.clock = voice_wait, quiet, clock
        self.player = player if player is not None else (shutil.which("pw-play") or shutil.which("paplay") or
                                                         shutil.which("aplay"))
        self.log = log if log is not None else []
        self.lock = threading.Lock()
        self.busy_until = 0.0
        self.seconds = {n: len(samples(n)) / RATE if n in TONES else curve_seconds(n[4:]) for n in self.paths}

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
            self.log.append(entry)
            return entry
