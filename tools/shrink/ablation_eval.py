#!/usr/bin/env python3
"""Relabel ablation: which of compression, frame spacing, or flags/determinism changes the hand boxes? One table per factor, limits fixed BEFORE the numbers.

    python3 ablation_eval.py C=CUR_BOXES R2=BOXES R3=BOXES P=BOXES [--min-common 20]

Arms (same takes, same model and flags except where the factor says otherwise):
  C   current boxes (old run: raw pictures, its own frames)                     R2  raw pictures at exactly C's frames, the pilot's flags
  R3  raw pictures at exactly the archive's kept frames, the pilot's flags      P   archive pictures (compressed), the pilot's flags
Factors (pairs):  flags  = R2 vs C  (same frames, same pictures: only flags/determinism/fp16 can differ; if it fails, C cannot serve as a reference)
                  spacing = R3 vs R2 (same raw pictures, different frames, compared on the frames both labelled)
                  compression = P vs R3 (same frames, same flags: only the codec differs)
                  pilot = P vs C (what the failed pilot compared)
Per take and camera, on the frames BOTH arms labelled (a frame is 'analysed' when it has a row):
  union_agree = matched boxes (IoU >= 0.7, best pairing) / sum of max(boxes) over frames where EITHER arm has a hand box (a frame one arm lost counts as 0; the old
                'agree' only looked at frames both found something and so could not see a lost hand);
  all_share   = share of frames with at least `want` hand boxes, `want` = hands the take's manifest says (the old measure used the largest count seen in either run,
                which made an extra false box in one run look like a loss in the other);
  raw_any / raw_all = the same shares BEFORE the time filter (the 'raw' detections stored in every row).
Verdict per factor and class (fast, crossed, lap): mean union_agree >= 0.90 AND mean |all_share diff| <= 0.05 (same limits as the pilot). Rows with fewer than --min-common
common frames, takes without hands, and takes missing in an arm are LISTED with the reason, never silently dropped. A class without a row is NO DATA; a factor is PASS only when all three classes have data and pass, INCOMPLETE when none fails but a class has no data."""
import argparse
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "train"))
import compare_labels as cl  # noqa: E402

CLASSES = {"fast": r"g17|fast", "crossed": r"cross", "lap": r"lap"}
MIN_AGREE, MAX_DALL = 0.90, 0.05
PAIRS = (("flags", "R2", "C"), ("spacing", "R3", "R2"), ("compression", "P", "R3"), ("pilot", "P", "C"))


def load_arm(folder):
    rows, want = {}, {}
    for f in sorted(glob.glob(os.path.join(folder, "*", "*.jsonl"))):
        ses, take = os.path.basename(os.path.dirname(f)), os.path.basename(f)[:-6]
        for line in open(f):
            r = json.loads(line)
            hands = [d["box"] for d in r["boxes"] if d["role"] == "hand"]
            rows.setdefault((ses, take, r["role"]), {})[r["frame"]] = (hands, r.get("raw", []))
    try:
        for r in json.load(open(os.path.join(folder, "summary.json"))):
            want[(r["session"], r["take"].replace("/", "_"))] = len(r.get("hands") or {})
    except (OSError, ValueError):
        pass
    return rows, want


def pair_rows(A, B, wa, wb, min_common):
    out, skipped = [], []
    for key in sorted(set(A) | set(B)):
        if key not in A or key not in B:
            skipped.append((key, "missing in " + ("the second arm" if key in A else "the first arm")))
            continue
        want = wa.get(key[:2]) or wb.get(key[:2]) or 0
        if not want:
            skipped.append((key, "no hand count in the summary (a take without hands, or no summary.json)"))
            continue
        fa, fb = A[key], B[key]
        common = sorted(set(fa) & set(fb))
        if len(common) < min_common:
            skipped.append((key, f"only {len(common)} common frames (< {min_common})"))
            continue
        either = [t for t in common if fa[t][0] or fb[t][0]]
        if not either:
            skipped.append((key, "no hand box in either arm on the common frames"))
            continue
        hit = sum(cl.match(fa[t][0], fb[t][0]) for t in either)
        tot = sum(max(len(fa[t][0]), len(fb[t][0])) for t in either)
        share = lambda arm, f, n: sum(len(arm[t][f] if f else arm[t][0]) >= n for t in common) / len(common)
        out.append(dict(key=key, want=want, common=len(common), either=len(either), agree=hit / tot,
                        all_a=share(fa, None, want), all_b=share(fb, None, want),
                        rawall_a=sum(len(fa[t][1]) >= want for t in common) / len(common),
                        rawall_b=sum(len(fb[t][1]) >= want for t in common) / len(common)))
    return out, skipped


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("arms", nargs="+", help="NAME=FOLDER for C, R2, R3, P")
    ap.add_argument("--min-common", type=int, default=20)
    a = ap.parse_args(argv)
    arms = {}
    for x in a.arms:
        k, v = x.split("=", 1)
        arms[k] = load_arm(v)
    scope = {k[:2] for n, (rows, _) in arms.items() if n != "C" for k in rows}       # C holds every take of the old run: only the takes of the test count
    if "C" in arms and scope:
        arms["C"] = ({k: v for k, v in arms["C"][0].items() if k[:2] in scope}, arms["C"][1])
    verdict = []
    for name, x, y in PAIRS:
        if x not in arms or y not in arms:
            print(f"== {name}: {x} vs {y}: arm missing, not run")
            continue
        rows, skipped = pair_rows(arms[x][0], arms[y][0], arms[x][1], arms[y][1], a.min_common)
        print(f"\n== {name}: {x} vs {y}")
        ok, nodata = True, []
        for cls, rx in CLASSES.items():
            rs = [r for r in rows if re.search(rx, r["key"][0] + "/" + r["key"][1])]
            if not rs:
                print(f"{cls}: NO DATA")
                nodata.append(cls)
                continue
            ag = sum(r["agree"] for r in rs) / len(rs)
            dd = sum(abs(r["all_a"] - r["all_b"]) for r in rs) / len(rs)
            good = ag >= MIN_AGREE and dd <= MAX_DALL
            ok &= good
            print(f"{cls}: {len(rs)} rows, mean union_agree {ag:.3f} (>= {MIN_AGREE}), mean |all_share diff| {dd:.3f} (<= {MAX_DALL}) -> {'PASS' if good else 'FAIL'}")
            for r in rs:
                print(f"    {r['key'][0]} {r['key'][1]} {r['key'][2]} want {r['want']}: common {r['common']}, either {r['either']}, union_agree {r['agree']:.3f}, "
                      f"all_share {x} {r['all_a']:.2f} / {y} {r['all_b']:.2f}, before filter {r['rawall_a']:.2f} / {r['rawall_b']:.2f}")
        for key, why in skipped:
            print(f"  not counted: {key[0]} {key[1]} {key[2]}: {why}")
        verdict.append(f"{name} " + ("FAIL" if not ok else (f"INCOMPLETE (no data: {', '.join(nodata)})" if nodata else "PASS")))
    print("\nABLATION: " + "; ".join(verdict))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
