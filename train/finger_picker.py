#!/usr/bin/env python3
"""Blind A/B check set for finger teachers: build a keyboard-only page from probe outputs (points.npz), score the answers.

Build:  python3 finger_picker.py build OUT_PAGE_DIR RUN_DIR [RUN_DIR ...] --n 150 --a wilor --b rtmpose
  samples crops stratified by (run, disagreement tier: low / mid / high), draws both candidates' skeletons on the crop in
  random A/B order (blinded), writes OUT/index.html, OUT/img/*.jpg, OUT/key.json (private, which side is which).
  Open OUT/index.html in a browser (file:// works). Pictures are turned 180 deg (fingers up). Buttons or keys: 1 = A closer, 2 = B closer,
  3 = both good, 4 = both wrong (fingers in wrong places), 5 = no visible hand, Backspace = undo; clicking an image picks it. At the end the page downloads answers.json (also kept in localStorage).
Score:  python3 finger_picker.py score OUT/key.json answers.json   -> win rates per run and tier.

The images show Trolli's room and hands: keep the page folder private, never commit it.
"""
import argparse
import json
import os
import random
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finger_probe as fp

COL = {"a": (0, 220, 0), "b": (0, 140, 255)}


def draw(crop, pts, col, scale=3, rot180=True):
    import cv2
    if rot180:  # most Frame hand crops have the fingers pointing down: show them upright (turn crop and points)
        crop = crop[::-1, ::-1]
        pts = None if pts is None else np.array([fp.CROP - 1, fp.CROP - 1], np.float32) - pts
    im = cv2.cvtColor(cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC), cv2.COLOR_GRAY2BGR)
    if pts is not None and not np.isnan(pts).any():
        for f in fp.FINGERS:
            chain = [0] + list(f)
            for a, b in zip(chain, chain[1:]):
                cv2.line(im, tuple(int(v * scale) for v in pts[a]), tuple(int(v * scale) for v in pts[b]), col, 2)
        for q in pts[[4, 8, 12, 16, 20]]:
            cv2.circle(im, (int(q[0] * scale), int(q[1] * scale)), 4, col, -1)
    return im


def tier(d, lo=0.02, hi=0.05):
    return "low" if d < lo else ("mid" if d < hi else "high")


def build(a):
    import cv2
    rng = random.Random(a.seed)
    pool = {}
    for rd in a.runs:
        z = np.load(os.path.join(rd, "points.npz"))
        pa, pb = z["pts_" + a.a], z["pts_" + a.b]
        for i in range(len(z["crops"])):
            if np.isnan(pa[i]).any() or np.isnan(pb[i]).any():
                continue
            d = float(np.mean(np.linalg.norm(pa[i] - pb[i], axis=1)) / fp.CROP)
            pool.setdefault((os.path.basename(rd.rstrip("/")), tier(d)), []).append((i, d))
    # equal share per stratum, high-disagreement strata get double weight (that is where the teacher decision lies)
    W = dict(zip(("low", "mid", "high"), (float(x) for x in a.weights.split(","))))
    w = {k: W[k[1]] for k in pool}
    tot = sum(w.values()) or 1
    picks = []
    for k, v in pool.items():
        n = min(len(v), round(a.n * w[k] / tot))
        if n <= 0:
            continue
        picks += [(k, x) for x in rng.sample(v, n)]
    rng.shuffle(picks)
    os.makedirs(os.path.join(a.out, "img"), exist_ok=True)
    key = []
    cache = {}
    import re
    batch = re.sub(r"[^A-Za-z0-9_-]", "_", os.path.basename(os.path.abspath(a.out)))  # own storage key + file name per batch
    for n, ((run, t), (i, d)) in enumerate(picks):
        rd = next(r for r in a.runs if os.path.basename(r.rstrip("/")) == run)
        z = cache.setdefault(rd, np.load(os.path.join(rd, "points.npz")))
        swap = rng.random() < 0.5
        first, second = (a.b, a.a) if swap else (a.a, a.b)
        left = draw(z["crops"][i], z["pts_" + first][i], COL["a"], rot180=not a.no_rot)
        right = draw(z["crops"][i], z["pts_" + second][i], COL["b"], rot180=not a.no_rot)
        cv2.imwrite(os.path.join(a.out, "img", f"{n:03d}_a.jpg"), left, [cv2.IMWRITE_JPEG_QUALITY, 88])
        cv2.imwrite(os.path.join(a.out, "img", f"{n:03d}_b.jpg"), right, [cv2.IMWRITE_JPEG_QUALITY, 88])
        key.append(dict(n=n, run=run, tier=t, dist=round(d, 4), A=first, B=second, track=str(z["tid"][i]), frame=int(z["frame"][i])))
    with open(os.path.join(a.out, "key.json"), "w") as f:
        json.dump(key, f, indent=1)
    with open(os.path.join(a.out, "index.html"), "w") as f:
        f.write(PAGE.replace("__N__", str(len(key))).replace("__BATCH__", batch))
    print(f"{len(key)} items -> {a.out}/index.html")


def score(a):
    key = {k["n"]: k for k in json.load(open(a.key))}
    ans = json.load(open(a.answers))
    names = {"1": "A", "2": "B", "3": "both_good", "4": "both_wrong", "5": "skip"}
    res = {}
    for n, v in ans.items():
        k = key[int(n)]
        o = names[v]
        winner = k[o] if o in ("A", "B") else o
        for g in ((k["run"], "all"), (k["run"], k["tier"]), ("ALL", "all"), ("ALL", k["tier"])):
            res.setdefault(g, {}).setdefault(winner, 0)
            res[g][winner] += 1
    for g in sorted(res):
        tot = sum(res[g].values())
        print(g, tot, {k: f"{100 * v / tot:.0f}%" for k, v in sorted(res[g].items())})


PAGE = """<!doctype html><meta charset=utf-8><title>Finger check</title>
<style>body{background:#111;color:#ddd;font:16px sans-serif;text-align:center;margin:8px}
.im{display:flex;justify-content:center;gap:0}.im div{position:relative;cursor:pointer}.im img{max-height:60vh;max-width:48vw;display:block}
.im div:hover{outline:3px solid #fff}.tag{position:absolute;top:6px;left:8px;font:bold 22px sans-serif}
.btns{margin:12px}button{font-size:22px;padding:10px 20px;margin:4px;border-radius:8px;border:0;cursor:pointer;color:#fff}
#a{background:#2a7}#b{background:#d70}#g{background:#375}#w{background:#933}#n{background:#555}#u{background:#333}
small{color:#999}</style>
<div id=p></div>
<div class=im><div onclick="ans('1')"><span class=tag style=color:#2d6>A</span><img id=l></div>
<div onclick="ans('2')"><span class=tag style=color:#f90>B</span><img id=r></div></div>
<div class=btns><button id=a onclick="ans('1')">A closer (1)</button><button id=b onclick="ans('2')">B closer (2)</button>
<button id=g onclick="ans('3')"><svg width=22 height=22 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=3 stroke-linecap=round stroke-linejoin=round style="vertical-align:-4px"><path d="M4 13l5 5L20 6"/></svg> both good (3)</button><button id=w onclick="ans('4')"><svg width=22 height=22 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=3 stroke-linecap=round stroke-linejoin=round style="vertical-align:-4px"><path d="M5 5l14 14M19 5L5 19"/></svg> both wrong (4)</button>
<button id=n onclick="ans('5')"><svg width=22 height=22 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=3 stroke-linecap=round stroke-linejoin=round style="vertical-align:-4px"><path d="M7 11V5a1.5 1.5 0 013 0v5M10 10V3.5a1.5 1.5 0 013 0V10M13 10V5a1.5 1.5 0 013 0v6M16 11V8a1.5 1.5 0 013 0v6c0 4-3 7-7 7s-6-3-7-6l-1-3a1.5 1.5 0 013-1l1 1.5"/><path d="M3 3l18 18"/></svg> no hand (5)</button><button id=u onclick="undo()"><svg width=22 height=22 viewBox="0 0 24 24" fill=none stroke=currentColor stroke-width=3 stroke-linecap=round stroke-linejoin=round style="vertical-align:-4px"><path d="M9 14L4 9l5-5M4 9h10a6 6 0 010 12h-3"/></svg> undo (Backspace)</button></div>
<small>Click an image or press a key. "Closer" = nearer the real hand shape (not necessarily perfect). Both wrong = fingers clearly in the wrong places.</small>
<script>
const N=__N__,KEY='fa_'+'__BATCH__';let a=JSON.parse(localStorage.getItem(KEY)||'{}'),i=0;
function nxt(){while(i<N&&a[i]!==undefined)i++;show()}
function show(){document.getElementById('p').textContent=i<N?(i+1)+' / '+N:'Done - answers___BATCH__.json was downloaded (also saved in this browser)';
if(i<N){const f=String(i).padStart(3,'0');document.getElementById('l').src='img/'+f+'_a.jpg';document.getElementById('r').src='img/'+f+'_b.jpg';}
else{const l=document.createElement('a');l.href=URL.createObjectURL(new Blob([JSON.stringify(a)]));l.download='answers___BATCH__.json';l.click();}}
function ans(k){if(i<N){a[i]=k;localStorage.setItem(KEY,JSON.stringify(a));i++;show()}}
function undo(){if(i>0){i--;delete a[i];localStorage.setItem(KEY,JSON.stringify(a));show()}}
onkeydown=e=>{if('12345'.includes(e.key))ans(e.key);else if(e.key=='Backspace')undo()};
nxt();</script>"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("out")
    b.add_argument("runs", nargs="+")
    b.add_argument("--n", type=int, default=150)
    b.add_argument("--a", default="wilor")
    b.add_argument("--b", default="rtmpose")
    b.add_argument("--weights", default="1,1,2", help="share of low,mid,high disagreement items (default 1,1,2; use 0,1,1 to rate only the contested ones)")
    b.add_argument("--seed", type=int, default=1)
    b.add_argument("--no-rot", action="store_true", help="do not turn the pictures 180 degrees")
    s = sub.add_parser("score")
    s.add_argument("key")
    s.add_argument("answers")
    a = ap.parse_args(argv)
    build(a) if a.cmd == "build" else score(a)


if __name__ == "__main__":
    main()
