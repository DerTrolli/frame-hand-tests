#!/usr/bin/env python3
"""Writes the morning findings file from what exists on disk: chain progress, every finished run's scores, the shard A/B,
the compare table, labelling results, the rim test, and (best effort, short timeout) the laptop runs. Safe to run any time,
any number of times, with missing pieces. Read-only apart from the output file.

    python3 morning_report.py --out ~/handtrain/MORNING.md
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time

HOME = os.path.expanduser("~")


def read(p, n=None):
    try:
        with open(p) as f:
            t = f.read()
        return t if n is None else "\n".join(t.splitlines()[-n:])
    except OSError:
        return ""


def metrics(run):
    try:
        with open(os.path.join(run, "metrics.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def row(run):
    m = metrics(run)
    name = os.path.basename(run)
    if not m:
        return f"| {name} | (no metrics: running or failed) | | | | | |"
    c = m.get("check", {})
    ea = f"{c.get('empty_alarm', 0)}/{c.get('empty_frames', 0)}"
    return (f"| {name} | {c.get('recall', 0) * 100:.1f} | {c.get('precision', 0) * 100:.1f} | {c.get('side_acc', 0) * 100:.1f} | "
            f"{ea} | {m.get('training_pictures', '?')} | {m.get('minutes', '?')} min, onnx {str(m.get('onnx', '?'))[:12]} |")


def table(runs):
    head = ["| Run | Found % | Boxes right % | Side right % | No-hand false alarms | Train pictures | Time |", "|---|---|---|---|---|---|---|"]
    return "\n".join(head + [row(r) for r in runs])


def laptop(cmd_timeout=25):
    try:
        out = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "lab",
                              "for d in ~/lab/runs/q20_s* ~/lab/runs/r3_gpu; do echo \"== $d\"; cat $d/metrics.json 2>/dev/null | head -c 1500; echo; done"],
                             capture_output=True, text=True, timeout=cmd_timeout)
        return out.stdout.strip() or "(laptop answered nothing)"
    except Exception as e:  # network drop at night is normal
        return f"(laptop not reachable now: {type(e).__name__})"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HOME, "handtrain", "MORNING.md"))
    ap.add_argument("--runs", default="/var/home/trolli/hand-runs")
    ap.add_argument("--o", default=os.path.join(HOME, "handtrain", "overnight"))
    ap.add_argument("--rim", default=os.path.join(HOME, "handtrain", "rimtest"))
    ap.add_argument("--labelq", default=os.path.join(HOME, "handtrain", "labelq18"))
    ap.add_argument("--no-laptop", action="store_true")
    a = ap.parse_args(argv)
    L = [f"# Morning findings, written {time.strftime('%Y-%m-%d %H:%M')} (rewritten every 30 min and at the end)", ""]
    prog = read(os.path.join(a.o, "progress.txt"))
    failed = [ln for ln in prog.splitlines() if "FAILED" in ln or "skipped" in ln or "refus" in ln]
    L += ["## Problems (FAILED / skipped lines of the chain)", ""] + (failed or ["none"]) + ["", "## Chain progress (last 40 lines)", "", "```", read(os.path.join(a.o, "progress.txt"), 40), "```", ""]
    runs = sorted(glob.glob(os.path.join(a.runs, "r3_*")) + glob.glob(os.path.join(a.runs, "rim_ft_*")))
    L += ["## Finished and running PC runs", "", table(runs), "",
          "Scores are on each run's own check pictures (holdout sessions where named). Same data and seed, different input: compare rows with the same holdout name only.", ""]
    raw = [r for r in runs if "r3_raw_darkbed_s1" in r]
    sh = [r for r in runs if "r3_shard_darkbed_s1" in r]
    L += ["## Shard A/B (all frames vs every third frame, same holdout, seed, steps)", ""]
    L += [table(raw + sh)] if raw or sh else ["not run yet"]
    L += ["", "## Raw against compressed (R3-COMPARE.md)", "", read(os.path.join(a.o, "R3-COMPARE.md")) or "not written yet", ""]
    done, bad = read(os.path.join(a.labelq, "done.txt")).split(), read(os.path.join(a.labelq, "failed.txt")).split()
    L += ["## Labelling of the Dec 18 sessions", "", f"done: {len(done)}  {', '.join(done)}", f"failed entries: {len(bad)}  {', '.join(sorted(set(bad)))}",
          "", "```", read(os.path.join(a.labelq, "log.txt"), 15), "```", ""]
    L += ["## Rim test (fine-tune on rim hands)", ""]
    rim = sorted(glob.glob(os.path.join(a.rim, "base_*.json")))
    for p in rim:
        try:
            m = json.load(open(p))["all"]
            L.append(f"- {os.path.basename(p)}: found {m['recall'] * 100:.1f}, boxes {m['precision'] * 100:.1f}, side {m['side_acc'] * 100:.1f}, empty alarms {m['empty_alarm']}/{m['empty_frames']}")
        except Exception:
            L.append(f"- {os.path.basename(p)}: unreadable")
    L += [] if rim else ["not run yet"]
    L += ["", "## Laptop runs", "", "```", "(skipped)" if a.no_laptop else laptop(), "```", ""]
    try:
        df = subprocess.run(["df", "-h", "/var/home/trolli"], capture_output=True, text=True, timeout=10).stdout
        fm = subprocess.run(["free", "-g"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        df = fm = ""
    L += ["## Machine", "", "```", df.strip(), fm.strip(), "```", ""]
    tmp = a.out + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(L) + "\n")
    os.replace(tmp, a.out)
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
