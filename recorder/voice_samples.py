#!/usr/bin/env python3
"""Single-word voice lines made three ways, for Trolli to listen to (EYE-RUN-V3-SPEC section 8, Dec 26: "a few single
word voice lines ... just sound a little bit weird"; Trolli's idea: make the word inside a short phrase, cut it out):

  (a) alone, as today;
  (b) as the middle of three ("Okay. Relax. Good."), cut out in the two longest silences, at the quietest point,
      20 ms fades, 60 ms of silence before and after;
  (c) a full short sentence instead ("Now relax.").

    python3 voice_samples.py OUT --kokoro http://HOST:8880 [--voice bm_fable]           English
    python3 voice_samples.py OUT --lang de --piper de_DE-thorsten-high.onnx             German
    python3 voice_samples.py --list                                                     the words only

OUT/<lang>/<n>_<word>_{a,b,c}.wav and OUT/<lang>/report.json. The checks need no ears: exactly two silences of
SIL_MIN_S or more in (b) (else it is not cut, only flagged), no click at the ends (first and last 5 ms under -50 dB),
loudness within 2 dB of the sentences, length 0.7 to 1.5 times (a), and the app's speech recogniser (vosk, voicecmd)
hears the word, where its model is there ("not checked" otherwise). Only the eye lines; the hand recorder's voice files
are not touched. Trolli decides which way wins.
"""
import argparse
import json
import math
import os
import struct
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "handrec"))

SIL_MIN_S = 0.12
SIL_DB = -40.0            # a 10 ms window this far under the line's loudest window counts as silence
FADE_S, PAD_S = 0.02, 0.06
END_S, END_DB = 0.005, -50.0
WINDOW_S = 0.01
FRAME = {"en": ("Okay.", "Good."), "de": ("Okay.", "Gut.")}
SENTENCE = {   # (c): a full short sentence for the word (English key; German in lang_de.json)
    "Again.": "And once again.", "Relax.": "Now relax.", "Hold.": "Now hold it.", "Wide.": "Now wide open.",
    "Squint.": "Now squint.", "Laugh.": "Now laugh.", "Frown.": "Now frown.", "Sad.": "Now look sad.",
    "Sun.": "Squint into the sun.", "Harder.": "A bit harder now.", "Stronger.": "A bit stronger now.",
    "Evil squint.": "Now an evil squint.", "Middle.": "Now the middle.", "Up.": "Now look up.", "Down.": "Now look down.",
    "Left.": "Now look left.", "Right.": "Now look right.", "Once more.": "Once more, please.",
}


def short_lines(max_words=2):
    """The eye lines with one or two words: V3's first, then V2's (to have enough samples)."""
    import eyes
    import eyes3
    v3 = [t for t in eyes3.spoken_lines() if len(t.split()) <= max_words]
    v2 = [t for t in eyes.spoken_lines() if len(t.split()) <= max_words and t not in v3]
    return v3, v2


def read(path):
    with wave.open(path) as w:
        rate, ch, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"{path}: only 16-bit WAV")
    xs = list(struct.unpack(f"<{len(raw) // 2}h", raw))[::ch]
    return xs, rate


def write(path, xs, rate):
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(struct.pack(f"<{len(xs)}h", *[max(-32768, min(32767, int(x))) for x in xs]))


def db(x):
    return 20 * math.log10(x / 32767.0) if x > 0 else -120.0


def windows(xs, rate):
    """RMS (dB) of each WINDOW_S window."""
    n = max(1, int(rate * WINDOW_S))
    return [db(math.sqrt(sum(v * v for v in xs[k:k + n]) / n)) for k in range(0, len(xs) - n + 1, n)], n


def silences(xs, rate):
    """(start, end) sample ranges of SIL_MIN_S or more under SIL_DB of the loudest window, inside the speech only
    (the silence before the first and after the last sound does not count)."""
    w, n = windows(xs, rate)
    if not w:
        return []
    top = max(w)
    quiet = [v < top + SIL_DB for v in w]
    first = next((i for i, q in enumerate(quiet) if not q), None)
    last = len(quiet) - 1 - next((i for i, q in enumerate(reversed(quiet)) if not q), 0)
    out, i = [], first or 0
    while i <= last:
        if quiet[i]:
            j = i
            while j <= last and quiet[j]:
                j += 1
            if (j - i) * n >= SIL_MIN_S * rate:
                out.append((i * n, j * n))
            i = j
        else:
            i += 1
    return out


def quietest(xs, a, b, rate):
    """The sample in [a, b) where a 5 ms window is quietest."""
    n = max(1, int(rate * 0.005))
    best, at = None, (a + b) // 2
    for k in range(a, max(a + 1, b - n), max(1, n // 2)):
        e = sum(v * v for v in xs[k:k + n])
        if best is None or e < best:
            best, at = e, k + n // 2
    return at


def fade(xs, rate):
    n = int(FADE_S * rate)
    out = list(xs)
    for i in range(min(n, len(out))):
        g = i / n
        out[i] *= g
        out[-1 - i] *= g
    return out


def cut_middle(xs, rate):
    """(b): the middle word of three. Returns (samples or None, why)."""
    sil = silences(xs, rate)
    if len(sil) < 2:
        return None, f"{len(sil)} silence(s) of {SIL_MIN_S * 1000:.0f} ms or more, not 2: not cut"
    two = sorted(sorted(sil, key=lambda s: s[1] - s[0], reverse=True)[:2])
    a, b = quietest(xs, *two[0], rate), quietest(xs, *two[1], rate)
    pad = [0] * int(PAD_S * rate)
    why = "cut" if len(sil) == 2 else f"{len(sil)} silences: cut in the two longest, flagged"
    return pad + fade(xs[a:b], rate) + pad, why


def speech_db(xs, rate):
    """Loudness of the speech: RMS over windows within 40 dB of the loudest."""
    w, n = windows(xs, rate)
    if not w:
        return None
    top = max(w)
    e = [10 ** (v / 10) for v in w if v > top - 40]
    return round(10 * math.log10(sum(e) / len(e)), 2) if e else None


def ends_quiet(xs, rate):
    n = max(1, int(END_S * rate))
    a = math.sqrt(sum(v * v for v in xs[:n]) / n)
    b = math.sqrt(sum(v * v for v in xs[-n:]) / n)
    return db(a) < END_DB and db(b) < END_DB


def hears(path, word, code):
    """True / False if the app's recogniser (vosk) is there, else None."""
    try:
        import vosk
        import voicecmd
        model = voicecmd.default_model(code)
        if not os.path.isdir(model):
            return None
        xs, rate = read(path)
        rec = vosk.KaldiRecognizer(vosk.Model(model), rate)
        rec.AcceptWaveform(struct.pack(f"<{len(xs)}h", *xs))
        said = json.loads(rec.FinalResult()).get("text", "")
        want = word.lower().strip(".!?,").split()
        return all(w in said.split() for w in want)
    except Exception:
        return None


def checks(word, a, b, c, rate, sentence_db, code, paths):
    out = {}
    la = len(a) / rate
    for tag, xs in (("a", a), ("b", b), ("c", c)):
        if xs is None:
            out[tag] = dict(made=False)
            continue
        d = speech_db(xs, rate)
        out[tag] = dict(made=True, seconds=round(len(xs) / rate, 3), ends_quiet=ends_quiet(xs, rate),
                        loudness_db=d, loudness_ok=(d is not None and sentence_db is not None and
                                                    abs(d - sentence_db) <= 2.0),
                        hears=hears(paths[tag], word, code) if tag != "c" else None)
    if b is not None:
        out["b"]["length_ratio"] = round((len(b) / rate) / la, 2) if la else None
        out["b"]["length_ok"] = out["b"]["length_ratio"] is not None and 0.7 <= out["b"]["length_ratio"] <= 1.5
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out", nargs="?")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--kokoro")
    ap.add_argument("--voice", default="bm_fable")
    ap.add_argument("--speed", type=float, default=0.85)
    ap.add_argument("--piper")
    ap.add_argument("--length-scale", type=float, default=1.0)
    ap.add_argument("--words", type=int, default=6, help="how many words (V3's first, then V2's)")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args(argv)
    import lang
    v3, v2 = short_lines()
    words = (v3 + v2)[:a.words]
    if a.list or not a.out:
        print("V3 lines with one or two words:", *v3, sep="\n  ")
        print("V2 lines with one or two words:", *v2, sep="\n  ")
        return 0
    import make_voice
    tr = lambda t: lang.tr(t, a.lang)

    def render(text, path):
        if a.piper:
            make_voice.piper(a.piper, tr(text), path, a.length_scale)
        elif a.kokoro:
            make_voice.kokoro(a.kokoro, text, path, a.voice, a.speed)
        else:
            sys.exit("needs --kokoro URL (English) or --piper MODEL")
    d = os.path.join(a.out, a.lang)
    os.makedirs(d, exist_ok=True)
    pre, post = FRAME.get(a.lang, FRAME["en"])
    ref = os.path.join(d, "_sentence.wav")      # the loudness the sentences have
    render("Look at me, as if we're talking.", ref)
    sxs, srate = read(ref)
    sentence_db = speech_db(sxs, srate)
    report = dict(lang=a.lang, sentence_db=sentence_db, words=[])
    for i, w in enumerate(words, 1):
        stem = os.path.join(d, f"{i}_{w.strip('.').replace(' ', '_').lower()}")
        paths = {t: f"{stem}_{t}.wav" for t in "abc"}
        render(w, paths["a"])
        xa, rate = read(paths["a"])
        tmp = stem + "_phrase.wav"
        # the phrase is rendered from its parts' own language words (b): "Okay. <word> Good." / "Okay. <Wort> Gut."
        phrase = f"{pre} {tr(w)} {post}" if a.lang != "en" else f"{pre} {w} {post}"
        if a.piper:
            make_voice.piper(a.piper, phrase, tmp, a.length_scale)
        else:
            make_voice.kokoro(a.kokoro, phrase, tmp, a.voice, a.speed)
        xp, prate = read(tmp)
        xb, why = cut_middle(xp, prate)
        if xb is not None:
            write(paths["b"], xb, prate)
        sentence = SENTENCE.get(w, "Now " + w[0].lower() + w[1:])
        render(sentence, paths["c"])
        xc, _ = read(paths["c"])
        report["words"].append(dict(word=w, said=tr(w), phrase=phrase, sentence=tr(sentence), b_cut=why,
                                    checks=checks(w, xa, xb, xc, rate, sentence_db, a.lang, paths),
                                    v3=w in v3))
    json.dump(report, open(os.path.join(d, "report.json"), "w"), indent=1, ensure_ascii=False)
    print(f"{len(words)} words x 3 in {d}; report.json has the checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
