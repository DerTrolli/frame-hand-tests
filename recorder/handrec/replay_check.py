#!/usr/bin/env python3
"""Offline replay of the live hand check on recorded sessions (PC; Dec 18).

For every staged take: after each spoken step (once the 1.2 s glide is over) it takes the lower cameras' frames twice a
second, as the recorder would, sends them to fht_findcheck (the x64 build from the CI run) and judges each hand with
handcheck.py against the ghost goal of that step. Prints per take how often each hand was "in place" and a total.
People followed the card in these takes, so most steps should come out in place; a low take is either a bad
projection, a wrong tolerance or a person who did something else (look at the take).

  python3 replay_check.py --helper ~/fht-findcheck-x64/fht_findcheck SESSION_DIR [...] [--tol 0.12] [--json out.json]
"""
import argparse, csv, json, os, sys, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import findcheck  # noqa: E402
import ghost  # noqa: E402
import handcheck  # noqa: E402
import record_shots as rs  # noqa: E402

STEP_S = 0.5


def said_of(st):
    out = ghost.earlier_words(st.get("shot")) + [st.get("instruction") or ""]
    return out + (st.get("cues") or [])[:st["cue"] + 1]


def frames(tdir):
    """node -> sorted [(t_s from the take's first frame, w, h, offset)], and a reader."""
    rows = {}
    with open(os.path.join(tdir, "frames.csv")) as f:
        for r in csv.DictReader(f):
            rows.setdefault(r["node"], []).append((int(r["timestamp_ns"]), int(r["width"]), int(r["height"]),
                                                   int(r["file_offset"])))
    t0 = min(r[0][0] for r in rows.values()) if rows else 0
    out = {n: sorted(((ts - t0) / 1e9, w, h, o) for ts, w, h, o in v) for n, v in rows.items()}
    cache = {}

    def read(node, w, h, off):
        p = os.path.join(tdir, f"cam{node}.raw")
        if os.path.exists(p):
            with open(p, "rb") as fh:
                fh.seek(off)
                return fh.read(w * h)
        if node not in cache:
            with open(p + ".z", "rb") as fh:
                cache[node] = zlib.decompress(fh.read())
        return cache[node][off:off + w * h]
    return out, read


def brightest_near(rows, t, read, node):
    """The brighter of the two frames nearest t (the cameras alternate lit and dark frames)."""
    near = sorted(rows, key=lambda r: abs(r[0] - t))[:2]
    best = None
    for ts, w, h, off in near:
        img = read(node, w, h, off)
        if len(img) == w * h:
            lvl = sum(img[::4099])
            if best is None or lvl > best[0]:
                best = (lvl, ts, w, h, img)
    return best


SHEETS_PER_TAKE = 6


def draw_sheet(path, frames_now, cams, trace, calib):
    """A miss as a picture: each lower camera at half size, the goal (cross + tolerance circle, blue L / orange R)
    and the finder's boxes (white = usable, grey = not)."""
    from canvas import Canvas, Image
    import theme
    tiles = sorted(frames_now)
    if not tiles:
        return
    W = sum(frames_now[c][0] // 2 for c in tiles) + 10 * (len(tiles) - 1)
    H = max(frames_now[c][1] // 2 for c in tiles)
    cv = Canvas(W, H, (0, 0, 0))
    x = 0
    for cam in tiles:
        w, h, img = frames_now[cam]
        cv.image(Image.from_gray(w, h, img, w // 2, h // 2), x, 0)
        for b in (cams.get(cam) or {}).get("boxes") or ():
            col = (255, 255, 255) if int(b[6]) & 1 or b[4] >= handcheck.FIRST_SURE else (120, 120, 120)
            x0, y0, x1, y1 = (int(v / 2) for v in b[:4])
            for rx, ry, rw, rh in ((x0, y0, x1 - x0, 2), (x0, y1 - 2, x1 - x0, 2), (x0, y0, 2, y1 - y0), (x1 - 2, y0, 2, y1 - y0)):
                cv.rect(x + rx, ry, max(rw, 1), max(rh, 1), col)
        for c in trace:
            if c["cam"] != cam:
                continue
            u, v = c["goal"][0] / 2, c["goal"][1] / 2
            col = theme.BLUE if c["side"] == "left" else theme.ACCENT
            r = int(handcheck.TOL * w / 2)
            for a in range(0, 360, 6):         # the tolerance circle, dotted
                import math
                px, py = u + r * math.cos(math.radians(a)), v + r * math.sin(math.radians(a))
                cv.rect(x + int(px) - 1, int(py) - 1, 3, 3, col)
            cv.rect(x + int(u) - 10, int(v) - 1, 20, 3, col)
            cv.rect(x + int(u) - 1, int(v) - 10, 3, 20, col)
        x += w // 2 + 10
    cv.png(path, level=6)


def replay(sdir, helper, tol, log, clock=None, sheet_dir=None, trace_f=None):
    man = json.load(open(os.path.join(sdir, "manifest.json")))
    roles = {n: c.get("role", "") for n, c in (man.get("cameras") or {}).items()}
    lower = {r: n for n, r in roles.items() if r in handcheck.LOWER}
    calib = ghost.load_calibration(os.path.join(sdir, "xrservice.json"))
    posture = man.get("position") or "sitting"
    shots = {s["id"]: s for s in rs.SHOTS}
    hc = handcheck.HandCheck(sdir, posture, calib)
    handcheck.TOL = tol
    out = []
    clock = clock if clock is not None else [0.0]
    sheets = {}      # a rising clock for the helper across takes (its gate)
    for pose in man.get("poses", []):
        sh = shots.get(pose["id"])
        cues = (pose.get("extra") or {}).get("cues")
        tdir = os.path.join(sdir, pose["id"])
        if not sh or not sh.get("targets") or not cues or not os.path.exists(os.path.join(tdir, "frames.csv")):
            continue
        rows, read = frames(tdir)
        end = max(r[-1][0] for r in rows.values())
        tally, misses = {}, {}
        for k, (t_k, _text) in enumerate(cues):
            if k >= len(sh["targets"]):
                break
            t_next = cues[k + 1][0] if k + 1 < len(cues) else end
            st = dict(shot=sh["id"], phase="recording", hands=sh["hands"], instruction=sh["text"],
                      cues=[c["text"] for c in sh["cues"]], cue=k, targets=sh["targets"][k], since=t_k)
            said = said_of(st)
            t = t_k + handcheck.GLIDE_S
            while t < t_next:
                cams, frames_now = {}, {}
                for cam, node in lower.items():
                    if node not in rows:
                        continue
                    got = brightest_near(rows[node], t, read, node)
                    if not got:
                        continue
                    _, ts, w, h, img = got
                    frames_now[cam] = (w, h, img)
                    ans = helper.ask(cam, w, h, img, t=clock[0] + ts)
                    if ans is None:
                        raise SystemExit("the helper stopped")
                    cams[cam] = dict(w=w, h=h, boxes=[[b["x0"], b["y0"], b["x1"], b["y1"], b["score"], b["p_right"],
                                                       b["gate"]] for b in ans[0]])
                judged = hc.judge(st, dict(time=t, cams=cams), said)
                if trace_f:
                    trace_f.write(json.dumps(dict(session=os.path.basename(sdir), take=pose["id"], cue=k,
                                                  t=round(t, 2), ok=judged, checks=hc.last_trace,
                                                  boxes={c: v["boxes"] for c, v in cams.items()})) + "\n")
                if sheet_dir and sheets.get(pose["id"], 0) < SHEETS_PER_TAKE and not all(judged.values()):
                    sheets[pose["id"]] = sheets.get(pose["id"], 0) + 1
                    draw_sheet(os.path.join(sheet_dir, f"{os.path.basename(sdir)}_{pose['id']}_{k}_{t:.1f}.png"),
                               frames_now, cams, hc.last_trace, calib)
                for side, ok in judged.items():
                    a = tally.setdefault(side, [0, 0])
                    a[0] += bool(ok)
                    a[1] += 1
                    if not ok:      # why: no box at all, nearest box too far (and how far), or near but not usable
                        near = [c["near"] for c in hc.last_trace if c["side"] == side and c["near"]]
                        best = min(near, key=lambda n: n[0]) if near else None
                        why = ("no box" if best is None else "near, not usable" if best[0] <= 1.0 else
                               "1-2x tolerance off" if best[0] < 2 else "far off")
                        m = misses.setdefault(side, {})
                        m[why] = m.get(why, 0) + 1
                t += STEP_S
        clock[0] += end + 10.0
        line = dict(session=os.path.basename(sdir), take=pose["id"], misses=misses, **{s: v for s, v in tally.items()})
        out.append(line)
        log(f"{line['session']} {pose['id']:32s} " + "  ".join(f"{s} {a}/{n}" for s, (a, n) in sorted(tally.items()))
            + ("   misses: " + "; ".join(f"{s} " + ", ".join(f"{k} {v}" for k, v in sorted(m.items()))
                                         for s, m in sorted(misses.items())) if misses else ""))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sessions", nargs="+")
    ap.add_argument("--helper", required=True, help="fht_findcheck (x64 build on the PC)")
    ap.add_argument("--tol", type=float, default=handcheck.TOL, help="fraction of the picture width")
    ap.add_argument("--json", help="write the per-take results here")
    ap.add_argument("--model", help="finder model for the helper (default: its own lookup)")
    ap.add_argument("--trace", help="JSON lines: every check with the goal, the nearest box and all boxes")
    ap.add_argument("--sheets", help="folder: up to 6 pictures per take of checks that missed (goal, tolerance, boxes)")
    ap.add_argument("--threshold", help="with --model: the run's threshold (r3_all: 0.40)")
    a = ap.parse_args(argv)
    extra = (["--model", a.model] if a.model else []) + (["--threshold", a.threshold] if a.threshold else [])
    helper = findcheck.Helper(a.helper, args=extra)
    if not helper.ok:
        return 1
    res = []
    trace_f = open(a.trace, "w") if a.trace else None
    try:
        for s in a.sessions:
            try:
                if a.sheets:
                    os.makedirs(a.sheets, exist_ok=True)
                res += replay(s, helper, a.tol, print, sheet_dir=a.sheets, trace_f=trace_f)
            except (OSError, ValueError, KeyError) as e:
                print(f"{s}: skipped ({e})")
    finally:
        helper.close()
        if trace_f:
            trace_f.close()
    tot = {}
    for r in res:
        for side in ("left", "right"):
            if side in r:
                t = tot.setdefault(side, [0, 0])
                t[0] += r[side][0]
                t[1] += r[side][1]
    print("TOTAL " + "  ".join(f"{s} {a}/{n} = {100 * a / max(n, 1):.1f}% in place" for s, (a, n) in sorted(tot.items())))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(dict(tol=a.tol, takes=res, total=tot), f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
