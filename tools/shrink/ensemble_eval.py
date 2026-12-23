#!/usr/bin/env python3
"""READ-ONLY step 1 of the 'combine the seeds' test (docs/STABILITY-TEST.md): how good is the AVERAGE of several finished runs on the test room? (PC, needs torch)

    python3 ensemble_eval.py CACHE_TESTROOM RUN_DIR [RUN_DIR ...] [--known F1:FALSE_BOXES ...] [--ckpt best.pt] [--thr 0.4]
Average = mean of the models' probabilities for heat and side (box sizes and offsets averaged), then the unchanged decode and scoring at ONE fixed threshold (default 0.4, fixed before
any result; never chosen on the test room). Also scores every single model at its own checkpoint threshold; with --known (one F1:false_boxes per run, in order, from the earlier
reports) it says whether the single scores are reproduced, which shows the pipeline is the same as the one that made the earlier numbers.
Rule fixed before the result: go on to the student step only if the ensemble reaches f1 >= 0.890 AND false boxes <= 300 (single models: mean f1 0.878, mean false boxes 680).
Never use this to pick a threshold or a checkpoint on a test room."""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "train"))

F1_MIN, FALSE_MAX = 0.890, 300


def verdict(f1, false_boxes):
    return "GO (ensemble reaches the ceiling set before)" if f1 >= F1_MIN and false_boxes <= FALSE_MAX else "STOP (below the ceiling set before; drop the idea)"


def known_check(f1, false_boxes, known):
    """known = 'F1:FALSE_BOXES'. f1 compared to 4 decimals (the reports give 4), false boxes exactly."""
    kf, kb = known.split(":")
    ok = abs(f1 - float(kf)) < 6e-5 and int(false_boxes) == int(kb)
    return ("reproduced" if ok else f"DIFFERENT (known {kf} / {kb})")


def mean_outputs(outs):
    """List of N x 6 x g x g network outputs -> one output whose heat and side logits are the logit of the mean probability, box channels the mean."""
    import torch
    p = torch.stack([torch.sigmoid(o[:, :2]) for o in outs]).mean(0).clamp(1e-6, 1 - 1e-6)
    box = torch.stack([o[:, 2:] for o in outs]).mean(0)
    return torch.cat([torch.log(p) - torch.log1p(-p), box], dim=1)


def main(argv=None):
    import torch
    import finder
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cache"); ap.add_argument("runs", nargs="+")
    ap.add_argument("--known", nargs="*", default=[]); ap.add_argument("--ckpt", default="best.pt"); ap.add_argument("--thr", type=float, default=0.4)
    ap.add_argument("--device", default=None)
    a = ap.parse_args(argv)
    device = a.device or ("cuda" if torch.cuda.is_available() else "cpu")
    size, items = finder.load_cache([a.cache], None, None, allow_benchmark=True)
    outs = []
    for i, run in enumerate(a.runs):
        ck = torch.load(os.path.join(run, a.ckpt), map_location=device)
        model = finder.build_model(ck["width"]).to(device); model.load_state_dict(ck["model"])
        table, out = finder.evaluate(model, items, size, device, (ck["thr"],))
        m = table[str(ck["thr"])]
        note = f"  [{known_check(m['f1'], m['fp'], a.known[i])}]" if i < len(a.known) else ""
        print(f"single {run}: threshold {ck['thr']}: f1 {m['f1']}, finds {m['recall']}, false boxes {m['fp']}, empty alarms {m['empty_alarm']}/{m['empty_frames']}{note}")
        outs.append(out)
    t = finder.score_outputs(mean_outputs(outs), items, (a.thr,))[str(a.thr)]
    print(f"ENSEMBLE of {len(outs)} at fixed threshold {a.thr}: f1 {t['f1']}, finds {t['recall']}, boxes right {t['precision']}, side right {t['side_acc']}, "
          f"false boxes {t['fp']}, empty alarms {t['empty_alarm']}/{t['empty_frames']}")
    print(f"rule (f1 >= {F1_MIN}, false boxes <= {FALSE_MAX}): {verdict(t['f1'], t['fp'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
