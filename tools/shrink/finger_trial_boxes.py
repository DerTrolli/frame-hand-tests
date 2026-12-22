#!/usr/bin/env python3
"""Finger trial helper: copy canon hand boxes of chosen takes, keeping ONLY the rows whose frame is in the final archive (compressed.json kept of that node).

    python3 finger_trial_boxes.py CANON_BOXES FINAL_ARCHIVE OUT --takes takes.txt [--per-take 400]
takes.txt lines '<session>/<take>' (take with / as _ allowed). Same rows go to BOTH arms of the trial (raw and archive), so both label exactly the same frames."""
import argparse
import json
import os
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("canon"); ap.add_argument("archive"); ap.add_argument("out"); ap.add_argument("--takes", required=True); ap.add_argument("--per-take", type=int, default=400)
    a = ap.parse_args(argv)
    tot = 0
    for line in open(a.takes):
        if not line.strip():
            continue
        ses, take = line.strip().split("/", 1); stem = take.replace("/", "_")
        cj = next((os.path.join(r, "compressed.json") for r, _, fs in os.walk(a.archive) if "compressed.json" in fs and r.endswith(os.path.join(ses, take))), None)
        if not cj:
            sys.exit(f"{ses}/{take}: not in the archive")
        kept = {str(n): set(c["kept"]) for n, c in json.load(open(cj))["cameras"].items() if c.get("kept") is not None}
        rows = [r for r in map(json.loads, open(os.path.join(a.canon, ses, stem + ".jsonl"))) if r["frame"] in kept.get(str(r["node"]), ())]
        step = max(1, len(rows) // a.per_take) if a.per_take else 1
        rows = rows[::step][:a.per_take] if a.per_take else rows
        os.makedirs(os.path.join(a.out, ses), exist_ok=True)
        with open(os.path.join(a.out, ses, stem + ".jsonl"), "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        tot += len(rows)
        print(f"{ses}/{take}: {len(rows)} rows on kept frames")
    print(f"{tot} rows -> {a.out}")
    return 0 if tot else 1


if __name__ == "__main__":
    sys.exit(main())
