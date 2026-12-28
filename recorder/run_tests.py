"""The recorder's unit tests, several test files at once (CI took ~16 of its 17 minutes running them one after
another, Dec 27). Same tests, same unittest runner, same pass rule as

    python3 -m unittest discover -s recorder -p 'test_*.py' -t recorder
    python3 -m unittest discover -s recorder/handrec -p 'test_*.py' -t recorder/handrec

but each test file runs in its own process, with its own XDG_RUNTIME_DIR and TMPDIR (the eye recording lock lives
there; two files sharing it clash). The number of tests that ran must equal the number those two commands find, or
it fails. Usage: python3 recorder/run_tests.py [--jobs N] [--only PATTERN ...]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
DIRS = (HERE, os.path.join(HERE, "handrec"))

CHILD = r"""
import json, sys, time, unittest
sys.path.insert(0, ".")
t0 = time.time()
suite = unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])
want = suite.countTestCases()
r = unittest.TextTestRunner(stream=sys.stderr, verbosity=1).run(suite)
print("RESULT " + json.dumps(dict(want=want, ran=r.testsRun, failures=len(r.failures), errors=len(r.errors),
                                  skipped=len(r.skipped), ok=r.wasSuccessful(), seconds=round(time.time() - t0, 1))))
"""

CLASSES = r"""
import sys, unittest
sys.path.insert(0, ".")
s = unittest.defaultTestLoader.loadTestsFromName(sys.argv[1])
names = []
def walk(x):
    for t in x:
        if isinstance(t, unittest.TestSuite):
            walk(t)
        else:
            n = type(t).__name__
            if n not in names:
                names.append(n)
walk(s)
print(" ".join(names))
"""
SPLIT = ()
# files to run as one process per test class. Empty: tried Dec 27, it saved 16 s of 307 (test_handrec's Flow class
# alone takes ~287 s) and a class name used twice in one file (test_handrec has two "Voice") can't be loaded alone

SOLO = ("test_record_poses",)
# run alone after the others (Dec 27, CI on b983442): its stand-in camera reuses 3 shared buffers at 60 fps, and with
# other files busy record_poses copied a frame after it had been overwritten (luma of seq + 3): a real check of a
# torn frame, but caused by this runner's load, not by the change being tested

COUNT = r"""
import sys, unittest
print(unittest.defaultTestLoader.discover(".", pattern="test_*.py", top_level_dir=".").countTestCases())
"""


def files(only=None):
    out = []
    for d in DIRS:
        for f in sorted(os.listdir(d)):
            if f.startswith("test_") and f.endswith(".py") and (not only or any(o in f for o in only)):
                out.append((d, f[:-3]))
    return out


def units(d, mod):
    """[name]: the file, or for a SPLIT file each of its test classes (mod.Class)."""
    if mod not in SPLIT:
        return [mod]
    r = subprocess.run([sys.executable, "-c", CLASSES, mod], cwd=d, capture_output=True, text=True)
    names = r.stdout.split()
    return [f"{mod}.{c}" for c in names] if r.returncode == 0 and names else [mod]


def discover_count(d):
    r = subprocess.run([sys.executable, "-c", COUNT], cwd=d, capture_output=True, text=True)
    try:
        return int(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        sys.stderr.write(r.stdout + r.stderr)
        return None


def run_one(d, mod):
    tmp = tempfile.mkdtemp(prefix=f"rt-{mod.replace('.', '-')}-")
    env = dict(os.environ, XDG_RUNTIME_DIR=tmp, TMPDIR=tmp)
    t0 = time.time()
    r = subprocess.run([sys.executable, "-c", CHILD, mod], cwd=d, env=env, capture_output=True, text=True)
    shutil.rmtree(tmp, ignore_errors=True)
    res = None
    for line in r.stdout.splitlines():
        if line.startswith("RESULT "):
            res = json.loads(line[7:])
    if res is None:
        res = dict(want=None, ran=0, failures=0, errors=1, skipped=0, ok=False, seconds=round(time.time() - t0, 1))
    res.update(dir=os.path.relpath(d, os.path.dirname(HERE)), mod=mod.split(".")[0], unit=mod, rc=r.returncode,
               log=(r.stdout + r.stderr) if (not res["ok"] or r.returncode) else "")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--only", nargs="*", help="only test files whose name contains one of these (no count check)")
    a = ap.parse_args(argv)
    t0 = time.time()
    todo = files(a.only)
    # the biggest files first, so a long one doesn't start last (file size is only a rough guess of the time)
    todo.sort(key=lambda dm: -os.path.getsize(os.path.join(dm[0], dm[1] + ".py")))
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        todo = [(d, u) for (d, m), us in zip(todo, ex.map(lambda dm: units(*dm), todo)) for u in us]
    solo = [dm for dm in todo if dm[1].split(".")[0] in SOLO]
    todo = [dm for dm in todo if dm not in solo]
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as ex:
        found = None if a.only else ex.submit(lambda: [discover_count(d) for d in DIRS])
        results = list(ex.map(lambda dm: run_one(*dm), todo))
        if found is not None:
            found.result()
    results += [run_one(*dm) for dm in solo]
    bad = [r for r in results if not r["ok"] or r["rc"]]
    for r in bad:
        print(f"\n===== {r['dir']}/{r['unit']} =====\n{r['log']}")
    per = {}
    for r in results:                   # per file: the sum of its parts (a split file ran in several processes)
        f = per.setdefault((r["dir"], r["mod"]), dict(seconds=0.0, ran=0, bad=False, longest=0.0))
        f["seconds"] += r["seconds"]
        f["longest"] = max(f["longest"], r["seconds"])
        f["ran"] += r["ran"]
        f["bad"] = f["bad"] or r in bad
    print("\nseconds  longest  tests  file   (seconds: all its processes together)")
    for (d, m), f in sorted(per.items(), key=lambda kv: -kv[1]["seconds"]):
        print(f"{f['seconds']:7.1f}  {f['longest']:7.1f}  {f['ran']:5d}  {d}/{m}.py" + ("  FAILED" if f["bad"] else ""))
    ran = sum(r["ran"] for r in results)
    print(f"\n{ran} tests in {len(per)} files ({len(results)} processes), {time.time() - t0:.0f} s with {a.jobs} "
          f"at once; failed: {len(bad)}")
    if found is not None:
        counts = found.result()
        want = sum(c for c in counts if c is not None) if None not in counts else None
        print(f"discover finds {want} tests ({' + '.join(str(c) for c in counts)})")
        if want != ran:
            print("FAILED: not every test ran (or more ran than discover finds)")
            return 1
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
