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
    font_dir = font_dir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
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


ROTATE = {"0": 180, "3": 180}   # fallback without calibration: the lower cameras are mounted upside down


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def image_roll(calib, role):
    """Degrees to turn (counter-clockwise, as PIL's rotate) a picture of the camera named `role` so that the head's
    up points up. The lower cameras are not only upside down but also rolled (Dec 15: a pose picture came out
    about 45 degrees tilted with a plain 180 degree turn). From the CAD axes in /persist/xrservice.json: camera
    picture x = plus_x, viewing direction = plus_z, picture y (down) = z x x; head up = head z x head x.
    None when the calibration does not name the camera."""
    import math
    try:
        cad = calib["cad"]
        i = next(k for k, c in enumerate(calib["cameras"]) if c.get("sourceCamera") == role)
        cam, head = cad["cameras"][i], cad["__head"]
        cx, cz = cam["plus_x"], cam["plus_z"]
        up = _cross(head["plus_z"], head["plus_x"])
    except (KeyError, IndexError, StopIteration, TypeError):
        return None
    cy = _cross(cz, cx)
    u, v = _dot(up, cx), _dot(up, cy)
    if abs(u) + abs(v) < 1e-6:
        return None
    theta = math.degrees(math.atan2(u, -v))
    if abs(theta) < 90:         # the lower cameras are known to be upside down: a frame convention flipped "up"
        theta += 180
    return round((theta + 180) % 360 - 180, 1)


def upright(full, angle, box):
    """The crop box of the whole frame, turned by angle about the box's centre (turning the whole frame first keeps
    the corners filled with picture instead of black)."""
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    im = full.rotate(angle, resample=Image.BICUBIC, center=(cx, cy)).crop(box)
    return ImageOps.autocontrast(im, cutoff=1)


def node_roll(sdir, node):
    """image_roll for a session's camera node (manifest camera roles + the session's xrservice.json copy)."""
    try:
        man = json.load(open(os.path.join(sdir, "manifest.json")))
        role = man.get("cameras", {}).get(str(node), {}).get("role") or {"0": "slam_left", "3": "slam_right"}.get(
            str(node))
        r = image_roll(json.load(open(os.path.join(sdir, "xrservice.json"))), role)
    except (OSError, ValueError):
        r = None
    return ROTATE.get(str(node), 0) if r is None else r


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


def read_frame(tdir, node, seq):
    """(w, h, luma bytes) of one frame of a take, by camera node and sequence number."""
    import csv
    import zlib
    with open(os.path.join(tdir, "frames.csv")) as f:
        row = next((r for r in csv.DictReader(f) if r["node"] == str(node) and r["seq"] == str(seq)), None)
    if row is None:
        return None
    w, h, off = int(row["width"]), int(row["height"]), int(row["file_offset"])
    raw = os.path.join(tdir, f"cam{node}.raw")
    if os.path.exists(raw):
        with open(raw, "rb") as f:
            f.seek(off)
            return w, h, f.read(w * h)
    data = zlib.decompress(open(raw + ".z", "rb").read())
    return w, h, data[off:off + w * h]


def boxed_picture(sdir, shot_id, boxes_root, size, nodes=("0", "3")):
    """A square around the teacher's hand boxes (train/owl_label.py output), from the lower-camera frame with the
    most hand boxes nearest the middle of the take. None without boxes."""
    path = os.path.join(boxes_root, os.path.basename(sdir), shot_id + ".jsonl")
    try:
        lines = [json.loads(x) for x in open(path)]
    except (OSError, ValueError):
        return None
    lines = [x for x in lines if str(x.get("node")) in nodes and any(b.get("role") == "hand" for b in x["boxes"])]
    if not lines:
        return None
    mid = len(lines) // 2
    best = max(enumerate(lines), key=lambda kv: (sum(b["role"] == "hand" for b in kv[1]["boxes"]), -abs(kv[0] - mid)))[1]
    fr = read_frame(os.path.join(sdir, shot_id), best["node"], best["seq"])
    if fr is None:
        return None
    w, h, img = fr
    bs = [b["box"] for b in best["boxes"] if b["role"] == "hand"]
    x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
    x1, y1 = max(b[2] for b in bs), max(b[3] for b in bs)
    side = int(min(max(x1 - x0, y1 - y0) * 1.6, w, h))
    side = max(side, min(360, w, h))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if shot_id.startswith("both_") and len(bs) < 2:
        # Both hands, but the teacher boxed only one (touching hands get one box): its crop cut the other hand off
        # (both_clap, Trolli Dec 16). Take a much wider square, pulled toward the picture's middle.
        side = int(min(max(side, max(x1 - x0, y1 - y0) * 3.0, 0.8 * min(w, h)), w, h))
        cx, cy = (cx + w / 2) / 2, (cy + h / 2) / 2
    ox = int(min(max(cx - side / 2, 0), w - side))
    oy = int(min(max(cy - side / 2, 0), h - side))
    im = upright(Image.frombytes("L", (w, h), bytes(img)), node_roll(sdir, best["node"]), (ox, oy, ox + side, oy + side))
    return im.resize((size, size), Image.LANCZOS).convert("RGB")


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
    if best is None or len(best[1]) > 0.45 * rs.GX * rs.GY:   # the head moved: no tight crop possible
        return None
    node, cells = best
    w, h, imgs = frames[node]
    x0, x1 = min(c[0] for c in cells) * w // rs.GX, (max(c[0] for c in cells) + 1) * w // rs.GX
    y0, y1 = min(c[1] for c in cells) * h // rs.GY, (max(c[1] for c in cells) + 1) * h // rs.GY
    side = min(max(x1 - x0, y1 - y0) + 2 * w // rs.GX, w, h)
    x0 = min(max((x0 + x1 - side) // 2, 0), w - side)
    y0 = min(max((y0 + y1 - side) // 2, 0), h - side)
    im = upright(Image.frombytes("L", (w, h), bytes(imgs[len(imgs) // 2])), node_roll(sdir, node),
                 (x0, y0, x0 + side, y0 + side))
    return im.resize((size, size), Image.LANCZOS).convert("RGB")


def stand_in(title, size, font_path):
    im = Image.new("RGB", (size, size), theme.PANEL)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(font_path, 26)
    d.multiline_text((size // 2, size // 2), title + "\n(no picture yet)", font=f, fill=theme.DIM, anchor="mm",
                     align="center", spacing=10)
    return im


def poses(out, shots_root, font_dir=None, boxes_root=None):
    import record_shots as rs
    pdir = os.path.join(out, "poses")
    os.makedirs(pdir, exist_ok=True)
    ids = {s["id"] for s in rs.SHOTS}
    found = pick_takes(shots_root, ids)
    font = find_font(theme.FONT_REGULAR, font_dir)
    index = {}
    for s in rs.SHOTS:
        img, src = None, None
        # No picture from a recording for the no-hands shot: its crops showed hands resting together in the lap,
        # which looked like a praying pose (Trolli, B3).
        if s["id"] in found and s["id"] != "ref":
            img = boxed_picture(found[s["id"]], s["id"], boxes_root, theme.PICTURE) if boxes_root else None
            img = img or pose_picture(found[s["id"]], s["id"], theme.PICTURE)
            src = os.path.basename(found[s["id"]]) if img else None
        if img is None:
            img = stand_in("No hands" if s["id"] == "ref" else s["title"], theme.PICTURE, font)
        write_raw(os.path.join(pdir, s["id"] + ".rgb"), img)
        index[s["id"]] = src
    json.dump(index, open(os.path.join(pdir, "index.json"), "w"), indent=1)
    print(f"{sum(1 for v in index.values() if v)} of {len(index)} shots have a picture from a recording")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=("fonts", "poses", "tilt"))
    ap.add_argument("out")
    ap.add_argument("--shots-root")
    ap.add_argument("--font-dir")
    ap.add_argument("--boxes-root", help="teacher boxes (train/owl_label.py --out), for tight crops around the hands")
    a = ap.parse_args()
    if a.what == "tilt":                 # check on the PC: the turn each session's lower cameras get
        for sess in sorted(os.listdir(a.out)):
            sdir = os.path.join(a.out, sess)
            if os.path.exists(os.path.join(sdir, "xrservice.json")):
                print(sess, {n: node_roll(sdir, n) for n in ("0", "3")})
    elif a.what == "fonts":
        fonts(a.out, a.font_dir)
    else:
        poses(a.out, a.shots_root, a.font_dir, a.boxes_root)


if __name__ == "__main__":
    main()
