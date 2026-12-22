#!/usr/bin/env python3
"""Gate: does the NEW training set have as much data as the OLD one, per session? (Trolli's condition: as much training data afterwards as now.)

    python3 set_compare.py --old SHARDS [SHARDS ...] --new SHARDS [...] [--old-every 3] [--new-every 2] [--min-ratio 0.90]

Both sides are counted AS TRAINING WOULD USE THEM: labels[::every] per take (finder.py load_cache), summed per session. The old set was labelled at
stride 2 and trained with --every 3 (one picture per 6 original frames); a new set labelled at stride 3 needs --every 2 for the same density.
Per session: pictures old/new, hand boxes old/new (entries of `pos`), ratio. FAILS (exit 1) when any old session is missing in the new set or any session
or the total is below --min-ratio on pictures or hands. The limit is set before the numbers are seen; 0.90 is a judgement (tolerance for relabelling
differences), not a measurement. Sessions only in the new set are listed, not a failure."""
import argparse
import collections
import json
import os
import sys

from every_map import every_for, parse_every_map


def count(shards, every, every_map=None):
    out = collections.defaultdict(lambda: [0, 0, 0])      # session -> [takes, pictures, hands]
    for sh in shards:
        idx = json.load(open(os.path.join(sh, "index.json")))
        for t in idx["takes"]:
            labels = json.load(open(os.path.join(sh, t["labels_file"])))[::every_for(t["session"], every, every_map)]
            s = out[t["session"]]
            s[0] += 1
            s[1] += len(labels)
            s[2] += sum(len(lab.get("pos", [])) for lab in labels)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--old", nargs="+", required=True)
    ap.add_argument("--new", nargs="+", required=True)
    ap.add_argument("--old-every", type=int, default=3)
    ap.add_argument("--new-every", type=int, default=2)
    ap.add_argument("--new-every-map", default="", help="own --every per session on the new side: 'REGEX=N;REGEX=N' (as finder train --every-map)")
    ap.add_argument("--min-ratio", type=float, default=0.90)
    a = ap.parse_args(argv)
    old, new = count(a.old, a.old_every), count(a.new, a.new_every, parse_every_map(a.new_every_map))
    bad = []
    for rx, n in parse_every_map(a.new_every_map):          # a rule that matches no session is a wrong pattern, not a harmless one
        if not any(rx.search(x) for x in new):
            bad.append(f"every-map rule {rx.pattern!r} matches no session of the new set")
    print(f"{'session':44} {'pics old':>9} {'pics new':>9} {'ratio':>6} {'hands old':>10} {'hands new':>10} {'ratio':>6}")
    for s in sorted(old):
        o, n = old[s], new.get(s)
        if n is None:
            bad.append(f"{s}: missing in the new set")
            print(f"{s:44} {o[1]:9d} {'MISSING':>9}")
            continue
        rp, rh = n[1] / max(1, o[1]), n[2] / max(1, o[2])
        flag = "" if min(rp, rh) >= a.min_ratio else "  BELOW"
        if flag:
            bad.append(f"{s}: pictures {n[1]}/{o[1]} = {rp:.2f}, hands {n[2]}/{o[2]} = {rh:.2f}")
        print(f"{s:44} {o[1]:9d} {n[1]:9d} {rp:6.2f} {o[2]:10d} {n[2]:10d} {rh:6.2f}{flag}")
    to, tn = [sum(v[i] for v in old.values()) for i in (1, 2)], [sum(v[i] for s, v in new.items() if s in old) for i in (1, 2)]
    print(f"TOTAL (sessions of the old set): pictures {tn[0]}/{to[0]} = {tn[0] / max(1, to[0]):.3f}, hands {tn[1]}/{to[1]} = {tn[1] / max(1, to[1]):.3f}; only in the new set: {sorted(set(new) - set(old))}")
    for k, name in ((0, "pictures"), (1, "hands")):
        if tn[k] / max(1, to[k]) < a.min_ratio:
            bad.append(f"total {name} {tn[k]}/{to[k]} below {a.min_ratio}")
    print("SET GATE " + ("PASS" if not bad else "FAIL: " + "; ".join(bad[:8]) + (f" (+{len(bad) - 8} more)" if len(bad) > 8 else "")))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
