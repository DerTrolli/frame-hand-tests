#!/usr/bin/env python3
"""Unworn self-test of the live hardware-encode path (recorder/livehw.py) with synthetic camera frames: no cameras, no tracker.
  python3 -I live_selftest.py [--seconds 30] [--fps 36] [--bitrate 16M] [--cams 0,3,9,13] [--kill-at S | --stall-at S] [--out DIR]
Feeds NV12 buffers shaped like the real cameras (slam 1056x1024 stride 1152; upper GREY 640x480) at the guest frame rate, a full-range ramp that
moves with the frame number, through LiveTake exactly as the recorder does. Reports per camera: frames accepted/dropped, packets, spot PSNR,
range fidelity (does 0..255 come back?), plus whole-run CPU seconds (this process + ffmpeg), MB written, MB/s, submit time per frame, temperature.
--kill-at S: kills one encoder after S seconds: the take must then FAIL with a reason, never pass silently.
--stall-at S: freezes every encoder for 3 s (SIGSTOP): the queue fills, frames are dropped and counted; the take passes only if drops stay under 1 %.
Exit code 0 = as expected."""
import argparse, json, mmap, os, shutil, signal, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
for cand in (os.path.join(HERE, "..", "..", "recorder"), os.path.join(HERE, "recorder"), HERE):
    if os.path.exists(os.path.join(cand, "livehw.py")):
        sys.path.insert(0, cand)
        break
import livehw  # noqa: E402

DIMS = {0: (1056, 1024, 1152, "NV12"), 3: (1056, 1024, 1152, "NV12"), 9: (640, 480, 640, "GREY"), 13: (640, 480, 640, "GREY")}


def buffer(k, w, h, st, kind):
    """Y rows of a moving full-range ramp, 0xEE in the stride padding, constant chroma for NV12."""
    base = bytes((x * 255 // (w - 1)) for x in range(w))
    rows = []
    for r in range(h):
        sh = (r + k * 5) % 256
        rows.append(bytes((b + sh) % 256 for b in base) + b"\xee" * (st - w))
    return b"".join(rows) + (b"\x55" * (st * h // 2) if kind == "NV12" else b"")


def temp():
    best = 0
    if os.path.isdir("/sys/class/thermal"):
        for z in os.listdir("/sys/class/thermal"):
            try:
                best = max(best, int(open(f"/sys/class/thermal/{z}/temp").read()))
            except (OSError, ValueError):
                pass
    return best / 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--fps", type=float, default=36, help="per camera (the guest filter keeps ~36 a second)")
    ap.add_argument("--bitrate", default="16M")
    ap.add_argument("--cams", default="0,3,9,13")
    ap.add_argument("--kill-at", type=float)
    ap.add_argument("--stall-at", type=float)
    ap.add_argument("--out")
    a = ap.parse_args()
    nodes = [int(x) for x in a.cams.split(",")]
    out = a.out or tempfile.mkdtemp(prefix="livetest-")
    os.makedirs(out, exist_ok=True)
    pool = {}          # 8 pre-built buffers per camera: building synthetic frames must not be the load being measured
    for n in nodes:
        w, h, st, kind = DIMS[n]
        pool[n] = []
        for k in range(8):
            f = tempfile.TemporaryFile()
            f.write(buffer(k, w, h, st, kind))
            f.flush()
            pool[n].append((mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ), f))
    import signal
    termed = []
    signal.signal(signal.SIGTERM, lambda *_: termed.append(1))      # U5: stop the run, still end the take (no ffmpeg or .part/.err left)
    take = livehw.LiveTake(out, bitrate=a.bitrate)
    counts = {n: 0 for n in nodes}
    t0, c0, sub = time.time(), os.times(), []
    killed, stall_until, stalled = False, None, a.stall_at is not None
    for k in range(int(a.seconds * a.fps)):
        if termed:
            break
        due = t0 + k / a.fps
        while time.time() < due:
            time.sleep(0.001)
        now = time.time() - t0
        if a.kill_at is not None and not killed and now >= a.kill_at and take.cams:
            next(iter(take.cams.values())).proc.kill()
            killed = True
        if a.stall_at is not None and stall_until is None and now >= a.stall_at and take.cams:
            for c in take.cams.values():
                c.proc.send_signal(signal.SIGSTOP)
            stall_until = now + 3
        if stall_until is not None and now >= stall_until:
            for c in take.cams.values():
                c.proc.send_signal(signal.SIGCONT)
            stall_until, a.stall_at = None, None
        for n in nodes:
            w, h, st, kind = DIMS[n]
            t1 = time.perf_counter()
            if take.submit(n, w, h, st, 0, pool[n][k % 8][0]):
                counts[n] += 1
            sub.append(time.perf_counter() - t1)
    if stall_until is not None:
        for c in take.cams.values():
            c.proc.send_signal(signal.SIGCONT)
    res = take.finish(counts)
    c1, wall = os.times(), time.time() - t0
    cpu = (c1.user + c1.system + c1.children_user + c1.children_system) - (c0.user + c0.system + c0.children_user + c0.children_system)
    sub.sort()
    total = sum(counts.values())
    print(f"take ok: {res['ok']}   reason: {res['reason'] or '-'}")
    print(f"frames accepted {counts}, dropped {res['dropped'] or '{}'}")
    print(f"codec {res['codec']}  written {res['bytes'] / 1e6:.1f} MB in {wall:.1f} s = {res['bytes'] / 1e6 / wall:.2f} MB/s "
          f"(raw would be about {sum(counts[n] * DIMS[n][0] * DIMS[n][1] for n in nodes) / 1e6 / wall:.0f} MB/s)")
    print(f"CPU (python + ffmpeg, whole run incl. finish) {cpu:.1f} s = {100 * cpu / wall:.0f} % of one core, {1000 * cpu / max(1, total):.1f} ms per frame")
    print(f"submit() per frame (the receiver thread's cost): median {1000 * sub[len(sub) // 2]:.2f} ms, p99 {1000 * sub[int(len(sub) * .99)]:.2f} ms, max {1000 * sub[-1]:.2f} ms")
    print(f"hottest zone {temp():.1f} C")
    if res["ok"]:
        info = json.load(open(os.path.join(out, "compressed.json")))["cameras"]
        for n, c in sorted(info.items(), key=lambda x: int(x[0])):
            print(f"  camera {n}: {c['frames']} frames, {c['packets']} packets, {c['bytes'] / 1e6:.1f} MB, spot PSNR {c['spot_psnr']}")
        n0 = nodes[0]
        w, h, st, _ = DIMS[n0]
        got = livehw.decode_frame(os.path.join(out, info[str(n0)]["file"]), 0, w, h)
        raw = pool[n0][0][0][:st * h]
        sent = b"".join(raw[r * st:r * st + w] for r in range(h))
        errs = [abs(x - y) for x, y in zip(got, sent)] if got else [255]
        print(f"range check, camera {n0} frame 0: sent min/max {min(sent)}/{max(sent)}, decoded {min(got) if got else '-'}/{max(got) if got else '-'}, "
              f"mean error {sum(errs) / len(errs):.2f}, PSNR {livehw.psnr(sent, got) if got else 0:.1f} dB")
    expect_ok = a.kill_at is None
    verdict = res["ok"] == expect_ok
    why = "a kill must fail the take, a stall must pass or fail with too slow, a clean run must pass"
    if stalled:        # a 3 s freeze may pass (under 1 % dropped) or fail cleanly with the drops counted, never pass silently with losses
        verdict = res["ok"] or "too slow" in res["reason"]
    if shutil.which(livehw.ffmpeg_bin()) is None:      # U4a: FFMPEG=/nonexistent: must fail cleanly with a reason, never raise
        verdict = (not res["ok"]) and bool(res["reason"])
        why = "a missing ffmpeg must fail the take with a reason"
    elif os.environ.get("FHT_LIVE_QUEUE", "") in ("1", "2"):     # U4b: tiny queue: too slow, or pass with start-up drops only
        verdict = res["ok"] or "too slow" in res["reason"]
        why = "a tiny queue must pass or fail with too slow"
    if termed:         # U5: the run was interrupted; the take must have been ended cleanly
        verdict, why = True, "interrupted"
    left = [f for f in os.listdir(out) if f.endswith((".part", ".err", ".ok"))]
    if left:
        verdict, why = False, f"left behind: {left}"
    print("RESULT", "PASS" if verdict else f"FAIL ({why})")
    if not a.out:
        shutil.rmtree(out, ignore_errors=True)
    return 0 if verdict else 1


if __name__ == "__main__":
    sys.exit(main())
