#!/usr/bin/env python3
"""Reads light_stats.csv from light_probe.py and prints per-session medians per slam camera plus the draft rule.

    python3 light_analyze.py light_stats.csv

Slam cameras are nodes 0 (left) and 3 (right); upper nodes 9/13 are left out. Of each frame pair the brighter frame is used.
Draft rule (fitted by eye on one room, see docs/LIGHT-DETECTION.md, so a hypothesis, not a result):
  natural   = left camera's biggest saturated blob is >= 0.75% of the picture and its centre is 25-45% down, or noise < 4.5
  artificial = a blob in the top 15% of the left picture, or (no natural flag and the picture has many dark pixels)
"""
import sys
import numpy as np
import pandas as pd


def prepare(path):
    d = pd.read_csv(path)
    s = d[d.node.isin([0, 3])].copy()
    s["rank"] = s.groupby(["session", "take", "node", "moment"])["mean"].rank(method="first")
    return s[s["rank"] == 2]


def rule(row):
    nat = (row.blob_area >= 0.0075 and 0.25 <= row.blob_cy <= 0.45) or row.noise < 4.5
    art = row.blob_cy < 0.15 and row.blob_area >= 0.003
    return nat, art


def main(path):
    s = prepare(path)
    cols = ["noise", "dark16", "p5", "blob_area", "blob_cy", "sat250", "mean_t", "mean_b"]
    pd.set_option("display.width", 200)
    for n in (0, 3):
        print(f"node {n}")
        print(s[s.node == n].groupby(["session", "light"])[cols].median().round(3).sort_values("noise").to_string())
    left = s[s.node == 0].groupby(["session", "light"])[cols].median().reset_index()
    print("\ndraft rule on the left camera, per session: natural / artificial")
    for _, r in left.iterrows():
        nat, art = rule(r)
        print(f"{r.session:50s} {r.light}  nat={int(nat)} art={int(art)}")


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1].startswith("-"):   # never a path named after a flag
        sys.exit("usage: light_analyze.py light_stats.csv")
    main(sys.argv[1])
