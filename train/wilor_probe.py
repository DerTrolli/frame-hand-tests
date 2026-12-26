#!/usr/bin/env python3
"""WiLoR as finger teacher candidate, same crops and metrics as finger_probe.py. PC GPU only; run from inside the WiLoR checkout
(~/finger/WiLoR) with its venv. MANO and the weights are NOT part of this repo.

WiLoR is given our hand box and the hand side (from the label; unknown side -> both flips are tried and the one closer to RTMPose is kept (NOT independent: agreement is optimistic for those
crops, counted in the metrics; in production the side comes from our finder's side head or the label)).
The 21 joints (pred_keypoints_3d) are projected with the predicted camera exactly as the repo demo projects the mesh, then mapped
into the 256 px crop frame of finger_probe so metrics()/sheet() compare all candidates.

    cd ~/finger/WiLoR && ~/finger/w/bin/python /path/train/wilor_probe.py <hand-shots> <boxes> --session S --takes t1 t2 \
        --out ~/finger/wilor-A --rtmpose model.onnx --frames 40 [--fast] [--rescale 2.0] [--clahe]
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finger_probe as fp


def load_models():
    """Only WiLoR's own load_wilor: the checkpoint's pickle holds plain tensors, so torch's default weights_only=True loads it
    (checked with pickletools on the PC). The YOLO detector is NOT used: its file is a whole pickled class and cannot be loaded safely."""
    from wilor.models import load_wilor
    return load_wilor(checkpoint_path="./pretrained_models/wilor_final.ckpt", cfg_path="./pretrained_models/model_config.yaml")


class WiLoR:
    name = "wilor"

    def __init__(self, fast=False, rescale=2.0, clahe=False, device=None):
        import torch
        self.torch, self.rescale, self.clahe, self.rot180 = torch, rescale, clahe, False
        self.model, self.cfg = load_models()
        self.dev = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.fp16 = fast
        if fast:
            self.model = self.model.half()
        self.model = self.model.to(self.dev).eval()

    def joints(self, img, box, right):
        """21 joints in picture pixels for one box and side flag (1 right, 0 left)."""
        import cv2
        from wilor.datasets.vitdet_dataset import ViTDetDataset
        from wilor.utils import recursive_to
        from wilor.utils.renderer import cam_crop_to_full
        torch = self.torch
        g = img
        if self.clahe:
            g = cv2.createCLAHE(2.0, (8, 8)).apply(g)
        bgr = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        ds = ViTDetDataset(self.cfg, bgr, np.array([box], np.float32), np.array([float(right)]), rescale_factor=self.rescale, fp16=self.fp16)
        batch = recursive_to(next(iter(torch.utils.data.DataLoader(ds, batch_size=1))), self.dev)
        with torch.no_grad():
            out = self.model(batch)
        mult = 2 * batch["right"] - 1
        cam = out["pred_cam"].clone()
        cam[:, 1] = mult * cam[:, 1]
        img_size = batch["img_size"].float()
        focal = self.cfg.EXTRA.FOCAL_LENGTH / self.cfg.MODEL.IMAGE_SIZE * img_size.max()
        cam_t = cam_crop_to_full(cam, batch["box_center"].float(), batch["box_size"].float(), img_size, focal).detach().cpu().numpy()[0]
        j = out["pred_keypoints_3d"][0].float().detach().cpu().numpy()
        j[:, 0] = (2 * float(right) - 1) * j[:, 0]
        p = (j + cam_t)
        p = p / p[:, 2:3]
        res = img_size[0].cpu().numpy()
        return np.stack([p[:, 0] * float(focal) + res[0] / 2.0, p[:, 1] * float(focal) + res[1] / 2.0], 1)

    def __call__(self, crop, geom, ref=None):
        sides = {"right": [1], "left": [0]}.get(geom["side"], [1, 0])  # no side in the label: try both flips
        if self.rot180:  # turn the whole picture and the box; the label's side stays (the hand is the same hand, seen upright)
            img = geom["img"][::-1, ::-1]
            h, w = img.shape
            b = geom["box"]
            box = [w - b[2], h - b[3], w - b[0], h - b[1]]
        best = None
        for r in sides:
            pts = self.joints(geom["img"] if not self.rot180 else img, geom["box"] if not self.rot180 else box, r)
            if self.rot180:
                pts = np.array([w - 1, h - 1], np.float32) - pts
            pts = (pts - np.array([geom["x0"], geom["y0"]])) / geom["s"] * fp.CROP
            d = 0.0 if ref is None else float(np.mean(np.linalg.norm(pts - ref, axis=1)))
            if best is None or d < best[0]:
                best = (d, pts, r)
        return best[1], 1.0, best[2], len(sides) > 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("boxes")
    ap.add_argument("--session", required=True)
    ap.add_argument("--takes", nargs="*", help="default: every take of the session that has a box file")
    ap.add_argument("--out", required=True)
    ap.add_argument("--rtmpose")
    ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--rescale", type=float, default=2.0)
    ap.add_argument("--clahe", action="store_true")
    ap.add_argument("--rot180", action="store_true", help="feed the models the picture turned 180 degrees (points are turned back)")
    ap.add_argument("--device", help="cuda or cpu (default: cuda if available)")
    a = ap.parse_args(argv)
    items = fp.collect(a.root, a.boxes, a.session, a.takes or fp.all_takes(a.boxes, a.session), a.frames, geom=True)
    rtm = fp.RTMPose(a.rtmpose) if a.rtmpose else None
    if rtm and a.rot180:
        rtm = fp.Rot180(rtm)
    w = WiLoR(a.fast, a.rescale, a.clahe, a.device)
    w.rot180 = a.rot180
    import time
    t0 = time.time()
    per = {"wilor": [], **({"rtmpose": []} if rtm else {})}
    unk = 0
    for tid, fr, crop, geom in items:
        ref = None
        if rtm:
            ref, sc = rtm(crop)
            per["rtmpose"].append((tid, fr, ref, sc))
        pts, sc, r, both = w(crop, geom, ref)
        unk += both
        per["wilor"].append((tid, fr, pts, sc))
    secs = time.time() - t0
    m = fp.metrics(per)
    m["timing"] = dict(device=str(w.dev), fp16=bool(a.fast), crops=len(items), seconds=round(secs, 1), crops_per_s=round(len(items) / max(secs, 1e-9), 2),
                       gpu_peak_mb=round(w.torch.cuda.max_memory_allocated() / 2**20) if w.dev.type == "cuda" else None)
    m["side_unknown_tried_both_flips"] = unk
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "metrics.json"), "w") as f:
        json.dump(m, f, indent=1)
    fp.save_points(per, [c for _, _, c, _ in items], os.path.join(a.out, "points.npz"))
    fp.sheet([c for _, _, c, _ in items][:48], {k: v[:48] for k, v in per.items()}, os.path.join(a.out, "sheet.jpg"))
    print(json.dumps(m, indent=1))


if __name__ == "__main__":
    main()
