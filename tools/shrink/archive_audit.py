#!/usr/bin/env python3
"""READ-ONLY audits before any raw recording goes (the last chance to save things).

    python3 archive_audit.py superset PLAIN_ROOT FINAL_ROOT     does FINAL keep every frame PLAIN kept? (per take and camera, from compressed.json 'kept')
    python3 archive_audit.py extras   RAW_ROOT   ARCH_ROOT      files in raw takes and sessions (not camera streams) that the archive does not have

Roots are the recordings folders: <place>/<session>/<take>/... . superset prints the takes that lack frames (and how many) and ends with 'SUPERSET OK' or 'SUPERSET FAILED'.
extras lists, per file-name pattern, how many takes lack it and the bytes; camera streams (cam*.raw, cam*.raw.z) and frames.csv are expected to differ and are skipped."""
import collections
import json
import os
import re
import sys


def takes(root):
    for d, _, fs in os.walk(root):
        if "compressed.json" in fs or "frames.csv" in fs:
            yield os.path.relpath(d, root), d, fs


def kept_map(root):
    out = {}
    for rel, d, fs in takes(root):
        if "compressed.json" not in fs:
            continue
        for node, c in json.load(open(os.path.join(d, "compressed.json"))).get("cameras", {}).items():
            out[(rel, str(node))] = None if c.get("kept") is None else set(c["kept"])
    return out


def superset(plain, final):
    P, F = kept_map(plain), kept_map(final)
    bad = 0
    for key, kp in sorted(P.items()):
        kf = F.get(key, "missing")
        if kf == "missing":
            print(f"MISSING in final: {key[0]} camera {key[1]}"); bad += 1
        elif kp is not None and (kf is not None and not kp <= kf):
            print(f"{key[0]} camera {key[1]}: final lacks {len(kp - kf)} of {len(kp)} plain frames"); bad += 1
    print(f"{len(P)} camera streams in plain, {len(F)} in final, {bad} problems")
    print("SUPERSET OK" if not bad else "SUPERSET FAILED")
    return 1 if bad else 0


def extras(raw, arch):
    miss = collections.defaultdict(lambda: [0, 0, []])
    for rel, d, fs in takes(raw):
        ad = os.path.join(arch, rel)
        for f in fs:
            if re.match(r"cam\d+\.raw(\.z)?$", f) or f == "frames.csv":
                continue
            if not os.path.exists(os.path.join(ad, f)):
                pat = re.sub(r"\d+", "N", f)
                m = miss[pat]; m[0] += 1; m[1] += os.path.getsize(os.path.join(d, f))
                if len(m[2]) < 2:
                    m[2].append(os.path.join(rel, f))
    for pat, (n, b, ex) in sorted(miss.items(), key=lambda kv: -kv[1][1]):
        print(f"{pat}: missing in {n} takes, {b} bytes, e.g. {ex}")
    print("EXTRAS: none" if not miss else f"EXTRAS: {len(miss)} file kinds exist only in the raw takes")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] not in ("superset", "extras"):
        sys.exit(__doc__)
    sys.exit((superset if sys.argv[1] == "superset" else extras)(sys.argv[2], sys.argv[3]))
