#!/usr/bin/env python3
"""How long one eye run takes, from its first spoken line to its last (Trolli, Dec 25). Recorded seconds come from the
script (exact); spoken seconds from the real voice files (WAV durations), per language. A line without a voice file is
listed as "not measured" and not guessed. Babble's start and stop answers are not counted (not measured here).

  python3 eye_run_length.py [--voice DIR] [--lang en|de] [--json]

What blocks and what does not (eyes.EyeRun): the main intro is spoken before Babble starts; each step intro is spoken
while recording and waited for; cues inside a step are spoken during its hold and add no time; the last line comes
after the stop."""
import argparse
import hashlib
import json
import os
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import eyes  # noqa: E402


def wav_seconds(path):
    try:
        with wave.open(path) as w:
            return w.getnframes() / float(w.getframerate())
    except (OSError, wave.Error, EOFError):
        return None


def voice_path(text, voice_dir, lang):
    name = hashlib.sha1(text.encode()).hexdigest()[:16] + ".wav"      # the English text names the file (lang.py)
    return os.path.join(voice_dir, lang, name) if lang != "en" else os.path.join(voice_dir, name)


def script_seconds(steps):
    rec = 0.0
    for st in steps:
        if len(st) > 3 and st[3] == "dots":
            rec += len(eyes.DOTS13) * 2 * (eyes.DOT_GROW_S + eyes.DOT_SETTLE_S + eyes.DOT_HOLD_S)
        rec += sum(sec for _, sec, *_ in st[2])
    return rec


def length(kind="run", voice_dir=None, lang="en"):
    steps, first, last = {"run": (eyes.STEPS, "intro", "done"), "check": (eyes.CHECK_STEPS, "check_intro", "check_done"),
                          "screen_test": (eyes.SCREEN_STEPS, "screen_intro", "screen_done")}[kind]
    voice_dir = voice_dir or os.environ.get("FHT_VOICE_DIR") or os.path.join(os.path.dirname(HERE), "voice")
    holds = script_seconds(steps)
    before = [eyes.LINES[first]]
    during = [st[1] for st in steps if st[1]]
    after = [eyes.LINES[last]]
    measured, missing = {}, []
    for t in before + during + after:
        s = wav_seconds(voice_path(t, voice_dir, lang))
        if s is None:
            missing.append(t)
        else:
            measured[t] = s
    sp = lambda ts: sum(measured.get(t, 0.0) for t in ts)
    out = dict(kind=kind, lang=lang, holds_s=round(holds, 2), spoken_while_recording_s=round(sp(during), 2),
               recorded_s=round(holds + sp(during), 2), spoken_before_and_after_s=round(sp(before) + sp(after), 2),
               total_s=round(holds + sp(during) + sp(before) + sp(after), 2), not_measured=missing,
               complete=not missing)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--voice", help="voice folder (default $FHT_VOICE_DIR or ../voice)")
    ap.add_argument("--lang", default="en")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rows = [length(k, a.voice, a.lang) for k in ("run", "check", "screen_test")]
    if a.json:
        print(json.dumps(rows, indent=1))
        return 0
    for r in rows:
        flag = "" if r["complete"] else f"  NOT COMPLETE: {len(r['not_measured'])} line(s) without a voice file"
        print(f"{r['kind']} ({r['lang']}): recorded {r['recorded_s']} s (holds {r['holds_s']} s + spoken while "
              f"recording {r['spoken_while_recording_s']} s), total {r['total_s']} s = {r['total_s'] / 60:.1f} min "
              f"from the first spoken line to the last{flag}")
        for t in r["not_measured"]:
            print(f"   not measured: {t}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
