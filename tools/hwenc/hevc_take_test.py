#!/usr/bin/env python3
"""Trolli Tools: real camera frames, every Nth picture, hardware HEVC on the Frame, then size/quality on the PC.

  On the Frame (UNWORN, announce first; ~1-2 min; encode only, nothing is deleted):
    python3 hevc_take_test.py frame TAKE_DIR --node 0 --every 3 --max 150 --out ~/hevc-take
  On the PC (needs numpy + ffmpeg with libsvtav1; the same TAKE_DIR must exist there, or pass --frames-from):
    python3 hevc_take_test.py pc TAKE_DIR --node 0 --every 3 --max 150 --hevc-dir ~/hevc-take --out report

TAKE_DIR = one take folder with frames.csv and cam<node>.raw (or .raw.z), as the recorder writes it (gray w x h per frame,
the luma of the NV12 camera frame). The Frame step pads each frame to the encoder's alignment (width x128, height x32; 1056x1024 ->
1152x1024, the slam layout), adds a constant chroma plane, and feeds the raw NV12 to the iris encoder through v4l2-ctl (no ffmpeg).
Settings: fixed QP 22/26/30/34 and VBR 4M/8M/16M. Y is passed as is (no range squeeze); the PC step compares Y plane to Y plane.
"""
import argparse, csv, json, os, re, resource, subprocess, sys, time, zlib

SETTINGS = [("qp22", ["frame_level_rate_control_enable=0", "hevc_i_frame_qp_value=22", "hevc_p_frame_qp_value=22"]),
            ("qp26", ["frame_level_rate_control_enable=0", "hevc_i_frame_qp_value=26", "hevc_p_frame_qp_value=26"]),
            ("qp30", ["frame_level_rate_control_enable=0", "hevc_i_frame_qp_value=30", "hevc_p_frame_qp_value=30"]),
            ("qp34", ["frame_level_rate_control_enable=0", "hevc_i_frame_qp_value=34", "hevc_p_frame_qp_value=34"]),
            ("vbr4", ["video_bitrate_mode=0", "video_bitrate=4000000"]),
            ("vbr8", ["video_bitrate_mode=0", "video_bitrate=8000000"]),
            ("vbr16", ["video_bitrate_mode=0", "video_bitrate=16000000"])]
ENC = "/dev/video-enc0"


def index(tdir, node):
    rows = []
    with open(os.path.join(tdir, "frames.csv")) as f:
        for r in csv.DictReader(f):
            if r["node"] == str(node):
                rows.append((int(r["width"]), int(r["height"]), int(r["file_offset"])))
    sizes = {(w, h) for w, h, _ in rows}
    if len(sizes) != 1:
        sys.exit(f"node {node}: {len(rows)} rows, sizes {sizes}")
    w, h = sizes.pop()
    return w, h, rows


def frames(tdir, node, w, h, every, maxn):
    p = None
    for name in (f"cam{node}.raw", f"cam{node}.raw.z"):
        if os.path.exists(os.path.join(tdir, name)):
            p = os.path.join(tdir, name)
    if not p:
        sys.exit(f"no cam{node}.raw[.z] in {tdir}")
    maxn = maxn or 10 ** 9                      # 0 = the whole take
    size, k, got = w * h, 0, 0
    d, buf = zlib.decompressobj(), b""
    with open(p, "rb") as f:
        while got < maxn:
            if p.endswith(".z"):
                while len(buf) < size:
                    c = f.read(1 << 20)
                    if not c:
                        break
                    buf += d.decompress(c)
                b, buf = buf[:size], buf[size:]
            else:
                b = f.read(size)
            if len(b) < size:
                return
            if k % every == 0:
                got += 1
                yield b
            k += 1


def align(v, a):
    return (v + a - 1) // a * a


def frame_mode(a):
    w, h, rows = index(a.take, a.node)
    aw, ah = align(w, 128), align(h, 32)
    os.makedirs(a.out, exist_ok=True)
    # one v4l2-ctl call: the format lives only as long as the open device, so set and read back in the same process
    g = subprocess.run(["v4l2-ctl", "-d", ENC, f"--set-fmt-video-out=width={aw},height={ah},pixelformat=NV12",
                        "--get-fmt-video-out"], capture_output=True, text=True).stdout
    si = int(re.search(r"Size Image\s*:\s*(\d+)", g).group(1)); bpl = int(re.search(r"Bytes per Line\s*:\s*(\d+)", g).group(1))
    need = aw * ah * 3 // 2
    print(f"camera {a.node}: {w}x{h} -> encoder input {aw}x{ah}, sizeimage {si}, bytesperline {bpl}, my frame {need}")
    if si != need or bpl != aw:
        sys.exit(f"STOP: encoder layout differs from the padded layout ({si} vs {need}, bpl {bpl} vs {aw}); send this line back")
    chroma = bytes([128]) * (aw * ah // 2)
    pad = bytes(aw - w)
    inp = os.path.join(a.out, "in.nv12"); n = 0
    with open(inp, "wb") as o:
        for b in frames(a.take, a.node, w, h, a.every, a.max):
            o.write(b"".join(b[r * w:(r + 1) * w] + pad for r in range(h)) + bytes(aw * (ah - h)) + chroma); n += 1
    print(f"input: {n} pictures (every {a.every}), {os.path.getsize(inp)} bytes")
    res = {"take": a.take, "node": a.node, "w": w, "h": h, "aw": aw, "ah": ah, "every": a.every, "n": n, "runs": {}}
    for name, ctrls in SETTINGS:
        out = os.path.join(a.out, name + ".hevc")
        if os.path.exists(out):
            os.remove(out)
        cmd = ["v4l2-ctl", "-d", ENC, f"--set-fmt-video-out=width={aw},height={ah},pixelformat=NV12",
               f"--set-fmt-video=width={aw},height={ah},pixelformat=HEVC",
               "--set-ctrl=" + ",".join(["sequence_header_mode=0", "video_b_frames=0", "video_gop_size=60"] + ctrls),
               "--stream-mmap=4", "--stream-out-mmap=4", f"--stream-from={inp}", f"--stream-to={out}"]
        r0 = resource.getrusage(resource.RUSAGE_CHILDREN); t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        wall = time.time() - t0; r1 = resource.getrusage(resource.RUSAGE_CHILDREN)
        cpu = (r1.ru_utime + r1.ru_stime) - (r0.ru_utime + r0.ru_stime)
        sz = os.path.getsize(out) if os.path.exists(out) else 0
        bad = "!=" in (p.stderr + p.stdout)
        res["runs"][name] = {"rc": p.returncode, "bytes": sz, "wall_s": round(wall, 2), "cpu_s": round(cpu, 2),
                             "layout_warning": bad, "tail": (p.stderr + p.stdout)[-200:]}
        print(name, res["runs"][name]["rc"], sz, f"wall {wall:.1f}s cpu {cpu:.2f}s", "LAYOUT WARNING" if bad else "")
    os.remove(inp)
    json.dump(res, open(os.path.join(a.out, "hevc_take.json"), "w"), indent=1)
    print("HEVC-TAKE-DONE")


def pc_mode(a):
    import numpy as np
    w, h, rows = index(a.take, a.node)
    aw, ah = align(w, 128), align(h, 32)
    os.makedirs(a.out, exist_ok=True)
    ref = list(frames(a.take, a.node, w, h, a.every, a.max))
    n = len(ref)
    refy = np.stack([np.frombuffer(b, np.uint8).reshape(h, w) for b in ref])
    raw_bytes = n * w * h
    gray = os.path.join(a.out, "ref.gray"); open(gray, "wb").write(b"".join(ref))
    report = {"n": n, "w": w, "h": h, "raw_gray_bytes": raw_bytes, "arms": {}}

    def psnr(dec):
        d = (refy[:len(dec)].astype(np.float32) - dec.astype(np.float32)) ** 2
        per = 10 * np.log10(255 ** 2 / np.maximum(d.mean(axis=(1, 2)), 1e-9))
        return round(float(np.median(per)), 2), round(float(per.min()), 2)

    for name in [s for s, _ in SETTINGS]:
        f = os.path.join(a.hevc_dir, name + ".hevc")
        if not os.path.exists(f) or os.path.getsize(f) == 0:
            continue
        o = os.path.join(a.out, name + ".dec.nv12")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", f, "-f", "rawvideo", "-pix_fmt", "nv12", o], check=True)
        fs = aw * ah * 3 // 2; data = np.fromfile(o, np.uint8); k = len(data) // fs
        y = data[:k * fs].reshape(k, fs)[:, :aw * ah].reshape(k, ah, aw)[:, :h, :w]
        m = min(k, n)
        p50, pmin = psnr(y[:m])
        report["arms"]["hevc_hw_" + name] = {"bytes": os.path.getsize(f), "frames": k, "of": n, "ratio_vs_raw_gray": round(raw_bytes / os.path.getsize(f), 1),
                                              "psnr_median": p50, "psnr_min": pmin}
        os.remove(o)
    for crf in (25, 30):                                  # AV1 from the SAME pictures, as the recorder does (libsvtav1 preset 10, gray -> yuv420p)
        o = os.path.join(a.out, f"av1_crf{crf}.mkv")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}", "-r", "10", "-i", gray,
                        "-pix_fmt", "yuv420p", "-c:v", "libsvtav1", "-preset", "10", "-crf", str(crf), o], check=True)
        d = os.path.join(a.out, f"av1_{crf}.gray")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", o, "-f", "rawvideo", "-pix_fmt", "gray", d], check=True)
        y = np.fromfile(d, np.uint8).reshape(-1, h, w); m = min(len(y), n)
        p50, pmin = psnr(y[:m])
        report["arms"][f"av1_crf{crf}"] = {"bytes": os.path.getsize(o), "frames": len(y), "of": n, "ratio_vs_raw_gray": round(raw_bytes / os.path.getsize(o), 1),
                                           "psnr_median": p50, "psnr_min": pmin}
        os.remove(d)
    json.dump(report, open(os.path.join(a.out, "report.json"), "w"), indent=1)
    print(f"{n} pictures {w}x{h}, raw gray {raw_bytes} bytes")
    for k, v in report["arms"].items():
        print(f"{k:16s} {v['bytes']:>10d} B  {v['ratio_vs_raw_gray']:>6}x  frames {v['frames']}/{v['of']}  PSNR p50 {v['psnr_median']}  min {v['psnr_min']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=("frame", "pc")); ap.add_argument("take")
    ap.add_argument("--node", default="0"); ap.add_argument("--every", type=int, default=3)
    ap.add_argument("--max", type=int, default=150); ap.add_argument("--out", required=True)
    ap.add_argument("--hevc-dir")
    a = ap.parse_args()
    frame_mode(a) if a.mode == "frame" else pc_mode(a)
