#!/usr/bin/env python3
"""READ-ONLY diagnosis (PC, needs torch): are the false boxes of different seeds the SAME boxes, or do they move?

    python3 false_box_agreement.py CACHE RUN_DIR [RUN_DIR ...] [--ckpt best.pt]
CACHE = the test-room cache (read only, never trained on), RUN_DIRs = finished runs of one recipe (e.g. r4_third_twin_ema_s1 s2 s3). Each model is scored at ITS OWN
checkpoint threshold (chosen on the check set). A false box = a detection whose centre is in no hand box and no ignore area (same rule as finder.score_frame). For every
false box the script counts how many of the models make a false box at the same place of the same picture (centres within one box width of each other). Prints:
false boxes per model, and how many false boxes are made by 1, 2, ... all models, overall and per session group. Reading: mostly 'by 1 model' = the boxes move with the seed
(variance: more data or averaging helps); mostly 'by all models' = one systematic thing (a lamp) that needs targeted data. Diagnosis only, no choice on the test room."""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "train"))


def false_dets(dets, pos, ign):
    import finder
    out = []
    for d in dets:
        cx, cy = (d[0] + d[2]) / 2, (d[1] + d[3]) / 2
        if not any(finder.inside(cx, cy, b) for b in list(ign) + [p[:4] for p in pos]):
            out.append(d)
    return out


def agreement(per_model):
    """per_model: list (one per model) of lists of false boxes [x0,y0,x1,y1,...] of ONE picture -> list of (model index, number of models with a false box there)."""
    res = []
    for m, boxes in enumerate(per_model):
        for d in boxes:
            cx, cy, w = (d[0] + d[2]) / 2, (d[1] + d[3]) / 2, max(1e-6, d[2] - d[0])
            n = 1
            for o, other in enumerate(per_model):
                if o != m and any(abs((e[0] + e[2]) / 2 - cx) <= w and abs((e[1] + e[3]) / 2 - cy) <= w for e in other):
                    n += 1
            res.append((m, n))
    return res


def main(argv=None):
    import collections
    import torch
    import finder
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cache"); ap.add_argument("runs", nargs="+"); ap.add_argument("--ckpt", default="best.pt"); ap.add_argument("--device", default=None)
    a = ap.parse_args(argv)
    device = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
    size, items = finder.load_cache([a.cache], None, None, allow_benchmark=True)
    dets_by_model = []
    for run in a.runs:
        ck = torch.load(os.path.join(run, a.ckpt), map_location=device)
        model = finder.build_model(ck["width"]).to(device); model.load_state_dict(ck["model"])
        model.eval(); outs = []
        with torch.no_grad():
            for k in range(0, len(items), 64):
                x = torch.from_numpy(__import__("numpy").stack([it["img"] for it in items[k:k + 64]])).float().div(255)[:, None].to(device)
                outs.append(model(x).float().cpu())
        dets_by_model.append(finder.decode(torch.cat(outs), ck["thr"]))
        print(f"{run}: threshold {ck['thr']}")
    tot, per_group, per_model = collections.Counter(), collections.defaultdict(collections.Counter), collections.Counter()
    for i, it in enumerate(items):
        fm = [false_dets(dm[i], it["pos"], it["ign"]) for dm in dets_by_model]
        for m, n in agreement(fm):
            per_model[m] += 1; tot[n] += 1; per_group[it["session"].split("_", 2)[-1]][n] += 1
    print("false boxes per model: " + ", ".join(f"{a.runs[m]} {per_model[m]}" for m in range(len(a.runs))))
    print("false boxes counted once per model, by how many models make a false box at that place: " + ", ".join(f"{n} model(s): {tot[n]}" for n in sorted(tot)))
    for g, c in sorted(per_group.items(), key=lambda kv: -sum(kv[1].values()))[:12]:
        print(f"  {g}: " + ", ".join(f"{n}: {c[n]}" for n in sorted(c)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
