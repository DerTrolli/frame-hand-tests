#!/usr/bin/env python3
"""Candidate pose pictures for the recording app's "copy this" cards, from labelled sessions. Trolli's real hands:
PC, headset and project files only, never git.

    pick_poses.py cands OUT --shots S --boxes B --sessions TEXT [TEXT..] [--ids ID..] [--handrec DIR]
    pick_poses.py pack  OUT --choice choice.json --tar FILE.tar.gz

cands: for every take id (the app's list, or --ids) it takes the NEWEST matching session (name contains one of the
TEXTs), then writes square candidate pictures <id>__<k>.jpg (512 px, lower camera, turned upright with the app's own
upright()/node_roll()) at three moments of the take: ~8 %, ~20 % and ~50 % of its boxed frames (a sweep starts at the
centre pose, a hold is the middle), the closest boxed frame that has at least one hand box (two for both_* ids).
Also contact sheets OUT/sheet_NN.jpg (candidates with their names) and OUT/cands.json. A person or Sonnet looks and
writes choice.json {"<id>": "<id>__<k>.jpg", ...}; ids without a good candidate are left out.
pack: writes the chosen ones as <id>.png (512 px, lossless) into one tar.gz (PNG bytes survive there, not on the
project-files mount) and prints its path. Missing ids are listed.
"""
import argparse
import io
import json
import os
import sys
import tarfile

FRACTIONS = (0.08, 0.20, 0.50)
SIZE = 512
IDS = ["quick_palms", "both_overhead", "quick_backs", "both_cross_right_first", "both_lap_pinch", "r_cross_palm",
       "l_cross_palm", "both_cross_left_first", "both_hang", "both_hands_up", "both_lap_rest", "both_low_use",
       "r_lap_lift", "l_lap_lift", "both_top_near", "both_sweep_beyond", "both_pray", "both_folded", "both_clap",
       "both_cover_left", "both_cover_right", "both_sweep_fists", "both_sweep_pinch", "both_shapes", "both_sweep_use"]


def load_ma(handrec):
    sys.path.insert(0, handrec)
    sys.path.insert(0, os.path.dirname(handrec))
    import make_assets
    return make_assets


def newest_sessions(shots, texts, ids, boxes):
    """id -> newest session (by folder name) whose name has one of the texts and that has a take folder AND a boxes
    file for the id (takes may carry suffixes _1/_2: the first part is used)."""
    best = {}
    for sess in sorted(os.listdir(shots)):
        if not any(t in sess for t in texts):
            continue
        for i in ids:
            for suf in ("_1", ""):
                tdir = os.path.join(shots, sess, i + suf)
                if os.path.isdir(tdir) and os.path.isfile(os.path.join(boxes, sess, i + suf + ".jsonl")):
                    best[i] = (sess, i + suf)
                    break
    return best


def hand_lines(path, need):
    out = []
    for ln in open(path):
        try:
            x = json.loads(ln)
        except ValueError:
            continue
        if str(x.get("node")) in ("0", "3") and sum(b.get("role") == "hand" for b in x.get("boxes", [])) >= need:
            out.append(x)
    return out


def crop(ma, sdir, take, line, need):
    from PIL import Image
    fr = ma.read_frame(os.path.join(sdir, take), line["node"], line["seq"])
    if fr is None:
        return None
    w, h, img = fr
    bs = [b["box"] for b in line["boxes"] if b["role"] == "hand"]
    x0, y0 = min(b[0] for b in bs), min(b[1] for b in bs)
    x1, y1 = max(b[2] for b in bs), max(b[3] for b in bs)
    side = int(min(max(x1 - x0, y1 - y0) * 1.6, w, h))
    side = max(side, min(360, w, h))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if need == 2 and len(bs) < 2:
        side = int(min(max(side, max(x1 - x0, y1 - y0) * 3.0, 0.8 * min(w, h)), w, h))
        cx, cy = (cx + w / 2) / 2, (cy + h / 2) / 2
    ox = int(min(max(cx - side / 2, 0), w - side))
    oy = int(min(max(cy - side / 2, 0), h - side))
    im = ma.upright(Image.frombytes("L", (w, h), bytes(img)), ma.node_roll(sdir, line["node"]), (ox, oy, ox + side, oy + side))
    return im.resize((SIZE, SIZE), Image.LANCZOS).convert("RGB")


def cands(a):
    from PIL import Image, ImageDraw
    ma = load_ma(a.handrec)
    os.makedirs(a.out, exist_ok=True)
    ids = a.ids or IDS
    found = newest_sessions(a.shots, a.sessions, ids, a.boxes)
    info, tiles, missing = {}, [], []
    for i in ids:
        if i not in found:
            missing.append(i)
            continue
        sess, take = found[i]
        need = 2 if i.startswith("both_") else 1
        lines = hand_lines(os.path.join(a.boxes, sess, take + ".jsonl"), need)
        if not lines:
            missing.append(i)
            continue
        lines.sort(key=lambda x: (x.get("timestamp_ns", 0), x.get("seq", 0)))
        for k, f in enumerate(FRACTIONS):
            line = lines[min(len(lines) - 1, int(f * len(lines)))]
            im = crop(ma, os.path.join(a.shots, sess), take, line, need)
            if im is None:
                continue
            name = f"{i}__{k}.jpg"
            im.save(os.path.join(a.out, name), quality=90)
            info[name] = dict(id=i, session=sess, take=take, fraction=f, node=line["node"], seq=line["seq"])
            tiles.append((name, im))
    json.dump(dict(cands=info, missing=missing), open(os.path.join(a.out, "cands.json"), "w"), indent=1)
    per, cell = 6, 256
    for n in range(0, len(tiles), per):
        sh = Image.new("RGB", (3 * cell, 2 * (cell + 18)), (20, 20, 20))
        d = ImageDraw.Draw(sh)
        for j, (name, im) in enumerate(tiles[n:n + per]):
            x, y = (j % 3) * cell, (j // 3) * (cell + 18)
            sh.paste(im.resize((cell, cell)), (x, y + 18))
            d.text((x + 3, y + 3), name, fill=(240, 240, 240))
        sh.save(os.path.join(a.out, f"sheet_{n // per:02d}.jpg"), quality=85)
    print(f"{len(info)} candidates for {len(info) // len(FRACTIONS)} ids, sheets in {a.out}; no picture for: {', '.join(missing) or '-'}")
    return 0


def pack(a):
    from PIL import Image
    choice = json.load(open(a.choice))
    missing = [i for i in IDS if i not in choice]
    with tarfile.open(a.tar, "w:gz") as tf:
        for i, name in sorted(choice.items()):
            buf = io.BytesIO()
            Image.open(os.path.join(a.out, name)).convert("RGB").resize((SIZE, SIZE)).save(buf, "PNG")
            ti = tarfile.TarInfo(i + ".png")
            ti.size = buf.tell()
            buf.seek(0)
            tf.addfile(ti, buf)
    print(f"{len(choice)} pictures in {os.path.abspath(a.tar)}; not included: {', '.join(missing) or '-'}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    c = sp.add_parser("cands")
    c.add_argument("out")
    c.add_argument("--shots", required=True)
    c.add_argument("--boxes", required=True)
    c.add_argument("--sessions", nargs="+", required=True)
    c.add_argument("--ids", nargs="*")
    c.add_argument("--handrec", required=True, help="folder recorder/handrec of the app checkout (make_assets.py)")
    p = sp.add_parser("pack")
    p.add_argument("out")
    p.add_argument("--choice", required=True)
    p.add_argument("--tar", required=True)
    a = ap.parse_args(argv)
    return cands(a) if a.cmd == "cands" else pack(a)


if __name__ == "__main__":
    sys.exit(main())
