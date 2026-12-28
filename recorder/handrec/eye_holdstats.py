"""What Babble's live values said during every recorded section, to choose the limits of the live check from real
recordings instead of guesses (coordinator, Dec 26 evening: the open-eyes try must be caught; the false alarm rate
on the good recordings must be known first).

    python3 eye_holdstats.py SESSION_DIR [SESSION_DIR ...] [--json OUT.json] [--good NAME ...] [--bad NAME ...]

Reads every manifest.json under the folders and the live.jsonl next to it (both written by `handrec.py eyes`; the
segments' start_ns/end_ns and live.jsonl's t_ns are the same monotonic clock). Prints one row per section with
Babble's lid (raw and relative to the run's normal open reference), squint and widen, then, for the shut holds, how
many a candidate "eyes are open" limit would have flagged. Reads only; prints numbers, no names; the session folder
names are shown as given. --good / --bad name sessions (folder name substrings) for the false alarm / catch table.
"""
import argparse
import json
import os
import sys

PHASES = ("hold", "count", "ramp", "back", "follow", "rest", "broken")
OPEN_LIMITS = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)      # "open" = the more open eye's lid / reference above this
CLOSE_LIMIT = 0.5                            # "closed by now" for the time to close


def q(xs, p):
    xs = sorted(x for x in xs if isinstance(x, (int, float)))
    if not xs:
        return None
    return round(xs[min(len(xs) - 1, int(p * len(xs)))], 3)


def load_live(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path) as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r.get("t_ns"), (int, float)):
                out.append(r)
    out.sort(key=lambda r: r["t_ns"])
    return out


KEY = "lid_raw"     # Babble's raw lid (the calibrated "lid" stops near 1: eye thread, Dec 26); --key lid for that


def reference(m, segs, live):
    """The run's normal open reference: the manifest's, else the median of the first normal open hold."""
    ref = ((m.get("live") or {}).get("reference")) or None
    if ref and any(isinstance((ref.get(e) or {}).get(KEY), (int, float)) for e in ("left", "right")):
        return {e: (ref.get(e) or {}).get(KEY) for e in ("left", "right")}, "manifest"
    for s in segs:
        if s.get("label") == "normal_open" and s.get("phase") == "hold":
            vals = window(live, s["start_ns"], s["end_ns"])
            r = {e: q([(v.get(e) or {}).get(KEY) for v in vals], 0.5) for e in ("left", "right")}
            if any(r.values()):
                return r, "first normal_open hold"
    return {"left": None, "right": None}, "none"


def window(live, t0, t1):
    return [r for r in live if t0 <= r["t_ns"] <= t1]


def rel(v, ref, e):
    lid, rl = (v.get(e) or {}).get(KEY), ref.get(e)
    if isinstance(lid, (int, float)) and isinstance(rl, (int, float)) and rl > 0:
        return lid / rl
    return None


def more_open(v, ref):
    xs = [x for x in (rel(v, ref, "left"), rel(v, ref, "right")) if x is not None]
    return max(xs) if xs else None


def section_rows(session, mpath):
    with open(mpath) as f:
        m = json.load(f)
    live = load_live(os.path.join(os.path.dirname(mpath), "live.jsonl"))
    segs = [s for s in (m.get("segments") or []) if isinstance(s.get("start_ns"), (int, float))]
    ref, ref_from = reference(m, segs, live)
    rows = []
    for i, s in enumerate(segs):
        if s.get("phase") not in PHASES:
            continue
        vals = window(live, s["start_ns"], s["end_ns"])
        row = dict(session=session, manifest=os.path.relpath(mpath, session), run=s.get("run") or m.get("routine"),
                   i=i, step=s.get("step"), label=s.get("label"), of=s.get("of"), phase=s.get("phase"),
                   dir=s.get("direction"), strength=s.get("strength"), attempt=s.get("attempt"),
                   secs=round((s["end_ns"] - s["start_ns"]) / 1e9, 2), n=len(vals), rule=s.get("rule"),
                   fit_share=s.get("fit_share"), ref_from=ref_from)
        for e in ("left", "right"):
            raw = [(v.get(e) or {}).get(KEY) for v in vals]
            rr = [rel(v, ref, e) for v in vals]
            row[f"lid_{e[0]}_p50"] = q(raw, 0.5)
            row[f"rel_{e[0]}_p10"], row[f"rel_{e[0]}_p50"], row[f"rel_{e[0]}_p90"] = q(rr, .1), q(rr, .5), q(rr, .9)
            row[f"squint_{e[0]}_p50"] = q([(v.get(e) or {}).get("squint") for v in vals], 0.5)
            row[f"widen_{e[0]}_p50"] = q([(v.get(e) or {}).get("widen") for v in vals], 0.5)
        mo = [more_open(v, ref) for v in vals]
        row["more_open_p50"] = q(mo, 0.5)
        row["more_open_p90"] = q(mo, 0.9)
        row["_more_open"] = [x for x in mo if x is not None]
        if s.get("label") == "shut" and s.get("phase") == "hold":
            # time to close: from the start of the settle (the count segment just before) to 0.3 s below CLOSE_LIMIT
            start = segs[i - 1]["start_ns"] if i and segs[i - 1].get("phase") == "count" else s["start_ns"]
            run, t_close = [], None
            for v in window(live, start, s["end_ns"]):
                x = more_open(v, ref)
                if x is not None and x < CLOSE_LIMIT:
                    run.append(v["t_ns"])
                    if run[-1] - run[0] >= 0.3e9:
                        t_close = round((run[0] - start) / 1e9, 2)
                        break
                else:
                    run = []
            row["closed_after_s"] = t_close
            row["settle_s"] = round((s["start_ns"] - start) / 1e9, 2)
        rows.append(row)
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--json")
    ap.add_argument("--good", nargs="*", default=[])
    ap.add_argument("--bad", nargs="*", default=[])
    ap.add_argument("--key", default="lid_raw", choices=("lid_raw", "lid"))
    a = ap.parse_args(argv)
    global KEY
    KEY = a.key
    rows = []
    for d in a.dirs:
        for root, _, files in os.walk(d):
            if "manifest.json" in files:
                rows += section_rows(os.path.basename(os.path.normpath(d)), os.path.join(root, "manifest.json"))
    cols = ["session", "run", "step", "label", "phase", "dir", "strength", "attempt", "secs", "n", "rule",
            "fit_share", "lid_l_p50", "lid_r_p50", "rel_l_p10", "rel_l_p50", "rel_l_p90", "rel_r_p10", "rel_r_p50",
            "rel_r_p90", "more_open_p50", "more_open_p90", "squint_l_p50", "squint_r_p50", "widen_l_p50",
            "widen_r_p50", "closed_after_s", "ref_from"]
    print("\t".join(cols))
    for r in rows:
        print("\t".join("" if r.get(c) is None else str(r.get(c)) for c in cols))
    shut = [r for r in rows if r["label"] == "shut" and r["phase"] == "hold" and r["n"]]
    print(f"\nSHUT HOLDS with live values ({KEY}): {len(shut)}")
    groups = [("good", a.good), ("bad", a.bad)] if (a.good or a.bad) else [("all", [""])]
    for name, keys in groups:
        g = [r for r in shut if any(k in r["session"] for k in keys)]
        if not g:
            continue
        print(f"{name}: {len(g)} shut holds; flagged as OPEN if the more open eye's median lid/ref is above:")
        for lim in OPEN_LIMITS:
            hit = [r for r in g if r["more_open_p50"] is not None and r["more_open_p50"] > lim]
            print(f"  {lim}: {len(hit)} of {len(g)}" + (f"  ({', '.join(r['session'] + ' step ' + str(r['step']) for r in hit)})" if hit else ""))
        allx = [x for r in g for x in r["_more_open"]]
        print(f"  pictures: {len(allx)}; more open eye lid/ref p50 {q(allx, .5)}, p90 {q(allx, .9)}, "
              f"p99 {q(allx, .99)}; closed_after_s: {[r.get('closed_after_s') for r in g]}")
    if a.json:
        with open(a.json, "w") as f:
            json.dump([{k: v for k, v in r.items() if not k.startswith("_")} for r in rows], f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
