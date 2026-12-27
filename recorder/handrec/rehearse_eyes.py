"""A full rehearsal of the eye runs without a person or a headset (coordinator, Dec 27 eve: no run goes to Trolli
before this passes). It runs the real `handrec.py eyes` command (--fake: a stand-in panel, no SteamVR) against a
stand-in Babble whose eyes do what the card asks, and plays the wearer: pauses by command, the headset off and on,
a half closed that swings before it settles, a run after a run in one sitting. Then it checks what was said and
what was saved. Shortened clock (HANDREC_EYE_SCALE); no real voice, no real eyes: what this can't show is listed
at the end of every report.

    python3 rehearse_eyes.py [--lang en|de|both] [--only NAME ...] [--scale 0.01]

Exit 0 only if every scenario passed. Synthetic data only, in a temporary folder that is deleted afterwards."""
import argparse
import contextlib
import io
import json
import os
import shutil
import signal
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import eyes  # noqa: E402
import eyes3  # noqa: E402
import handrec  # noqa: E402
import lang  # noqa: E402
from test_eyes import FakeBabble, eyes_at  # noqa: E402

# what a willing wearer's lids do in the named face (share of normal open), Go and Hold
FACE = dict(shut=0.05, half_closed=0.55, relaxed=0.9, laugh=0.5, evil_squint=0.45, sun_squint=0.5, very_angry=0.5,
            grin=0.7, angry=0.7)
OPEN_PHASES = ("ready", "rest", "broken", "overview", "count")


class Wearer:
    """The stand-in eyes: follow the card of the run that is going (EyeRunV3._card3 is watched)."""

    def __init__(self):
        self.run, self.label, self.phase, self.dir = None, None, None, None
        self.half = None            # None: a calm half closed; "swing": 1.5 s swinging in the green first
        self.half_t0 = None
        self.shut = False           # told to close the eyes until told to open them (every run, pupils too)

    def live(self, babble):
        r = self.run
        if self.shut:
            return eyes_at(0.05)
        if r is None or self.phase is None:
            return eyes_at(1.0)
        yaw, pitch = 0.0, -5.0
        if getattr(r, "dot_at", None):
            yaw, pitch = r.dot_at[0], r.dot_at[1]
        lb, ph = self.label, self.phase
        if self.shut:
            return eyes_at(0.05, yaw, pitch)
        if ph in OPEN_PHASES or lb in (None, "normal_open", "wide", "talk", "gaze_dots", "follow", "break"):
            return eyes_at(1.0, yaw, pitch)
        if lb == "wink_left":
            return eyes_at(1.0, yaw, pitch, left=0.05)
        if lb == "wink_right":
            return eyes_at(0.05, yaw, pitch, left=1.0)
        if lb == "half_closed" and self.half == "swing":
            t0 = self.half_t0 = self.half_t0 or time.monotonic()
            u = (time.monotonic() - t0) / SCALE[0]           # unscaled seconds since the bar came up
            if u < 1.5:
                return eyes_at((0.50, 0.58, 0.69, 0.62, 0.55)[int(u * 15) % 5], yaw, pitch)
        return eyes_at(FACE.get(lb, 1.0), yaw, pitch)


SCALE = [0.01]
OFF_LIMIT = eyes.OFF_LIMIT_S
VERBOSE = [False]
WEARER = Wearer()
PANEL = {}
SAID = []
TRIGGERS = []           # (line, action): when the app says line, action() runs (once)


def _install_hooks():
    eyes.hand_run_active = lambda: False    # a hand recording elsewhere on this machine is not this rehearsal's
    orig_card3 = eyes3.EyeRunV3._card3

    def card3(self, it, phase, *a, **kw):
        WEARER.run, WEARER.label, WEARER.phase = self, it.get("label"), phase
        if it.get("label") != "half_closed":
            WEARER.half_t0 = None
        return orig_card3(self, it, phase, *a, **kw)
    eyes3.EyeRunV3._card3 = card3
    orig_panel = handrec.FakePanel.__init__

    def panel_init(self, *a, **kw):
        orig_panel(self, *a, **kw)
        PANEL["p"] = self
        self.events.put(["worn", "1"])
    handrec.FakePanel.__init__ = panel_init
    orig_say = handrec.App.say

    def say(self, text):
        SAID.append(text)
        if text in (eyes3.LINES3["shut"], lang.tr(eyes3.LINES3["shut"], lang.current())):
            WEARER.shut = True
        elif text in (eyes3.LINES3["open_eyes"], lang.tr(eyes3.LINES3["open_eyes"], lang.current())):
            WEARER.shut = False
        if VERBOSE[0]:
            print(f"{time.strftime('%H:%M:%S')} say: {text}", file=sys.__stderr__, flush=True)
        for i, (line, action) in enumerate(list(TRIGGERS)):
            if line == text:
                TRIGGERS.remove((line, action))
                threading.Thread(target=action, daemon=True).start()
                break
        return orig_say(self, text)
    handrec.App.say = say


def worn(on):
    PANEL["p"].events.put(["worn", "1" if on else "0"])


def off_then_on(off_s=3.0):
    def act():
        worn(False)
        time.sleep(off_s)
        worn(True)
    return act


def command(which, delay=0.0):
    def act():
        time.sleep(delay)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            handrec.main(["eyes", "--pause" if which == "pause" else "--continue"])
    return act


def then(*acts):
    def act():
        for a in acts:
            a()
    return act


def cue(run, label, n=1):
    """The cue of the n-th section with this label (the line said when it starts)."""
    its = [it for it in eyes3.script(run, 1, cut=0) if it["label"] == label and not it["again"]]
    return its[n - 1]["cue"]


# ---- the scenarios: (name, runs, setup(), checks(manifests, said) -> [problems])
def sc_sitting():
    """All five runs back to back in one sitting. Between the first two the wearer takes the headset off and on (a
    new wear), between the others eyes --continue (the same wear)."""
    acts = [off_then_on(2.0)] + [command("continue", 0.5)] * 3
    for a in acts:
        TRIGGERS.append((eyes.LINES["off_on"], a))


def ck_sitting(ms, said):
    p = []
    runs = [m["meta"]["routine"] for m in ms if m["outcome"] == "finished"]
    want = [eyes3.ROUTINES[r] for r in ("levels", "faces1", "faces2", "eyes", "pupils")]
    if runs != want:
        p.append(f"finished runs {runs}, wanted {want}")
    wears = [m["meta"].get("wear") for m in ms]
    if wears[:2] != [1, 2] or len(set(wears[1:])) != 1:
        p.append(f"wears {wears}: off and on after the first run should start wear 2, kept after that")
    if said.count(eyes.LINES["off_on"]) != 4:
        p.append(f"'{eyes.LINES['off_on']}' said {said.count(eyes.LINES['off_on'])} times, wanted 4")
    return p


def sc_pauses():
    """The eyes run: a pause by command in "relaxed" and eyes --continue; the headset off in half closed and back
    on; a pause by command in "wide", gone on by taking the headset off and on."""
    TRIGGERS.append((cue("eyes", "relaxed"), command("pause", 0.05)))
    TRIGGERS.append((cue("eyes", "half_closed"), then(lambda: time.sleep(0.05), off_then_on(3.0))))
    TRIGGERS.append((cue("eyes", "wide"), command("pause", 0.05)))
    TRIGGERS.append((eyes.LINES["paused_quiet"], command("continue", 1.0)))     # 1st pause
    TRIGGERS.append((eyes.LINES["paused_quiet"], lambda: None))                 # 2nd: the off itself
    TRIGGERS.append((eyes.LINES["paused_quiet"], off_then_on(2.0)))             # 3rd


def ck_pauses(ms, said):
    p = []
    outs = [m["outcome"] for m in ms]
    if outs != ["paused", "paused", "paused", "finished"]:
        p.append(f"outcomes {outs}, wanted 3 paused parts and a finished one")
        return p
    if said.count(eyes3.LINES3["intro_eyes"]) != 1:
        p.append("the intro was said again after a pause")
    if said.count(eyes.LINES["resumed"]) != 3:
        p.append(f"'Okay, next.' said {said.count(eyes.LINES['resumed'])} times, wanted 3")
    if eyes.LINES["taken_off"] in said:
        p.append("'not kept' said: the headset off discarded the run")
    refs = [m["meta"]["resume"]["references"] for m in ms[1:]]
    if refs != ["carried", "repeated", "repeated"]:
        p.append(f"references after the pauses {refs}, wanted carried (stayed on), repeated, repeated (came off)")
    for m in ms:
        if [x["session"] for x in m.get("run_parts") or []] != [x["babble_session"] for x in ms]:
            p.append(f"{m['babble_session']}: run_parts does not list every part")
    for m, x in zip(ms[1:], ms[:-1]):
        first = m["meta"]["resume"]["first_section"]
        if first != x["paused"]["interrupted_section"]:
            p.append(f"part goes on at {first}, interrupted at {x['paused']['interrupted_section']}")
    return p


def sc_half():
    """Levels: the first half closed swings in the green for 1.5 s before it settles; the headset comes off in the
    angry looks and is put back on."""
    WEARER.half = "swing"
    TRIGGERS.append((cue("levels", "angry"), then(lambda: time.sleep(0.05), off_then_on(2.5))))


def ck_half(ms, said):
    p = []
    outs = [m["outcome"] for m in ms]
    if outs != ["paused", "finished"]:
        p.append(f"outcomes {outs}, wanted paused + finished")
    tg = [s for m in ms for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "target"]
    if not tg or tg[0].get("target") != "yes":
        p.append(f"half closed never got still: {[s.get('target') for s in tg]}")
    hold = [s for m in ms for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold"]
    if not hold or hold[-1].get("check") != "ok":
        p.append(f"half closed hold checks {[s.get('check') for s in hold]}")
    return p


def sc_left():
    """faces1: the headset comes off in a hold and nobody puts it back on within the limit; someone puts it on
    later. The run must end at the limit with its finished part kept, and nothing more is recorded."""
    eyes.OFF_LIMIT_S = 4.0          # 180 s in real use; shortened here (restored after the scenario)

    def act():
        time.sleep(0.05)
        worn(False)
        time.sleep(8.0)             # past the limit: someone else puts it on
        worn(True)
    TRIGGERS.append((cue("faces1", "smile"), act))


def ck_left(ms, said):
    p = []
    outs = [m["outcome"] for m in ms]
    if outs != ["paused"]:
        p.append(f"outcomes {outs}, wanted one paused part and nothing after it")
    if said.count(eyes.LINES["resumed"]):
        p.append("it went on after the limit")
    return p


SCENARIOS = {
    "sitting": ("levels,faces1,faces2,eyes,pupils", sc_sitting, ck_sitting),
    "pauses": ("eyes", sc_pauses, ck_pauses),
    "half": ("levels", sc_half, ck_half),
    "left": ("faces1", sc_left, ck_left),
}
RC_OK = {"left": 1}             # the command ends with 1 when the run did not finish
OWN_SCALE = {"half": 0.2}       # the half closed rule needs pictures over time: a slower clock


def run_scenario(name, code, scale):
    runs, setup, check = SCENARIOS[name]
    td = tempfile.mkdtemp(prefix=f"rehearse-{name}-")
    env = dict(os.environ)
    SAID.clear()
    TRIGGERS.clear()
    WEARER.__init__()
    out = io.StringIO()
    try:
        os.environ.update(HOME=td, XDG_RUNTIME_DIR=td, XDG_DATA_HOME=os.path.join(td, "data"),
                          XDG_STATE_HOME=os.path.join(td, "state"), HANDREC_EYE_ROOT=os.path.join(td, "eye-shots"),
                          BABBLE_CAPTURE_SOCKET=os.path.join(td, "capture.sock"), TT_HANDREC_CONFIG=os.path.join(
                              td, "handrec.json"), FHT_NO_HEADWATCH="1", FHT_NO_SYSTEMCTL="1",
                          HANDREC_EYE_SCALE=str(scale), HANDREC_LANG=code)
        lang.set_current(code)
        os.makedirs(eyes.captures_root())
        handrec.Settings().set("help", True)
        eyes.set_enabled(True)
        babble = FakeBabble(os.environ["BABBLE_CAPTURE_SOCKET"], eyes.captures_root(), live=WEARER.live)
        babble.start()
        setup()
        t0 = time.monotonic()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = handrec.main(["eyes", "--run", runs, "--fake", "--no-voice", "--agree", "--wears", "1"])
        secs = time.monotonic() - t0
        babble.close()
        ms = []
        root = eyes.eye_root()
        for s in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            f = os.path.join(root, s, "manifest.json")
            if os.path.isfile(f):
                ms.append(json.load(open(f)))
        ms.sort(key=lambda m: m.get("babble_session") or "")
        problems = [] if rc == RC_OK.get(name, 0) else [f"the command ended with {rc}"]
        problems += check(ms, list(SAID))
        for m in babble.received:       # never Babble's upload, never consent in a request (fixed rule)
            if m.get("op") == "upload" or "consent" in m:
                problems.append("Babble got an upload or consent request")
        if code != "en":
            missing = sorted({t for t in SAID if t and lang.tr(t, code) == t and t not in lang.table(code)
                              and any(c.isalpha() for c in t)})
            if missing:
                problems.append(f"said in English in a {code} run: {missing[:5]}")
        flags = [(m["meta"]["routine"], f["label"]) for m in ms for f in m.get("flagged") or []]
        return dict(name=name, lang=code, rc=rc, seconds=round(secs, 1), parts=len(ms), flagged=flags,
                    problems=problems, log=out.getvalue()[-4000:] if problems else "")
    except Exception:
        return dict(name=name, lang=code, problems=["crashed: " + traceback.format_exc()], log=out.getvalue()[-4000:])
    finally:
        eyes.OFF_LIMIT_S = OFF_LIMIT
        os.environ.clear()
        os.environ.update(env)
        shutil.rmtree(td, ignore_errors=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", choices=("en", "de", "both"), default="both")
    ap.add_argument("--only", nargs="*", choices=sorted(SCENARIOS))
    ap.add_argument("--scale", type=float, default=0.01, help="the clock (HANDREC_EYE_SCALE); 1.0 = real time")
    ap.add_argument("--verbose", action="store_true", help="every spoken line as it is said, on stderr")
    a = ap.parse_args(argv)
    VERBOSE[0] = a.verbose
    if a.verbose:
        import faulthandler
        faulthandler.dump_traceback_later(120, repeat=True, file=sys.__stderr__)
    SCALE[0] = a.scale
    _install_hooks()
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    results = []
    for code in (("en", "de") if a.lang == "both" else (a.lang,)):
        for name in a.only or SCENARIOS:
            SCALE[0] = max(a.scale, OWN_SCALE.get(name, 0))
            r = run_scenario(name, code, SCALE[0])
            results.append(r)
            ok = not r["problems"]
            print(f"{'PASS' if ok else 'FAIL'}  {name:8s} {code}  {r.get('seconds', '-')} s, {r.get('parts', '-')} "
                  f"saved parts, flagged {r.get('flagged')}", flush=True)
            for pr in r["problems"]:
                print("      - " + pr)
            if not ok and r.get("log"):
                print("      log tail:\n" + "\n".join("        " + x for x in r["log"].splitlines()[-25:]))
    print("\nNot shown by this rehearsal: real eyes and Babble's real values, the real panel and SteamVR, the real "
          "voices and their lengths, spoken pause (off by default), the headset's own sensor and sleep.")
    return 0 if all(not r["problems"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
