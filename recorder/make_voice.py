#!/usr/bin/env python3
"""Renders every spoken prompt of record_poses.py, record_shots.py and the hand recording app (handrec/texts.py) to
WAV files, for headsets without a speech tool (the Steam Frame has none). Copy recorder/voice/ next to record_poses.py
on the headset. File names are a hash of the text, so a changed sentence needs a new run.

    python3 make_voice.py [--out DIR]                                   espeak-ng, slow, clear voice
    python3 make_voice.py --kokoro http://HOST:8880 [--voice bm_fable]  a Kokoro TTS server (POST /tts -> WAV)
    python3 make_voice.py --list                                        print the sentences only
    python3 make_voice.py --lang de --piper de_DE-thorsten-high.onnx    German (lang_de.json) with Piper, into
                                                                        voice/de/ (needs piper-tts importable)
Every language uses the same file names (a hash of the ENGLISH line), so the app finds voice/<lang>/<hash>.wav.
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "handrec"))
import record_poses as rp  # noqa: E402
import record_shots as rs  # noqa: E402
import texts as app_texts  # noqa: E402
import eyes  # noqa: E402
import eyes3  # noqa: E402
import eyes_pupils  # noqa: E402
import lang  # noqa: E402


def all_texts():
    every = ({p["text"] for ps in rp.SETS.values() for p in ps} | set(rp.FIXED_PHRASES) | set(rs.all_phrases())
             | set(app_texts.all_sentences()) | {app_texts.CONSENT_ASK + " " + app_texts.CONSENT}
             | set(eyes.spoken_lines()) | set(eyes3.spoken_lines())
             | set(eyes_pupils.spoken_lines()))     # the eye runs (eyes.py; eyes3.py: V3; eyes_pupils.py)
    return sorted(t for t in every if t and t.strip())   # later pieces of a take say nothing before they start


def kokoro(url, text, path, voice, speed, timeout=120):
    req = urllib.request.Request(url.rstrip("/") + "/tts", method="POST", headers={"Content-Type": "application/json"},
                                 data=json.dumps(dict(text=text, voice=voice, speed=speed)).encode())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise RuntimeError(f"the server did not answer with a WAV for: {text[:40]}")
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


_PIPER = {}


def piper(model, text, path, length_scale=1.0):
    """A WAV from a Piper voice (local, offline, CPU). The phonemes are left as Piper makes them: joining espeak's
    "c" + cedilla into "ç" silenced the German ich-sound (Dec 17, Thorsten-high was trained on the split form)."""
    import wave
    if model not in _PIPER:
        from piper import PiperVoice
        _PIPER[model] = PiperVoice.load(model)
    voice = _PIPER[model]
    from piper import SynthesisConfig
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as w:
        voice.synthesize_wav(text, w, syn_config=SynthesisConfig(length_scale=length_scale))
    os.replace(tmp, path)


INDEX = "index.json"      # in the cache: file -> text, engine (voice, speed), when it was made; readable by people


def load_index(cache):
    try:
        return json.load(open(os.path.join(cache, INDEX)))
    except (OSError, ValueError):
        return {}


def save_index(cache, index):
    p = os.path.join(cache, INDEX)
    with open(p + ".tmp", "w") as f:
        json.dump(index, f, indent=1, sort_keys=True, ensure_ascii=False)
    os.replace(p + ".tmp", p)


def prune(cache, texts):
    """Cache files that no current line uses (any engine). Only listed: delete them by hand if wanted. A kit only ever
    gets the lines the current build uses, so old lines never reach the headset either way."""
    index, used = load_index(cache), set(texts)
    files = sorted(f for f in os.listdir(cache) if f.endswith(".wav")) if os.path.isdir(cache) else []
    old = [f for f in files if index.get(f, {}).get("text") not in used]
    for f in old:
        e = index.get(f, {})
        print(f"{os.path.join(cache, f)}\t{e.get('made', '?')}\t{e.get('engine', '?')}\t{e.get('text', '(not in index)')[:70]}")
    print(f"{len(old)} of {len(files)} cached lines are not used by the current build (nothing deleted)")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(HERE, "voice"))
    ap.add_argument("--kokoro", help="base URL of a Kokoro TTS server, e.g. http://<tts-host>:8880")
    ap.add_argument("--voice", default="bm_fable")
    ap.add_argument("--speed", type=float, default=0.85, help="Kokoro: slower than normal is clearer (user: 0.95 was too fast)")
    ap.add_argument("--lang", default="en", choices=[c for c, _ in lang.LANGS],
                    help="render the lines in this language (lang_<code>.json), into OUT/<code>/")
    ap.add_argument("--piper", help="a Piper voice (.onnx with its .onnx.json), e.g. de_DE-thorsten-high.onnx")
    ap.add_argument("--length-scale", type=float, default=1.0, help="Piper: above 1 is slower")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--cache", default=os.environ.get("HANDREC_VOICE_CACHE") or os.path.expanduser("~/.cache/handrec-voice"),
                    help="WAVs already made, keyed by voice + speed + text; only new lines go to the TTS server "
                         "('' = no cache)")
    ap.add_argument("--overrides", default=os.environ.get("HANDREC_VOICE_OVERRIDES") or os.path.expanduser(
        "~/.cache/handrec-voice/overrides"),
                    help="chosen takes that win over a render: OVERRIDES/<lang>/<file>.wav (voice_samples.py "
                         "--override puts them there; Dec 26: English single words cut from a phrase)")
    ap.add_argument("--prune", action="store_true", help="list cache entries no current line uses (deletes nothing)")
    ap.add_argument("--group", help="only this recorder group's sentences plus the fixed phrases (quick re-render)")
    a = ap.parse_args()
    texts = all_texts()
    if a.group:
        shots = [s for i in rs.group_ids(a.group) for s in rs.SHOTS if s["id"] == i]
        texts = sorted(t for t in {s["text"] for s in shots} | {c["text"] for s in shots for c in s.get("cues", [])}
                       | set(rs.PHRASES) if t and t.strip())
    said = {t: lang.tr(t, a.lang) for t in texts}       # what is spoken: English, or its translation
    if a.lang != "en":
        missing = sorted(lang.MISSES)
        if missing:
            print(f"{len(missing)} lines have no {a.lang} text in lang_{a.lang}.json:", *missing, sep="\n  ")
            return 1
        if a.out == os.path.join(HERE, "voice"):
            a.out = os.path.join(a.out, a.lang)
    if a.list:
        print("\n".join(said[t] for t in texts))
        return 0
    if a.prune:
        return prune(a.cache, texts)
    os.makedirs(a.out, exist_ok=True)
    if a.lang != "en" and not a.piper:
        sys.exit(f"--lang {a.lang} needs --piper MODEL (Kokoro has no {a.lang} voice)")
    if not a.kokoro and not a.piper:
        tts = shutil.which("espeak-ng") or sys.exit("espeak-ng is needed (or pass --kokoro URL)")
    engine = (f"piper|{os.path.basename(a.piper)}|{a.length_scale}" if a.piper else
              f"kokoro|{a.voice}|{a.speed}" if a.kokoro else "espeak-ng|en-us+f3|130")
    index = load_index(a.cache) if a.cache else {}
    if a.cache:
        os.makedirs(a.cache, exist_ok=True)
    reused = kept = 0
    for i, t in enumerate(texts, 1):
        path = os.path.join(a.out, os.path.basename(rp.voice_file(t)))
        chosen = os.path.join(a.overrides, a.lang, os.path.basename(path)) if a.overrides else None
        if chosen and os.path.exists(chosen):
            shutil.copyfile(chosen, path)
            kept += 1
            continue
        cached = (os.path.join(a.cache, hashlib.sha256(f"{engine}|{said[t]}".encode()).hexdigest() + ".wav")
                  if a.cache else None)
        if cached and os.path.exists(cached):
            shutil.copyfile(cached, path)
            reused += 1
        else:
            if a.piper:
                piper(a.piper, said[t], path, a.length_scale)
            elif a.kokoro:
                kokoro(a.kokoro, t, path, a.voice, a.speed)
            else:
                subprocess.run([tts, "-v", "en-us+f3", "-s", "130", "-a", "200", "-g", "4", "-w", path, t], check=True)
            if cached:
                shutil.copyfile(path, cached + ".tmp")
                os.replace(cached + ".tmp", cached)
                index[os.path.basename(cached)] = dict(text=said[t], engine=engine,
                                                       made=time.strftime("%Y-%m-%d %H:%M:%S"))
                save_index(a.cache, index)
            print(f"[{i}/{len(texts)}] {said[t][:70]}", flush=True)
    print(f"{len(texts)} prompts in {a.out}, {reused} from the cache, {kept} chosen takes (overrides)"
          + (f" (Piper, {os.path.basename(a.piper)}, {a.lang})" if a.piper else
             f" (Kokoro, voice {a.voice})" if a.kokoro else " (espeak-ng)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
