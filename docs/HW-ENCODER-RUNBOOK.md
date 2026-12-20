# Hardware encoder: run sheet for the PC session (ssh frame)

Headset on the desk, awake, NOT worn. One job at a time. Total about 20 min. Stop at the first failing gate.

**Awake:** the Frame suspends ~5-8 min after it comes off the head. Trolli turns it on and leaves it on the desk. Each block below
is under 6 min; check `uptime` first and re-ask Trolli to press power if ssh dropped. Never cover the proximity sensor.
**Power numbers need battery:** while charging, the battery watts are charge minus load and hide the encode. For block 5 ask
Trolli to unplug the USB-C cable (runs on battery ~6 min, battery level is logged). CPU % and fps stay valid on charger.

Setup (once, on the Frame; the repo is public):

    SHA=claude/project-thread-heoee0; mkdir -p ~/codec-test && cd ~/codec-test
    for f in probe.sh hwtest.sh powerlog.sh energy.sh; do curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/$SHA/tools/hwenc/$f -o $f; done
    ls dump1/list.tsv   # must exist (Dec 16 dump); if not: python3 train/codec_test.py dump ... on the PC and scp it

1. Probe (5 s, read only): `bash probe.sh | tee hwenc-probe.txt`. Return all. Gate: encoder node listed and `v4l2m2m` encoders present.
2. `bash hwtest.sh A 2>&1 | tee a.txt` (1 min). Gate: both RESULT A psnr above 35.
3. `bash hwtest.sh B 2>&1 | tee b.txt` (2 min). THE test. Gate: some padded setting above 35 dB; unpadded control about 12.
4. `bash hwtest.sh C 2>&1 | tee c.txt` (3 min). Do sizes change with bitrate/QP? If not and the probe lists a rate-control mode: `bash hwtest.sh E 2>&1 | tee e.txt`.
5. Energy (about 5 min, unplugged if possible; on the charger it still gives CPU and fps):
   `HW_CODEC=h264 HW_BR=16M bash energy.sh 2>&1 | tee energy.txt` (use the codec and bitrate that passed B). Return `energy.txt`, `energy-out/power.csv`.
   First line says if the supply was Charging. Idle baseline is logged before and after (drift check); the net watts over idle per encoder is the fair figure; J/frame = watts / encode fps (software runs below real time, hardware faster, so also read net_mW and CPU).
6. `bash hwtest.sh D 2>&1 | tee d.txt` (full take: size, CPU).
7. PC: copy `hwtest-out/` back, import and score per docs/HW-ENCODER.md step 7.

Return everything; do not edit the Frame beyond ~/codec-test. Software AV1 reference (Dec 16): lp2 119 fps, 280 % CPU.

## Rerun after the Dec 20 first run (scripts fixed at the next commit)

First run found: encoder node `/dev/video-enc0` -> video23, H.264 works, HEVC crashes in ffmpeg on testsrc2, hardware padded sizes ~equal. PSNR numbers were
invalid (same file gave 29/38/44 dB: the old check compared bare-stream timestamps) and the energy loop measured mostly idle. Fixed: PSNR now decodes to raw and
compares by frame index, prints frames decoded vs expected; energy.sh v2 times each encode, counts frames and integrates net joules over the window; new step F
measures the encoder alone (padded NV12 prepared first). Rerun, H.264 only, about 8 min:

    for f in hwtest.sh energy.sh; do curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/claude/project-thread-heoee0/tools/hwenc/$f -o $f; done
    bash hwtest.sh B 2>&1 | tee b2.txt          # 1 min: real PSNR, expect > 35 dB and the unpadded control ~12
    CODEC=h264 BR=16M bash hwtest.sh F 2>&1 | tee f.txt      # 1 min: encoder-only CPU
    HW_CODEC=h264 HW_BR=16M bash energy.sh 2>&1 | tee energy2.txt   # ~4.5 min, battery, return energy-out/power.csv + windows.tsv too
    # keep the encoded files: scp -r hwtest-out to the PC (needed for the label-agreement check)

## PC side after the rerun (no headset needed for the first part)

Let SCR be the scratch folder holding hwtest-out and energy-out.

    # 1. per-frame truth about the stored streams (1 min)
    git -C ~/Documents/GitHub/frame-hand-tests fetch -q origin claude/project-thread-heoee0 && git -C ~/Documents/GitHub/frame-hand-tests checkout -q claude/project-thread-heoee0
    R=~/Documents/GitHub/frame-hand-tests; python3 -I $R/tools/hwenc/check_stream.py $SCR/hwtest-out/F.h264 $SCR/energy-out/in.nv12 1056 1024
    python3 -I $R/tools/hwenc/check_stream.py $SCR/hwtest-out/B.pad_1152_1024_0_0.h264 $SCR/energy-out/in.nv12 1056 1024 --frames 90   # exact file name: ls hwtest-out

Read: determinism True; min/p5 PSNR close to the median means a healthy stream. A few frames near 12 dB or a shifted "closest reference frame" means
dropped/broken frames: then HW is not usable as is (try CBR at a higher rate, or `-g 1`). Return the output.

    # 2. label agreement (the real gate). Needs the Frame awake and unworn for ~10 min; raw sessions are copied there first.
    T=/var/home/trolli/hand-codec-test; S1=20261216_115229_C_p1_room1_g2_sweep; S2=20261216_125340_S_p1_room1_g1_sweep
    du -sh /var/home/trolli/hand-shots/$S1 /var/home/trolli/hand-shots/$S2; ssh frame df -h ~ | tail -1      # go only if it fits
    rsync -a /var/home/trolli/hand-shots/$S1 /var/home/trolli/hand-shots/$S2 frame:~/hwenc-agree/
    ssh frame 'cd ~; curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/claude/project-thread-heoee0/recorder/encode_session.py -o encode_session.py;
       for s in '$S1' '$S2'; do nice -n 19 python3 encode_session.py ~/hwenc-agree/$s --codec h264_hw_b16 --threads 1 --keep-raw | tail -2; done'
    mkdir -p $T/hw && rsync -a --exclude 'cam*.raw*' frame:~/hwenc-agree/ $T/hw/
    # then the run-5 agree call with --comp-root $T/hw and the same wrapper/model, once; compare with agree_crf25:
    nice -n 19 ionice -c3 distrobox enter handtrain -- env FFMPEG=<run-4 wrapper> /var/home/trolli/handtrain/venv/bin/python \
      $R/train/codec_test.py agree /var/home/trolli/hand-shots $T/hw --sessions $S1 $S2 --model /var/home/trolli/hand-runs/r1/best.pt \
      --every 2 --threads 4 --out-json $T/hw/agree_h264_hw.json 2>&1 | tail -3
    ssh frame 'rm -rf ~/hwenc-agree'      # afterwards, raw copies off the Frame

Decision: HW H.264 goes into the recording app (as an option, off by default) if step 1 is healthy and agreement is within ~1 point of AV1 crf25.
