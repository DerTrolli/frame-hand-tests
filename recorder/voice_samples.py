#!/usr/bin/env python3
"""Single-word voice lines made three ways, for Trolli to listen to (EYE-RUN-V3-SPEC section 8, Dec 26: "a few single
word voice lines ... just sound a little bit weird"; Trolli's idea: make the word inside a short phrase, cut it out):

  (a) alone, as today;
  (b) as the middle of three ("Okay. Relax. Good."), cut out in the two longest silences, at the quietest point,
      20 ms fades, 60 ms of silence before and after. The phrase is tried in PHRASES' ways in turn (other
      punctuation, then slower) until one has two pauses; if none has, it is cut at the two quietest dips between
      the words (Kokoro speaks "Okay. Relax. Good." without a 120 ms pause, Dec 26; its installed model gives no word
      times). With --align (Vosk, Apache 2.0, the app's own recogniser, in its own environment) a phrase without
      pauses is cut at the word times Vosk hears instead, and only if Vosk hears the right word there; every cut is
      kept only if it is 0.7 to 1.5 times as long as (a), otherwise (b) is not made and the report says use (a)/(c);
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
# ways to say the phrase, tried in turn until one has two pauses: (before, after, how much slower)
PHRASES = {"en": [("Okay.", "Good.", 1.0), ("Okay...", "... Good.", 1.0), ("Okay...", "... Good.", 1.25)],
           "de": [("Okay.", "Gut.", 1.0), ("Okay...", "... Gut.", 1.0), ("Okay...", "... Gut.", 1.25)]}
DIP_EDGE_S = 0.1          # a dip cut keeps at least this much of the outer words, and the middle at least DIP_MID_S
DIP_MID_S = 0.15
PEAK_MAX = 30000          # levelling never pushes a peak past this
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
    one = lambda t: len(t.split()) <= max_words and "," not in t     # "Laugh, slowly." is a cue, not a word
    v3 = [t for t in eyes3.spoken_lines() if one(t)]
    v2 = [t for t in eyes.spoken_lines() if one(t) and t not in v3]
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


def dips(xs, rate):
    """The two quietest dips between the words when there are no pauses: local minima of the 10 ms loudness inside the
    speech, at least DIP_EDGE_S from its ends and DIP_MID_S apart; the pair whose louder one is quietest.
    Returns (a, b) sample positions or None."""
    w, n = windows(xs, rate)
    if len(w) < 5:
        return None
    top = max(w)
    loud = [i for i, v in enumerate(w) if v > top + SIL_DB]
    if not loud:
        return None
    first, last = loud[0], loud[-1]
    edge, mid = int(DIP_EDGE_S / WINDOW_S), int(DIP_MID_S / WINDOW_S)
    sm = [sum(w[max(0, i - 1):i + 2]) / len(w[max(0, i - 1):i + 2]) for i in range(len(w))]
    cand = [i for i in range(first + edge, last - edge + 1) if 0 < i < len(sm) - 1 and sm[i] <= sm[i - 1]
            and sm[i] <= sm[i + 1]]
    best = None
    for x in range(len(cand)):
        for y in range(x + 1, len(cand)):
            i, j = cand[x], cand[y]
            if j - i < mid:
                continue
            score = max(sm[i], sm[j])
            if best is None or score < best[0]:
                best = (score, i, j)
    if best is None:
        return None
    _, i, j = best
    return quietest(xs, i * n, (i + 1) * n, rate), quietest(xs, j * n, (j + 1) * n, rate)


def cut_at_dips(xs, rate):
    """(b) without pauses: cut at dips(), 20 ms fades, the same padding."""
    d = dips(xs, rate)
    if d is None:
        return None, "no two dips between the words: not cut"
    pad = [0] * int(PAD_S * rate)
    return pad + fade(xs[d[0]:d[1]], rate) + pad, "cut at the two quietest dips (no pauses)"


def level(xs, rate, target_db):
    """The speech loudness set to target_db (speech_db), peaks kept under PEAK_MAX. Returns (samples, gain dB)."""
    have = speech_db(xs, rate)
    if have is None or target_db is None:
        return xs, 0.0
    g = 10 ** ((target_db - have) / 20)
    peak = max(abs(v) for v in xs) or 1
    g = min(g, PEAK_MAX / peak)
    return [v * g for v in xs], round(20 * math.log10(g), 2)


def word_times(path, model):
    """[(word, start_s, end_s)] as Vosk hears the file, or None when vosk or the model is not there."""
    try:
        import vosk
    except ImportError:
        return None
    if not model or not os.path.isdir(model):
        return None
    xs, rate = read(path)
    rec = vosk.KaldiRecognizer(vosk.Model(model), rate)
    rec.SetWords(True)
    raw = struct.pack(f"<{len(xs)}h", *xs)
    for k in range(0, len(raw), 8000):
        rec.AcceptWaveform(raw[k:k + 8000])
    res = json.loads(rec.FinalResult()).get("result") or []
    return [(r["word"], float(r["start"]), float(r["end"])) for r in res]


def norm(text):
    return [t.strip(".,!?;:\"'").lower() for t in text.split() if t.strip(".,!?;:\"'")]


ALIGN_EDGE_S = 0.03       # a cut is looked for this far around a word's edge when the words touch


def cut_by_words(xs, rate, words, before, target, after):
    """(b) at Vosk's word times: from the end of the `before` words to the start of the `after` words, each cut at the
    quietest point between the neighbouring words (ALIGN_EDGE_S around the edge when they touch). Returns
    (samples or None, why)."""
    if words is None:
        return None, "no word times (vosk or its model missing)"
    nb, na = len(norm(before)), len(norm(after))
    heard = [w for w, _, _ in words]
    mid = words[nb:len(words) - na] if len(words) > nb + na else []
    if not mid:
        return None, f"heard {heard}: not cut"
    if [w for w, _, _ in mid] != norm(target):
        return None, f"heard {heard}, not {norm(target)} in the middle: not cut"
    e0 = words[nb - 1][2] if nb else 0.0
    s1 = words[len(words) - na][1] if na else len(xs) / rate
    a0, a1 = sorted((e0, mid[0][1]))
    b0, b1 = sorted((mid[-1][2], s1))
    a0, a1 = a0 - ALIGN_EDGE_S, a1 + ALIGN_EDGE_S
    b0, b1 = b0 - ALIGN_EDGE_S, b1 + ALIGN_EDGE_S
    clamp = lambda t: max(0, min(len(xs) - 1, int(t * rate)))
    a = quietest(xs, clamp(a0), clamp(a1), rate)
    b = quietest(xs, clamp(b0), clamp(b1), rate)
    if b <= a:
        return None, "word times overlap: not cut"
    pad = [0] * int(PAD_S * rate)
    return pad + fade(xs[a:b], rate) + pad, "cut at the word times Vosk heard"


def length_ok(xb, rate_b, xa, rate_a):
    if xb is None or not xa:
        return False
    r = (len(xb) / rate_b) / (len(xa) / rate_a)
    return 0.7 <= r <= 1.5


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
    ap.add_argument("--align", nargs="?", const="app", default=None, metavar="VOSK_MODEL",
                    help="cut phrases without pauses at Vosk's word times (model dir; default: the app's own model)")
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
        # the phrase is rendered from its parts' own language words (b): "Okay. <word> Good." / "Okay. <Wort> Gut.";
        # PHRASES' ways in turn until one has two pauses, else the first way, cut at its dips
        tries, xb, why, phrase, first = [], None, None, None, None
        for k, (p0, p1, slower) in enumerate(PHRASES.get(a.lang, PHRASES["en"])):
            ph = f"{p0} {tr(w) if a.lang != 'en' else w} {p1}"
            f = f"{stem}_phrase{k}.wav"
            if a.piper:
                make_voice.piper(a.piper, ph, f, a.length_scale * slower)
            else:
                make_voice.kokoro(a.kokoro, ph, f, a.voice, a.speed / slower)
            xp, prate = read(f)
            first = first or (ph, xp, prate)
            got, why = cut_middle(xp, prate)
            tries.append(dict(phrase=ph, slower=slower, pauses=len(silences(xp, prate)), result=why))
            if got is not None:
                xb, phrase = got, ph
                break
        if xb is None and a.align:
            model = a.align
            if model == "app":
                import voicecmd
                model = voicecmd.default_model(a.lang)
            phrase, xp, prate = first
            f0 = f"{stem}_phrase0.wav"
            p0, p1, _ = PHRASES.get(a.lang, PHRASES["en"])[0]
            xb, why = cut_by_words(xp, prate, word_times(f0, model), p0, tr(w) if a.lang != "en" else w, p1)
            tries.append(dict(phrase=phrase, how="word times", result=why))
        if xb is None:
            phrase, xp, prate = first
            xb, why = cut_at_dips(xp, prate)
            tries.append(dict(phrase=phrase, how="dips", result=why))
        if xb is not None and not length_ok(xb, prate, xa, rate):       # the second safeguard
            ratio = round((len(xb) / prate) / (len(xa) / rate), 2)
            xb, why = None, f"{why}; but {ratio} times as long as (a): not kept, use (a) or (c)"
            tries.append(dict(how="length check", result=why))
        sentence = SENTENCE.get(w, "Now " + w[0].lower() + w[1:])
        render(sentence, paths["c"])
        xc, _ = read(paths["c"])
        gains = {}                      # all three levelled to the sentences (eye thread, Dec 26: 9 takes were off)
        xa, gains["a"] = level(xa, rate, sentence_db)
        write(paths["a"], xa, rate)
        if xb is not None:
            xb, gains["b"] = level(xb, prate, sentence_db)
            write(paths["b"], xb, prate)
        xc, gains["c"] = level(xc, rate, sentence_db)
        write(paths["c"], xc, rate)
        report["words"].append(dict(word=w, said=tr(w), phrase=phrase, sentence=tr(sentence), b_cut=why,
                                    tries=tries, level_gain_db=gains,
                                    checks=checks(w, xa, xb, xc, rate, sentence_db, a.lang, paths),
                                    v3=w in v3))
    json.dump(report, open(os.path.join(d, "report.json"), "w"), indent=1, ensure_ascii=False)
    print(f"{len(words)} words x 3 in {d}; report.json has the checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
