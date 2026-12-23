#!/usr/bin/env python3
"""Write label files from existing shards, so shrink_session.py keeps exactly the frames those shards (and so training) use.

    python3 shard_labels.py SHARDS [SHARDS ...] --out LABELS_DIR

For every take of every shard folder: <out>/<session>/<take with / as _>.jsonl with one row {session, take, role, frame} per picture.
Rows carry the camera ROLE (a shard label has no node); shrink_session.py maps role -> node through the session's manifest.json.
Only labels[::--every] of each take are written (the pictures `finder.py train --every N` uses). Several shard folders with the same take are merged (frames are unioned). Read-only on the shards."""
import argparse
import json
import os


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shards", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--every", type=int, default=1, help="keep labels[::every] per take in the shard's own order, exactly as finder.py load_cache slices it "
                    "(training with --every 3 uses 3); applied per shard folder BEFORE shard folders are merged")
    a = ap.parse_args(argv)
    seen, n = {}, 0
    for sh in a.shards:
        idx = json.load(open(os.path.join(sh, "index.json")))
        for t in idx["takes"]:
            labels = json.load(open(os.path.join(sh, t["labels_file"])))
            seen.setdefault((t["session"], t["take"]), set()).update((lab["role"], int(lab["frame"])) for lab in labels[::a.every])
    for (s, t), rf in sorted(seen.items()):
        d = os.path.join(a.out, s)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, t.replace("/", "_") + ".jsonl"), "w") as f:
            for role, fr in sorted(rf):
                f.write(json.dumps(dict(session=s, take=t, role=role, frame=fr)) + "\n")
        n += len(rf)
    print(f"{len(seen)} takes, {n} (role, frame) rows -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
