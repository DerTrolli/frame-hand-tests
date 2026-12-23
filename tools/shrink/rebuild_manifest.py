#!/usr/bin/env python3
"""Rebuild <session>/manifest.jsonl of a shrink archive tree from each take's compressed.json (the take file is authoritative).

    python3 -I rebuild_manifest.py ARCHIVE_ROOT        (<place>/<session>/<take>/compressed.json)

Writes a NEW file and renames it over the old one, so a hardlinked old manifest (cp -al merge) is never modified in place."""
import json
import os
import sys


def main(root):
    sessions = {}
    for r, _, fs in os.walk(root):
        if "compressed.json" in fs:
            rel = os.path.relpath(r, root).split(os.sep)
            if len(rel) >= 3:
                sessions.setdefault(os.path.join(root, rel[0], rel[1]), []).append(("/".join(rel[2:]), r))
    n = 0
    for sdir, takes in sessions.items():
        tmp = os.path.join(sdir, "manifest.jsonl.new")
        with open(tmp, "w") as m:
            for take, r in sorted(takes):
                cj = json.load(open(os.path.join(r, "compressed.json")))
                for node, c in sorted(cj["cameras"].items()):
                    m.write(json.dumps(dict(session=os.path.basename(sdir), take=take, node=node, codec=cj["codec"], frames=c["frames"],
                                            kept=len(c["kept"]), picked=c["picked"], labelled=c["labelled"],
                                            labelled_not_picked=c["labelled_not_picked"], source=c["source"],
                                            source_bytes=c["source_bytes"], source_sha256=c["source_sha256"], out_bytes=c["bytes"],
                                            out_sha256=c["sha256"], psnr_min=c["psnr_min"], psnr_mean=c["psnr_mean"])) + "\n")
                    n += 1
        os.replace(tmp, os.path.join(sdir, "manifest.jsonl"))
    print(f"{len(sessions)} session manifests rebuilt, {n} camera tracks")


if __name__ == "__main__":
    main(sys.argv[1])
