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


def per_seed(out):
    """Test-set rows per seed and per session (end-of-training weights), plus each setting minus A on the same seed."""
    rows = {}
    for f in glob.glob(os.path.join(out, "bench-stab_*_s*-last.json")):
        m = re.search(r"stab_([A-Z])_s(\d+)-", os.path.basename(f))
        if not m or "smoke" in f:
            continue
        j = json.load(open(f))
        rows[(m.group(1), int(m.group(2)))] = j["all"]
    if not rows:
        return ""
    L = ["### Test set per seed (end of training)", "", "| Setting | seed | pictures | finds | boxes | side | false boxes | empty alarms |", "|---|---|---|---|---|---|---|---|"]
    for (st, sd), a in sorted(rows.items()):
        L.append(f"| {st} | {sd} | {a['frames']} | {a['recall'] * 100:.1f} | {a['precision'] * 100:.1f} | {a['side_acc'] * 100:.1f} | {a['fp']} | {a['empty_alarm']} of {a['empty_frames']} |")
    L += ["", "### Same seed, setting minus A (finds / boxes / false boxes)", "", "| Setting | seed | finds | boxes | false boxes |", "|---|---|---|---|---|"]
    for (st, sd), a in sorted(rows.items()):
        b = rows.get(("A", sd))
        if st != "A" and b:
            L.append(f"| {st} | {sd} | {(a['recall'] - b['recall']) * 100:+.1f} | {(a['precision'] - b['precision']) * 100:+.1f} | {a['fp'] - b['fp']:+d} |")
    L += ["", "### Test set per session (end of training; mean over seeds of finds / boxes)", "", "| Setting | session group | seeds | finds | boxes |", "|---|---|---|---|---|"]
    by = {}
    for (st, sd), a in rows.items():
        for g, m in a.get("groups", {}).items():
            by.setdefault((st, g), []).append(m)
    for (st, g), ms in sorted(by.items()):
        L.append(f"| {st} | {g} | {len(ms)} | {sum(x['recall'] for x in ms) / len(ms) * 100:.1f} | {sum(x['precision'] for x in ms) / len(ms) * 100:.1f} |")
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
    print(per_seed(out))


if __name__ == "__main__":
    main()
