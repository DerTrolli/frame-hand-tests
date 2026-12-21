#!/usr/bin/env python3
"""Compressed twin of existing training shards: the SAME pictures and labels, only the codec differs.

    python3 twin_shards.py plan   SHARDS --every 3                                  (read-only: pictures, bytes)
    python3 twin_shards.py verify SHARDS --every 3 --shots RAW --archive ARCH       (read-only: finds every picture again)
    python3 twin_shards.py build  SHARDS --every 3 --shots RAW --archive ARCH --out TWIN --rawview VIEW
    python3 twin_shards.py relink VIEW --shards SHARDS   (points VIEW's symlinks at the shards on THIS machine)
    python3 twin_shards.py compare VIEW --every 3 --out TWIN        (before training: same takes, labels, boxes, picture count)

SHARDS = a shardify output (index.json with session/take/file/labels_file; labels carry frame and role), e.g. hand-shards-r4b.
RAW = folder <session>/<take>/frames.csv + cam files (the raw recordings); ARCH = shrink_session.py output <place>/<session>/<take>.
For each picture that finder.py train --every N would use (labels[::N]) the tool finds its camera by recomputing the picture from the RAW
frame (cv2 INTER_AREA at the shard size, as finder.py prepare does) and demanding an EXACT pixel match with the shard picture. Then the
twin picture is the same frame from ARCH, resized the same way. A take whose pictures do not ALL match exactly is left out of BOTH arms.
build writes TWIN (npy shards of the every-Nth pictures, train it with --every 1) and VIEW (symlinks to the original shards, index lists
the same takes; train it with --every N). Both arms then see identical pictures, boxes and take order; only the codec noise differs.
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al  # noqa: E402


def load(shards):
    with open(os.path.join(shards, "index.json")) as f:
        idx = json.load(f)
    if not idx.get("npy"):
        raise SystemExit(f"{shards}: not a shardify output (no npy)")
    return idx


def take_labels(shards, t):
    with open(os.path.join(shards, t["labels_file"])) as f:
        return json.load(f)


def archive_takes(arch):
    """session -> folder of that session (place/session)"""
    out = {}
    for place in sorted(os.listdir(arch)):
        pd = os.path.join(arch, place)
        if os.path.isdir(pd):
            for s in sorted(os.listdir(pd)):
                out[s] = os.path.join(pd, s)
    return out


def rs(im, size):
    return cv2.resize(im, (size, size), interpolation=cv2.INTER_AREA)


def check_take(shards, size, t, every, shots, sessions):
    """-> dict(ok, n, matched, pics (compressed twin pictures), mean_psnr, why)"""
    labels = take_labels(shards, t)
    imgs = np.load(os.path.join(shards, t["file"]), mmap_mode="r")
    pick = list(range(0, len(labels), every))
    raw_dir = os.path.join(shots, t["session"], t["take"])
    arc_dir = os.path.join(sessions.get(t["session"], "/nonexistent"), t["take"])
    if not os.path.isfile(os.path.join(raw_dir, "frames.csv")):
        return dict(ok=False, n=len(pick), matched=0, why="raw take not found")
    if not os.path.isfile(os.path.join(arc_dir, "compressed.json")):
        return dict(ok=False, n=len(pick), matched=0, why="take not in archive")
    rows = al.read_index(raw_dir)
    raw, arc = {}, {}
    role_node, pics, psnr, matched = {}, [], [], 0
    try:
        for k in pick:
            lab, shard_pic = labels[k], np.asarray(imgs[k])
            guess = role_node.get(lab["role"])
            found = None
            for node in ([guess] if guess else []) + [n for n in sorted(rows) if n != guess]:
                if node not in raw:
                    raw[node] = al.Clip(raw_dir, node)
                _, _, w, h, off = rows[node][lab["frame"]]
                im = raw[node].frame(w, h, off)
                if im is not None and np.array_equal(rs(im, size), shard_pic):
                    found = node
                    break
            if found is None:
                return dict(ok=False, n=len(pick), matched=matched, why=f"picture {k} (frame {lab['frame']}) is not any camera's raw frame")
            role_node[lab["role"]] = found
            if found not in arc:
                arc[found] = al.Clip(arc_dir, found)
            _, _, w, h, off = rows[found][lab["frame"]]
            cim = arc[found].frame(w, h, off)
            if cim is None:
                return dict(ok=False, n=len(pick), matched=matched, why=f"frame {lab['frame']} is not in the archive")
            matched += 1
            twin = rs(cim, size)
            pics.append(twin)
            mse = float(np.mean((twin.astype(np.float32) - shard_pic.astype(np.float32)) ** 2))
            psnr.append(99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse))
    finally:
        for c in list(raw.values()) + list(arc.values()):
            c.close()
    return dict(ok=True, n=len(pick), matched=matched, pics=np.stack(pics), labels=[labels[k] for k in pick],
                mean_psnr=round(float(np.mean(psnr)), 2), min_psnr=round(float(min(psnr)), 2))


def compare(view, twin, every):
    """VIEW (original shards, every N) against TWIN (every 1): same takes in the same order, and for every take the same labels
    (pos, ign, role, frame) and picture count; reports the mean absolute pixel difference over a sample (codec noise only)."""
    a, b = load(view), load(twin)
    ka = [(t["session"], t["take"]) for t in a["takes"]]
    kb = [(t["session"], t["take"]) for t in b["takes"]]
    if a["size"] != b["size"] or ka != kb:
        print("DIFFERENT: size or take list/order differ")
        return 1
    bad, n_pics, diffs = 0, 0, []
    rng = np.random.default_rng(0)
    for ta, tb in zip(a["takes"], b["takes"]):
        la, lb = take_labels(view, ta)[::every], take_labels(twin, tb)
        ia = np.load(os.path.join(view, ta["file"]), mmap_mode="r")[::every]
        ib = np.load(os.path.join(twin, tb["file"]), mmap_mode="r")
        if la != lb or len(ia) != len(ib) or len(ib) != len(lb):
            bad += 1
            print(f"DIFFERENT take {ta['session']} {ta['take']}: labels equal {la == lb}, pictures {len(ia)} vs {len(ib)}")
            continue
        n_pics += len(ib)
        for k in rng.choice(len(ib), min(20, len(ib)), replace=False):
            diffs.append(float(np.abs(ia[k].astype(np.int16) - ib[k].astype(np.int16)).mean()))
    print(f"{len(ka)} takes, {n_pics} pictures with identical labels; {bad} takes differ; mean abs pixel difference on a sample of "
          f"{len(diffs)}: {np.mean(diffs) if diffs else float('nan'):.2f} (max {max(diffs) if diffs else float('nan'):.2f})")
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["plan", "verify", "build", "compare", "relink"])
    ap.add_argument("shards")
    ap.add_argument("--every", type=int, default=3)
    ap.add_argument("--shots")
    ap.add_argument("--archive")
    ap.add_argument("--out")
    ap.add_argument("--rawview")
    ap.add_argument("--max-takes", type=int, default=0)
    ap.add_argument("--shards", dest="relink_to")
    a = ap.parse_args(argv)
    if a.mode == "relink":
        n = 0
        for fn in sorted(os.listdir(a.shards)):
            p = os.path.join(a.shards, fn)
            if os.path.islink(p):
                os.remove(p)
                os.symlink(os.path.join(os.path.abspath(a.relink_to), fn), p)
                n += 1
                if not os.path.exists(p):
                    raise SystemExit(f"{fn}: not found in {a.relink_to}")
        print(f"{n} links now point into {a.relink_to}")
        return 0
    idx = load(a.shards)
    size = idx["size"]
    takes = idx["takes"][:a.max_takes] if a.max_takes else idx["takes"]
    if a.mode == "compare":
        return compare(a.shards, a.out, a.every)
    npics = sum(len(range(0, t["frames"], a.every)) for t in takes)
    print(f"{a.shards}: {len(takes)} takes, size {size}, pictures every {a.every}: {npics}, twin bytes {npics * size * size} "
          f"({npics * size * size / 1e9:.2f} GB)")
    if a.mode == "plan":
        return 0
    if not (a.shots and a.archive):
        raise SystemExit("--shots and --archive are needed")
    if a.mode == "build":
        if not (a.out and a.rawview):
            raise SystemExit("--out and --rawview are needed")
        if os.path.abspath(a.out) == os.path.abspath(a.shards):
            raise SystemExit("--out must be a new folder")
        os.makedirs(a.out, exist_ok=True)
        os.makedirs(a.rawview, exist_ok=True)
    sessions = archive_takes(a.archive)
    good, bad, tot, ok_pics = [], [], 0, 0
    for n, t in enumerate(takes, 1):
        r = check_take(a.shards, size, t, a.every, a.shots, sessions)
        tot += r["n"]
        if not r["ok"]:
            bad.append((t["session"], t["take"], r["matched"], r["n"], r["why"]))
            print(f"[{n}/{len(takes)}] {t['session']} {t['take']}: LEFT OUT ({r['why']}; {r['matched']}/{r['n']} matched)", flush=True)
            continue
        ok_pics += r["n"]
        good.append((t, r))
        print(f"[{n}/{len(takes)}] {t['session']} {t['take']}: {r['n']} pictures exact, twin PSNR mean {r['mean_psnr']} min {r['min_psnr']}", flush=True)
        if a.mode == "build":
            base = os.path.splitext(t["file"])[0]
            np.save(os.path.join(a.out, base + ".npy"), r["pics"])
            with open(os.path.join(a.out, base + ".json"), "w") as f:
                json.dump(r["labels"], f)
            link = os.path.join(a.rawview, t["file"])
            for fn in (t["file"], t["labels_file"]):
                dst = os.path.join(a.rawview, fn)
                if not os.path.lexists(dst):
                    os.symlink(os.path.abspath(os.path.join(a.shards, fn)), dst)
    print(f"takes: {len(good)} usable, {len(bad)} left out; pictures: {ok_pics} of {tot} in usable takes")
    if a.mode == "build" and good:
        twin_takes = [dict(t, frames=r["n"], file=os.path.splitext(t["file"])[0] + ".npy",
                           labels_file=os.path.splitext(t["file"])[0] + ".json") for t, r in good]
        with open(os.path.join(a.out, "index.json"), "w") as f:
            json.dump(dict(size=size, npy=True, takes=twin_takes), f)
        with open(os.path.join(a.rawview, "index.json"), "w") as f:
            json.dump(dict(idx, takes=[t for t, _ in good]), f)
        with open(os.path.join(a.out, "left_out.json"), "w") as f:
            json.dump(bad, f, indent=1)
        print(f"wrote {a.out} (train --every 1) and {a.rawview} (train --every {a.every})")
    return 0 if good and not bad else (1 if bad else 2)


if __name__ == "__main__":
    sys.exit(main())
