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

## Next Frame window (Dec 20): bitrate sweep 2/4/8 Mbps and the two failed takes

Codecs `h264_hw_b2`, `h264_hw_b4`, `h264_hw_b8`, `h264_hw_b16` exist from the integration PR (branch claude/project-thread-heoee0). Frame awake, unworn, one job at a time.
S1/S2 are the sessions from step 2; raw copies must be on the Frame in ~/hwenc-agree (re-copy with rsync if deleted; compressed.json and old outputs must NOT be copied: use the excludes).

    T=/var/home/trolli/hand-codec-test; S1=20261216_115229_C_p1_room1_g2_sweep; S2=20261216_125340_S_p1_room1_g1_sweep; R=~/Documents/GitHub/frame-hand-tests
    git -C $R fetch -q origin claude/project-thread-heoee0 && git -C $R checkout -q claude/project-thread-heoee0
    # A. the two failed takes first, stderr kept (about 1 min). On the Frame:
    ssh frame 'cd ~; curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/claude/project-thread-heoee0/recorder/encode_session.py -o encode_session.py
      mkdir -p hwenc-agree; ls hwenc-agree'      # if S2 is missing: rsync -a --exclude "cam*.h264*" --exclude "cam*.av1*" --exclude compressed.json /var/home/trolli/hand-shots/'$S2' frame:~/hwenc-agree/
    ssh frame 'cd ~; for t in quick_backs_1 quick_backs_2; do d=$(find hwenc-agree -type d -name "$t" | head -1); echo "== $d"; ls $d
      rm -f $d/compressed.json $d/cam*.h264_hw_b16.h264*; python3 -I encode_session.py $(dirname $d) --codec h264_hw_b16 --threads 1 --keep-raw 2>&1 | tee ~/qb-$t.log | tail -15; done'

(`encode_session.py` takes a SESSION folder and does all takes in it; for a single take, copy it to a scratch session folder first:
`mkdir -p qb/S && cp -a <take dir> qb/S/ && python3 -I encode_session.py qb/S --codec h264_hw_b16 --keep-raw 2>&1 | tee qb.log`.) Return the FAILED lines and `qb.log`.
If it says "frame k is too far from raw" or "decoder finds X frames": rate control dropped frames; try `h264_hw_b16` again with CBR is not possible from this tool, so note the take's brightness and send me the log.

    # B. the sweep (about 3 x 6 min of Frame time; each encode only needs the Frame awake). Per bitrate B in 2 4 8, per session:
    for B in 2 4 8; do
      ssh frame 'cd ~; for s in '$S1' '$S2'; do rm -rf hwenc-b'$B'/$s; mkdir -p hwenc-b'$B'; cp -a hwenc-agree/$s hwenc-b'$B'/;
         find hwenc-b'$B'/$s -name compressed.json -delete; find hwenc-b'$B'/$s -name "cam*.h264*" -delete -o -name "cam*.mkv" -delete
         nice -n 19 python3 -I encode_session.py hwenc-b'$B'/$s --codec h264_hw_b'$B' --threads 1 --keep-raw 2>&1 | tail -3; done'
      mkdir -p $T/hw$B && rsync -a --exclude 'cam*.raw*' frame:~/hwenc-b$B/ $T/hw$B/
      nice -n 19 ionice -c3 distrobox enter handtrain -- env FFMPEG=<run-4 wrapper> /var/home/trolli/handtrain/venv/bin/python \
        $R/train/codec_test.py agree /var/home/trolli/hand-shots $T/hw$B --sessions $S1 $S2 --model /var/home/trolli/hand-runs/r1/best.pt \
        --every 2 --threads 4 --out-json $T/hw$B/agree_h264_hw_b$B.json 2>&1 | tail -3
    done
    ssh frame 'rm -rf ~/hwenc-b2 ~/hwenc-b4 ~/hwenc-b8 ~/hwenc-agree'

Return the three agree tables plus the compressed sizes (`du -sh $T/hw*`). Pick the lowest bitrate within ~1 point of AV1 crf25 (S1 95.2, S2 94.2) and 16M (95.1 / 96.3).

## Stress run for the intermittent failure (after the retry/log change, about 6 min, Frame awake, unworn)

Reproduces and captures the failure text; 20 encodes of one session's takes at 16 M, no fallback and no retry masking: the log shows every attempt.

    ssh frame 'cd ~; curl -fsSL https://raw.githubusercontent.com/DerTrolli/frame-hand-tests/claude/project-thread-heoee0/recorder/encode_session.py -o encode_session.py
      S=20261216_115229_C_p1_room1_g2_sweep; for i in $(seq 1 6); do rm -rf stress/$S; mkdir -p stress; cp -a hwenc-agree/$S stress/;
        find stress/$S \( -name compressed.json -o -name "cam*.h264*" -o -name "cam*.mkv" -o -name encode.log \) -delete
        nice -n 19 python3 -I encode_session.py stress/$S --codec h264_hw_b16 --keep-raw | tail -2; cat stress/$S/encode.log >> ~/stress-all.log; done; grep -c FAILED ~/stress-all.log'
    scp frame:~/stress-all.log /mnt/project-files/hwenc-stress-20261220.log     # then rm -rf ~/stress on the Frame

Look for: `Resource temporarily unavailable`, `VIDIOC_*`, `Cannot allocate memory`, frame-count or PSNR refusals, which take, which attempt. If it only fails while SteamVR/compositor is busy, schedule HW encodes only when unworn (as the app already does) and keep the retry + fallback.
