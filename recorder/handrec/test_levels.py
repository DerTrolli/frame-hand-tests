"""The levels run since the Dec 27 redesign (EYE-INSTRUCTIONS-REDESIGN.md section 5A, EYE-LABEL-CHECK.md): the full
pairs that scale the staircases, the staircases on bar C, the single partial faces by words, and the Ready check in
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
        for w in (1, 2, 3):
            st = eyes3.script("levels", w)
            self.assertEqual([(i["label"], i["kind"]) for i in st[:6]],
                             [("normal_open", "hold"), ("shut", "hold"), ("laugh", "move"), ("evil_squint", "move"),
                              ("laugh", "move"), ("evil_squint", "move")])
            self.assertEqual(st[0].get("ref"), "ahead")
            self.assertTrue(all(i["strength"] == "full" and i["full_pair"] for i in st[2:6]))
            self.assertEqual([i["cue"] for i in st[2:6]], [eyes3.FULL_CUE["laugh"], eyes3.FULL_CUE["evil_squint"]] * 2)
            self.assertEqual([(i["label"], i["kind"]) for i in st[6:8]], [("laugh", "stair"), ("evil_squint", "stair")])
            self.assertEqual(st[7]["asked"], "lid")              # the squint's staircase asks how narrow, not how angry
            singles = st[8:-1]
            self.assertEqual(sorted((i["label"], i["strength"]) for i in singles),
                             sorted([(lb, a) for lb in ("laugh", "evil_squint") for a in ("little", "little", "half")]))
            self.assertTrue(all(i["guided"] == "words" and i["cue"] == eyes3.SINGLE_CUE[(i["label"], i["strength"])]
                                for i in singles))
            labels = [i["label"] for i in st[6:-1]]
            self.assertFalse([k for k in range(len(labels) - 2) if labels[k] == labels[k + 1] == labels[k + 2]])
            self.assertEqual((st[-1]["label"], st[-1]["kind"], st[-1]["cue"]),
                             ("half_closed", "half", eyes3.LEVELS_HALF_CUE))
            self.assertNotIn(eyes3.LINES3["again"], [i["cue"] for i in st])
        orders = {tuple((i["label"], i["strength"]) for i in eyes3.script("levels", w)) for w in (1, 2, 3)}
        self.assertEqual(len(orders), 3)
        self.assertEqual(eyes3.script("levels", 1), eyes3.script("levels", 1))

    def test_cut_order(self):
        """Cut first: the second "a little" of each face, then the evil squint's staircase (label check)."""
        for w in (1, 2, 3):
            full = eyes3.script("levels", w, cut=0)
            c1 = eyes3.script("levels", w, cut=1)
            c2 = eyes3.script("levels", w, cut=2)
            self.assertEqual(len(full) - len(c1), 2)
            gone = [i for i in full if i not in c1]
            self.assertEqual({(i["label"], i["strength"], i["repeat"]) for i in gone},
                             {("laugh", "little", 2), ("evil_squint", "little", 2)})
            self.assertEqual([(i["label"], i["kind"]) for i in c1 if i not in c2], [("evil_squint", "stair")])
            for st in (c1, c2):
                labels = [i["label"] for i in st[6:-1]]
                self.assertFalse([k for k in range(len(labels) - 2) if labels[k] == labels[k + 1] == labels[k + 2]])

    def test_levels_length(self):
        st = eyes3.script("levels", 1)
        stair = eyes3.READY_HOLD_S + eyes3.STAIR_IN_S + 2 * max(eyes3.STAIR_IN_S, eyesound.CHIME_S) + \
            3 * eyes3.STAIR_HOLD_S + 1.8 + eyes3.RELAX_S
        four = eyes3.READY_HOLD_S + eyes3.GO_MIN_S + 3 + eyes3.RELAX_S
        want = (1 + 3) + (1.5 + 3 + 2) + 4 * four + 2 * stair + 6 * four + (1 + 0.5 + 4 + 2)
        self.assertAlmostEqual(eyes3.fixed_seconds(st, False), want, places=3)
        r = eyes3.length("levels", 1, speech=lambda t: None)
        self.assertFalse(r["complete"])
        self.assertEqual(r["limit_s"], eyes3.LEVELS_LIMIT_S)
        lines = eyes3.spoken_in(st, "levels")
        self.assertEqual(lines[:2], [eyes3.LINES3["intro_levels"], eyes3.LINES3["red_dot"]])   # the intro says it all
        self.assertEqual(lines.count(eyes3.LINES3["relax_now"]), 4 + 2 + 6 + 1)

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
    FULL = {1: 0.50, 2: 0.52, 3: 0.51}       # the full holds' lid share by try: they agree within 0.10

    def run_levels(self, full=None, scale=0.01, beyond=None):
        """A levels run whose fake eyes do what the card asks: open in Ready, the full face in Go and the hold, the
        green zone's lid on bar C (beyond: the position given in the open full zone, a stronger face)."""
        full = full or self.FULL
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
            barc = st.get("barc")
            if barc and barc.get("zone") and st["phase"] in ("stair", "hold") and it.get("kind") == "stair":
                lo, hi = barc["zone"]
                p = (lo + hi) / 2 if hi is not None else (beyond if beyond is not None else lo + 0.1)
                scale_ = r.level_scale[it["label"]]["scale"]
                return eyes_at(1 - p * (1 - scale_))
            now = getattr(r, "step_now", None) or {}
            if now.get("full_pair") and st["phase"] in ("go", "hold"):
                return eyes_at(full[now["repeat"]])
            return eyes_at(1.0)
        eyes3.EyeRunV3.__init__ = init
        try:
            return run3(self, "levels", live=live, scale=scale, live_scale=0.05)
        finally:
            eyes3.EyeRunV3.__init__ = orig

    def test_whole_run_fake(self):
        b, r, out, m, card, snd, sent = self.run_levels()
        self.assertEqual(out["outcome"], "finished", out)
        self.assertEqual(m["meta"]["routine"], "levels-v4")
        self.assertEqual(self.said[0], eyes3.LINES3["intro_levels"])
        for label in ("laugh", "evil_squint"):
            sc = m["level_scale"][label]
            self.assertAlmostEqual(sc["scale"], 0.51, places=2)
            self.assertEqual(sorted({h["try"] for h in sc["holds"]}), [1, 2])     # no third try
        for k, it in enumerate(r.items):
            if it["kind"] != "stair":
                continue
            holds = [s for s in m["segments"] if s["step"] == k and s["phase"] == "hold"]
            self.assertEqual([s["strength"] for s in holds], list(eyes3.STAIR_ZONE_NAMES))
            self.assertEqual([s["reached"] for s in holds], ["yes"] * 3)
            self.assertTrue(all(s["guided"] == "bar" for s in holds))
            self.assertEqual([s["asked_share"] for s in holds], [0.333, 0.667, 1.0])
            self.assertEqual([s["check"] for s in holds], ["not_checked"] * 3)        # staircase holds: never judged
            self.assertEqual([s["zone_half"] for s in holds], [0.12] * 3)            # scale 0.51: the 0.12 floor
            self.assertIsNone(holds[2]["zone"][1])                                  # the full zone is open
            if it["label"] == "evil_squint":
                self.assertTrue(all(s["asked"] == "lid" for s in holds))
            tgts = [s for s in m["segments"] if s["step"] == k and s["phase"] == "target"]
            self.assertEqual(len(tgts), 3)
            for t, h in zip(tgts, holds):            # the hold starts after the green was reached and the chime ended
                self.assertGreaterEqual(h["start_ns"], t["end_ns"])
                if h.get("chime"):
                    self.assertGreaterEqual(h["start_ns"], h["chime"]["asked_ns"] + h["chime"]["seconds"] * 1e9 * 0.9)
        # sounds: zone 2 and 3 chimes and the release per staircase, nothing else
        self.assertEqual([e["sound"] for e in snd.log], ["chime_2", "chime_3", "release"] * 2)
        # bar C frozen in every staircase hold; the single partial faces have no bar
        stair_holds = [st for st in card.states if st["phase"] == "hold" and st.get("barc")]
        self.assertTrue(stair_holds and all(st["barc"]["state"] == "frozen" for st in stair_holds))
        single = [s for s in m["segments"] if s["phase"] == "hold" and s.get("strength") in ("little", "half")]
        self.assertEqual(len(single), 6)
        self.assertTrue(all(s["guided"] == "words" for s in single))
        self.assertEqual(m["pattern"]["stair_zones"], [0.3333, 0.6667, 1.0])
        moves = [s for s in m["segments"] if s["phase"] == "move" and s.get("go_move") is not None]
        self.assertEqual({s["go_move"] for s in moves if s["strength"] == "little"}, {eyes3.GO_MOVE_LITTLE})
        self.assertEqual({s["go_move"] for s in moves if s["strength"] == "full"}, {eyes3.GO_MOVE})
        self.assert_private()

    def test_zone_width_follows_the_scale(self):
        """Eye thread, review of fac2044: at least 0.04 of lid either side, at most 1/6 of the face."""
        self.assertEqual(eyes3.stair_half(0.4), 0.12)
        self.assertAlmostEqual(eyes3.stair_half(0.8), 1 / 6)
        self.assertAlmostEqual(eyes3.stair_half(0.7), 0.1333, places=3)
        self.assertEqual(eyes3.stair_zone(0, 0.4), (1 / 3 - 0.12, 1 / 3 + 0.12))
        self.assertIsNone(eyes3.stair_zone(2, 0.8)[1])
        for full, half in ((0.4, 0.12), (0.8, 0.167)):
            b, r, out, m, card, snd, sent = self.run_levels(full={1: full, 2: full, 3: full})
            self.assertEqual(out["outcome"], "finished", out)
            holds = [s for s in m["segments"] if s["phase"] == "hold" and s.get("asked_share")
                     and s.get("guided") == "bar"]
            self.assertEqual(len(holds), 6)
            self.assertEqual({s["zone_half"] for s in holds}, {half})
            self.assertEqual([s["reached"] for s in holds], ["yes"] * 6)
            self.tearDown()
            self.setUp()

    def test_a_stronger_face_than_full_counts(self):
        b, r, out, m, card, snd, sent = self.run_levels(beyond=1.3)
        holds = [s for s in m["segments"] if s["phase"] == "hold" and s.get("asked_share") == 1.0]
        self.assertEqual([s["reached"] for s in holds], ["yes", "yes"])
        shown = [st["barc"] for st in card.states if st.get("barc") and st["barc"].get("marker") == 1.3
                 and st["barc"]["state"] != "frozen"]
        self.assertTrue(shown and all(b_["state"] == "in" for b_ in shown))

    def test_full_pair_not_agreeing_gets_a_third_try(self):
        b, r, out, m, card, snd, sent = self.run_levels(full={1: 0.40, 2: 0.60, 3: 0.55})
        self.assertEqual(out["outcome"], "finished", out)
        sc = m["level_scale"]["laugh"]
        self.assertEqual(sorted({h["try"] for h in sc["holds"]}), [1, 2, 3])
        self.assertAlmostEqual(sc["scale"], 0.575, places=3)                 # 0.60 and 0.55: the closest two
        self.assertEqual(self.said.count(eyes3.FULL_CUE["laugh"]), 3)

    def test_no_pair_means_words_only(self):
        b, r, out, m, card, snd, sent = self.run_levels(full={1: 0.30, 2: 0.60, 3: 0.82})
        self.assertEqual(out["outcome"], "finished", out)
        self.assertIsNone(m["level_scale"]["laugh"]["scale"])
        k = next(i for i, it in enumerate(r.items) if it["kind"] == "stair" and it["label"] == "laugh")
        holds = [s for s in m["segments"] if s["step"] == k and s["phase"] == "hold"]
        self.assertEqual([s["guided"] for s in holds], ["words"] * 3)
        self.assertIn(eyes3.LINES3["more"], self.said)
        self.assertIn(eyes3.LINES3["full_way"], self.said)


if __name__ == "__main__":
    unittest.main()
