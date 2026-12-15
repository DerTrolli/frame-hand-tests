#!/usr/bin/env python3
"""Draws the app's pictures with Pillow, on a PC or in CI (never on the headset):

    python3 make_assets.py fonts OUT                     glyph strips for every style in theme.py, plus the tab icon
    python3 make_assets.py poses OUT --shots-root DIR    a pose picture per shot, cut from earlier sessions' clips
                                                         (DIR/<session>/<shot>/, kept takes, the session's ref shot
                                                         finds the hand); missing ones get a drawn stand-in. They show
                                                         the owner's hands: headset kit only, never the repository.
Fonts: Inter if installed (fc-match), else DejaVu Sans; --font-dir to point at other .ttf/.otf files.
"""
import argparse
import json
import os
import struct
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import theme  # noqa: E402

FALLBACK = {theme.FONT_REGULAR: ("DejaVuSans", "DejaVu Sans"), theme.FONT_BOLD: ("DejaVuSans-Bold", "DejaVu Sans:bold")}
QUERY = {theme.FONT_REGULAR: "Inter:style=Regular", theme.FONT_BOLD: "Inter:style=SemiBold"}


def find_font(name, font_dir=None):
    if font_dir:
        for ext in (".ttf", ".otf"):
            p = os.path.join(font_dir, name + ext)
            if os.path.exists(p):
                return p
    for q in (QUERY[name], FALLBACK[name][1]):
        try:
            p = subprocess.run(["fc-match", "-f", "%{file}", q], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            p = ""
        if p and os.path.exists(p) and (q != QUERY[name] or "Inter" in os.path.basename(p)):
            return p
    raise SystemExit(f"no font for {name}: install Inter or DejaVu Sans, or pass --font-dir")


def write_raw(path, img):
    img = img.convert("RGB")
    with open(path, "wb") as f:
        f.write(struct.pack("<II", *img.size) + img.tobytes())


def fonts(out, font_dir=None):
    os.makedirs(out, exist_ok=True)
    cache = {}
    sym = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans"], capture_output=True, text=True).stdout
    fallback = ImageFont.truetype(sym or "DejaVuSans.ttf", 10)   # for the few symbols a text font may lack
    for style, (fname, size, fg, bg) in theme.STYLES.items():
        path = cache.setdefault(fname, find_font(fname, font_dir))
        font = ImageFont.truetype(path, size)
        alt = fallback.font_variant(size=size)
        asc, desc = font.getmetrics()
        h = asc + desc
        cells, x = {}, 0
        for ch in theme.CHARS:
            f = font if font.getmask(ch).getbbox() or ch == " " else alt
            w = max(1, int(round(f.getlength(ch))))
            cells[ch] = (x, w, f)
            x += w
        strip = Image.new("RGB", (x, h), bg)
        for ch, (cx, w, f) in cells.items():
            cell = Image.new("RGB", (w, h), bg)   # drawn per cell, so an overhang never spills into a neighbour
            ImageDraw.Draw(cell).text((0, asc), ch, font=f, fill=fg, anchor="ls")
            strip.paste(cell, (cx, 0))
        with open(os.path.join(out, style + ".rgb"), "wb") as fh:
            fh.write(strip.tobytes())
        json.dump(dict(height=h, width=x, bg=bg, fg=fg, font=os.path.basename(path), size=size,
                       glyphs={ch: [cx, w] for ch, (cx, w, _) in cells.items()}),
                  open(os.path.join(out, style + ".json"), "w"))
    icon(os.path.join(out, "icon.png"), find_font(theme.FONT_BOLD, font_dir))
    print(f"{len(theme.STYLES)} styles in {out}")


def icon(path, bold):
    im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((8, 8, 248, 248), 56, fill=theme.ACCENT)
    d.ellipse((92, 64, 164, 136), fill=theme.RED)           # a record dot over a palm line
    d.rounded_rectangle((60, 158, 196, 176), 9, fill=theme.INK)
    d.rounded_rectangle((60, 190, 160, 208), 9, fill=theme.INK)
    im.save(path)


ROTATE = {"0": 180, "3": 180}   # the lower cameras look down upside down; turned, the arms come up from below


def pick_takes(root, ids):
    """shot id -> (session dir, shot id) of its newest kept take, preferring takes whose check passed and sessions
    with a no-hands ref shot (needed to find the hand)."""
    best = {}
    for sess in sorted(os.listdir(root)) if root and os.path.isdir(root) else []:
        sdir = os.path.join(root, sess)
        try:
            man = json.load(open(os.path.join(sdir, "manifest.json")))
        except (OSError, ValueError):
            continue
        kept = {p["id"]: p for p in man.get("poses", [])}
        if "ref" not in kept:
            continue
        for i, p in kept.items():
            if i in ids and i != "ref" and os.path.isdir(os.path.join(sdir, i)):
                score = (1 if p.get("check_passed") else 0, sess)
                if i not in best or score > best[i][0]:
                    best[i] = (score, sdir)
    return {k: v[1] for k, v in best.items()}


def pose_picture(sdir, shot_id, size, nodes=("0", "3")):
    """A square around everything that differs from the session's no-hands shot, from the lower camera that sees
    the most of it, turned the way the wearer sees the room, contrast stretched. None if nothing differs."""
    import record_shots as rs
    ref = rs.clip_grids(rs.clip_frames(os.path.join(sdir, "ref")))
    frames = rs.clip_frames(os.path.join(sdir, shot_id))
    grids = rs.clip_grids(frames)
    best = None
    for node in nodes:
        if node not in frames or node not in ref:
            continue
        cells = [(i % rs.GX, i // rs.GX) for i, (a, b) in enumerate(zip(grids[node], ref[node]))
                 if abs(a - b) > max(10.0, 0.18 * b)]
        if len(cells) >= 2 and (best is None or len(cells) > len(best[1])):
            best = (node, cells)
    if best is None:
        return None
    node, cells = best
    w, h, imgs = frames[node]
    x0, x1 = min(c[0] for c in cells) * w // rs.GX, (max(c[0] for c in cells) + 1) * w // rs.GX
    y0, y1 = min(c[1] for c in cells) * h // rs.GY, (max(c[1] for c in cells) + 1) * h // rs.GY
    side = min(max(x1 - x0, y1 - y0) + 2 * w // rs.GX, w, h)
    x0 = min(max((x0 + x1 - side) // 2, 0), w - side)
    y0 = min(max((y0 + y1 - side) // 2, 0), h - side)
    im = Image.frombytes("L", (w, h), bytes(imgs[len(imgs) // 2])).crop((x0, y0, x0 + side, y0 + side))
    im = ImageOps.autocontrast(im, cutoff=1).rotate(ROTATE.get(node, 0))
    return im.resize((size, size), Image.LANCZOS).convert("RGB")


def stand_in(title, size, font_path):
    im = Image.new("RGB", (size, size), theme.PANEL)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(font_path, 26)
    d.multiline_text((size // 2, size // 2), title + "\n(no picture yet)", font=f, fill=theme.DIM, anchor="mm",
                     align="center", spacing=10)
    return im


def poses(out, shots_root, font_dir=None):
    import record_shots as rs
    pdir = os.path.join(out, "poses")
    os.makedirs(pdir, exist_ok=True)
    ids = {s["id"] for s in rs.SHOTS}
    found = pick_takes(shots_root, ids)
    font = find_font(theme.FONT_REGULAR, font_dir)
    index = {}
    for s in rs.SHOTS:
        img, src = None, None
        if s["id"] in found:
            img = pose_picture(found[s["id"]], s["id"], theme.PICTURE)
            src = os.path.basename(found[s["id"]]) if img else None
        if img is None:
            img = stand_in("No hands" if s["id"] == "ref" else s["title"], theme.PICTURE, font)
        write_raw(os.path.join(pdir, s["id"] + ".rgb"), img)
        index[s["id"]] = src
    json.dump(index, open(os.path.join(pdir, "index.json"), "w"), indent=1)
    print(f"{sum(1 for v in index.values() if v)} of {len(index)} shots have a picture from a recording")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("fonts", "poses"))
    ap.add_argument("out")
    ap.add_argument("--shots-root")
    ap.add_argument("--font-dir")
    a = ap.parse_args()
    if a.what == "fonts":
        fonts(a.out, a.font_dir)
    else:
        poses(a.out, a.shots_root, a.font_dir)


if __name__ == "__main__":
    main()
