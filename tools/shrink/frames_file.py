#!/usr/bin/env python3
"""Build the --frames-file for owl_label.py: the exact frames to label, taken from an archive or from an older boxes folder.

    python3 frames_file.py --archive SHOTS_ARCHIVE_ROOT   OUT.json [--takes takes.txt]   kept frames of each camera (compressed.json "kept")
    python3 frames_file.py --boxes   BOXES_FOLDER         OUT.json [--takes takes.txt]   frames the older run analysed (<session>/<take>.jsonl: node, frame)

takes.txt lines are '<place>/<session>/<take>' (as pilot_takes.txt) or '<session>/<take>'; without it every take found is used.
Output {session: {take: {node: [frame, ...]}}}. Prints the frame total, so the labelling time follows from the measured seconds per frame."""
import argparse
import glob
import json
import os
import re
import sys


def wanted(path):
    if not path:
        return None
    out = set()
    for ln in open(path):
        parts = ln.strip().split("/")
        if len(parts) >= 3:
            out.add((parts[1], "/".join(parts[2:])))
        elif len(parts) == 2:
            out.add((parts[0], parts[1]))
    return out


def split_rel(root, rel, places):
    """(session, take) of a take folder given relative to root. Layouts: <session>/<take> (flat, e.g. the chain's copy) or <place>/<session>/<take> (the lab archive:
    --places, or detected when <root>/<rel[0]>/manifest.json is missing but <root>/<rel[0]>/<rel[1]>/manifest.json exists)."""
    date = re.compile(r"\d{8}_")                               # session folders start with the recording date
    if places is None:
        if date.match(rel[0]):
            places = False
        elif len(rel) > 2 and date.match(rel[1]):
            places = True
        else:
            places = not os.path.exists(os.path.join(root, rel[0], "manifest.json")) and len(rel) > 2 and os.path.exists(os.path.join(root, rel[0], rel[1], "manifest.json"))
    return (rel[1], "/".join(rel[2:])) if places else (rel[0], "/".join(rel[1:]))


def from_archive(root, want, places=None, report=None):
    out = {}
    for cj in glob.glob(os.path.join(root, "**", "compressed.json"), recursive=True):
        tdir = os.path.dirname(cj)
        rel = os.path.relpath(tdir, root).split(os.sep)
        ses, take = split_rel(root, rel, places)
        if want is not None and (ses, take) not in want:
            continue
        got = False
        for node, ent in json.load(open(cj)).get("cameras", {}).items():
            if ent.get("kept") is not None:
                out.setdefault(ses, {}).setdefault(take, {})[str(node)] = sorted(ent["kept"]); got = True
        if not got and report is not None:
            report.append(f"{ses}/{take}: compressed.json has no camera with a 'kept' list (a take that is not thinned, or no cameras)")
    return out


def from_boxes(folder, want):
    flat = {(s, t.replace("/", "_")): t for s, t in want} if want is not None else None   # owl_label writes take names with / as _
    out = {}
    for f in sorted(glob.glob(os.path.join(folder, "*", "*.jsonl"))):
        ses, stem = os.path.basename(os.path.dirname(f)), os.path.basename(f)[:-6]
        if flat is not None and (ses, stem) not in flat:
            continue
        take = flat[(ses, stem)] if flat is not None else stem
        for line in open(f):
            r = json.loads(line)
            out.setdefault(ses, {}).setdefault(take, {}).setdefault(str(r["node"]), []).append(r["frame"])
    return {s: {t: {n: sorted(set(v)) for n, v in nodes.items()} for t, nodes in ts.items()} for s, ts in out.items()}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--archive"); g.add_argument("--boxes")
    ap.add_argument("out"); ap.add_argument("--takes")
    ap.add_argument("--places", action="store_true", help="the archive is <place>/<session>/<take> (the lab archive); default: detected from manifest.json")
    ap.add_argument("--cameras", help="with --manifests: also count the frames of cameras whose manifest role starts with this (e.g. slam)")
    ap.add_argument("--manifests", help="folder with <session>/manifest.json (cameras: node -> role); default: the archive folder itself")
    ap.add_argument("--spf", type=float, help="seconds per frame as MEASURED (pilot: 0.254): prints the single-process hours for the counted frames")
    a = ap.parse_args(argv)
    want = wanted(a.takes)
    report = []
    res = from_archive(a.archive, want, True if a.places else None, report) if a.archive else from_boxes(a.boxes, want)
    for line in report:
        print("NO FRAMES:", line)
    if a.archive and want is not None:
        for ses, take in sorted(want - {(s_, t_) for s_, ts_ in res.items() for t_ in ts_}):
            print(f"NO FRAMES: {ses}/{take}: listed in --takes but not found in the archive")
    n = sum(len(v) for ts in res.values() for nodes in ts.values() for v in nodes.values())
    takes = sum(len(ts) for ts in res.values())
    if not n:
        print("no frames found", file=sys.stderr)
        return 1
    json.dump(res, open(a.out, "w"))
    if a.cameras:
        root = a.manifests or a.archive or a.boxes
        cnt, miss = 0, []
        for ses, ts in res.items():
            mp = next((m for m in [os.path.join(root, ses, "manifest.json")] + glob.glob(os.path.join(root, "*", ses, "manifest.json")) if os.path.isfile(m)), None)
            try:
                roles = {str(k): v.get("role", "") for k, v in json.load(open(mp)).get("cameras", {}).items()}
            except (OSError, ValueError, TypeError):
                miss.append(ses); continue
            cnt += sum(len(v) for nodes in ts.values() for n, v in nodes.items() if roles.get(n, "").startswith(a.cameras))
        print(f"frames of cameras '{a.cameras}': {cnt}" + (f"; no manifest for {len(miss)} sessions (not counted)" if miss else "")
              + (f"; at the measured {a.spf} s/frame: {cnt * a.spf / 3600:.1f} h in ONE process (parallel parts: measure, not assumed)" if a.spf else ""))
    print(f"{takes} takes, {n} frames -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
