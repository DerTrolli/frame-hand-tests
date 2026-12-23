#!/usr/bin/env python3
"""Independent, read-only check of shrink_session.py output. Imports nothing from this repo (numpy + ffmpeg only).

    python3 -I independent_check.py RAW_SESSION_DIR OUT_SESSION_DIR [--samples 30] [--full-sha]

Reads the raw frames itself from frames.csv offsets (.raw by seek, .raw.z by zlib) and decodes the .mkv itself with ffmpeg.
Per take and camera it checks:
  A completeness: output take exists, frames.csv byte-identical, compressed.json + the camera's file present, sha256 of the mkv equals
    compressed.json, no .part files/folders, camera list equal to the raw take's (--full-sha also re-hashes the raw source file)
  B every 3rd: kept list sorted/unique/in range; decoded frame count == len(kept); gap histogram; kept/total flagged outside 0.28-0.40
  B2 with --labels DIR [DIR...] (exact rule, replaces the 0.28-0.40 band): kept must equal (own re-implementation of the every-3rd picks,
    dark exposures skipped) UNION (frames those label folders name for this camera, rows by node or, without a node, by camera role through the
    session manifest.json). So every kept frame beyond the every-3rd run is a named frame, and every named frame is kept.
  C right picture: EVERY kept frame's decoded picture is compared with raw frame kept[i] (PSNR; the minimum is reported). For a sample
    (first, last, frames next to dropped dark frames, random) it must also be closer to raw[k] than to raw[k-1] and raw[k+1].
    Takes whose neighbours are not distinguishable from the codec noise (near-static) are reported separately, not as failures.
Exit status 1 on any PROBLEM line.
"""
import argparse
import collections
import csv
import hashlib
import json
import os
import random
import subprocess
import sys
import zlib

import numpy as np


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def read_csv(path):
    rows = collections.defaultdict(list)
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            rows[r["node"]].append((int(r["width"]), int(r["height"]), int(r["file_offset"])))
    return rows


def raw_bytes(tdir, node):
    for ext in (".raw", ".raw.z"):
        p = os.path.join(tdir, f"cam{node}{ext}")
        if os.path.exists(p):
            b = open(p, "rb").read()
            return zlib.decompress(b) if ext.endswith(".z") else b, p
    return None, None


def decode(path, w, h):
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace")[-200:])
    n = len(r.stdout) // (w * h)
    if n * w * h != len(r.stdout):
        raise RuntimeError("decoded size is not a whole number of frames")
    return np.frombuffer(r.stdout, np.uint8).reshape(n, h, w)


def mse(a, b):
    return float(np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2))


def psnr(m):
    return 99.0 if m == 0 else 10 * np.log10(255 ** 2 / m)


def picks(br, stride=3):
    """Own re-implementation of the labeller's frame choice (every stride-th frame, skipping short dark exposures) on the raw brightness list."""
    n = len(br)
    step = max(1, n // 40)
    floor = 0.6 * float(np.median([br[i] for i in range(0, n, step)])) if n else 0.0
    out, since = [], stride
    for i in range(n):
        since += 1
        if since < stride:
            continue
        if br[i] < floor:
            continue
        out.append(i)
        since = 0
    return out


def label_index(dirs):
    """(session folder name, take stem) -> [label files]"""
    idx = {}
    for root in dirs:
        for r, _, fs in os.walk(root):
            for f in fs:
                if f.endswith(".jsonl"):
                    idx.setdefault((os.path.basename(r), f[:-6]), []).append(os.path.join(r, f))
    return idx


def named_frames(a, session, rel, node, role):
    out = set()
    for p in a.lab_idx.get((session, rel.replace("/", "_")), []):
        for ln in open(p):
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            mine = str(r["node"]) == str(node) if "node" in r else (bool(role) and r.get("role") == role)
            if mine and "frame" in r:
                out.add(int(r["frame"]))
    return out


def check_take(rawd, outd, rel, a, problems, notes):
    rt, ot = os.path.join(rawd, rel), os.path.join(outd, rel)
    tag = rel
    def bad(msg):
        problems.append(f"PROBLEM {tag}: {msg}")
    if not os.path.isdir(ot):
        return bad("take missing in output")
    if os.path.isdir(ot + ".part") or any(f.endswith(".part") for f in os.listdir(ot)):
        bad(".part left behind")
    if not os.path.isfile(os.path.join(ot, "frames.csv")) or open(os.path.join(rt, "frames.csv"), "rb").read() != open(os.path.join(ot, "frames.csv"), "rb").read():
        bad("frames.csv missing or not byte-identical")
    try:
        cj = json.load(open(os.path.join(ot, "compressed.json")))["cameras"]
    except Exception as e:
        return bad(f"compressed.json unreadable: {e}")
    rows = read_csv(os.path.join(rt, "frames.csv"))
    if set(rows) != set(cj):
        bad(f"cameras differ: raw {sorted(rows)} output {sorted(cj)}")
    for node in sorted(rows):
        if node not in cj:
            continue
        c, tg = cj[node], f"{tag} cam{node}"
        mk = os.path.join(ot, c["file"])
        if not os.path.isfile(mk):
            problems.append(f"PROBLEM {tg}: {c['file']} missing")
            continue
        if sha(mk) != c["sha256"]:
            problems.append(f"PROBLEM {tg}: sha256 of {c['file']} differs from compressed.json")
        w, h, n = rows[node][0][0], rows[node][0][1], len(rows[node])
        data, src = raw_bytes(rt, node)
        if data is None:
            problems.append(f"PROBLEM {tg}: raw file missing")
            continue
        if a.full_sha and sha(src) != c["source_sha256"]:
            problems.append(f"PROBLEM {tg}: raw source sha256 differs from compressed.json")
        if any(off != k * w * h for k, (_, _, off) in enumerate(rows[node])) or len(data) < n * w * h:
            problems.append(f"PROBLEM {tg}: raw layout is not frames one after another")
            continue
        raw = np.frombuffer(data, np.uint8)[: n * w * h].reshape(n, h, w)
        kept = c["kept"]
        if kept != sorted(set(kept)) or not kept or kept[0] < 0 or kept[-1] >= n:
            problems.append(f"PROBLEM {tg}: kept list not sorted/unique/in range")
            continue
        if c["frames"] != n:
            problems.append(f"PROBLEM {tg}: compressed.json frames {c['frames']} != raw {n}")
        try:
            dec = decode(mk, w, h)
        except Exception as e:
            problems.append(f"PROBLEM {tg}: decode failed: {e}")
            continue
        if len(dec) != len(kept):
            problems.append(f"PROBLEM {tg}: decoded {len(dec)} frames, kept {len(kept)}")
            continue
        gaps = collections.Counter(np.diff(kept).tolist())
        ratio = len(kept) / n
        flag = "" if (a.labels or 0.28 <= ratio <= 0.40) else "  RATIO OFF"
        if flag:
            problems.append(f"PROBLEM {tg}: kept/total {len(kept)}/{n} = {ratio:.3f} outside 0.28-0.40")
        if a.labels:
            brt = raw[:, ::16, ::16].reshape(n, -1).mean(axis=1)
            named = {f for f in named_frames(a, os.path.basename(rawd.rstrip("/")), rel, node, a.roles.get(node, "")) if 0 <= f < n}
            want = sorted(set(picks(brt)) | named)
            if want != kept:
                missing, extra = sorted(set(want) - set(kept)), sorted(set(kept) - set(want))
                problems.append(f"PROBLEM {tg}: kept differs from picks + named frames: {len(missing)} missing {missing[:5]}, {len(extra)} unexplained {extra[:5]}")
            else:
                print(f"{tg}: kept == every-3rd picks ({len(picks(brt))}) + named frames ({len(named)}, {len(named - set(picks(brt)))} beyond the picks)", flush=True)
        # C: every kept frame vs its raw frame
        ms = np.array([mse(dec[i], raw[k]) for i, k in enumerate(kept)])
        # brightness of every raw frame, to find dropped dark exposures
        br = raw[:, ::16, ::16].reshape(n, -1).mean(axis=1)
        dark = set(np.where(br < 0.6 * np.median(br))[0].tolist()) - set(kept)
        near = sorted({i for i, k in enumerate(kept) if any(abs(k - d) <= 2 for d in dark)})
        pick = sorted({0, len(kept) - 1} | set(near[:10]) | set(random.Random(1).sample(range(len(kept)), min(a.samples, len(kept)))))
        noise = max(float(np.median(ms)), 1.0)           # the camera's typical codec error, not the (possibly broken) frame's own
        if psnr(ms.max()) < 28.0:
            problems.append(f"PROBLEM {tg}: a kept frame is only {psnr(ms.max()):.1f} dB from its raw frame (floor 28 dB)")
        wrong, static, tested = 0, 0, 0
        for i in pick:
            k = kept[i]
            nb = [j for j in (k - 1, k + 1) if 0 <= j < n and j not in kept[i:i + 1]]
            dn = [mse(raw[k], raw[j]) for j in nb]
            if not nb or min(dn) < 2 * noise:
                static += 1
                continue
            tested += 1
            if any(mse(dec[i], raw[j]) <= ms[i] for j in nb):
                wrong += 1
                problems.append(f"PROBLEM {tg}: decoded picture {i} (raw frame {k}) is not closest to raw frame {k}")
        print(f"{tg}: kept {len(kept)}/{n} ({ratio:.3f}) gaps {dict(sorted(gaps.items()))} dropped-dark {len(dark)} | "
              f"min PSNR all kept {psnr(ms.max()):.1f} mean {psnr(ms.mean()):.1f} | right-picture tested {tested} wrong {wrong} "
              f"static(not distinguishable) {static}{flag}", flush=True)
        if static and not tested:
            notes.append(f"{tg}: near-static, neighbours not distinguishable (only the PSNR vs raw[k] check applies)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("raw")
    ap.add_argument("out")
    ap.add_argument("--samples", type=int, default=30)
    ap.add_argument("--full-sha", action="store_true")
    ap.add_argument("--labels", nargs="*", default=[], help="label folders (<session>/<take>.jsonl): exact kept-frame rule instead of the ratio band")
    ap.add_argument("--only", nargs="*", help="take folders (relative to the session) to check; default all")
    a = ap.parse_args()
    takes = sorted(os.path.relpath(r, a.raw) for r, _, fs in os.walk(a.raw) if "frames.csv" in fs)
    if a.only:
        takes = [t for t in takes if t in a.only]
    a.lab_idx = label_index(a.labels) if a.labels else {}
    a.roles = {}
    mp = os.path.join(a.raw, "manifest.json")
    if a.labels and os.path.isfile(mp):
        a.roles = {str(k): v.get("role", "") for k, v in json.load(open(mp)).get("cameras", {}).items()}
    problems, notes = [], []
    for t in takes:
        check_take(a.raw, a.out, t, a, problems, notes)
    extra = [] if a.only else sorted(os.path.relpath(r, a.out) for r, _, fs in os.walk(a.out) if "frames.csv" in fs and os.path.relpath(r, a.out) not in takes)
    for e in extra:
        problems.append(f"PROBLEM {e}: output take that is not in the raw session")
    print(f"takes checked: {len(takes)}; notes: {len(notes)}; problems: {len(problems)}")
    for x in notes + problems:
        print(x)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
