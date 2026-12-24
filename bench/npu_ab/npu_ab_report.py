#!/usr/bin/env python3
"""Report for an npu_ab.sh run: per arm (A = 1.2 CPU, B = 1.2 + PR 14 NPU, C = B + our NPU changes), from the
tracker's own 10 s log lines inside each "hands up" window.

    python3 npu_ab_report.py RESULT_DIR_OR_TAR [--out report.md]

Reads marks.tsv (run, arm, start_unix, end_unix, battery[, planned_s, full]) and journal.txt (journalctl -o short-unix). A 10 s line
counts for a run when the whole 10 s it covers lies inside that run's window (its time stamp at least 10 s after
the window starts, and not after it ends). Per window:
  battery: "X W avg (lo to hi), STATUS; tracker CPU N% of one core"
  "... sets/s tracked, backend X ms avg / Y max ..."
  "backend spread: p50 X ms, p95 Y ms over N sets; hands in packets: left L%, right R% of P packets"
  "cdsp_hmx: N runs, X ms mean, F failed (last 10 s)"  (C only)
Events inside the window: "dropout watch: ..." lines (a hand missing > 200 ms, or no packets > 200 ms), NPU errors
(umetrack error lines, cdsp_hmx unavailable / failed lines). Prints medians per arm, the spread between that arm's
runs, and a per-run table. Only measured numbers; nothing is estimated.

Cut-off parts (a run stopped early) never count: a part counts only when marks.tsv says full=1, or, for marks from
before that column, when it lasted at least 95% of the longest part in the file. Cut parts are listed and left out.
--skip-runs 4,5 leaves out runs by number as well.
"""
import argparse
import io
import json
import os
import re
import statistics
import sys
import tarfile

RE_BATT = re.compile(r"battery: (-?[\d.]+) W avg \((-?[\d.]+) to (-?[\d.]+)\), ([^;(]+?)(?: \(on a cable[^)]*\))?(?:; tracker CPU (\d+)% of one core)?$")
RE_CPU_ONLY = re.compile(r"battery: tracker CPU (\d+)% of one core")
RE_BACKEND = re.compile(r"([\d.]+) sets/s tracked, backend ([\d.]+) ms avg / ([\d.]+) max")
RE_SPREAD = re.compile(r"backend spread: p50 ([\d.]+) ms, p95 ([\d.]+) ms over (\d+) sets; hands in packets: "
                       r"(?:left (\d+)%, right (\d+)% of (\d+) packets|no packets)")
RE_NPU = re.compile(r"cdsp_hmx: (\d+) runs, ([\d.]+) ms mean, (\d+) failed")
RE_DROP = re.compile(r"dropout watch: (?:(left|right) hand was missing from the packets for (\d+) ms|no hand packets sent for (\d+) ms)")
# NPU trouble: the fallback lines, and umetrack's error line (printed when the error text changes, so B's count is a
# lower bound; C also has the per-10 s failure counter).
RE_NPU_ERR = re.compile(r"cdsp_hmx unavailable|cdsp_hmx failed|cdsp_hmx: \d+ consecutive failures|fallback from cdsp_hmx|umetrack: .*(?:cdsp|CDSP|VTCM|dsp_service|DMA-BUF)|whole network runs in ONNX")
RE_TS = re.compile(r"^(\d+\.\d+) \S+ [^:]+: (.*)$")


def read_result(path):
    """-> (marks list of dicts, journal lines [(t, text)])"""
    files = {}
    if os.path.isdir(path):
        for n in ("marks.tsv", "journal.txt"):
            with open(os.path.join(path, n), encoding="utf-8", errors="replace") as f:
                files[n] = f.read()
    else:
        with tarfile.open(path) as t:
            for m in t.getmembers():
                b = os.path.basename(m.name)
                if b in ("marks.tsv", "journal.txt") and m.isfile():
                    files[b] = t.extractfile(m).read().decode("utf-8", "replace")
    marks = []
    for i, line in enumerate(files.get("marks.tsv", "").splitlines()):
        p = line.split("\t")
        if i == 0 or len(p) < 4:
            continue
        marks.append(dict(run=int(p[0]), arm=p[1], start=float(p[2]), end=float(p[3]), battery=p[4] if len(p) > 4 else "",
                          planned=float(p[5]) if len(p) > 6 else None, full=(p[6] == "1") if len(p) > 6 else None))
    lines = []
    for line in files.get("journal.txt", "").splitlines():
        m = RE_TS.match(line)
        if m:
            lines.append((float(m.group(1)), m.group(2)))
    return marks, lines


def windows(mark, lines):
    """10 s values fully inside the run, plus events inside it."""
    w = dict(watts=[], cpu=[], backend_avg=[], backend_max=[], sets_s=[], p50=[], p95=[], sets=[], left=[], right=[],
             npu_runs=0, npu_fail=0, npu_ms=[], drops=0, drop_ms=[], npu_errors=0, status=set())
    for t, text in lines:
        inside_10s = mark["start"] + 10.0 <= t <= mark["end"] + 0.5
        inside = mark["start"] <= t <= mark["end"] + 0.5
        if inside_10s:
            m = RE_BATT.search(text)
            if m:
                # The tracker logs the battery's flow: negative while discharging (1.2 on the Frame). The draw is its size.
                w["watts"].append(abs(float(m.group(1))))
                w["status"].add(m.group(4).strip())
                if m.group(5):
                    w["cpu"].append(int(m.group(5)))
            else:
                m = RE_CPU_ONLY.search(text)
                if m:
                    w["cpu"].append(int(m.group(1)))
            m = RE_BACKEND.search(text)
            if m:
                w["sets_s"].append(float(m.group(1)))
                w["backend_avg"].append(float(m.group(2)))
                w["backend_max"].append(float(m.group(3)))
            m = RE_SPREAD.search(text)
            if m:
                w["p50"].append(float(m.group(1)))
                w["p95"].append(float(m.group(2)))
                w["sets"].append(int(m.group(3)))
                if m.group(4) is not None:
                    w["left"].append(int(m.group(4)))
                    w["right"].append(int(m.group(5)))
            m = RE_NPU.search(text)
            if m:
                w["npu_runs"] += int(m.group(1))
                w["npu_ms"].append(float(m.group(2)))
                w["npu_fail"] += int(m.group(3))
        if inside:
            m = RE_DROP.search(text)
            if m:
                w["drops"] += 1
                w["drop_ms"].append(int(m.group(2) or m.group(3)))
            if RE_NPU_ERR.search(text):
                w["npu_errors"] += 1
    w["minutes"] = (mark["end"] - mark["start"]) / 60.0
    w["windows"] = len(w["backend_avg"])
    return w


def split_cut(marks, skip=()):
    """-> (parts that count, [(mark, reason)] left out). A part counts only if it ran its whole planned time."""
    longest = max((m["end"] - m["start"] for m in marks), default=0.0)
    keep, out = [], []
    for m in marks:
        dur = m["end"] - m["start"]
        if m["run"] in skip:
            out.append((m, f"left out on request ({dur:.0f} s)"))
        elif m.get("full") is False:
            out.append((m, f"cut off at {dur:.0f} s of {m['planned']:.0f} s"))
        elif m.get("full") is None and dur < 0.95 * longest:
            out.append((m, f"cut off at {dur:.0f} s (the full parts lasted {longest:.0f} s)"))
        else:
            keep.append(m)
    return keep, out


def med(v):
    return statistics.median(v) if v else None


def fmt(v, nd=1, unit=""):
    return "-" if v is None else f"{v:.{nd}f}{unit}"


def summarize(marks, lines):
    runs = []
    for mk in marks:
        w = windows(mk, lines)
        runs.append(dict(mark=mk, w=w))
    arms = {}
    for r in runs:
        a = arms.setdefault(r["mark"]["arm"], dict(runs=[], all={k: [] for k in ("watts", "cpu", "backend_avg", "backend_max", "p50", "p95", "left", "right", "sets_s")},
                                                   drops=0, minutes=0.0, npu_runs=0, npu_fail=0, npu_errors=0, status=set()))
        a["runs"].append(r)
        for k in a["all"]:
            a["all"][k] += r["w"][k]
        a["drops"] += r["w"]["drops"]
        a["minutes"] += r["w"]["minutes"]
        a["npu_runs"] += r["w"]["npu_runs"]
        a["npu_fail"] += r["w"]["npu_fail"]
        a["npu_errors"] += r["w"]["npu_errors"]
        a["status"] |= r["w"]["status"]
    return runs, arms


NAMES = {"A": "A: 1.2, ncnn_int8 (CPU)", "B": "B: 1.2 + PR 14, cdsp_hmx", "C": "C: B + our NPU changes, cdsp_hmx",
         "D": "D: 1.2 + PR 14 as of Dec 24 (mask, fallback), cdsp_hmx"}


def report(marks, lines, skip=()):
    marks, left_out = split_cut(marks, skip)
    runs, arms = summarize(marks, lines)
    out = ["# NPU A/B/C on the Steam Frame", "",
           f"{len(runs)} runs, order {''.join(r['mark']['arm'] for r in runs)}. Values are medians of the tracker's 10 s "
           "log lines that lie fully inside each arm's \"hands up\" windows; \"runs\" shows each run's median, to see "
           "how much repeats differ.", "",
           "| Arm | 10 s windows | Sets/s tracked | Power draw (W) | Tracker CPU (% of one core) | Backend avg (ms) | Backend p95 (ms) | "
           "Hands in packets L / R | Dropouts > 200 ms | NPU failed runs / errors | Battery |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm in sorted(arms):
        a = arms[arm]
        al = a["all"]
        per_run = lambda k, nd=1: ", ".join(fmt(med(r["w"][k]), nd) for r in a["runs"])
        npu = "-" if arm == "A" else (f"{a['npu_fail']} of {a['npu_runs']} / {a['npu_errors']}" if arm in ("C", "D") else f"n/a (no counter) / {a['npu_errors']}")
        out.append(f"| {NAMES.get(arm, arm)} | {sum(r['w']['windows'] for r in a['runs'])} | {fmt(med(al['sets_s']))} | {fmt(med(al['watts']), 2)} (runs {per_run('watts', 2)}) | "
                   f"{fmt(med(al['cpu']), 0)} (runs {per_run('cpu', 0)}) | {fmt(med(al['backend_avg']))} | "
                   f"{fmt(med(al['p95']), 2)} (worst window {fmt(max(al['p95']) if al['p95'] else None, 2)}) | "
                   f"{fmt(med(al['left']), 0, '%')} / {fmt(med(al['right']), 0, '%')} | "
                   f"{a['drops']} in {a['minutes']:.1f} min | {npu} | {', '.join(sorted(a['status'])) or '-'} |")
    out += ["", "## Per run", "", "| Run | Arm | Windows | W | CPU % | Backend avg | p95 | Hands L/R | Dropouts | Battery at end |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for r in runs:
        w = r["w"]
        out.append(f"| {r['mark']['run']} | {r['mark']['arm']} | {w['windows']} | {fmt(med(w['watts']), 2)} | {fmt(med(w['cpu']), 0)} | "
                   f"{fmt(med(w['backend_avg']))} | {fmt(med(w['p95']), 2)} | {fmt(med(w['left']), 0)}/{fmt(med(w['right']), 0)} | "
                   f"{w['drops']}{' (' + ', '.join(str(x) for x in w['drop_ms']) + ' ms)' if w['drop_ms'] else ''} | {r['mark']['battery'] or '-'} |")
    if left_out:
        out += ["", "## Left out", ""] + [f"- run {m['run']} (arm {m['arm']}): {why}" for m, why in left_out]
    warn = []
    for arm, a in arms.items():
        if any(s != "Discharging" for s in a["status"]):
            warn.append(f"arm {arm}: battery status {sorted(a['status'])}: power is not the real draw on a cable")
        n = sum(r["w"]["windows"] for r in a["runs"])
        if n < 3:
            warn.append(f"arm {arm}: only {n} full 10 s windows")
        low = sum(1 for l, r in zip(a["all"]["left"], a["all"]["right"]) if min(l, r) < 90)
        if low:
            warn.append(f"arm {arm}: {low} of {len(a['all']['left'])} windows had a hand in fewer than 90% of packets "
                        "(less tracking work in those windows: its CPU, power and backend numbers are not like for like)")
        if len(a["runs"]) < 2:
            warn.append(f"arm {arm}: one part only, so no repeat to show how much parts differ")
    sh = {arm: med(a["all"]["left"] + a["all"]["right"]) for arm, a in arms.items()}
    if len([v for v in sh.values() if v is not None]) > 1:
        lo, hi = min(v for v in sh.values() if v is not None), max(v for v in sh.values() if v is not None)
        if hi - lo > 20:
            warn.append(f"hands were in view a different share of the time per arm ({', '.join(f'{k} {v:.0f}%' for k, v in sorted(sh.items()) if v is not None)}): compare with care")
    if warn:
        out += ["", "## Warnings", ""] + [f"- {x}" for x in warn]
    return "\n".join(out) + "\n", dict(runs=[dict(r["mark"], windows=r["w"]["windows"]) for r in runs],
                                       left_out=[m["run"] for m, _ in left_out])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("result")
    ap.add_argument("--out")
    ap.add_argument("--skip-runs", default="", help="run numbers to leave out, e.g. 4,5")
    a = ap.parse_args(argv)
    marks, lines = read_result(a.result)
    if not marks:
        print("no finished runs in marks.tsv", file=sys.stderr)
        return 1
    skip = {int(x) for x in a.skip_runs.split(",") if x.strip()}
    md, _ = report(marks, lines, skip)
    if a.out:
        with open(a.out, "w") as f:
            f.write(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
