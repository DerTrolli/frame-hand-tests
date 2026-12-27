#!/usr/bin/env python3
"""Trolli Tools: headset self-test of the training format (every 3rd frame, hardware HEVC), UNWORN, ~1-2 minutes.

    python3 thinned_selftest.py [--kit ~/.local/share/trolli-tools/handrec] [--frames 90] [--keep]

Writes a synthetic session in a temp folder through the recorder's own receiver code (record_poses.Receiver with
keep_every 3: 1056x1024 lower-camera frames and 640x480 upper-camera frames, a moving pattern with dark exposures),
then runs the app's encoder (encode_session.py --codec hevc_hw_qp26: v4l2-ctl on /dev/video-enc0, the hevc_metadata
header fix, every kept frame checked). Prints one line per camera and SELFTEST PASSED / FAILED. Nothing outside the
temp folder is touched; the folder is removed unless --keep. Needs: python3, ffmpeg, ffprobe, v4l2-ctl.
"""
import argparse
import json
import os
import resource
import shutil
import sys
import tempfile
import time


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kit", default=os.path.expanduser("~/.local/share/trolli-tools/handrec"))
    ap.add_argument("--frames", type=int, default=90, help="recorded frames per camera (a third are kept)")
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    here = os.path.dirname(os.path.abspath(__file__))
    # copies next to this script win (before install the kit still holds the old encode_session)
    for d in (here, os.path.join(here, "recorder"), os.path.join(here, "..", "..", "recorder"), a.kit,
              os.path.join(a.kit, "recorder")):
        if os.path.isfile(os.path.join(d, "encode_session.py")):
            sys.path.insert(0, d)
            break
    import encode_session as es
    import record_poses as rp
    for t in ("ffmpeg", "ffprobe", "v4l2-ctl"):
        if not shutil.which(t):
            print(f"SELFTEST FAILED: {t} not found")
            return 1

    for aw, ah in ((1152, 1024), (640, 480)):              # how v4l2-ctl will read the frames we write (encode_session)
        try:
            lay = es.hw_layout(aw, ah)
            print(f"encoder input {aw}x{ah}: mode {lay['mode']}, {lay['frame']} bytes per frame in the file, "
                  f"Size Image {lay['size_image']}, {lay['bytes_per_line']} per line")
        except RuntimeError as e:
            print(f"SELFTEST FAILED: {e}")
            return 1

    class Buf:
        def __init__(self, data, w, h):
            self.width, self.height, self.stride, self.data_off, self.mm = w, h, w, 0, data

    cams = {0: (1056, 1024), 3: (1056, 1024), 9: (640, 480)}

    def pic(node, k, w, h):
        if k % 3 == 2 and node != 9:
            return bytes([6]) * (w * h)                       # the slam cameras' short dark exposure
        row = bytes(((x // 4 + 3 * k + 50 * node) % 180) + 40 for x in range(w))
        return b"".join(row[(y // 8) % 7:] + row[:(y // 8) % 7] for y in range(h))

    td = tempfile.mkdtemp(prefix="thin-selftest-")
    rc = 1
    try:
        sess = os.path.join(td, "20990101_000000_C_p0_selftest_g1_sweep")
        take = os.path.join(sess, "quick_palms_1")
        r = rp.Receiver(os.path.join(td, "s.sock"))
        r.keep_every = 3
        r.start_recording(take)
        t0 = time.time()
        for k in range(a.frames):
            for node, (w, h) in cams.items():
                r.bufs[(node, k % 3)] = Buf(pic(node, k, w, h), w, h)
                r._on_frame((0, 0, node, k % 3, k, 0, 1_000_000_000 + k * 66_666_667, 0, 0, 0, 0))
        res = r.stop_recording()
        r.close()
        print(f"recorded: {res['counts']} frames, kept {res['kept']} ({time.time() - t0:.1f} s)")
        u0 = resource.getrusage(resource.RUSAGE_CHILDREN)
        t0 = time.time()
        code = es.main([sess, "--codec", "hevc_hw_qp26", "--cpus", "0-3", "--timeout-per-frame", "0"])
        u1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu = (u1.ru_utime + u1.ru_stime) - (u0.ru_utime + u0.ru_stime)
        print(f"encode_session exit {code}, wall {time.time() - t0:.1f} s, child CPU {cpu:.1f} s")
        info = json.load(open(os.path.join(take, "compressed.json"))) if os.path.isfile(os.path.join(take, "compressed.json")) else {}
        ok = code == 0 and info.get("codec") == "hevc_hw_qp26"
        for node, c in sorted(info.get("cameras", {}).items()):
            print(f"camera {node}: {c['width']}x{c['height']}, {len(c['kept'])} of {c['frames']} frames, {c['bytes']} bytes "
                  f"(raw {len(c['kept']) * c['width'] * c['height']}), psnr min {c['psnr_min']} mean {c['psnr_mean']}, "
                  f"mean diff {c['mean_diff']}")
            ok = ok and c["psnr_min"] >= 28 and abs(c["mean_diff"]) < 1.5
        left = sorted(f for f in os.listdir(take) if f.endswith(".raw"))
        print("files left: " + " ".join(sorted(os.listdir(take))))
        ok = ok and not left and len(info.get("cameras", {})) == len(cams)
        print("SELFTEST PASSED" if ok else "SELFTEST FAILED")
        rc = 0 if ok else 1
    finally:
        if a.keep:
            print(f"kept: {td}")
        else:
            shutil.rmtree(td, ignore_errors=True)
    return rc


if __name__ == "__main__":
    sys.exit(main())
