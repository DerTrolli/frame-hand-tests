#!/usr/bin/env python3
"""Does each test-set take match what the script asked for? (Trolli, Dec 20: a pinch while the hand should be open, hands
left in the lap during "behind your back".) A test set must not hold mislabelled takes.

    take_check.py sheets SHOTS --sessions TEXT [TEXT ..] --out DIR [--tiles 16]
        One picture per take: the take's script text on top, then tiles of the left and right lower camera spread evenly over
        the take. DIR/takes.json lists session, take, instruction, expected hands. Pictures show a person and a room: project
        files only, never git.
    take_check.py apply VERDICTS.json --out takecheck.json
        VERDICTS.json = [{"session":..., "take":..., "verdict": "match"|"partial"|"mismatch", "note": "..."}] from the reader.
        Writes takecheck.json {session: {take: {verdict, note}}}. Raw recordings are never touched or deleted.
    finder.py eval ... --takecheck takecheck.json   skips takes judged mismatch (and partial, unless --keep-partial).

READER PROMPT (Sonnet, about 30 pictures per reader): "Each picture is one take of a hand-tracking test recording: the line at
the top is what the person was asked to do, the tiles are both lower cameras over time. Judge whether the hands did what the
line says: right hand/left hand, palm/back, hands behind the back (= out of view, not in the lap), open hand or fist/pinch.
Answer one line per picture: <file> | match / partial / mismatch | what differs and in which tiles. Partial = right for part
of the take. Unsure = say so, do not guess; hands out of view on purpose are fine."""
import argparse
import json
import os
import sys

VERDICTS = ("match", "partial", "mismatch")


def sheets(a):
    import cv2
    import numpy as np
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import autolabel as al
    os.makedirs(a.out, exist_ok=True)
    listing = []
    for s in sorted(os.listdir(a.shots)):
        if not any(t in s for t in a.sessions) or not os.path.isfile(os.path.join(a.shots, s, "manifest.json")):
            continue
        with open(os.path.join(a.shots, s, "manifest.json")) as f:
            man = json.load(f)
        roles = {str(k): v.get("role", "") for k, v in man.get("cameras", {}).items()}
        for p in man.get("poses", []):
            take = p["id"]
            if a.takes and not any(t in take for t in a.takes):
                continue
            tdir = os.path.join(a.shots, s, take)
            if not os.path.isfile(os.path.join(tdir, "frames.csv")):
                continue
            idx = al.read_index(tdir)
            rows = []
            for node in sorted(idx):
                if not roles.get(node, "").startswith("slam"):
                    continue
                n = len(idx[node])
                picks = sorted({int(i * (n - 1) / max(1, a.tiles - 1)) for i in range(a.tiles)})
                clip, tiles = al.Clip(tdir, node), []
                try:
                    for k in picks:
                        _, _, w, h, off = idx[node][k]
                        im = clip.frame(w, h, off)
                        if im is not None:
                            t = cv2.cvtColor(cv2.resize(im, (a.size, int(a.size * h / w))), cv2.COLOR_GRAY2BGR)
                            cv2.putText(t, f"{k * 100 // max(1, n - 1)}%", (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1)
                            tiles.append(t)
                finally:
                    clip.close()
                if tiles:
                    per = a.per
                    for r in range(0, len(tiles), per):
                        line = tiles[r:r + per]
                        line += [np.zeros_like(tiles[0])] * (per - len(line))
                        rows.append(np.hstack(line))
                    cap = np.zeros((22, a.size * per, 3), np.uint8)
                    cv2.putText(cap, roles[node], (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
                    rows.insert(len(rows) - (len(tiles) + per - 1) // per, cap)
            if not rows:
                continue
            head = np.zeros((70, a.size * a.per, 3), np.uint8)
            cv2.putText(head, f"{s[-34:]}  {take}", (4, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
            instr = p.get("instruction", "")
            for j in range(0, min(len(instr), 240), 120):
                cv2.putText(head, instr[j:j + 120], (4, 44 + 18 * (j // 120)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
            fn = f"{s}__{take.replace('/', '_')}{a.suffix}.jpg"
            cv2.imwrite(os.path.join(a.out, fn), np.vstack([head] + rows), [cv2.IMWRITE_JPEG_QUALITY, 82])
            listing.append(dict(session=s, take=take, file=fn, instruction=instr, hands=p.get("extra", {}).get("hands", {}) or p.get("hand")))
    with open(os.path.join(a.out, "takes.json"), "w") as f:
        json.dump(listing, f, indent=1)
    print(f"{len(listing)} take pictures in {a.out}")
    return 0 if listing else 1


def apply_verdicts(a):
    with open(a.verdicts) as f:
        rows = json.load(f)
    out = {}
    for r in rows:
        if r.get("verdict") not in VERDICTS:
            raise SystemExit(f"bad verdict {r.get('verdict')!r} for {r.get('session')} {r.get('take')}: use {VERDICTS}")
        out.setdefault(r["session"], {})[r["take"]] = dict(verdict=r["verdict"], note=r.get("note", ""))
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    cnt = {k: sum(1 for s in out.values() for t in s.values() if t["verdict"] == k) for k in VERDICTS}
    print(f"takecheck written to {a.out}: {cnt}")
    return 0


def dropped(path, keep_partial=False):
    """{(session, take)} that eval should skip: judged mismatch, and partial unless keep_partial."""
    with open(path) as f:
        d = json.load(f)
    bad = ("mismatch",) if keep_partial else ("mismatch", "partial")
    return {(s, t) for s, takes in d.items() for t, v in takes.items() if v["verdict"] in bad}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sheets")
    s.add_argument("shots")
    s.add_argument("--sessions", nargs="+", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--tiles", type=int, default=16)
    s.add_argument("--size", type=int, default=264, help="tile width in pixels (264 = overview; 700 with --per 3 for a close look at a few frames)")
    s.add_argument("--per", type=int, default=8, help="tiles per row")
    s.add_argument("--takes", nargs="*", help="only takes whose id contains one of these")
    s.add_argument("--suffix", default="", help="added to the picture names, so a close-up does not overwrite the overview")
    s.set_defaults(fn=sheets)
    p = sub.add_parser("apply")
    p.add_argument("verdicts")
    p.add_argument("--out", required=True)
    p.set_defaults(fn=apply_verdicts)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
