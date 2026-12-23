"""CPU checks of finder.py train --teachers / --soft-weight (needs torch, numpy, opencv): python3 -m unittest test_soft -v   (a few minutes)
1 soft_loss equals the formula written out; teacher_targets is the mean of the teachers' probabilities and has no gradient; teachers are frozen and in eval mode
2 the student's training input and the input the teachers get are the SAME tensor in every step (augmentation moves picture and soft target together)
3 --soft-weight 0 with teachers gives exactly the weights of a run without teachers (the teachers use no random numbers and change nothing else)
4 a student with weight 0.5 trains (finite losses, soft parts in the history) and its weights differ from the run without teachers"""
import json, math, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import torch
import finder as fd
from test_ema import make_cache, train, max_diff


class SoftLossPieces(unittest.TestCase):
    def test_formula_and_teachers(self):
        torch.manual_seed(0)
        out = torch.randn(2, 6, 4, 4)
        qh, qs = torch.rand(2, 4, 4), torch.rand(2, 4, 4)
        pm = torch.zeros(2, 4, 4); pm[0, 1, 1] = 1; pm[1, 2, 2] = 1                    # two labelled hands in the batch
        loss, parts = fd.soft_loss(out, qh, qs, pm)
        p = torch.sigmoid(out[:, 0]).clamp(1e-4, 1 - 1e-4); ps = torch.sigmoid(out[:, 1])
        heat = (-((qh - p).abs() ** 2) * (qh * torch.log(p) + (1 - qh) * torch.log(1 - p))).sum() / 2
        w = (qh > 0.5).float()
        ent = -(qs * torch.log(qs) + (1 - qs) * torch.log(1 - qs))
        side = ((-(qs * torch.log(ps) + (1 - qs) * torch.log(1 - ps)) - ent) * w).sum() / max(1.0, float(w.sum()))
        self.assertAlmostEqual(float(loss), float(heat + side), places=4)
        self.assertAlmostEqual(parts["soft_heat"], float(heat), places=4)
        # no labelled hand in the batch: normalised by 1, not by 0
        self.assertTrue(math.isfinite(float(fd.soft_loss(out, qh, qs, torch.zeros(2, 4, 4))[0])))
        # the loss is 0 when the student equals the teachers (no entropy floor), both for heat and side
        q = torch.rand(2, 4, 4) * 0.9 + 0.05
        same = torch.zeros(2, 6, 4, 4); same[:, 0] = torch.log(q) - torch.log1p(-q); same[:, 1] = torch.log(q) - torch.log1p(-q)
        l0, _ = fd.soft_loss(same, q, q, pm)
        self.assertLess(abs(float(l0)), 1e-4)
        # teacher_targets: mean of probabilities, no gradient
        class T(torch.nn.Module):
            def __init__(self, shift):
                super().__init__(); self.shift = shift
            def forward(self, x):
                return torch.zeros(x.shape[0], 6, 4, 4) + self.shift
        x = torch.zeros(2, 1, 8, 8, requires_grad=True)
        h, s_ = fd.teacher_targets([T(0.0), T(2.0)], x)
        self.assertAlmostEqual(float(h[0, 0, 0]), (0.5 + float(torch.sigmoid(torch.tensor(2.0)))) / 2, places=5)
        self.assertFalse(h.requires_grad); self.assertFalse(s_.requires_grad)

    def test_loading_teachers_does_not_touch_the_random_generator(self):
        with tempfile.TemporaryDirectory() as td:
            cache = make_cache(td); a = os.path.join(td, "a"); train(cache, a)
            torch.manual_seed(7); before = torch.get_rng_state()
            fd.load_teachers([a, a, a], 64, "cpu")
            self.assertTrue(torch.equal(before, torch.get_rng_state()), "build_model for the teachers used up random numbers")

    def test_load_teachers_frozen(self):
        with tempfile.TemporaryDirectory() as td:
            cache = make_cache(td); a = os.path.join(td, "a"); train(cache, a)
            ts = fd.load_teachers([a, a], 64, "cpu")
            self.assertEqual(len(ts), 2)
            for t in ts:
                self.assertFalse(t.training); self.assertTrue(all(not q.requires_grad for q in t.parameters()))
            with self.assertRaises(SystemExit):
                fd.load_teachers([a], 96, "cpu")


class SoftTraining(unittest.TestCase):
    def test_same_input_weight_zero_and_training(self):
        with tempfile.TemporaryDirectory() as td:
            cache = make_cache(td)
            a, b, c = (os.path.join(td, n) for n in "abc")
            train(cache, a)                                                     # no teachers; also the teacher for b and c
            a2 = os.path.join(td, "a2"); train(cache, a2)                       # control: two runs without teachers must be identical (one thread, deterministic kernels, CPU)
            ctrl = max_diff(a, a2)
            print(f"\nCONTROL (no teachers twice): max weight difference {ctrl:.3e}", flush=True)
            self.assertLess(ctrl, 1e-6, "two runs without teachers already differ: the test cannot judge the teachers")
            train(cache, b, "--teachers", a, "--soft-weight", "0")
            d0 = max_diff(a, b)
            print(f"\nweight 0 with a teacher against no teacher: max weight difference {d0:.3e}", flush=True)
            self.assertLess(d0, 1e-6)
            student_in, teacher_in = [], []
            real = fd.teacher_targets
            def spy(teachers, x):
                teacher_in.append(x.detach().clone())
                return real(teachers, x)
            def pre(module, args):
                if type(module).__name__ == "Finder" and module.training:
                    student_in.append(args[0].detach().clone())
            fd.teacher_targets = spy
            h = torch.nn.modules.module.register_module_forward_pre_hook(pre)
            try:
                mc, hc = train(cache, c, "--teachers", a, "--soft-weight", "0.5")
            finally:
                fd.teacher_targets = real; h.remove()
            self.assertGreater(len(student_in), 0); self.assertEqual(len(student_in), len(teacher_in))
            for s, t in zip(student_in, teacher_in):
                self.assertTrue(torch.equal(s, t), "the teachers saw another picture than the student")
            rows = [r for r in hc if "soft_heat" in r]
            self.assertEqual(len(rows), 4)
            for r in rows:
                self.assertTrue(all(math.isfinite(r[k]) for k in ("heat", "soft_heat", "soft_side", "train_seconds")), r)
                self.assertGreater(r["steps"], 0)
            d1 = max_diff(a, c)
            print(f"weight 0.5 against no teacher: max weight difference {d1:.3e}; soft_heat per epoch {[r['soft_heat'] for r in rows]}, label heat {[r['heat'] for r in rows]}", flush=True)
            self.assertGreater(d1, 1e-6)


if __name__ == "__main__":
    unittest.main()
