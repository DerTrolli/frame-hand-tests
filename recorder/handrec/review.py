"""Look through every take of a visit before anything is sent, and delete a whole take or single camera tracks
(Trolli, Dec 16: "give the person the option to delete camera tracks where someone walked in"). Kept takes and takes
set aside (still training data) are both listed: everything that would be sent can be checked.

Deleting removes the files at once and leaves only a note without pictures in the session's manifest."""
import csv
import glob
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import record_poses as rp  # noqa: E402
import record_shots as rs  # noqa: E402

TITLES = {s["id"]: s.get("title") or s["id"] for s in rs.SHOTS}


def _manifest(sdir):
    with open(os.path.join(sdir, "manifest.json")) as f:
        return json.load(f)


def cameras(tdir):
    """Camera nodes that still have a file in a take folder, sorted."""
    nodes = set()
    for p in glob.glob(os.path.join(tdir, "cam*")):
        n = os.path.basename(p)[3:].split(".", 1)[0]
        if n.isdigit():
            nodes.add(n)
    return sorted(nodes, key=int)


def takes(session_dirs):
    """Every take of these sessions that has files: [dict(session, id, dir, title, kind, cameras)]."""
    out = []
    for sdir in session_dirs:
        try:
            man = _manifest(sdir)
        except (OSError, ValueError):
            continue
        rows = [(p["id"], p["id"], "kept") for p in man.get("poses", [])] + \
               [(r["id"], r["dir"], "set aside") for r in man.get("rejected", [])]
        for sid, rel, kind in rows:
            tdir = os.path.join(sdir, rel)
            if not os.path.isdir(tdir):
                continue
            out.append(dict(session=sdir, id=sid, dir=tdir, rel=rel, kind=kind,
                            title=TITLES.get(sid, sid).split(" (")[0], cameras=cameras(tdir)))
    return out


def pictures(tdir):
    """node -> (width, height, gray bytes) of one bright frame from the middle of the take, or {}."""
    try:
        frames = rs.clip_frames(tdir, pairs=1)
    except (OSError, ValueError, KeyError, Exception):     # compressed only, or cut very short: no picture
        return {}
    return {n: (w, h, imgs[0]) for n, (w, h, imgs) in frames.items() if imgs}


def _note(sdir, entry):
    man = _manifest(sdir)
    man.setdefault("deleted_in_review", []).append(entry)
    return man


def delete_take(t):
    """The whole take: files gone, its manifest entry replaced by a note."""
    shutil.rmtree(t["dir"], ignore_errors=True)
    man = _note(t["session"], dict(id=t["id"], dir=t["rel"], what="take"))
    if t["kind"] == "kept":
        man["poses"] = [p for p in man.get("poses", []) if p["id"] != t["id"]]
    else:
        man["rejected"] = [r for r in man.get("rejected", []) if r.get("dir") != t["rel"]]
    rp.write_manifest(t["session"], man)


def delete_camera(t, node):
    """One camera's track of a take: its files (raw, packed, compressed, half-written), its frames.csv rows and its
    compressed.json entry; the manifest notes which camera went."""
    node = str(node)
    for p in glob.glob(os.path.join(t["dir"], f"cam{node}.*")):
        try:
            os.remove(p)
        except OSError:
            pass
    fc = os.path.join(t["dir"], "frames.csv")
    if os.path.exists(fc):
        with open(fc) as f:
            r = csv.DictReader(f)
            fields, rows = r.fieldnames, [x for x in r if x.get("node") != node]
        tmp = fc + ".tmp"
        with open(tmp, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, fc)
    for cj in (os.path.join(t["dir"], "compressed.json"), os.path.join(t["dir"], "thinned.json")):
        if not os.path.exists(cj):
            continue
        try:
            c = json.load(open(cj))
            c.get("cameras", {}).pop(node, None)
            json.dump(c, open(cj, "w"), indent=1)
        except (OSError, ValueError):
            pass
    man = _note(t["session"], dict(id=t["id"], dir=t["rel"], what="camera", camera=node))
    for p in man.get("poses", []) + man.get("rejected", []):
        if p.get("id") == t["id"] and (t["kind"] == "kept" or p.get("dir") == t["rel"]):
            dc = p.setdefault("deleted_cameras", [])
            if node not in dc:
                dc.append(node)
    rp.write_manifest(t["session"], man)
    t["cameras"] = cameras(t["dir"])
    if not t["cameras"]:                    # nothing left: the take goes as a whole
        delete_take(t)
