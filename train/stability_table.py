#!/usr/bin/env python3
"""One table per setting from the stability runs: mean, lowest and highest over seeds (spread = highest - lowest).

    stability_table.py OUT      reads OUT/eval-stab_<S>_s<N>-<ckpt>.json (check takes) and OUT/bench-stab_<S>_s<N>-<ckpt>.json (test set)
Metrics in percent: finds (recall), boxes (precision), side, f1, empty-picture false alarms. Headline = last.pt (no epoch picking)."""
import glob
import json
import os
import re
import sys


def collect(out, kind, ck):
    rows = {}
    for f in glob.glob(os.path.join(out, f"{kind}-stab_*_s*-{ck}.json")):
        m = re.search(r"stab_([A-Z])_s(\d+)-", os.path.basename(f))
        if not m or "smoke" in f:
            continue
        a = json.load(open(f))["all"]
        rows.setdefault(m.group(1), {})[int(m.group(2))] = a
    return rows


def fmt(vals):
    return f"{sum(vals) / len(vals):.1f} ({min(vals):.1f}-{max(vals):.1f}, spread {max(vals) - min(vals):.1f})"


def table(out, kind, ck, title):
    rows = collect(out, kind, ck)
    if not rows:
        return ""
    L = [f"### {title}", "", "| Setting | seeds | finds | boxes | side | f1 | empty alarms (mean) |", "|---|---|---|---|---|---|---|"]
    for s in sorted(rows):
        r = list(rows[s].values())
        L.append(f"| {s} | {len(r)} | " + " | ".join(fmt([x[k] * 100 for x in r]) for k in ("recall", "precision", "side_acc", "f1"))
                 + f" | {sum(x['empty_alarm'] for x in r) / len(r):.1f} of {r[0]['empty_frames']} |")
    return "\n".join(L) + "\n"


def main():
    out = sys.argv[1]
    names = {"A": "base", "B": "ema 0.999", "C": "ema + bigger shift 0.2", "D": "bigger shift 0.2 (not a lens warp; real edge-lens warp not tested)"}
    print("# Stability test\n\nSettings: " + ", ".join(f"{k} = {v}" for k, v in names.items()) + ". Same data and recipe, only seed (and the named option) differ.\n")
    n = [len(v) for v in collect(out, "eval", "last").values()]
    print(f"**Read with care:** {min(n) if n else 0} to {max(n) if n else 0} seeds per setting. With so few seeds a gap smaller than the seed spread shown "
          "is noise and does not prove a stability gain; a third seed per setting is the next step.\n")
    for kind, title in (("eval", "Check takes"), ("bench", "Frozen test set (take check, partial kept)")):
        for ck, t in (("last", "end of training"), ("best", "best epoch picked on the check takes")):
            print(table(out, kind, ck, f"{title}: {t}"))


if __name__ == "__main__":
    main()
