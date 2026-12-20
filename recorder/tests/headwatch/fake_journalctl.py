#!/usr/bin/env python3
"""A stand-in for `journalctl -t XRService` in tests (headwatch.py, record_shots.py).

FAKE_JOURNAL_BACKLOG  file of short-unix lines printed for a plain (non -f) call
FAKE_JOURNAL_FOLLOW   file of "+SECONDS message" lines printed by `-f`, each at that many seconds after start,
                      stamped with the real time; then it waits until killed. A line "?PATH|TEXT|message"
                      waits instead until file PATH holds TEXT (an event, not a time: slow runners)
FAKE_JOURNAL_NO_GREP  set: refuse -g like a journalctl built without pattern matching
FAKE_JOURNAL_CALLS    file: each call's arguments are appended (one line per call)
"""
import os, sys, time

args = sys.argv[1:]
if os.environ.get("FAKE_JOURNAL_CALLS"):
    with open(os.environ["FAKE_JOURNAL_CALLS"], "a") as f:
        f.write(" ".join(args) + "\n")
if "-g" in args and os.environ.get("FAKE_JOURNAL_NO_GREP"):
    print("Compiled without pattern matching support", file=sys.stderr)
    sys.exit(1)
if "-f" in args:
    t0 = time.time()
    path = os.environ.get("FAKE_JOURNAL_FOLLOW")
    for line in (open(path) if path else ()):
        if line.startswith("?"):
            fpath, needle, msg = line[1:].rstrip("\n").split("|", 2)
            while True:
                try:
                    if needle in open(fpath).read():
                        break
                except OSError:
                    pass
                time.sleep(0.02)
            print(f"{time.time():.6f} frame XRService[4242]: {msg}", flush=True)
            continue
        if not line.startswith("+"):
            continue
        dt, msg = line[1:].rstrip("\n").split(" ", 1)
        while time.time() < t0 + float(dt):
            time.sleep(0.02)
        print(f"{time.time():.6f} frame XRService[4242]: {msg}", flush=True)
    while True:
        time.sleep(1)
path = os.environ.get("FAKE_JOURNAL_BACKLOG")
for line in (open(path) if path else ()):
    if line[:1].isdigit():
        sys.stdout.write(line)
