#!/usr/bin/env python3
"""Pictures for a camera-window preview from a recorded session (PC; Dec 18). For each TAKE:SECONDS it writes the
four cameras' frames at that moment, downscaled exactly as the recorder does for the live window
(OUT/<take>_<seconds>/inset_<camera>.pgm), plus a full-size raw frame of each camera as PNG for a look, and copies
the session's xrservice.json (private: it holds the headset serial; the folder must stay out of git).

  python3 preview_export.py SESSION OUT both_hang:4.0 both_overhead:20.0 stand_palms_1:19.3
"""
import json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import findcheck  # noqa: E402
import replay_check  # noqa: E402
from canvas import Canvas, Image  # noqa: E402


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 3:
        print(__doc__)
        return 2
    sdir, out = argv[0], argv[1]
    man = json.load(open(os.path.join(sdir, "manifest.json")))
    roles = {n: c.get("role", "") for n, c in (man.get("cameras") or {}).items()}
    for spec in argv[2:]:
        take, t = spec.rsplit(":", 1)
        t = float(t)
        rows, read = replay_check.frames(os.path.join(sdir, take))
        d = os.path.join(out, f"{take}_{t:.1f}")
        os.makedirs(d, exist_ok=True)
        shutil.copy(os.path.join(sdir, "xrservice.json"), os.path.join(d, "xrservice.json"))
        for node, rr in rows.items():
            cam = roles.get(node) or f"node{node}"
            got = replay_check.brightest_near(rr, t, read, node)
            if not got:
                continue
            _, ts, w, h, img = got
            findcheck.write_pgm(os.path.join(d, f"inset_{cam}.pgm"), *findcheck.downscale(w, h, img))
            cv = Canvas(w // 2, h // 2, (0, 0, 0))
            cv.image(Image.from_gray(w, h, img, w // 2, h // 2), 0, 0)
            cv.png(os.path.join(d, f"raw_{cam}.png"), level=6)
        print(d, sorted(os.listdir(d)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
