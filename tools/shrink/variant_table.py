#!/usr/bin/env python3
"""Size, pixel difference and model scores of the test-room storage variants, with the pass rule fixed BEFORE the numbers.

    python3 variant_table.py VARIANTS_DIR --eval DIR_OF_EVAL_JSONS [--target-ratio 0.53]

VARIANTS_DIR/<variant>/<place>/<session>/<take>/compressed.json (lossless_copy.py or shrink_session.py output) plus VARIANTS_DIR/raw_bytes.json {<place>/<session>/<take>: bytes as stored}.
DIR_OF_EVAL_JSONS/<model>__<variant>.json = `finder.py eval RUN CACHE --out` ('raw' is the variant of the original pictures). Prints per variant:
  bytes and ratio against the stored raw bytes of the same takes, largest and mean pixel difference (max over cameras / byte-weighted mean), and per model the counts
  (found hands tp, missed fn, false boxes fp, side_ok/side_n, empty pictures with an alarm) next to the raw ones.
RULE (fixed before any result):
  lossless variant (a, b): every camera bit-exact (max_abs_diff 0 / lossless true) AND every count of every model identical to raw.
  near-lossless variant (c): mean_abs_diff <= 0.5 gray levels AND share of pixels differing by more than 4 <= 0.5% AND for every model |tp, fp difference| <= max(2, 0.5% of the raw count).
  SIZE: ratio <= --target-ratio (0.53 = 20 GB of the 37.60 GB test room). The ratio is measured on these takes only; the total is known after the full conversion, not before.
A variant that passes the quality rule but misses the size is listed as 'quality ok, size missed'. Nothing here chooses by the test-room score beyond the rule: raw and variant pictures are the SAME frames."""
import argparse
import glob
import json
import os
import sys

COUNTS = ("tp", "fn", "fp", "side_ok", "side_n", "empty_alarm", "empty_frames", "frames")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("variants"); ap.add_argument("--eval", required=True); ap.add_argument("--target-ratio", type=float, default=0.53)
    a = ap.parse_args(argv)
    rawb = json.load(open(os.path.join(a.variants, "raw_bytes.json")))
    evals = {}
    for f in glob.glob(os.path.join(a.eval, "*__*.json")):
        m, v = os.path.basename(f)[:-5].split("__", 1)
        evals.setdefault(v, {})[m] = json.load(open(f))["all"]
    ref = evals.get("raw", {})
    if not ref:
        sys.exit("no raw evals (<model>__raw.json)")
    verdicts = []
    print(f"{'variant':22} {'bytes':>12} {'ratio':>7} {'max diff':>8} {'mean diff':>9} {'>4 share':>8}  counts vs raw")
    for vdir in sorted(d for d in glob.glob(os.path.join(a.variants, "*")) if os.path.isdir(d)):
        v = os.path.basename(vdir)
        cjs = glob.glob(os.path.join(vdir, "**", "compressed.json"), recursive=True)
        if not cjs:
            continue
        size = rawsize = 0
        mx, wsum, wtot, g4 = 0, 0.0, 0, 0.0
        lossless = True
        for cj in cjs:
            take = os.path.relpath(os.path.dirname(cj), vdir)
            rawsize += rawb.get(take, 0)
            for c in json.load(open(cj))["cameras"].values():
                size += c["bytes"]
                lossless &= bool(c.get("lossless", c.get("psnr_min") == float("inf")))
                n = c.get("source_bytes", 0) or 1
                mx = max(mx, c.get("max_abs_diff", 0)); wsum += c.get("mean_abs_diff", 0) * n; g4 += c.get("share_diff_gt4", 0) * n; wtot += n
        # a take may also hold frames.csv etc.: those few KB count too
        for cj in cjs:
            for f in os.listdir(os.path.dirname(cj)):
                if not (f.startswith("cam") and f.endswith(".mkv")):
                    size += os.path.getsize(os.path.join(os.path.dirname(cj), f))
        ratio = size / rawsize if rawsize else float("nan")
        ok_counts, notes = True, []
        for m, r in sorted(ref.items()):
            e = evals.get(v, {}).get(m)
            if e is None:
                ok_counts = False; notes.append(f"{m}: no eval"); continue
            diff = {k: e[k] - r[k] for k in COUNTS if k in r}
            if lossless:
                ok_counts &= all(d == 0 for d in diff.values())
            else:
                ok_counts &= abs(diff["tp"]) <= max(2, 0.005 * r["tp"]) and abs(diff["fp"]) <= max(2, 0.005 * max(1, r["fp"]))
            notes.append(f"{m}: tp {e['tp']}/{r['tp']} fp {e['fp']}/{r['fp']} alarm {e['empty_alarm']}/{r['empty_alarm']} f1 {e['f1']}/{r['f1']}")
        meandiff = wsum / wtot if wtot else 0.0
        share4 = g4 / wtot if wtot else 0.0
        quality = ok_counts and (mx == 0 and lossless if lossless else meandiff <= 0.5 and share4 <= 0.005)
        size_ok = ratio <= a.target_ratio
        verdicts.append((v, "PASS" if quality and size_ok else ("quality ok, size missed" if quality else "FAIL quality")))
        print(f"{v:22} {size:12d} {ratio:7.3f} {mx:8d} {meandiff:9.4f} {share4:8.4f}  " + " | ".join(notes))
    print("\nVERDICT: " + "; ".join(f"{v} {x}" for v, x in verdicts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
