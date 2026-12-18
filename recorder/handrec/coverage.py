"""What is already recorded, and which groups are still missing for this person, room, light and posture (Trolli,
Dec 18: "Alex is ready, we are in the living room: what data do we still need?").

A record is one finished group run: dict(person, place, light, position, group, takes, date). They come from two
places, merged and de-duplicated by session name:
  - the sessions still on the headset (~/hand-shots/<session>/manifest.json)
  - coverage.json in handrec-private, written on the PC from every recording there and on the NAS
    (`python3 coverage.py scan DIR... --out coverage.json`), because finished sessions leave the headset.
Only person numbers, room slugs and light codes are stored: no names, nothing from the pictures.

The suggestion ranks the groups that are possible in this posture: never done by this person in this room and light
first, then never done by this person at all, then the ones the hand model needs most (focus.json), then those with
the fewest runs here by anyone; it picks them in that order until about ten minutes are filled.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import record_shots as rs  # noqa: E402

FILE = "coverage.json"
TARGET_MIN = 10.0       # a suggestion fills about this much time
MOST = 4                # and never more groups than this


def light_family(code):
    """Natural light (S, A, B) or not (C, D, E): the training cares about daylight vs none more than lamps."""
    return "natural" if code in ("S", "A", "B") else "dark" if code == "D" else "artificial"


def record_of(name, man):
    """One record from a session manifest, None when it holds no kept take (a stop before the first take)."""
    takes = sorted({p["id"] for p in man.get("poses", []) if p.get("id") and p["id"] != "ref"})
    if not takes or not man.get("group"):
        return None
    return dict(session=name, person=str(man.get("person") or ""), place=str(man.get("place") or ""),
                light=str(man.get("light") or ""), position=str(man.get("position") or "sitting"),
                group=str(man["group"]), takes=takes, date=str(man.get("started") or "")[:10])


def scan(dirs):
    """Records from every manifest.json under the given folders (the PC copy, the NAS, the headset)."""
    out = {}
    for top in dirs:
        for base, subdirs, files in os.walk(top):
            if "manifest.json" in files:
                try:
                    man = json.load(open(os.path.join(base, "manifest.json")))
                except (OSError, ValueError):
                    continue
                r = record_of(os.path.basename(base), man) if man.get("finished") else None
                if r:
                    out[r["session"]] = r
                subdirs[:] = []         # a session's own take folders hold no more manifests
    return sorted(out.values(), key=lambda r: r["session"])


def load(path):
    try:
        d = json.load(open(path))
        return [r for r in d.get("records", []) if isinstance(r, dict) and r.get("session")]
    except (OSError, ValueError, AttributeError):
        return []


def merge(*lists):
    out = {}
    for lst in lists:
        for r in lst:
            out[r["session"]] = r
    return list(out.values())


def counts(records, person, place, light, position):
    """group -> dict(here, person, anyone_here): finished runs by this person in this room + light family +
    posture, by this person anywhere, and by anyone in this room + light family + posture."""
    fam = light_family(light)
    c = {}
    for r in records:
        if r.get("position", "sitting") != position:
            continue
        same_spot = r.get("place") == place and light_family(r.get("light")) == fam
        d = c.setdefault(r["group"], dict(here=0, person=0, anyone_here=0))
        if r.get("person") == person:
            d["person"] += 1
            if same_spot:
                d["here"] += 1
        if same_spot:
            d["anyone_here"] += 1
    return c


def is_bench(place):
    """A test-only room: its slug starts with "bench" (the trainer refuses those sessions)."""
    return str(place or "").startswith(rs.BENCH_TAG)


def suggest(records, person, place, light, position, focus=(), minutes=None, target=TARGET_MIN, most=MOST):
    """The groups still missing here, best first, about `target` minutes. minutes(g) -> length of a group."""
    bench = is_bench(place)
    if not bench:       # the frozen test set never counts as training coverage (benchmark contract, Dec 18)
        records = [r for r in records if not is_bench(r.get("place", ""))]
    c = counts(records, person, place, light, position)
    zero = dict(here=0, person=0, anyone_here=0)
    gs = [g for g, _, _ in rs.GROUPS if rs.group_available(g, position) and (bench or g not in rs.TEST_ONLY_GROUPS)]
    ranked = sorted(gs, key=lambda g: (c.get(g, zero)["here"] > 0, c.get(g, zero)["person"] > 0, g not in focus,
                                       c.get(g, zero)["anyone_here"], int(g)))
    pick, total = [], 0.0
    for g in ranked:
        if c.get(g, zero)["here"] > 0 and pick:
            break                       # only groups not yet done here, unless everything is done
        m = minutes(g) if minutes else 3.0
        if pick and total + m > target + 1.0:
            continue
        pick.append(g)
        total += m
        if total >= target or len(pick) >= most:
            break
    return sorted(pick, key=int), c


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="write coverage.json from every recording under the folders")
    s.add_argument("dirs", nargs="+")
    s.add_argument("--out", required=True)
    t = sub.add_parser("show", help="print what is missing for a person/room/light/posture")
    t.add_argument("file")
    t.add_argument("--person", default="p1")
    t.add_argument("--place", default="bedroom")
    t.add_argument("--light", default="C")
    t.add_argument("--position", default="sitting")
    a = ap.parse_args(argv)
    if a.cmd == "scan":
        if a.out.startswith("-"):
            ap.error("--out must be a file name")
        recs = scan(a.dirs)
        tmp = a.out + ".tmp"
        with open(tmp, "w") as f:
            json.dump(dict(version=1, records=recs), f, indent=1)
        os.replace(tmp, a.out)
        print(f"{len(recs)} group runs from {len({r['person'] for r in recs})} people -> {a.out}")
        return 0
    recs = load(a.file)
    pick, c = suggest(recs, a.person, a.place, a.light, a.position)
    for g, title, _ in rs.GROUPS:
        d = c.get(g, dict(here=0, person=0, anyone_here=0))
        print(f"{g:>3} {title:<16} here {d['here']}  {a.person} anywhere {d['person']}  anyone here {d['anyone_here']}"
              + ("   <- suggested" if g in pick else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
