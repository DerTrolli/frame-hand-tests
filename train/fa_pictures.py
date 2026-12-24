"""Writes the pictures on which a finished run finds a hand where the labels have none (false alarms), with its boxes drawn.
usage: python fa_pictures.py RUN_DIR CACHE [CACHE ...] --sessions _p2_ --out DIR [--max 40]"""
import argparse, os, sys
import numpy as np
import finder as fd


def main():
    p = argparse.ArgumentParser()
    p.add_argument("run"); p.add_argument("cache", nargs="+")
    p.add_argument("--sessions", nargs="*"); p.add_argument("--out", required=True)
    p.add_argument("--max", type=int, default=40); p.add_argument("--val-only", action="store_true"); p.add_argument("--device", default=None)
    a = p.parse_args()
    import cv2, torch
    dev = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
    ck = torch.load(os.path.join(a.run, "best.pt"), map_location=dev)
    size, items = fd.load_cache(a.cache, a.sessions, None)
    if a.val_only:
        items = [it for it in items if it["val"]]
    items = [it for it in items if not it["pos"]]                 # pictures with no labelled hand
    model = fd.build_model(ck["width"]).to(dev); model.load_state_dict(ck["model"]); model.eval()
    os.makedirs(a.out, exist_ok=True)
    n = 0
    with torch.no_grad():
        for k in range(0, len(items), 64):
            chunk = items[k:k + 64]
            x = torch.from_numpy(np.stack([it["img"] for it in chunk])).float().div(255)[:, None].to(dev)
            out = model(x).float().cpu()
            for it, d in zip(chunk, fd.decode(out, ck["thr"])):
                if not d:
                    continue
                o = cv2.cvtColor(cv2.resize(it["img"], (384, 384)), cv2.COLOR_GRAY2BGR)
                for b in d:
                    cv2.rectangle(o, tuple(int(v * 384) for v in b[:2]), tuple(int(v * 384) for v in b[2:4]), (0, 0, 255), 2)
                name = f"{it['session']}__{it['take']}__{it['role']}_{it['frame']}.png".replace("/", "_")
                cv2.imwrite(os.path.join(a.out, name), o)
                n += 1
                if n >= a.max:
                    print(f"{n} alarm pictures in {a.out}"); return 0
    print(f"{n} alarm pictures in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
