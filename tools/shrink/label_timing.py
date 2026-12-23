#!/usr/bin/env python3
"""Read-only: logged labelling speed of owl_label.py runs, from their summary.json files (rows: session, take, seconds, cameras{role: {frames}}).

    python3 -I label_timing.py BOXES_DIR [BOXES_DIR ...]       (e.g. ~/hand-boxes-r3 ~/hand-boxes-r4b; parts/*.json are read too)

Per folder: takes, frames (all cameras), summed seconds of take labelling. Seconds per frame = summed seconds / frames. Summed seconds are
per-take wall times; two parts running at once overlap on the clock, so wall time of a whole run is shorter than the sum. Prints nothing it cannot read."""
import glob
import json
import os
import sys


def rows(d):
    seen = {}
    for f in sorted(glob.glob(os.path.join(d, "parts", "*.json")), key=os.path.getmtime) + [os.path.join(d, "summary.json")]:
        try:
            for r in json.load(open(f)):
                seen[(r["session"], r["take"])] = r
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return list(seen.values())


for d in sys.argv[1:]:
    rs = rows(d)
    fr = sum(st.get("frames", 0) for r in rs for st in r.get("cameras", {}).values())
    sec = sum(r.get("seconds", 0) for r in rs)
    print(f"{d}: {len(rs)} takes, {fr} frames, {sec:.0f} s summed" + (f", {sec / fr:.3f} s per frame" if fr and sec else ", no timing"))
