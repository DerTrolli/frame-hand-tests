#!/usr/bin/env python3
"""Blind A/B check set for finger teachers: build a keyboard-only page from probe outputs (points.npz), score the answers.

Build:  python3 finger_picker.py build OUT_PAGE_DIR RUN_DIR [RUN_DIR ...] --n 150 --a wilor --b rtmpose
  samples crops stratified by (run, disagreement tier: low / mid / high), draws both candidates' skeletons on the crop in
  random A/B order (blinded), writes OUT/index.html, OUT/img/*.jpg, OUT/key.json (private, which side is which).
  Open OUT/index.html in a browser (file:// works). Keys: 1 = A better, 2 = B better, 3 = both good, 4 = both wrong,
  5 = no visible hand (skip), Backspace = undo. At the end the page downloads answers.json (also kept in localStorage).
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


def draw(crop, pts, col, scale=3):
    import cv2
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
    w = {k: (2 if k[1] == "high" else 1) for k in pool}
    tot = sum(w.values())
    picks = []
    for k, v in pool.items():
        n = min(len(v), max(1, round(a.n * w[k] / tot)))
        picks += [(k, x) for x in rng.sample(v, n)]
    rng.shuffle(picks)
    os.makedirs(os.path.join(a.out, "img"), exist_ok=True)
    key = []
    cache = {}
    for n, ((run, t), (i, d)) in enumerate(picks):
        rd = next(r for r in a.runs if os.path.basename(r.rstrip("/")) == run)
        z = cache.setdefault(rd, np.load(os.path.join(rd, "points.npz")))
        swap = rng.random() < 0.5
        first, second = (a.b, a.a) if swap else (a.a, a.b)
        left = draw(z["crops"][i], z["pts_" + first][i], COL["a"])
        right = draw(z["crops"][i], z["pts_" + second][i], COL["b"])
        cv2.imwrite(os.path.join(a.out, "img", f"{n:03d}.jpg"), np.hstack([left, right]), [cv2.IMWRITE_JPEG_QUALITY, 88])
        key.append(dict(n=n, run=run, tier=t, dist=round(d, 4), A=first, B=second, track=str(z["tid"][i]), frame=int(z["frame"][i])))
    with open(os.path.join(a.out, "key.json"), "w") as f:
        json.dump(key, f, indent=1)
    with open(os.path.join(a.out, "index.html"), "w") as f:
        f.write(PAGE.replace("__N__", str(len(key))))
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
<style>body{background:#111;color:#ddd;font:16px sans-serif;text-align:center}img{max-width:96vw}b{color:#6c6}</style>
<h3>Which skeleton fits the real fingers better? <b>green = A</b> (left), <b style=color:#f90>orange = B</b> (right)</h3>
<div>1 = A better &nbsp; 2 = B better &nbsp; 3 = both good &nbsp; 4 = both wrong &nbsp; 5 = no visible hand &nbsp; Backspace = undo</div>
<p id=p></p><img id=im><script>
const N=__N__;let a=JSON.parse(localStorage.getItem('fa')||'{}'),i=0;
function nxt(){while(i<N&&a[i]!==undefined)i++;show()}
function show(){document.getElementById('p').textContent=i<N?(i+1)+' / '+N:'Done - answers.json was downloaded (also saved in this browser)';
if(i<N)document.getElementById('im').src='img/'+String(i).padStart(3,'0')+'.jpg';else{document.getElementById('im').removeAttribute('src');
const l=document.createElement('a');l.href=URL.createObjectURL(new Blob([JSON.stringify(a)]));l.download='answers.json';l.click();}}
onkeydown=e=>{if('12345'.includes(e.key)&&i<N){a[i]=e.key;localStorage.setItem('fa',JSON.stringify(a));i++;show()}
else if(e.key=='Backspace'&&i>0){i--;delete a[i];localStorage.setItem('fa',JSON.stringify(a));show()}};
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
    b.add_argument("--seed", type=int, default=1)
    s = sub.add_parser("score")
    s.add_argument("key")
    s.add_argument("answers")
    a = ap.parse_args(argv)
    build(a) if a.cmd == "build" else score(a)


if __name__ == "__main__":
    main()
