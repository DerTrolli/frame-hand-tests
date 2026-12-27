"""Slower "3, 2, 1" takes (Trolli, Dec 27: the count was said too fast). Made on the PC on Dec 27 night; this keeps the
method in the repo so a fresh voice build gets the same takes.

Each number is rendered inside a carrier phrase (EN "And three more.", DE "Noch drei, bitte."; "Noch drei Mal." made
the recogniser merge the words) and only the number is cut out with Vosk word times (12 ms fades). The line itself is
rendered whole and cut right before its count; then 0.3 s silence, the numbers exactly 1.0 s apart onset to onset,
0.15 s silence at the end.

Output: <overrides>/<lang>/<sha1(English text)[:16]>.wav, the override takes make_voice.py picks up
(--overrides, default $HANDREC_VOICE_OVERRIDES or ~/.cache/handrec-voice/overrides). Needs numpy and vosk.

  python count_takes.py --lang en      Kokoro at $KOKORO_URL (voice bm_fable, speed 0.85), Vosk model $VOSK_EN
  python count_takes.py --lang de      Piper ($PIPER_MODEL, an .onnx voice), Vosk model $VOSK_DE; with $PIPER_SSH
                                       (an ssh host alias) Piper runs there with $PIPER_PY (its python)
"""
import argparse
import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import urllib.request
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "handrec")]

CARRIER = {"en": ("And {} more.", ["three", "two", "one"]), "de": ("Noch {}, bitte.", ["drei", "zwei", "eins"])}
LEAD_GAP_S, STEP_S, TAIL_S, CLIP_FADE_MS, LEAD_FADE_MS = 0.30, 1.0, 0.15, 12, 15


def count_lines():
    """The English lines that end in the count (the voice file name is always the English text's)."""
    import eyes3
    return [eyes3.LINES3["shut"], eyes3.SLOW_CUE, eyes3.BLINK_CUE, "3, 2, 1."]


def said(lang_code):
    import lang
    return {t: (t if lang_code == "en" else lang.tr(t, lang_code)) for t in count_lines()}


def kokoro(texts):
    url = os.environ.get("KOKORO_URL")
    if not url:
        raise SystemExit("set KOKORO_URL (the Kokoro server, POST /tts)")
    out = []
    for t in texts:
        r = urllib.request.Request(url.rstrip("/") + "/tts", headers={"Content-Type": "application/json"},
                                   data=json.dumps(dict(text=t, voice="bm_fable", speed=0.85)).encode())
        out.append(urllib.request.urlopen(r, timeout=120).read())
    return out


PIPER_CODE = ("import sys,json,io,wave,base64,os\nfrom piper import PiperVoice,SynthesisConfig\n"
              "v=PiperVoice.load(os.path.expanduser(sys.argv[1]))\nout=[]\n"
              "for t in json.load(sys.stdin):\n b=io.BytesIO(); w=wave.open(b,'wb')\n"
              " v.synthesize_wav(t,w,syn_config=SynthesisConfig(length_scale=1.0)); w.close()\n"
              " out.append(base64.b64encode(b.getvalue()).decode())\nprint(json.dumps(out))\n")


def piper(texts):
    model = os.environ.get("PIPER_MODEL")
    if not model:
        raise SystemExit("set PIPER_MODEL (the German Piper voice, .onnx)")
    host = os.environ.get("PIPER_SSH")
    if host:
        b64 = base64.b64encode(PIPER_CODE.encode()).decode()      # no quoting through the remote shell
        py = os.environ.get("PIPER_PY", "python3")
        cmd = ["ssh", host, f"{py} -c 'import sys,base64; exec(base64.b64decode(sys.argv[1]))' {b64} {model}"]
    else:
        cmd = [sys.executable, "-c", PIPER_CODE, model]
    p = subprocess.run(cmd, input=json.dumps(texts), capture_output=True, text=True)
    if p.returncode:
        raise SystemExit("piper failed:\n" + p.stderr[-2000:])
    return [base64.b64decode(x) for x in json.loads(p.stdout.strip().splitlines()[-1])]


def load(b):
    import numpy as np
    w = wave.open(io.BytesIO(b))
    return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32), w.getframerate()


def words(vm, x, sr):
    import numpy as np
    import vosk
    y = np.interp(np.arange(0, len(x), sr / 16000), np.arange(len(x)), x).astype(np.int16)
    r = vosk.KaldiRecognizer(vm, 16000)
    r.SetWords(True)
    r.AcceptWaveform(y.tobytes())
    return json.loads(r.FinalResult()).get("result", [])


def fade(x, sr, ms):
    import numpy as np
    n = min(len(x) // 2, int(sr * ms / 1000))
    x = x.copy()
    if n:
        r = np.linspace(0, 1, n)
        x[:n] *= r
        x[-n:] *= r[::-1]
    return x


def assemble(lead, clips, sr):
    """The line up to its count (faded; may be empty), LEAD_GAP_S, the numbers STEP_S apart onset to onset, TAIL_S.
    Returns int16 samples."""
    import numpy as np
    parts = ([fade(lead, sr, LEAD_FADE_MS), np.zeros(int(LEAD_GAP_S * sr), np.float32)] if len(lead) else
             [np.zeros(int(0.05 * sr), np.float32)])
    for j, c in enumerate(clips):
        if len(c) > STEP_S * sr:
            raise ValueError(f"number {j + 1} is {len(c) / sr:.2f} s, longer than the {STEP_S} s step")
        parts.append(c)
        if j < len(clips) - 1:
            parts.append(np.zeros(int(STEP_S * sr) - len(c), np.float32))
    parts.append(np.zeros(int(TAIL_S * sr), np.float32))
    return np.clip(np.concatenate(parts), -32768, 32767).astype(np.int16)


def main(argv=None):
    import numpy as np
    import vosk
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", choices=("en", "de"), default="en")
    ap.add_argument("--overrides", default=os.environ.get("HANDREC_VOICE_OVERRIDES") or os.path.expanduser(
        "~/.cache/handrec-voice/overrides"))
    a = ap.parse_args(argv)
    model = os.environ.get("VOSK_EN" if a.lang == "en" else "VOSK_DE")
    if not model:
        raise SystemExit(f"set {'VOSK_EN' if a.lang == 'en' else 'VOSK_DE'} (a Vosk model folder)")
    out = os.path.join(a.overrides, a.lang)
    os.makedirs(out, exist_ok=True)
    vosk.SetLogLevel(-1)
    vm = vosk.Model(model)
    render = kokoro if a.lang == "en" else piper
    fmt, nums = CARRIER[a.lang]
    lines = said(a.lang)
    wavs = render([fmt.format(n) for n in nums] + list(lines.values()))
    clips = []
    for n, b in zip(nums, wavs[:3]):
        x, sr = load(b)
        ws = words(vm, x, sr)
        if len(ws) != 3:
            sys.exit(f"carrier for {n}: Vosk heard {[w['word'] for w in ws]}, want 3 words")
        w = ws[1]
        clips.append(fade(x[int((w["start"] - 0.02) * sr):int(min(w["end"] + 0.05, ws[2]["start"]) * sr)], sr,
                          CLIP_FADE_MS))
        print(f"{n}: heard {w['word']}, {len(clips[-1]) / sr:.2f} s")
    for (key, text), b in zip(lines.items(), wavs[3:]):
        x, sr = load(b)
        ws = words(vm, x, sr)
        first = [i for i, q in enumerate(ws) if q["word"] in (nums[0], "3")]
        if not first:
            sys.exit(f"no {nums[0]} heard in {text!r}: {[q['word'] for q in ws]}")
        i = first[-1] if key != "3, 2, 1." else first[0]
        cut = int((min(ws[i - 1]["end"], ws[i]["start"]) if i > 0 else 0.0) * sr)
        y = assemble(x[:cut], clips, sr)
        h = hashlib.sha1(key.encode()).hexdigest()[:16]
        with wave.open(os.path.join(out, h + ".wav"), "wb") as o:
            o.setnchannels(1)
            o.setsampwidth(2)
            o.setframerate(sr)
            o.writeframes(y.tobytes())
        heard = " ".join(q["word"] for q in words(vm, y.astype(np.float32), sr))
        print(f"{h} {len(y) / sr:.2f} s (was {len(x) / sr:.2f}) | {text} | Vosk: {heard}")


if __name__ == "__main__":
    main()
