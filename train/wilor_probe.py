#!/usr/bin/env python3
"""WiLoR as finger teacher candidate, same crops and metrics as finger_probe.py. PC GPU only; run from inside the WiLoR checkout
(~/finger/WiLoR) with its venv. MANO and the weights are NOT part of this repo.

WiLoR is given our hand box and the hand side (from the label; unknown side -> WiLoR's own detector decides, only if it finds nothing both flips are tried and the one closer to RTMPose is kept (counted in the metrics)).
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
    """Checkpoints come from the official repo/Space (trusted); torch>=2.6 refuses their pickled classes by default, so torch.load
    is relaxed only while these two files load."""
    import torch
    real = torch.load
    torch.load = lambda *a, **k: real(*a, **{**k, "weights_only": False})
    try:
        from wilor.models import load_wilor
        from ultralytics import YOLO
        model, cfg = load_wilor(checkpoint_path="./pretrained_models/wilor_final.ckpt", cfg_path="./pretrained_models/model_config.yaml")
        det = YOLO("./pretrained_models/detector.pt")
    finally:
        torch.load = real
    return model, cfg, det


class WiLoR:
    name = "wilor"

    def __init__(self, fast=False, rescale=2.0, clahe=False):
        import torch
        self.torch, self.rescale, self.clahe = torch, rescale, clahe
        self.model, self.cfg, self.det = load_models()
        self.dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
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

    def detect_side(self, img, box, min_iou=0.3):
        """Side (1 right / 0 left) from WiLoR's own detector (class = is_right) for the detection that overlaps our box most; None if none."""
        import cv2
        r = self.det(cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), conf=0.2, verbose=False)[0]
        best = None
        for d in r.boxes.data.cpu().numpy():
            ix = max(0.0, min(box[2], d[2]) - max(box[0], d[0])) * max(0.0, min(box[3], d[3]) - max(box[1], d[1]))
            iou = ix / ((box[2] - box[0]) * (box[3] - box[1]) + (d[2] - d[0]) * (d[3] - d[1]) - ix + 1e-9)
            if iou >= min_iou and (best is None or iou > best[0]):
                best = (iou, int(d[5]))
        return None if best is None else best[1]

    def __call__(self, crop, geom, ref=None):
        sides = {"right": [1], "left": [0]}.get(geom["side"])
        if sides is None:  # label has no side: ask WiLoR's detector, else try both flips
            d = self.detect_side(geom["img"], geom["box"])
            sides = [d] if d is not None else [1, 0]
        best = None
        for r in sides:
            pts = self.joints(geom["img"], geom["box"], r)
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
    ap.add_argument("--takes", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--rtmpose")
    ap.add_argument("--frames", type=int, default=40)
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--rescale", type=float, default=2.0)
    ap.add_argument("--clahe", action="store_true")
    a = ap.parse_args(argv)
    items = fp.collect(a.root, a.boxes, a.session, a.takes, a.frames, geom=True)
    rtm = fp.RTMPose(a.rtmpose) if a.rtmpose else None
    w = WiLoR(a.fast, a.rescale, a.clahe)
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
    m = fp.metrics(per)
    m["side_unknown_tried_both_flips"] = unk
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "metrics.json"), "w") as f:
        json.dump(m, f, indent=1)
    fp.sheet([c for _, _, c, _ in items][:48], {k: v[:48] for k, v in per.items()}, os.path.join(a.out, "sheet.jpg"))
    print(json.dumps(m, indent=1))


if __name__ == "__main__":
    main()
