#!/usr/bin/env python3
"""Renders the V3 eye card as the runs show it (eyes3.script, eyecard.draw_card_v3, the runs' own words), with the
dot drawn where the panel puts it (its own overlay over the card's drawing middle), for a look before a test version:

  python3 eye_render3.py OUT [--langs en,de]

OUT/<lang>/<run>_<nn>_<label>_<direction>_<phase>.png: every screen of both runs, in English and German.
OUT/hold_views_<lang>.png: the hold with the drawing small above the dot, and with no drawing (the eye thread picks).
OUT/down_<lang>.png: the card in the down block, with the angles of its text below straight ahead.
Drawings only: no camera picture is read or written.
"""
import argparse
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import eyecard  # noqa: E402
import eyes  # noqa: E402
import eyes3  # noqa: E402
import lang  # noqa: E402


def dot_image(px):
    from PIL import Image
    import tempfile
    p = eyes.write_dot_rgba(os.path.join(tempfile.mkdtemp(), "dot.rgba"))
    raw = open(p, "rb").read()
    n = struct.unpack("<II", raw[:8])[0]
    return Image.frombytes("RGBA", (n, n), raw[8:]).resize((px, px), Image.LANCZOS)


DOT_PX = int(round(0.05 / eyecard.PX_M))      # the panel's dot is 0.05 m wide; the card is 1.0 m for 1120 px


def picture(fonts, st, dot=True):
    from PIL import Image
    cv = eyecard.draw_card_v3(fonts, st)
    im = Image.frombytes("RGB", (cv.w, cv.h), bytes(cv.px)).convert("RGBA")
    if dot:
        d = dot_image(DOT_PX)
        im.alpha_composite(d, (eyecard.V3_MID[0] - DOT_PX // 2, eyecard.V3_MID[1] - DOT_PX // 2))
    return im.convert("RGB")


def state(it, phase, t=1.0, seconds=3.0, run="eyes", **kw):
    nm = kw.pop("name", None) or eyes3.EyeRunV3._shape(it)
    motion = kw.pop("motion", "still" if it["kind"] == "hold" else None)
    shp, k = eyecard.card_state(nm, phase, t, seconds, motion)
    return dict(dict(name=nm, phase=phase, shape=shp, strength=k, title=eyes3.TITLES3.get(it["label"], it["label"]),
                     text=it.get("cue") or "", run_p=0.4, part_p=min(1.0, t / seconds) if seconds else None,
                     hold_view=eyes3.HOLD_VIEW, meta=f"Eyes · {'Faces' if run == 'faces' else 'Eyes'}"), **kw)


def screens(run, wear=1):
    """(file name, state) for every screen of a run, in run order (each repeat's first look once)."""
    out = []
    seen = set()
    for k, it in enumerate(eyes3.script(run, wear)):
        if it["kind"] in ("dots", "follow"):
            continue            # no card (the dot alone)
        key = (it["label"], it["dir"], it.get("brows"), it["again"])
        if key in seen:
            continue
        seen.add(key)
        base = f"{run}_{k:02d}_{it['label']}{'_' + it['brows'] if it['label'] == 'brows' else ''}_{it['dir']}"
        if it["kind"] == "break":
            out.append((base + "_break", state(it, "break", name="relaxed", run=run)))
            continue
        if not it["again"]:
            out.append((base + "_cue", state(it, "preview", 2.0, run=run)))
        out.append((base + "_count", state(it, "count", count=1 if it["again"] and run == "faces" else 3,
                                           count_frac=0.3, part_p=None, run=run)))
        if it["kind"] == "half":
            out.append((base + "_target", state(it, "half", half=dict(value=0.62), part_p=None, run=run)))
        if it["kind"] == "hum":
            out.append((base + "_move", state(it, "hold", eyesound_mid(it), it["hold"], name="normal_open",
                                              motion="hum:" + it["curve"], run=run)))
            continue
        if it["ramp"]:
            out.append((base + "_ramp", state(it, "ramp", 1.0, 2.0, run=run)))
        out.append((base + "_hold", state(it, "hold", 1.5, it["hold"], run=run)))
        rule = eyes3.RULES3.get(it["label"])
        hint = eyes.HINTS.get({"half": "half_closed"}.get(rule, rule))
        if hint and not it.get("loose") and not it["again"]:
            out.append((base + "_broken", state(it, "broken", hint=hint, part_p=None, run=run)))
        if it["rest"]:
            out.append((base + "_rest", state(it, "rest", 1.0, 2.0, run=run)))
    return out


def eyesound_mid(it):
    import eyesound
    return eyesound.curve_seconds(it["curve"]) / 2


def angles_below(px_y):
    """Degrees below the drawing's middle of a card row (the card is 1.3 m away, facing the eye)."""
    return math.degrees(math.atan((px_y - eyecard.V3_MID[1]) * eyecard.PX_M / eyecard.CARD_DIST_M))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--langs", default="en,de")
    a = ap.parse_args(argv)
    import handrec
    from PIL import Image, ImageDraw
    fonts = handrec.Assets(handrec.assets_dir())
    n = 0
    for lg in a.langs.split(","):
        lang.set_current(lg)
        d = os.path.join(a.out, lg)
        os.makedirs(d, exist_ok=True)
        for run in ("eyes", "faces"):
            for name, st in screens(run):
                picture(fonts, st).save(os.path.join(d, name + ".png"))
                n += 1
        # the two hold views side by side
        it = eyes3.move("laugh", "ahead", eyes3.FACE_CUES[("laugh", "ahead")])
        ims = [picture(fonts, state(it, "hold", 1.5, 3.0, run="faces", hold_view=v)) for v in eyecard.HOLD_VIEWS]
        sheet = Image.new("RGB", (ims[0].width * 2 + 40, ims[0].height + 70), (0, 0, 0))
        dr = ImageDraw.Draw(sheet)
        for i, (im, v) in enumerate(zip(ims, ("hold view: small drawing above the dot", "hold view: no drawing"))):
            sheet.paste(im, (i * (im.width + 40), 70))
            dr.text((i * (im.width + 40) + 10, 20), v, fill=(230, 230, 230))
        sheet.save(os.path.join(a.out, f"hold_views_{lg}.png"))
        # the down block: the longest cue, with the angles of the rows below straight ahead
        it = eyes3.move("frown", "down", eyes3.FACE_CUES[("frown", "down")])
        im = picture(fonts, state(it, "preview", 2.0, run="faces"))
        pitch = eyecard.DIRECTIONS["down"][1]
        rows = dict(text_end=448, bar_bottom=560, card_bottom=600)
        out = Image.new("RGB", (im.width + 520, im.height), (0, 0, 0))
        out.paste(im, (0, 0))
        dr = ImageDraw.Draw(out)
        for k, (nm, y) in enumerate(rows.items()):
            deg = pitch - angles_below(y)
            dr.line([(im.width - 40, y), (im.width + 10, y)], fill=(255, 153, 51), width=2)
            dr.text((im.width + 20, y - 8), f"{nm}: {deg:.1f} deg (straight ahead = 0)", fill=(230, 230, 230))
        dr.text((im.width + 20, 20), f"down block: drawing middle at {pitch:.0f} deg", fill=(230, 230, 230))
        out.save(os.path.join(a.out, f"down_{lg}.png"))
    print(f"{n} pictures in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
