#!/usr/bin/env python3
"""Relabel pilot verdict: new owl_label boxes (made on the compressed archive) against the current boxes, per class, with limits fixed beforehand.

    python3 pilot_eval.py CURRENT_BOXES NEW_BOXES [--class NAME=REGEX ...]

Uses train/compare_labels.py (frames both runs analysed and both labelled; a box matches at IoU >= 0.7). Per take and camera row: agree = matched boxes / boxes.
Class limits (docs/RELABEL-ON-ARCHIVE.md, set before any result): mean agree >= 0.90 AND mean |all-hands share difference| <= 0.05 over the rows of the class
that have common labelled frames. A class with no row is reported as NO DATA, not as a pass. Also prints seconds per frame from the new summary.json."""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "train"))
import compare_labels as cl  # noqa: E402

CLASSES = {"fast": r"g17|fast", "crossed": r"cross", "lap": r"lap"}
MIN_AGREE, MAX_DALL = 0.90, 0.05


def main(argv):
    args = [a for a in argv if not a.startswith("--class")]
    cur, new = args[0], args[1]
    classes = dict(CLASSES)
    for a in argv:
        if a.startswith("--class="):
            k, v = a[len("--class="):].split("=", 1)
            classes[k] = v
    rows = cl.compare(cl.load(cur, None), cl.load(new, None))
    ok_all = True
    for name, rx in classes.items():
        rs = [r for r in rows if re.search(rx, r["key"][0] + "/" + r["key"][1]) and r["both"] > 0 and r["agree"] == r["agree"]]
        if not rs:
            print(f"{name}: NO DATA (no take with common labelled frames)")
            ok_all = False
            continue
        agree = sum(r["agree"] for r in rs) / len(rs)
        dall = sum(abs(r["all_a"] - r["all_b"]) for r in rs) / len(rs)
        good = agree >= MIN_AGREE and dall <= MAX_DALL
        ok_all &= good
        print(f"{name}: {len(rs)} take-camera rows, mean agree {agree:.3f} (limit >= {MIN_AGREE}), mean |all-hands share diff| {dall:.3f} (limit <= {MAX_DALL}) -> {'PASS' if good else 'FAIL'}")
        for r in rs:
            print(f"    {r['key'][0]} {r['key'][1]} {r['key'][2]}: common {r['common']}, both {r['both']}, agree {r['agree']:.3f}, all-hands share {r['all_a']:.2f} vs {r['all_b']:.2f}")
    try:
        sm = json.load(open(os.path.join(new, "summary.json")))
        fr = sum(st["frames"] for r in sm for st in r["cameras"].values())
        sec = sum(r.get("seconds", 0) for r in sm)
        print(f"new labelling: {len(sm)} takes, {fr} analysed frames, {sec:.0f} s summed -> {sec / fr:.3f} s per frame" if fr and sec else "new labelling: no timing in summary.json")
    except (OSError, ValueError, KeyError):
        print("new labelling: summary.json not readable")
    print("PILOT " + ("PASS" if ok_all else "NOT PASSED"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
