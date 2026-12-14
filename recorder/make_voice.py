#!/usr/bin/env python3
"""Renders every spoken prompt of record_poses.py and record_shots.py to WAV files (espeak-ng, slow, clear voice) for headsets without a
speech tool (the Steam Frame has none). Run on a PC, copy recorder/voice/ next to record_poses.py on the headset.
    python3 make_voice.py [--out DIR]"""
import argparse
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import record_poses as rp  # noqa: E402
import record_shots as rs  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice"))
    a = ap.parse_args()
    tts = shutil.which("espeak-ng") or sys.exit("espeak-ng is needed")
    os.makedirs(a.out, exist_ok=True)
    texts = sorted({p["text"] for ps in rp.SETS.values() for p in ps} | set(rp.FIXED_PHRASES) | set(rs.all_phrases()))
    for t in texts:
        path = os.path.join(a.out, os.path.basename(rp.voice_file(t)))
        subprocess.run([tts, "-v", "en-us+f3", "-s", "130", "-a", "200", "-g", "4", "-w", path, t], check=True)
    print(f"{len(texts)} prompts in {a.out}")


if __name__ == "__main__":
    main()
