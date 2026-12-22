#!/usr/bin/env python3
"""Which teacher can mark the hands in Frame pictures? Run on the PC (GPU), reads recordings, changes nothing.

Takes a few frames from many takes and draws on each what the candidates say:

    green   Grounding DINO, asked for "a hand."            (boxes, score)
    yellow  OWLv2, asked for "a photo of a human hand"      (boxes, score)
    white   outline of what changed against the session's no-hands shot (no model: hand plus arm, exact but only
            valid while the head kept still)

Output: <out>/sheet_NN.jpg (8 pictures per sheet) and probe.json with every box, for a person or Claude to judge.

    python3 teacher_probe.py /var/home/trolli/hand-shots --out /var/home/trolli/hand-probe
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autolabel as al

GD = "IDEA-Research/grounding-dino-base"
OWL = "google/owlv2-base-patch16-ensemble"


def changed_mask(img, ref):
    """Pixels that differ from the no-hands picture by more than max(14, 30% of it), cleaned of specks."""
    import cv2
    a, b = cv2.GaussianBlur(img, (9, 9), 0).astype(np.int16), cv2.GaussianBlur(ref, (9, 9), 0).astype(np.int16)
    m = (np.abs(a - b) > np.maximum(14, 0.3 * b)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((7, 7), np.uint8))
    return cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))


def blobs(mask, min_frac=0.003):
    """Outer contours of the changed areas that cover at least min_frac of the picture, largest first."""
    import cv2
    cs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    need = min_frac * mask.size
    return sorted([c for c in cs if cv2.contourArea(c) >= need], key=cv2.contourArea, reverse=True)


def ref_picture(sdir, node):
    """Median of a few bright frames of the session's no-hands take for this camera, or None."""
    tdir = os.path.join(sdir, "ref")
    if not os.path.isfile(os.path.join(tdir, "frames.csv")):
        return None
    rows = al.read_index(tdir).get(node)
    if not rows:
        return None
    clip = al.Clip(tdir, node)
    try:
        fr = al.pick_frames(rows, clip, max(1, len(rows) // 7))
    finally:
        clip.close()
    return np.median(np.stack([im for _, im in fr]), axis=0).astype(np.uint8) if fr else None


class Detector:
    def __init__(self, name, device, fp16=False):
        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        self.torch, self.name, self.device = torch, name, device
        self.proc = AutoProcessor.from_pretrained(name)
        kw = {"torch_dtype": torch.float16} if fp16 and device != "cpu" else {}
        self.fp16 = bool(kw)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(name, **kw).to(device).eval()

    def boxes(self, img, thr):
        from PIL import Image
        rgb = Image.fromarray(np.stack([img] * 3, -1))
        size = [(img.shape[0], img.shape[1])]
        with self.torch.no_grad():
            if "owl" in self.name:
                inp = self.proc(text=[["a photo of a human hand"]], images=rgb, return_tensors="pt").to(self.device)
                if self.fp16:
                    inp["pixel_values"] = inp["pixel_values"].half()
                r = self.proc.post_process_grounded_object_detection(self.model(**inp), threshold=thr, target_sizes=size)[0]
            else:
                inp = self.proc(images=rgb, text="a hand.", return_tensors="pt").to(self.device)
                r = self.proc.post_process_grounded_object_detection(
                    self.model(**inp), inp.input_ids, threshold=thr, text_threshold=0.25, target_sizes=size)[0]
        return [[round(v, 1) for v in b] + [round(s, 3)] for b, s in zip(r["boxes"].tolist(), r["scores"].tolist())]


    def boxes_many(self, imgs, thr):
        """The same boxes as boxes() for a list of pictures of one size, in one model call (OWL only; others one by one). Same results up to
        numeric noise; compare with compare_labels.py before relying on it."""
        if "owl" not in self.name or len(imgs) == 1:
            return [self.boxes(i, thr) for i in imgs]
        from PIL import Image
        rgbs = [Image.fromarray(np.stack([i] * 3, -1)) for i in imgs]
        size = [(i.shape[0], i.shape[1]) for i in imgs]
        with self.torch.no_grad():
            inp = self.proc(text=[["a photo of a human hand"]] * len(imgs), images=rgbs, return_tensors="pt").to(self.device)
            if self.fp16:
                inp["pixel_values"] = inp["pixel_values"].half()
            res = self.proc.post_process_grounded_object_detection(self.model(**inp), threshold=thr, target_sizes=size)
        return [[[round(v, 1) for v in b] + [round(s, 3)] for b, s in zip(r["boxes"].tolist(), r["scores"].tolist())] for r in res]


def draw(img, found, contours, text, side=528):
    import cv2
    o = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    cv2.drawContours(o, contours, -1, (255, 255, 255), 2)
    for name, col in (("gd", (0, 255, 0)), ("owl", (0, 220, 255))):
        for x0, y0, x1, y1, s in found.get(name, []):
            cv2.rectangle(o, (int(x0), int(y0)), (int(x1), int(y1)), col, 3)
            cv2.putText(o, f"{name} {s:.2f}", (int(x0), max(20, int(y0) - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, col, 2)
    o = cv2.resize(o, (side, side))
    cv2.putText(o, text, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
    return o


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("root")
    ap.add_argument("--out", required=True)
    ap.add_argument("--models", nargs="*", default=["gd", "owl"], help="gd, owl; none = only the changed-area outline")
    ap.add_argument("--sessions", nargs="*")
    ap.add_argument("--every", type=int, default=2, help="use every n-th take of a session")
    ap.add_argument("--frames", type=int, default=1, help="frames per take and camera")
    ap.add_argument("--cameras", nargs="*", default=["slam"])
    ap.add_argument("--gd-thr", type=float, default=0.3)
    ap.add_argument("--owl-thr", type=float, default=0.15)
    ap.add_argument("--device", default=None)
    a = ap.parse_args(argv)
    import cv2
    os.makedirs(a.out, exist_ok=True)
    dets = {}
    if a.models and a.models != ["none"]:
        import torch
        dev = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
        for m in a.models:
            dets[m] = Detector(GD if m == "gd" else OWL, dev)
            print(f"loaded {m} on {dev}", flush=True)
    a.sessions, a.stride = a.sessions, 3
    jobs = al.jobs_of(a.root, a)
    by_session = {}
    for j in jobs:
        by_session.setdefault(j[0], []).append(j)
    pics, records, refs = [], [], {}
    for sdir, js in sorted(by_session.items()):
        for sdir, tdir, name, hands, cams, *_ in js[::a.every]:
            session = os.path.basename(sdir.rstrip("/"))
            for node, rows in sorted(al.read_index(tdir).items()):
                role = cams.get(node, {}).get("role", "") or f"node{node}"
                if a.cameras and not any(role.startswith(c) for c in a.cameras):
                    continue
                if (sdir, node) not in refs:
                    refs[(sdir, node)] = ref_picture(sdir, node)
                ref = refs[(sdir, node)]
                clip = al.Clip(tdir, node)
                try:
                    fr = al.pick_frames(rows, clip, max(1, len(rows) // (a.frames + 1)))
                finally:
                    clip.close()
                for i, im in fr[1:a.frames + 1] or fr[:1]:
                    found = {m: d.boxes(im, a.gd_thr if m == "gd" else a.owl_thr) for m, d in dets.items()}
                    cs = blobs(changed_mask(im, ref)) if ref is not None and ref.shape == im.shape and name != "ref" else []
                    pics.append(draw(im, found, cs, f"{session[9:]} {name} {role}"))
                    records.append(dict(session=session, take=name, hands=hands, role=role, frame=i, found=found,
                                        changed=[[int(v) for v in cv2.boundingRect(c)] for c in cs]))
            print(f"{session} {name}: done", flush=True)
    for n in range(0, len(pics), 8):
        chunk = pics[n:n + 8] + [np.zeros_like(pics[0])] * (-len(pics[n:n + 8]) % 4)
        sheet = np.vstack([np.hstack(chunk[k:k + 4]) for k in range(0, len(chunk), 4)])
        cv2.imwrite(os.path.join(a.out, f"sheet_{n // 8:02d}.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 80])
    with open(os.path.join(a.out, "probe.json"), "w") as f:
        json.dump(records, f)
    print(f"done: {len(pics)} pictures on {(len(pics) + 7) // 8} sheets in {a.out}")
    return 0 if pics else 1


if __name__ == "__main__":
    sys.exit(main())
