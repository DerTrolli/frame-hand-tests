#!/usr/bin/env python3
"""READ-ONLY step 0 of the light-augmentation night (docs/STABILITY-TEST.md): how many training pictures already contain a saturated blob?

    python3 light_share.py CACHE [CACHE ...] [--max-pictures 20000]
CACHE = shard folders of the compressed set (finder.py load_cache). A blob = a connected group of pixels >= 250 grey with area >= 0.2% of the picture. It counts as a
NEGATIVE blob only if it does not overlap a hand box (pos) and does not overlap an ignore area (ign); a blob on a hand or inside an ignore area teaches nothing about lights.
LIMIT set before any number was seen: if 15% or more of the training pictures already hold a negative blob, the premise (the model never sees overexposed lights as 'not a hand')
is weak and the night is skipped. Training pictures only (the check split is left out); the test room is never read."""
import argparse
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "train"))
import finder  # noqa: E402

LIMIT = 0.15
MIN_AREA = 0.002
THRESH = 250


def blobs(img):
    n, lab, stats, _ = cv2.connectedComponentsWithStats((img >= THRESH).astype(np.uint8), connectivity=8)
    size = img.shape[0]
    return [(x / size, y / size, (x + w) / size, (y + h) / size) for x, y, w, h, a in stats[1:] if a >= MIN_AREA * size * size]


def overlaps(b, boxes):
    return any(b[0] < c[2] and c[0] < b[2] and b[1] < c[3] and c[1] < b[3] for c in boxes)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cache", nargs="+"); ap.add_argument("--max-pictures", type=int, default=20000)
    a = ap.parse_args(argv)
    _, items = finder.load_cache(a.cache)
    items = [it for it in items if not it["val"]]
    step = max(1, len(items) // a.max_pictures)
    items = items[::step]
    any_blob = neg_blob = on_hand = in_ign = 0
    for it in items:
        bl = blobs(np.asarray(it["img"]))
        if bl:
            any_blob += 1
        neg = [b for b in bl if not overlaps(b, [p[:4] for p in it["pos"]]) and not overlaps(b, it["ign"])]
        neg_blob += bool(neg)
        on_hand += any(overlaps(b, [p[:4] for p in it["pos"]]) for b in bl)
        in_ign += any(overlaps(b, it["ign"]) and not overlaps(b, [p[:4] for p in it["pos"]]) for b in bl)
    n = max(1, len(items))
    print(f"{len(items)} training pictures looked at (every {step}th): with any saturated blob {any_blob} ({any_blob / n:.1%}); blob on a hand {on_hand}; "
          f"blob in an ignore area {in_ign}; NEGATIVE blob (outside hand and ignore boxes) {neg_blob} ({neg_blob / n:.1%})")
    share = neg_blob / n
    print(f"limit {LIMIT:.0%}: " + ("SKIP THE NIGHT (lights are already common negatives)" if share >= LIMIT else "premise not refuted, the night is worth running"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
