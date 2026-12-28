"""The levels run v5 (rework thread, Dec 27 after Trolli's worn run): six named stages in two families, each twice,
an overview line per family, the frown and not-shut checks, half closed with its 1 s dwell, and the Ready check in
front of every face. Synthetic data only."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))         # recorder/lang.py, before anything imports canvas
import eyecard  # noqa: E402
import eyes3  # noqa: E402
import eyesound  # noqa: E402
from test_eyes import Base, eyes_at  # noqa: E402
from test_eyes3 import REF, run3  # noqa: E402


class Script(unittest.TestCase):
    def test_levels_steps(self):
        """Levels v5: reference, shut, per family the overview and its three named stages twice, then half closed."""
        for w in (1, 2, 3):
            st = eyes3.script("levels", w)
            self.assertEqual([(i["label"], i["kind"]) for i in st[:2]], [("normal_open", "hold"), ("shut", "hold")])
            self.assertEqual(st[0].get("ref"), "ahead")
            k = 2
            for fam, title, overview, stages in eyes3.LEVEL_FAMILIES:
                ov = st[k]
                self.assertEqual((ov["label"], ov["kind"], ov["cue"], ov["title"]), (fam, "overview", overview, title))
                self.assertEqual(ov["stages"], [lb for lb, _ in stages])
                one, two = st[k + 1:k + 4], st[k + 4:k + 7]
                self.assertEqual([(i["label"], i["cue"]) for i in one], list(stages))        # round 1: light to full
                self.assertEqual(sorted((i["label"], i["cue"]) for i in two), sorted(stages))
                self.assertNotEqual([i["label"] for i in two], [i["label"] for i in one])   # round 2: another order
                for i in one + two:
                    self.assertEqual((i["kind"], i["strength"], i["guided"], i["family"]),
                                     ("move", "named", "words", fam))
                self.assertEqual([i["repeat"] for i in one + two], [1, 1, 1, 2, 2, 2])
                k += 7
            self.assertEqual(k, len(st) - 1)
            self.assertEqual((st[-1]["label"], st[-1]["kind"], st[-1]["cue"]),
                             ("half_closed", "half", eyes3.LEVELS_HALF_CUE))
            self.assertFalse([i for i in st if i["kind"] == "stair" or i.get("full_pair")])
        self.assertEqual(eyes3.LEVEL_LABELS, ("smile", "grin", "laugh", "frown", "angry", "very_angry"))
        orders = {tuple(i["label"] for i in eyes3.script("levels", w)) for w in (1, 2, 3, 4, 5)}
        self.assertGreater(len(orders), 1)
        self.assertEqual(eyes3.script("levels", 1), eyes3.script("levels", 1))
        self.assertEqual(eyes3.ROUTINES["levels"], "levels-v5")

    def test_levels_length(self):
        st = eyes3.script("levels", 1)
        four = eyes3.READY_HOLD_S + eyes3.GO_MIN_S + 3 + eyes3.RELAX_S
        want = (1 + 3) + (1.5 + 3 + 2) + 12 * four + (eyes3.READY_HOLD_S + eyes3.HALF_IN_S + 4 + eyes3.RELAX_S)
        self.assertAlmostEqual(eyes3.fixed_seconds(st, False), want, places=3)
        self.assertAlmostEqual(want, 102.5, places=3)
        r = eyes3.length("levels", 1, speech=lambda t: None)
        self.assertFalse(r["complete"])
        self.assertEqual(r["limit_s"], eyes3.LEVELS_LIMIT_S)
        lines = eyes3.spoken_in(st, "levels")
        self.assertEqual(lines[:2], [eyes3.LINES3["intro_levels"], eyes3.LINES3["red_dot"]])   # the intro says it all
        for _, _, overview, stages in eyes3.LEVEL_FAMILIES:
            self.assertEqual(lines.count(overview), 1)
            for _, cue in stages:
                self.assertEqual(lines.count(cue), 2)
        self.assertEqual(lines.count(eyes3.LINES3["relax_now"]), 12 + 1)

    def test_german_for_every_new_line(self):
        import lang
        de = lang.table("de")
        news = [eyes3.LINES3["intro_levels"], eyes3.LEVEL_OVERVIEW_WORDS, "Good, hold it", eyes3.LINES3["not_shut_again"]]
        for _, title, overview, stages in eyes3.LEVEL_FAMILIES:
            news += [title, overview] + [c for _, c in stages]
        for t in news:
            self.assertIn(t, de)
        for lb in eyes3.LEVEL_LABELS:
            self.assertIn(eyes3.TITLES3[lb], de)

    def test_range_drawing(self):
        _, k0 = eyecard.card_state("laugh", "ramp", 0.0, 2.0, "range:0:0.4")
        _, k1 = eyecard.card_state("laugh", "ramp", 2.0, 2.0, "range:0:0.4")
        _, kb = eyecard.card_state("laugh", "rest", 4.0, 4.0, "range:1:0")
        self.assertEqual((k0, round(k1, 3), kb), (0.0, 0.4, 0.0))

    def test_pair_choice(self):
        P = eyes3.EyeRunV3._pair
        h = lambda v, ok=True: dict(value=v, counts=ok)
        self.assertEqual(P([h(0.45), h(0.50)])[:2], (0, 1))
        self.assertIsNone(P([h(0.40), h(0.55)]))                       # more than 0.10 apart
        self.assertEqual(P([h(0.40), h(0.70), h(0.48)])[:2], (0, 2))  # the third try: the two closest
        self.assertIsNone(P([h(0.45), h(0.46, False)]))                # a hold that doesn't count is never used


def ready_segs(m):
    return [s for s in m["segments"] if s["phase"] == "count" and s.get("count") == "ready"]


class Ready(Base):
    def test_ready_yes(self):
        items = [REF, eyes3.move("laugh", "ahead", "Laugh.")]
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0), items=items, scale=0.05, live_scale=0.05)
        self.assertEqual(out["outcome"], "finished", out)
        segs = ready_segs(m)
        self.assertEqual([s["start_neutral"] for s in segs], ["yes"])
        self.assertEqual(self.said.count(eyes3.neutral_intro(r.run_name)), 1)
        self.assertNotIn(eyes3.LINES3["ready_again"], self.said)

    def test_no_live_goes_on(self):
        items = [REF, eyes3.move("evil_squint", "ahead", "Squint.")]
        b, r, out, m, *_ = run3(self, live=None, items=items)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual({s["start_neutral"] for s in ready_segs(m)}, {"no_data"})

    def test_relaxed_has_no_ready(self):
        items = [REF, eyes3.item("relaxed", "hold", "ahead", "Relax.", 3)]
        b, r, out, m, *_ = run3(self, live=None, items=items)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertFalse([s for s in ready_segs(m) if s["step"] == 1])

    def test_half_closed_has_a_ready(self):
        items = [REF, eyes3.item("half_closed", "half", "ahead", "Halfway.", 4)]
        b, r, out, m, *_ = run3(self, live=None, items=items)
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(len([s for s in ready_segs(m) if s["step"] == 1]), 1)

    def test_looking_down_takes_its_own_reference_first(self):
        """Eye thread change 5: the lid sinks looking down, so 2 s of open eyes on the lower dot first."""
        items = [REF, eyes3.move("sad", "down", "Look sad.", dir_line=eyes3.LINES3["look_down"])]
        b, r, out, m, *_ = run3(self, live=lambda b: eyes_at(1.0 if not b.segments else 0.7), items=items,
                                scale=0.05, live_scale=0.05)
        self.assertEqual(out["outcome"], "finished", out)
        down = [s for s in m["segments"] if s.get("count") == "down_reference"]
        self.assertEqual(len(down), 1)
        self.assertEqual(down[0]["reference_ok"], "yes")                   # 0.7 of ahead: at least 0.5
        self.assertEqual(ready_segs(m)[0]["start_neutral"], "yes")         # against the down reference
        self.assertIn(eyes3.LINES3["look_down"], self.said)


class LevelsRun(Base):
    def run_levels(self, face=None, half=0.6, scale=0.01):
        """A levels run whose fake eyes do what is asked: open in Ready, face[label] (lid share) in the named
        stage's go and hold (open by default), half (share of normal open) in half closed."""
        face = face or {}
        holder = {}
        orig = eyes3.EyeRunV3.__init__

        def init(self_, *a, **kw):
            orig(self_, *a, **kw)
            holder["r"] = self_

        def live(b):
            r = holder.get("r")
            st = r.card.st if r is not None and r.card is not None else None
            if not st or r.live_ref is None:
                return eyes_at(1.0)
            it = r.items[r._k] if r._k < len(r.items) else {}
            if it.get("kind") == "half" and st["phase"] in ("stair", "hold"):
                return eyes_at(half)
            now = getattr(r, "step_now", None) or {}
            if now.get("label") in face and st["phase"] in ("go", "hold"):
                return eyes_at(face[now["label"]])
            return eyes_at(1.0)
        eyes3.EyeRunV3.__init__ = init
        try:
            return run3(self, "levels", live=live, scale=scale, live_scale=0.05, check=True)
        finally:
            eyes3.EyeRunV3.__init__ = orig

    def holds(self, m, label):
        return [s for s in m["segments"] if s["label"] == label and s["phase"] == "hold"]

    def test_whole_run_fake(self):
        b, r, out, m, card, snd, sent = self.run_levels(face={"grin": 0.7, "laugh": 0.5, "angry": 0.7,
                                                              "very_angry": 0.5})
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(m["meta"]["routine"], "levels-v5")
        self.assertEqual(self.said[0], eyes3.LINES3["intro_levels"])
        self.assertNotIn("level_scale", m)
        for lb in eyes3.LEVEL_LABELS:
            hs = self.holds(m, lb)
            self.assertEqual(len(hs), 2, lb)                               # each stage twice, nothing repeated
            self.assertEqual({s["check"] for s in hs}, {"ok"}, lb)
            self.assertTrue(all(s["strength"] == "named" and s["guided"] == "words" for s in hs))
        ovs = [s for s in m["segments"] if s["phase"] == "overview"]
        self.assertEqual([s["label"] for s in ovs], [f for f, *_ in eyes3.LEVEL_FAMILIES])
        shown = [st for st in card.states if st.get("words") == eyes3.LEVEL_OVERVIEW_WORDS]
        self.assertLessEqual({t for _, t, *_ in eyes3.LEVEL_FAMILIES}, {st["title"] for st in shown})
        self.assertEqual({st["name"] for st in card.states if st.get("barc")}, {"half_closed"})   # the only bar
        moves = [s for s in m["segments"] if s["phase"] == "move" and s["label"] in eyes3.LEVEL_LABELS]
        self.assertEqual({s["label"]: s.get("go_move") for s in moves},          # eye thread, review of 83cb3f0
                         {"smile": None, "frown": None, "grin": 0.04, "angry": 0.04, "laugh": 0.07, "very_angry": 0.07})
        self.assertTrue(all(s["settled"] == "yes" and s["moved"] for s in moves), moves)
        self.assertEqual([e["sound"] for e in snd.log if e["sound"].startswith("chime")], [])
        self.assert_private()

    def test_frown_with_narrowed_lids_is_repeated_once(self):
        b, r, out, m, *_ = self.run_levels(face={"frown": 0.7})
        self.assertEqual(out["outcome"], "finished", out)
        hs = self.holds(m, "frown")
        self.assertEqual(len(hs), 4)                                       # both frowns, each once more
        checks = [s["check"] for s in hs]
        self.assertEqual(checks.count("repeat"), 2, checks)
        self.assertEqual(checks.count("failed"), 2, checks)
        self.assertEqual([s["check_value"] for s in hs], [0.7] * 4)
        flags = [f for f in m["flagged"] if f["label"] == "frown"]
        self.assertEqual(len(flags), 2)
        self.assertTrue(all(f["why"] == "lids narrowed in the frown" for f in flags), flags)

    def test_a_shut_laugh_is_repeated_once(self):
        b, r, out, m, *_ = self.run_levels(face={"laugh": 0.12})
        self.assertEqual(out["outcome"], "finished", out)
        checks = [s["check"] for s in self.holds(m, "laugh")]
        self.assertEqual((checks.count("repeat"), checks.count("failed")), (2, 2), checks)
        self.assertEqual(self.said.count(eyes3.LINES3["not_shut_again"]), 2)
        self.assertNotIn(eyes3.LINES3["full_again"], self.said)
        self.assertEqual([s["check"] for s in self.holds(m, "grin")], ["ok", "ok"])
        flags = [f for f in m["flagged"] if f["label"] == "laugh"]
        self.assertEqual([f["why"] for f in flags], ["eyes fully shut in the face"] * 2)

    def test_strong_real_faces_pass(self):
        """Eye thread: tonight's full faces went to 0.26-0.55 of normal open; only below 0.20 is shut."""
        b, r, out, m, *_ = self.run_levels(face={"laugh": 0.26, "very_angry": 0.26, "angry": 0.45, "grin": 0.45,
                                                 "smile": 0.26})
        self.assertEqual(out["outcome"], "finished", out)
        for lb in ("smile", "grin", "laugh", "angry", "very_angry"):
            self.assertEqual([s["check"] for s in self.holds(m, lb)], ["ok", "ok"], lb)
        self.assertFalse(m["flagged"][1:] if m["flagged"] and m["flagged"][0]["label"] == "shut" else m["flagged"])

    def test_a_shut_smile_is_repeated_too(self):
        b, r, out, m, *_ = self.run_levels(face={"smile": 0.12, "frown": 1.0})
        self.assertEqual([s["check"] for s in self.holds(m, "smile")].count("repeat"), 2)
        self.assertEqual([s["check"] for s in self.holds(m, "frown")], ["ok", "ok"])

    def test_no_lid_move_goes_on_after_the_longest_wait(self):
        """A grin may really not move the lids: settled no after GO_MAX_S, moved false, no repeat, no flag."""
        b, r, out, m, *_ = self.run_levels(face={"grin": 1.0})
        moves = [s for s in m["segments"] if s["phase"] == "move" and s["label"] == "grin"]
        self.assertEqual([(s["settled"], s["moved"]) for s in moves], [("no", False)] * 2)
        self.assertTrue(all(s["go_after_name_s"] >= eyes3.GO_MAX_S - 0.2 for s in moves), moves)
        self.assertEqual([s["check"] for s in self.holds(m, "grin")], ["ok", "ok"])
        self.assertFalse([f for f in m["flagged"] if f["label"] == "grin"])

    def test_half_closed_dwell_fills_and_says_good(self):
        b, r, out, m, card, *_ = self.run_levels(half=0.6)
        self.assertEqual(out["outcome"], "finished", out)
        tgt = [s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "target"]
        self.assertEqual([s["target"] for s in tgt], ["yes"])
        bars = [st for st in card.states if st.get("barc") and st.get("name") == "half_closed"
                and st["barc"].get("state") == "in"]
        self.assertEqual([w for i, w in enumerate(st["words"] for st in bars) if i == 0 or bars[i - 1]["words"] != w],
                         ["Hold still", "Good, hold it"])           # still first (Dec 27 eve), then the fill
        bars = [st for st in bars if st["words"] == "Good, hold it"]
        fills = [st["barc"]["fill"] for st in bars]
        self.assertTrue(any(f and f > 0 for f in fills), fills)
        self.assertEqual(fills, sorted(fills, key=lambda f: f or 0))
        held = [s for s in m["segments"] if s["label"] == "half_closed" and s["phase"] == "hold"]
        self.assertEqual(len(held), 1)
        self.assertGreaterEqual(held[0]["start_ns"], tgt[0]["end_ns"])
        self.assertEqual((held[0]["check"], held[0]["hold_spread"]), ("ok", 0.0))
        self.assertEqual(tgt[0]["still_spread"], 0.0)
        self.assertGreaterEqual(tgt[0]["still_s"], eyes3.HALF_STILL_S)


if __name__ == "__main__":
    unittest.main()
