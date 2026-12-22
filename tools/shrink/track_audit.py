#!/usr/bin/env python3
"""Read-only: why do cam files and converted camera tracks differ in number?

    python3 -I track_audit.py RAW_ROOT OUT_ROOT       (e.g. data/recordings compressed/hevc_sw_crf22/recordings)

Lists, per camera of every take (frames.csv node): raw files present (.raw, .raw.z), and whether the output has it (compressed.json).
Prints: tracks by frames.csv, tracks converted, cam files counted, takes where .raw AND .raw.z both exist (one track, two files),
cam files without a frames.csv row, frames.csv nodes without a raw file, tracks not converted."""
import csv
import json
import os
import sys


def main(raw, out):
    tracks, files = {}, 0
    for r, _, fs in os.walk(raw):
        if "frames.csv" not in fs:
            continue
        nodes = {row["node"] for row in csv.DictReader(open(os.path.join(r, "frames.csv")))}
        have = {}
        for f in fs:
            if f.startswith("cam") and (f.endswith(".raw") or f.endswith(".raw.z")):
                files += 1
                have.setdefault(f[3:].split(".")[0], []).append(f)
        for n in nodes | set(have):
            tracks[(os.path.relpath(r, raw), n)] = (n in nodes, have.get(n, []))
    done = set()
    for r, _, fs in os.walk(out):
        if "compressed.json" in fs:
            for n in json.load(open(os.path.join(r, "compressed.json")))["cameras"]:
                done.add((os.path.relpath(r, out), n))
    print(f"tracks by frames.csv: {sum(1 for v in tracks.values() if v[0])}; converted tracks: {len(done)}; cam raw files: {files}")
    for k, (in_csv, fl) in sorted(tracks.items()):
        if len(fl) > 1:
            print(f"both .raw and .raw.z (one track, two files): {k[0]} cam{k[1]}: {fl}")
        if fl and not in_csv:
            print(f"cam file without a frames.csv row: {k[0]} cam{k[1]}: {fl}")
        if in_csv and not fl:
            print(f"frames.csv node without a raw file: {k[0]} cam{k[1]}")
        if in_csv and k not in done:
            print(f"track NOT converted: {k[0]} cam{k[1]} files {fl}")
    for k in sorted(done - {k for k, v in tracks.items() if v[0]}):
        print(f"converted but not in frames.csv: {k}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
