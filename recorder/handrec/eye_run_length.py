#!/usr/bin/env python3
"""How long one eye run takes, from its first spoken line to its last (Trolli, Dec 25). Recorded seconds come from the
script (exact); spoken seconds from the real voice files (WAV durations), per language. A line without a voice file is
listed as "not measured" and not guessed. Babble's start and stop answers are not counted (not measured here).

  python3 eye_run_length.py [--voice DIR] [--lang en|de] [--json]

What blocks and what does not (eyes.EyeRun): the main intro is spoken before Babble starts; each step intro is spoken
while recording and waited for; cues inside a step are spoken during its hold and add no time, except before a
"settle" hold (the hold starts once the cue was spoken, plus eyes.SETTLE_S); the last line comes after the stop.
The live check's waits are listed apart as the longest they can add (max_live_wait_s)."""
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


def settle_parts(steps):
    """(count, cues) of the holds that start only after their cue was spoken (eyes.SETTLE_S each)."""
    n, cues = 0, []
    for st in steps:
        info = st[3] if len(st) > 3 and isinstance(st[3], dict) else {}
        if info.get("settle"):
            for p, _, cue, *_ in st[2]:
                if p == "hold":
                    n += 1
                    if cue:
                        cues.append(cue)
    return n, cues


def script_seconds(steps):
    rec = settle_parts(steps)[0] * eyes.SETTLE_S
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
    during = [st[1] for st in steps if st[1]] + settle_parts(steps)[1]   # intros and the cues a settle waits for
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
               complete=not missing, max_live_wait_s=eyes.live_max_wait_s(steps),
               ready_wait_s=dict(min=eyes.READY_WORN_S + eyes.READY_HOLD_S, max=eyes.READY_WORN_S + eyes.READY_CAMERA_S,
                                 note="before each run, while worn; longer while the headset is off"))
    return out


def walk(kind="run", tr=None):
    """The whole script as a person goes through it (DELIVERY-CHECKS section 1): every line in order, who waits for
    it, where the card is and the script time at the start of each part (speech not counted: not measured here)."""
    steps, first, last = {"run": (eyes.STEPS, "intro", "done"), "check": (eyes.CHECK_STEPS, "check_intro", "check_done"),
                          "screen_test": (eyes.SCREEN_STEPS, "screen_intro", "screen_done")}[kind]
    tr = tr or (lambda t: "")
    rows, t = [], 0.0
    say = lambda when, text, how, card="", seg="": rows.append((when, text, tr(text) if text else "", how, card, seg))
    say("before", eyes.LINES[first], "waited for, before Babble starts")
    dot_s = len(eyes.DOTS13) * 2 * (eyes.DOT_GROW_S + eyes.DOT_SETTLE_S + eyes.DOT_HOLD_S)
    for k, st in enumerate(steps):
        label, intro, segs = st[:3]
        extra = st[3] if len(st) > 3 else None
        info = extra if isinstance(extra, dict) else {}
        shown = bool(info) and info.get("card", True)
        where = (f"{info.get('dir', 'ahead')} {eyes.eyecard.DIRECTIONS[info.get('dir', 'ahead')]}" if shown else
                 "no card")
        if isinstance(extra, tuple):
            where = f"screen to {extra[0]} over {extra[1]} s"
        if intro:
            say(f"{t:6.1f}", intro, "waited for" + (" (drawing plays it once)" if info.get("preview") else ""), where,
                f"step {k} {label}")
        if extra == "dots":
            say(f"{t:6.1f}", None, "", "dots, no card", f"step {k}: 26 gaze_dot holds, {dot_s:.1f} s")
            t += dot_s
        for phase, sec, cue, *r in segs:
            strength = r[0] if r else None
            if info.get("settle") and phase == "hold":
                say(f"{t:6.1f}", cue, "waited for, then 0.7 s" if cue else "0.7 s", where, "settle")
                t += eyes.SETTLE_S
                cue = None
            seg = f"{'rest' if phase == 'rest' and kind == 'run' else label} {phase} {sec} s" + \
                (f" {strength}" if strength and strength != "normal" else "") + (f" #{r[1]}" if len(r) > 1 else "")
            say(f"{t:6.1f}", cue, "during the part" if cue else "", where if shown or isinstance(extra, tuple) else
                ("no card" if info else ""), seg)
            t += sec
    say(f"{t:6.1f}", eyes.LINES[last], "after the stop")
    return rows, round(t, 2)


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
              f"from the first spoken line to the last; the live check can add up to {r['max_live_wait_s']} s; the wait "
              f"before each run {r['ready_wait_s']['min']:.0f}-{r['ready_wait_s']['max']:.0f} s while worn{flag}")
        for t in r["not_measured"]:
            print(f"   not measured: {t}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
