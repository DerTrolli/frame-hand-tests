#!/usr/bin/env python3
"""A/B: do the finger teachers (WiLoR, RTMPose) do better on straightened crops (rectify.py) than on today's raw fisheye crops?

Same crops, both ways. Metrics in PICTURE pixels, divided by the hand box size, split by how far the box is from the picture centre
(centre < 0.35, mid 0.35-0.6, edge > 0.6 of the centre-to-corner distance):
  agree_raw / agree_rect : mean point distance between WiLoR and RTMPose in that mode (lower = the two teachers agree more);
                           share_over5 = crops where they are more than 5% apart (the 'drop' tier of wilor_label.py)
  wilor_shift            : mean distance between WiLoR raw and WiLoR rect results (how much straightening changes the answer)
Also writes RUN/points.npz for finger_picker.py (A = wilor_raw, B = wilor_rect, both drawn on the raw crop) so a person can pick.

    cd ~/finger/WiLoR && PYTHONPATH=$PWD PYOPENGL_PLATFORM=egl python rectify_probe.py ROOT BOXES --session S --takes ... --out RUN --rtmpose m.onnx
Calibration: <ROOT>/<...>/<session>/xrservice.json (found next to the take). Never commit it or the pictures."""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finger_probe as fp
import rectify as rc

BINS = (("centre", 0.0, 0.35), ("mid", 0.35, 0.6), ("edge", 0.6, 9.0))


def compare_item(crop, g, cal, rtm, wilor):
    """One crop both ways. Returns dict with points in picture pixels (wilor_raw, rtm_raw, wilor_rect, rtm_rect), box size and edge distance."""
    s = g["s"] / fp.CROP
    px = lambda p: np.asarray(p, np.float64) * s + np.array([g["x0"], g["y0"]])
    ref, _ = rtm(crop)
    w_pts, _, side, _ = wilor(crop, g, ref)
    out = dict(wilor_raw=px(w_pts), rtm_raw=px(ref))
    bx = g["box"]
    out["box"] = max(bx[2] - bx[0], bx[3] - bx[1])
    out["edge"] = rc.edge_distance(cal["kb"], cal["width"], cal["height"], bx)
    r = rc.Rectified(g["img"], cal["kb"], bx)
    rp, _ = rtm(r.crop)
    out["rtm_rect"] = r.to_source(rp)
    wj = wilor.joints(r.crop, r.box(), side)
    out["wilor_rect"] = r.to_source(wj)
    out["side"] = side
    return out


def summarize(rows):
    res = {}
    for name, lo, hi in BINS + (("all", 0.0, 9.0),):
        sel = [r for r in rows if lo <= r["edge"] < hi]
        if not sel:
            continue
        nd = lambda a, b: np.array([np.mean(np.linalg.norm(r[a] - r[b], axis=1)) / r["box"] for r in sel])
        ar, ae, sh = nd("wilor_raw", "rtm_raw"), nd("wilor_rect", "rtm_rect"), nd("wilor_raw", "wilor_rect")
        res[name] = dict(n=len(sel), agree_raw=round(float(ar.mean()), 4), agree_rect=round(float(ae.mean()), 4),
                         share_over5_raw=round(float((ar > 0.05).mean()), 3), share_over5_rect=round(float((ae > 0.05).mean()), 3),
                         wilor_shift=round(float(sh.mean()), 4))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("boxes")
    ap.add_argument("--session", required=True)
    ap.add_argument("--takes", nargs="*")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rtmpose", required=True)
    ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--device")
    a = ap.parse_args(argv)
    import wilor_probe as wp
    rtm = fp.RTMPose(a.rtmpose)
    w = wp.WiLoR(device=a.device)
    items = fp.collect(a.root, a.boxes, a.session, a.takes or fp.all_takes(a.boxes, a.session), a.frames, geom=True)
    cals, rows, crops, npz = {}, [], [], dict(a=[], b=[], r=[], tid=[], fr=[])
    for tid, fr, crop, g in items:
        cp = os.path.join(os.path.dirname(g["tdir"]), "xrservice.json")
        if cp not in cals:
            cals[cp] = rc.load_kb(cp)
        cal = cals[cp].get(g["role"])
        if not cal:
            continue
        r = compare_item(crop, g, cal, rtm, w)
        rows.append(r)
        back = lambda p: ((p - np.array([g["x0"], g["y0"]])) / g["s"] * fp.CROP).astype(np.float32)
        crops.append(crop)
        npz["a"].append(back(r["wilor_raw"]))
        npz["b"].append(back(r["wilor_rect"]))
        npz["r"].append(back(r["rtm_raw"]))
        npz["tid"].append(tid)
        npz["fr"].append(fr)
    res = summarize(rows)
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "metrics.json"), "w") as f:
        json.dump(res, f, indent=1)
    np.savez_compressed(os.path.join(a.out, "points.npz"), crops=np.stack(crops), tid=np.array(npz["tid"]), frame=np.array(npz["fr"]),
                        pts_wilor_raw=np.stack(npz["a"]), pts_wilor_rect=np.stack(npz["b"]), pts_rtmpose=np.stack(npz["r"]))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
