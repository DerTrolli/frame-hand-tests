#!/usr/bin/env python3
"""Per-frame check of a hardware-encoded stream against its source, on the PC (numpy + ffmpeg only).
  python3 -I check_stream.py CODED REF_NV12 W H [--ref-w 1152 --ref-h 1024] [--frames N]
CODED: bare .h264/.hevc from the Frame. REF_NV12: the padded NV12 source (energy-out/in.nv12 or hwtest-out/F.nv12): only its Y plane is read.
Decodes TWICE (1 thread, 4 threads) to prove the decode is deterministic, then prints per-frame PSNR statistics and the worst frames.
Why: the Dec 20 Frame runs gave 29.1 / 38.9 dB for the same file; a mean over frames hides a few broken ones."""
import argparse, hashlib, subprocess, sys, tempfile, os
import numpy as np

def decode(path, threads, w, h, rw, rh):
    with tempfile.NamedTemporaryFile(suffix=".gray", delete=False) as t:
        out = t.name
    try:
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-threads", str(threads), "-r", "30", "-i", path,
                        "-vf", f"crop={w}:{h}:0:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", out], check=True)
        return open(out, "rb").read()
    finally:
        os.unlink(out)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("coded"); ap.add_argument("ref"); ap.add_argument("w", type=int); ap.add_argument("h", type=int)
    ap.add_argument("--ref-w", type=int, default=0); ap.add_argument("--ref-h", type=int, default=0); ap.add_argument("--frames", type=int, default=0)
    a = ap.parse_args()
    w, h = a.w, a.h
    rw = a.ref_w or (w + 127) // 128 * 128; rh = a.ref_h or (h + 31) // 32 * 32
    d1, d4 = decode(a.coded, 1, w, h, rw, rh), decode(a.coded, 4, w, h, rw, rh)
    print("decode deterministic (1 vs 4 threads):", hashlib.sha1(d1).hexdigest()[:12] == hashlib.sha1(d4).hexdigest()[:12])
    n = len(d1) // (w * h)
    refsz = rw * rh * 3 // 2
    nref = os.path.getsize(a.ref) // refsz
    m = min(n, nref, a.frames or 10**9)
    print(f"frames decoded {n}, reference {nref}, compared {m}")
    D = np.frombuffer(d1, np.uint8)[: m * w * h].reshape(m, h, w).astype(np.float64)
    R = np.memmap(a.ref, np.uint8, "r")
    refy = lambda j: R[j * refsz: j * refsz + rw * rh].reshape(rh, rw)[:h, :w].astype(np.float64)
    ps = []
    for k in range(m):
        mse = ((D[k] - refy(k)) ** 2).mean(); ps.append(99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse))
    ps = np.array(ps)
    # RANGE CHECK: gray -> NV12 in ffmpeg squeezes full-range grey (0-255) into video range (16-235), and decoding to gray expands it back. The reference NV12
    # file holds the squeezed Y, so compare against the same Y expanded as well; the right one is ~10 dB higher.
    ps_tv = []
    for k in range(m):
        y = refy(k); y = np.clip((y - 16) * 255.0 / 219.0, 0, 255); mse = ((D[k] - y) ** 2).mean(); ps_tv.append(99.0 if mse == 0 else 10 * np.log10(255 ** 2 / mse))
    ps_tv = np.array(ps_tv)
    print(f"RANGE: median PSNR vs Y as stored {np.median(ps):.1f} dB, vs Y expanded 16-235 -> 0-255 {np.median(ps_tv):.1f} dB (use the higher; if the expanded one wins the 'low PSNR' was the range, not the codec)")
    if np.median(ps_tv) > np.median(ps) + 3:
        ps = ps_tv; print("-> using the EXPANDED reference below")
    mean_mse = np.mean([255 ** 2 / 10 ** (p / 10) for p in ps]); print(f"PSNR per frame: min {ps.min():.1f}  p5 {np.percentile(ps, 5):.1f}  median {np.median(ps):.1f}  max {ps.max():.1f}  mean-of-MSE {10 * np.log10(255 ** 2 / mean_mse):.1f} dB")
    print("first 10:", " ".join(f"{p:.0f}" for p in ps[:10]))
    bad = [(k, round(p, 1)) for k, p in enumerate(ps) if p < 30]
    print(f"frames below 30 dB: {len(bad)}  {bad[:20]}")
    # shifted match: is the stream offset by whole frames (dropped / duplicated frames)?
    best = [min(range(max(0, k - 3), min(nref, k + 4)), key=lambda j: ((D[k] - refy(j)) ** 2).mean()) for k in range(min(m, 10))]
    # duplicates: is decoded frame k (nearly) identical to k-1 while the SOURCE frames k and k-1 differ? Then the encoder was fed a frame twice (and one source frame never encoded).
    def psnr_pair(x, y):
        e = ((x - y) ** 2).mean(); return 99.0 if e == 0 else 10 * np.log10(255 ** 2 / e)
    dup_dec = [k for k in range(1, m) if psnr_pair(D[k], D[k - 1]) > 50]
    dup_ref = [k for k in range(1, m) if psnr_pair(refy(k), refy(k - 1)) > 50]
    print(f"decoded frames identical to the previous one: {len(dup_dec)} {dup_dec[:12]};  same in the SOURCE: {len(dup_ref)}")
    near = [min(range(max(0, k - 3), min(nref, k + 4)), key=lambda j: ((D[k] - refy(j)) ** 2).mean()) for k in range(m)]
    lost = sorted(set(range(m)) - set(near))
    print(f"source frames that no decoded frame resembles best: {len(lost)} {lost[:12]}  (a pattern every 3rd frame = dropped/duplicated by pacing)")
    print("closest reference frame for decoded frames 0-9:", best)
    return 0 if not bad else 1

if __name__ == "__main__":
    sys.exit(main())
