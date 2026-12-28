#!/usr/bin/env python3
"""Renders the eye card as the eye run shows it (the real eyes.STEPS, eyecard.draw_card and the run's own words), for
a look before a kit (EYE-CARD-SPEC "Before the kit", EYE-RUN-V2-SPEC section 5):

  python3 eye_render.py OUT [--pairs]

OUT/<lang>/<nn>_<label>_<direction>_<phase>_<when>.png: every step with a card, in English and German, at the start,
middle and end of each part (ramp, hold, rest), plus its intro, settle and a hint where it has them.
--pairs: OUT/pairs/<lang>_<name>.png, each eye screen next to the matching hand recording card (needs Pillow).
Drawings only: no camera picture is read or written.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import eyecard  # noqa: E402
import eyes  # noqa: E402
import lang  # noqa: E402


def card_st(info, label, phase, t, seconds, text, strength=None, run_p=0.3, hint=None):
    """The state EyeRun._card + EyeCard.state_now give the card at t seconds into a part."""
    name = info.get("shape") or eyecard.shape_name(label, strength)
    motion = info.get("motion")
    if phase in ("intro", "preview"):
        motion = None if phase == "preview" else "still"
    shp, k = eyecard.card_state(name, phase, t, seconds, motion)
    return dict(name=name, phase=phase, shape=shp, strength=k, title=eyes.TITLES.get(label, ""), text=text or "",
                run_p=run_p, hint=hint, part_p=(min(1.0, t / seconds) if seconds else None),
                meta=f"Eyes · Part {info['part']} of {eyes.PARTS}" if info.get("part") else "Eyes · Check")


def states(steps=None):
    """(file name, state) for every picture of a run, in run order."""
    out = []
    steps = steps or eyes.STEPS
    for k, st in enumerate(steps):
        label, intro, segs = st[:3]
        info = st[3] if len(st) > 3 and isinstance(st[3], dict) else None
        if not info or info.get("card") is False:
            continue
        d = info.get("dir", "ahead")
        first = next((r[0] for _, _, _, *r in segs if r), None)
        base = f"{k:02d}_{label}_{d}"
        if intro:
            ph = "preview" if info.get("preview") else "intro"
            out.append((f"{base}_{ph}", card_st(info, label, ph, 1.5, 0, intro, first)))
        seen = set()
        for i, (phase, sec, cue, *r) in enumerate(segs):
            strength = r[0] if r else None
            key = (phase, strength)
            if key in seen:
                continue
            seen.add(key)
            tag = f"{phase}" + (f"-{strength}" if strength and strength != "normal" else "")
            if info.get("settle") and phase == "hold":
                out.append((f"{base}_settle", card_st(info, label, "settle", 0, 0, cue, strength)))
            for when, t in (("start", 0.0), ("middle", sec / 2), ("end", sec)):
                out.append((f"{base}_{tag}_{when}", card_st(info, label, phase, t, sec, cue, strength)))
            if phase == "hold":
                rule = eyes.live_rule(label, strength)
                hint = eyes.HINTS.get({"half": "half_closed"}.get(rule, rule))
                if hint:
                    out.append((f"{base}_{tag}_hint", card_st(info, label, "wait", 0, 0, cue, strength, hint=hint)))
    return out


PAIRS = [   # eye picture (first file whose name ends so) -> hand card phase
    ("laugh_ahead_preview", "ready"), ("normal_open_ahead_settle", "countdown"), ("laugh_ahead_ramp_middle", "recording"),
    ("laugh_ahead_hold_middle", "recording"), ("laugh_ahead_rest_end", "again"),
    ("evil_squint_ahead_hold-light_middle", "recording"), ("frown_up_hold_middle", "recording"),
    ("sad_down_hold_middle", "recording"), ("half_closed", None), ("break_ahead_hold_middle", "kept"),
    ("shut_ahead_hold_hint", "countdown"),
]


def hand_card(phase, out_dir):
    import handrec
    app = handrec.App(handrec.Assets(handrec.assets_dir()), handrec.FakePanel(), out_dir, voice=False,
                      settings=handrec.Settings(os.path.join(out_dir, "settings.json")), mode=handrec.FakeMode(),
                      tracker_on=True, is_installed=lambda t: t == "gaze")
    app.person, app.place, app.light, app.screen = "p3", "room2", "C", "running"
    st = dict(group="1", shot="r_back", index=3, total=5, kept=2, seconds=5, hands={"right": "away"},
              instruction=next(s["text"] for s in handrec.rs.SHOTS if s["id"] == "r_back"))
    return app.draw_card(dict(st, phase=phase), (1, 5))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--pairs", action="store_true")
    ap.add_argument("--langs", default="en,de")
    a = ap.parse_args(argv)
    import handrec
    fonts = handrec.Assets(handrec.assets_dir())
    n = 0
    for lg in a.langs.split(","):
        os.environ["HANDREC_LANG"] = lg
        lang.set_current(lg)
        d = os.path.join(a.out, lg)
        os.makedirs(d, exist_ok=True)
        pics = {}
        for name, st in states() + [("check_" + nm, s) for nm, s in states(eyes.CHECK_STEPS)]:
            cv = eyecard.draw_card(fonts, st)
            cv.png(os.path.join(d, name + ".png"), radius=36)
            pics[name] = cv
            n += 1
        if a.pairs:
            from PIL import Image
            pd = os.path.join(a.out, "pairs")
            os.makedirs(pd, exist_ok=True)
            for want, hand_phase in PAIRS:
                if hand_phase is None:
                    continue
                name = next((k for k in pics if k.split("_", 1)[1].startswith(want) or k.endswith(want)), None)
                if not name:
                    continue
                e = pics[name]
                h = hand_card(hand_phase, os.path.join(a.out, "tmp"))
                img = Image.new("RGB", (e.w + h.w + 40, max(e.h, h.h)), (0, 0, 0))
                img.paste(Image.frombytes("RGB", (e.w, e.h), bytes(e.px)), (0, 0))
                img.paste(Image.frombytes("RGB", (h.w, h.h), bytes(h.px)), (e.w + 40, 0))
                img.save(os.path.join(pd, f"{lg}_{name}__hand_{hand_phase}.png"))
    print(f"{n} pictures in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
