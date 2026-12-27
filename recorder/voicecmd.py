"""Spoken commands between takes: "yes", "next", "again"; "stop" and "pause" at any time (Trolli, Dec 16).

Offline: Vosk (Kaldi) with a small English model, limited to these few words, fed 16 kHz mono from PipeWire
(`pw-record`) or PulseAudio (`parec`). Nothing leaves the headset and no audio is stored.

The recorder listens only while it waits for an answer; during a clip and while its own voice plays, words are
ignored (its own "Say yes" must not start the take). Without Vosk, a model or a recorder program, `Listener.start`
returns why, and the recorder falls back to its other start modes.
"""
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lang  # noqa: E402

WORDS = ("yes", "next", "again", "stop", "pause")
ANYTIME = ("stop", "pause")     # heard at any moment, also during a take and while our voice plays
EYE_MIN_CONF = 0.95     # eye runs with --voice-pause (Dec 27 eve): every word of the phrase this sure. NOT measured
#                         on real speech yet: `voicecmd.py replay --show` on the PC gives the numbers to set it by
RATE = 16000
ECHO_S = 0.3        # after our own speech ends, ignore this long (B6: "yes" 1 s after the prompt was missed)
GUARD_TAIL_S = 0.8  # guarded any-time words wait this long after our speech in another language (room echo, Dec 19)


def default_model(code=None):
    """vosk-model/ (English) or vosk-model-<lang>/ next to this file for the app's language (lang.py)."""
    if os.environ.get("HANDREC_VOSK_MODEL"):
        return os.environ["HANDREC_VOSK_MODEL"]
    here = os.path.dirname(os.path.abspath(__file__))
    code = code or lang.current()
    return os.path.join(here, "vosk-model" if code == "en" else f"vosk-model-{code}")


def spoken_words(words=WORDS, code=None):
    """What a person says for these command words in the app's language ("yes" -> "ja")."""
    table = lang.command_words(code)
    return tuple(w for w, cmd in table.items() if cmd in words)


def mic_command():
    if shutil.which("pw-record"):
        return ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16", "-"]
    if shutil.which("parec"):
        return ["parec", "--rate", str(RATE), "--channels", "1", "--format", "s16le", "--raw"]
    return None


def _use_pylib():
    """The kit's own arm64 copy of Vosk, only on an arm64 machine (the Frame); on the PC a pip-installed one."""
    import platform
    lib = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pylib")
    if platform.machine() in ("aarch64", "arm64") and os.path.isdir(lib) and lib not in sys.path:
        sys.path.insert(0, lib)


def pick(text, words=WORDS, code=None):
    """The (English) command word in a recognised phrase, or None ("[unk]" and anything else is ignored). German
    words count in German runs ("weiter" -> "next")."""
    table = lang.command_words(code)
    for w in (text or "").lower().split():
        cmd = table.get(w, w if (code or lang.current()) == "en" else None)
        if cmd in words:
            return cmd
    return None


class Listener:
    def __init__(self, model_dir=None, words=WORDS, recognizer=None, audio=None):
        """`recognizer` (accept(bytes) -> final text or None) and `audio` (file-like with read(n)) are for tests."""
        self.model_dir, self.words = model_dir or default_model(), tuple(words)
        self.rec, self.audio, self.proc = recognizer, audio, None
        self.heard = queue.Queue()
        self.open = False           # listening for an answer right now
        self.quiet_until = 0.0
        self.stop_ev = threading.Event()
        self.reset = None           # drops a half-heard phrase (our own prompt) from the recognizer
        self.on_stop = None         # "stop" works at any time, also during a take (B4: it did nothing)
        self.on_pause = None        # "pause": cut the take, rest, redo it after "yes" (Trolli, Dec 16)
        self.on_next = None         # set during the brief/practice only: "next" skips them (Trolli, Dec 17)
        self.guard_until = 0.0      # our own sentence says "stop"/"pause" (the brief): those don't count meanwhile
        self.guard_words = set()
        self.was_deaf = True
        self.was_guarded = False
        self.min_conf = None        # eye runs (Dec 27 eve): only finished phrases whose words Vosk is this sure of
        self.on_heard = None        # on_heard(text, [(word, conf)], counted word or None): every finished phrase

    def start(self):
        """None when listening, else the reason it can't. HANDREC_HEAR_FIFO=<path>: words written there count as
        heard, one per line (desk checks: the Frame's own speaker can't be heard by its microphone)."""
        fifo = os.environ.get("HANDREC_HEAR_FIFO")
        if fifo:
            if not os.path.exists(fifo):
                os.mkfifo(fifo)
            threading.Thread(target=self._fifo, args=(fifo,), daemon=True).start()
            if self.rec is None and self.audio is None:
                return None                 # words only from the FIFO
        if self.rec is None:
            _use_pylib()
            try:
                import vosk
            except ImportError:
                return "vosk is not installed"
            if not os.path.isdir(self.model_dir):
                return f"no speech model in {self.model_dir}"
            vosk.SetLogLevel(-1)
            kr = vosk.KaldiRecognizer(vosk.Model(self.model_dir), RATE,
                                      json.dumps(list(spoken_words(self.words)) + ["[unk]"]))
            try:
                kr.SetWords(True)           # each word's confidence in the finished phrase
            except AttributeError:
                pass

            def accept(data):
                """(final or None, partial text): "stop" also counts from a partial result, so it is heard while our
                own voice keeps the phrase from ending. final: Vosk's result (text, and per word conf)."""
                if kr.AcceptWaveform(data):
                    return json.loads(kr.Result()), ""
                return None, json.loads(kr.PartialResult()).get("partial", "")
            self.rec = accept
            self.reset = kr.Reset
        if self.audio is None:
            cmd = mic_command()
            if cmd is None:
                return "no pw-record or parec"
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            except OSError as e:
                return f"microphone: {e}"
            self.audio = self.proc.stdout
        if self.audio is not None or self.rec is not None:
            threading.Thread(target=self._run, daemon=True).start()
        return None

    def inject(self, w, how="injected"):
        """A word as if heard: "stop"/"pause" call back at once, the others count while asking."""
        toks = (w or "").strip().lower().split()
        w = None
        if len(toks) == 1:      # one word, as before; "weiter" in German; the desk FIFO also takes the English word
            w = pick(toks[0], self.words) or (toks[0] if toks[0] in self.words else None)
        if w is None:
            return
        print(f"heard: {w} ({how})", file=sys.stderr, flush=True)
        cb = self.callbacks().get(w)
        if cb:
            cb()
        elif self.open:
            self.heard.put(w)

    def _fifo(self, path):
        while not self.stop_ev.is_set():
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                return
            with os.fdopen(fd) as f:
                while not self.stop_ev.is_set():
                    line = f.readline()
                    if line:
                        self.inject(line)
                    else:
                        time.sleep(0.1)

    def _run(self):
        while not self.stop_ev.is_set():
            data = self.audio.read(4000)
            if not data:
                break
            deaf = time.monotonic() < self.quiet_until
            if not deaf and self.was_deaf and self.reset:   # "Ready? Say yes" was heard as "yes" (PC test)
                self.reset()
            self.was_deaf = deaf
            guarded = time.monotonic() < self.guard_until
            if not guarded and self.was_guarded and self.reset:  # our "say stop or pause" must not linger
                self.reset()
            self.was_guarded = guarded
            out = self.rec(data)
            final, partial = out if isinstance(out, tuple) else (out, "")
            words = None
            if isinstance(final, dict):     # Vosk's whole result: the text and, with SetWords, each word's conf
                words = [(w.get("word"), w.get("conf")) for w in final.get("result") or []]
                final = final.get("text", "")
            if self.min_conf is not None:   # eye runs: partials never count, finals only when Vosk is sure
                partial = ""
            # "stop" and "pause" count at any time, even while our voice plays (B5: ignored for 10 s), except
            # while our own sentence names them (guard). Other words only from a finished phrase, while asking.
            # Only a CLEAR word counts (Alex's run, Dec 16: false stops; the PC repro showed Vosk partials flash
            # "stop" for "Hello there." and "[unk] stop" for "Ready? Say yes."): a finished phrase that is just the
            # word, or a partial that has been just the word for PARTIAL_RUN chunks in a row.
            hit = self.clear_word(final, partial)
            if guarded and hit in self.guard_words:
                hit = None
            if hit and self.min_conf is not None and not self.sure(words):
                hit = None
            if final and self.on_heard:
                try:
                    self.on_heard(final, words, hit)
                except Exception:
                    pass
            cb = self.callbacks().get(hit)
            if cb:
                self.run_n = -10 ** 6   # the same word still in the partials is the same "stop": once
                cb()
                if self.reset:
                    self.reset()
                continue
            w = pick(final, self.words) if final else None
            if w and w not in self.anytime() and self.open and not deaf:
                self.heard.put(w)

    def sure(self, words):
        """Every word of the phrase at least min_conf (no confidences: not sure)."""
        confs = [c for _, c in words or []]
        return bool(confs) and all(isinstance(c, (int, float)) and c >= self.min_conf for c in confs)

    def callbacks(self):
        cb = {"stop": self.on_stop, "pause": self.on_pause}
        if self.on_next:
            cb["next"] = self.on_next
        return cb

    def anytime(self):
        return ANYTIME + (("next",) if self.on_next else ())

    PARTIAL_RUN = 4     # chunks of 0.125 s: a partial that says only "stop" for half a second

    def clear_word(self, final, partial):
        """"stop"/"pause" when it was said on its own, else None (see _run)."""
        table = lang.command_words()

        def canon(t):        # "stopp" -> "stop" in a German run; other words stay as they are
            return table.get(t, t) if lang.current() != "en" else t
        def alone(text):
            toks = [canon(t) for t in (text or "").lower().split()]
            real = [t for t in toks if t != "[unk]"]
            if real and all(t == real[0] for t in real) and real[0] in self.anytime() and len(toks) - len(real) == 0:
                return real[0]
            return None
        if final is not None:
            self.run_word, self.run_n = None, 0
            return alone(final)
        w = alone(partial)
        if w and w == getattr(self, "run_word", None):
            self.run_n += 1
        else:
            self.run_word, self.run_n = w, 1 if w else 0
        return w if w and self.run_n >= self.PARTIAL_RUN else None

    def speaking(self, on, guard=False):
        """Our own voice plays (on) or just ended (off): no words count meanwhile. guard: the any-time words the
        sentence itself says (True = all of them), which don't count until it has ended. Per word since Dec 17: the
        brief said "beep means next", and the old all-words guard ignored the person's "next" for the whole brief."""
        self.quiet_until = float("inf") if on else time.monotonic() + ECHO_S
        if guard or self.guard_until == float("inf"):
            if on:
                self.guard_words = set(ANYTIME + ("next",)) if guard is True else set(guard)
            tail = ECHO_S if lang.current() == "en" else GUARD_TAIL_S
            self.guard_until = float("inf") if on else time.monotonic() + tail

    def ask(self):
        """Start listening for an answer; earlier words are dropped."""
        while not self.heard.empty():
            self.heard.get_nowait()
        self.open = True

    def wait(self, timeout):
        """The next command word, or None after `timeout` seconds."""
        try:
            return self.heard.get(timeout=timeout)
        except queue.Empty:
            return None
        finally:
            pass

    def close_ask(self):
        self.open = False

    def stop(self):
        self.stop_ev.set()
        if self.proc:
            self.proc.terminate()


def _vosk(model_dir, rate, words=WORDS):
    _use_pylib()
    import vosk
    vosk.SetLogLevel(-1)
    return vosk.KaldiRecognizer(vosk.Model(model_dir), rate, json.dumps(list(spoken_words(words)) + ["[unk]"]))


def replay_file(rec, data, reset=None, eyes=True, min_conf=None, heard=None):
    """Feed 16 kHz 16-bit mono audio through the Listener's own loop (0.125 s chunks, the same clear-word rule:
    the word alone in a finished phrase, or alone in the partials for PARTIAL_RUN chunks), as in an eye run:
    pause and next at any time, no stop, no app voice playing. Returns [(seconds, word)] for every callback."""
    import io
    hits = []
    pos = [0]

    class Audio(io.BytesIO):
        def read(self, n=-1):
            out = super().read(n)
            pos[0] += len(out)
            return out
    lis = Listener(recognizer=rec, audio=Audio(data))
    lis.reset = reset
    lis.on_pause = lambda: hits.append((round(pos[0] / (2 * RATE), 2), "pause"))
    if eyes:
        lis.on_next = lambda: hits.append((round(pos[0] / (2 * RATE), 2), "next"))
    else:
        lis.on_stop = lambda: hits.append((round(pos[0] / (2 * RATE), 2), "stop"))
    lis.quiet_until = 0.0
    lis.min_conf = min_conf
    if heard is not None:               # every finished phrase: (seconds, text, [(word, conf)], counted)
        lis.on_heard = lambda text, words, hit: heard.append((round(pos[0] / (2 * RATE), 2), text, words, hit))
    lis._run()
    return hits


def replay(model_dir, paths, min_conf=None, show=False, thresholds=None):
    """Print what an eye run would have done for each WAV (16 kHz 16-bit mono), and a total. For measuring false
    pauses on speech that is NOT the app's own voice (that is guarded while it plays), and hits on real commands.
    min_conf: the eye runs' rule with --voice-pause (finished phrases only, every word at least this sure).
    show: also every finished phrase with its words' confidences. thresholds: [t, ...]: finished phrases only, and
    how many pause / next would count at each min conf t (one pass; replaces min_conf)."""
    if thresholds:
        min_conf = 0.0
    import wave
    _use_pylib()
    import vosk
    vosk.SetLogLevel(-1)
    model = vosk.Model(model_dir)
    total = {"files": 0, "seconds": 0.0, "pause": 0, "next": 0}
    at = {t: {"pause": 0, "next": 0} for t in thresholds or []}
    for path in paths:
        w = wave.open(path)
        if w.getnchannels() != 1 or w.getsampwidth() != 2 or w.getframerate() != RATE:
            print(f"{path}: needs 16 kHz 16-bit mono (ffmpeg -i IN -ar 16000 -ac 1 -sample_fmt s16 OUT.wav)")
            continue
        data = w.readframes(w.getnframes())
        kr = vosk.KaldiRecognizer(model, RATE, json.dumps(list(spoken_words(WORDS)) + ["[unk]"]))

        try:
            kr.SetWords(True)
        except AttributeError:
            pass

        def accept(chunk):
            if kr.AcceptWaveform(chunk):
                return json.loads(kr.Result()), ""
            return None, json.loads(kr.PartialResult()).get("partial", "")
        heard = []
        hits = replay_file(accept, data, kr.Reset, min_conf=min_conf, heard=heard)
        for _, _, words, hit in heard:
            low = min((c for _, c in words or [] if isinstance(c, (int, float))), default=None)
            for t in at:
                if hit and low is not None and low >= t:
                    at[t][hit] += 1
        if show:
            for t, text, words, hit in heard:
                print(f"  {t} s\t{text!r}\t" + " ".join(f"{w}:{c:.2f}" if isinstance(c, (int, float)) else f"{w}:?"
                                                     for w, c in words or []) + (f"\t-> {hit}" if hit else ""))
        secs = len(data) / (2 * RATE)
        total["files"] += 1
        total["seconds"] += secs
        for _, h in hits:
            total[h] += 1
        print(f"{os.path.basename(path)}\t{secs:.1f} s\t" + (", ".join(f"{h} at {t} s" for t, h in hits) or "-"),
              flush=True)
    print(f"TOTAL\t{total['files']} files, {total['seconds']:.1f} s, lang {lang.current()}, min conf "
          f"{min_conf if min_conf is not None else 'off'}: pause {total['pause']}, next {total['next']}")
    for t in sorted(at):
        print(f"AT\tmin conf {t:.2f}: pause {at[t]['pause']}, next {at[t]['next']} "
              f"({total['seconds'] / 60:.1f} min of sound)")
    return 0


def main(argv=None):
    """check FILE.wav ...   : the command word heard in each WAV (16-bit mono, any rate), for the PC test
       replay FILE.wav ...  : what an eye run would do with each WAV (16 kHz mono): the listener's real rule
       listen [SECONDS]      : print words heard from the microphone (headset check, default 30 s)"""
    import argparse
    import wave
    ap = argparse.ArgumentParser(description=main.__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("check", "listen", "replay"))
    ap.add_argument("args", nargs="*")
    ap.add_argument("--model", default=None)
    ap.add_argument("--lang", default=None, help="en or de (default: the app's language)")
    ap.add_argument("--eyes", action="store_true", help="listen: as in an eye run (pause and next/weiter at any "
                    "time, no stop)")
    ap.add_argument("--min-conf", type=float, default=None, help="replay/listen: the eye runs' --voice-pause rule "
                    f"(finished phrases only, every word at least this sure; the app uses {EYE_MIN_CONF})")
    ap.add_argument("--show", action="store_true", help="replay/listen: every finished phrase with confidences")
    ap.add_argument("--thresholds", default=None, help="replay: e.g. 0.8,0.9,0.95,0.99: counts at each min conf")
    a = ap.parse_intermixed_args(argv)      # options before or after the files (the PC, Dec 26)
    if a.lang:
        lang.set_current(a.lang)
    a.model = a.model or default_model()
    if a.what == "replay":
        return replay(a.model, a.args, a.min_conf, a.show,
                      [float(x) for x in a.thresholds.split(",")] if a.thresholds else None)
    if a.what == "check":
        for path in a.args:
            w = wave.open(path)
            kr = _vosk(a.model, w.getframerate())
            data = w.readframes(w.getnframes())
            if w.getnchannels() != 1 or w.getsampwidth() != 2:
                print(f"{path}: needs 16-bit mono")
                continue
            t0 = time.time()
            for k in range(0, len(data), 8000):
                kr.AcceptWaveform(data[k:k + 8000])
            text = json.loads(kr.FinalResult()).get("text", "")
            print(f"{os.path.basename(path)}\t{pick(text) or '-'}\t({text!r}, {time.time() - t0:.2f} s)")
        return 0
    lis = Listener(a.model)
    why = lis.start()
    if why:
        print("can't listen:", why)
        return 1
    # "stop" and "pause" are any-time words: the listener calls these instead of queueing them (Dec 20 desk check:
    # without them `listen` could never show stop or pause, though the recorder hears them).
    if not a.eyes:
        lis.on_stop = lambda: print(time.strftime("%H:%M:%S"), "stop", flush=True)
    lis.on_pause = lambda: print(time.strftime("%H:%M:%S"), "pause", flush=True)
    if a.eyes:
        lis.on_next = lambda: print(time.strftime("%H:%M:%S"), "next (any time, as in an eye run)", flush=True)
    lis.min_conf = a.min_conf
    if a.show:
        lis.on_heard = lambda text, words, hit: print(time.strftime("%H:%M:%S"), repr(text), " ".join(
            f"{w}:{c:.2f}" if isinstance(c, (int, float)) else f"{w}:?" for w, c in words or []),
            f"-> {hit}" if hit else "", flush=True)
    lis.ask()
    end = time.time() + float(a.args[0] if a.args else 30)
    print("say: " + ", ".join(spoken_words()), flush=True)
    while time.time() < end:
        w = lis.wait(0.5)
        if w:
            print(time.strftime("%H:%M:%S"), w, flush=True)
    lis.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
