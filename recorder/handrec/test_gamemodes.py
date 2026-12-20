#!/usr/bin/env python3
"""Game modes: points, combo, rotation, the store, history and the tip where the most points are. No headset, no sound, no pictures."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gamemodes as gm  # noqa: E402


def kept(shot, group="1", ok=True, failed=(), attempt=0, more=False):
    return dict(phase="kept", shot=shot, group=group, ok=ok, failed=list(failed), attempt=attempt, more=more)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.store = gm.Store(os.path.join(self.td, "games.json"))

    clock = [1000.0]

    def game(self, mode="score", key="p1", name="Alex", now=None, sounds=True, ctx=""):
        if now is None:                 # every game is its own visit: its own timestamp
            Base.clock[0] += 100.0
            now = Base.clock[0]
        return gm.Game(mode, self.store, key, name, now=now, sounds=sounds, ctx=ctx)


class Points(Base):
    def test_first_clean_take(self):
        g = self.game()
        g.observe(kept("l_palm"))
        self.assertEqual(g.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR + gm.NEW_POSE)      # 10+5+7+10 = 32
        self.assertEqual(g.takes, 1)

    def test_seen_take_in_the_same_room_and_light_pays_half_the_base(self):
        self.store.mark_seen("p1", "1:l_palm@")
        g = self.game()
        g.observe(kept("l_palm"))
        self.assertEqual(g.points, gm.SEEN_BASE + gm.CLEAN + gm.SPOT_FLOOR)
        self.assertIn("Seen before.", g.breakdown())

    def test_same_take_in_a_new_room_or_light_is_not_a_new_pose(self):
        a = self.game(ctx="bedroom+C")
        a.observe(kept("l_palm"))
        b = self.game(ctx="living+A")
        b.observe(kept("l_palm"))
        self.assertEqual(b.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR)       # no new-pose bonus; a new cell
        self.assertIn("New room or light.", b.breakdown())
        c = self.game(ctx="living+A")
        c.observe(kept("l_palm"))
        self.assertEqual(c.points, gm.SEEN_BASE + gm.CLEAN + gm.SPOT_FLOOR)

    def test_failed_checks_still_score_and_never_lose(self):
        g = self.game()
        g.observe(kept("a", ok=False, failed=["view"]))
        self.assertEqual(g.points, gm.BASE + gm.SPOT_FLOOR + gm.NEW_POSE)
        before = g.points
        g.observe(kept("b", ok=False, failed=["hand seen"], attempt=1))
        self.assertGreater(g.points, before)
        self.assertEqual(g.streak, 0)

    def test_a_retake_that_ends_clean_earns_clean(self):
        g = self.game()
        g.observe(kept("a", ok=True, attempt=1))
        self.assertEqual(g.clean, 1)

    def test_spot_floor_and_cap(self):
        g = self.game()
        g.observe(kept("a"))                                 # the check is off: the floor
        self.assertIn("Spot 7.", g.breakdown())
        h = self.game(key="p2")
        h.observe(dict(kept("a"), spot_extra=3))
        self.assertEqual(h.points - g.points, 3)
        i = self.game(key="p3")
        i.observe(dict(kept("a"), spot_extra=99))            # never above the cap
        self.assertEqual(i.points, h.points)
        j = self.game(key="p4")
        j.observe(dict(kept("a"), spot_extra=-5))            # never below the floor
        self.assertEqual(j.points, g.points)

    def test_moves_groups_pay_extra(self):
        g = self.game()
        g.observe(kept("wave", group="17"))
        self.assertEqual(g.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR + gm.MOVES + gm.NEW_POSE)

    def test_visit_multiplier_steps_by_finished_groups(self):
        self.assertEqual([gm.multiplier(n) for n in range(5)], [1.0, 1.2, 1.4, 1.5, 1.5])
        g = self.game()
        g.observe(kept("a"))
        first = g.points
        g.group_done("finished", 1, "1")
        g.observe(kept("b"))
        self.assertEqual(g.points - first - gm.GROUP_DONE, round((gm.BASE + gm.CLEAN + gm.SPOT_FLOOR) * 1.2) + gm.NEW_POSE)

    def test_streak_scores_nothing(self):
        g = self.game()
        got = []
        for i in range(6):
            before = g.points
            g.observe(kept(f"t{i}"))
            got.append(g.points - before)
        self.assertEqual(len(set(got)), 1)                   # same every take: no streak multiplier
        g.observe(kept("x", ok=False, failed=["view"]))
        self.assertEqual(g.streak, 0)

    def test_take_counted_once_and_pieces_only_at_the_end(self):
        g = self.game()
        g.observe(kept("a", more=True))
        self.assertEqual(g.takes, 0)
        g.observe(kept("a"))
        g.observe(kept("a"))                       # the status file is written again: still one take
        self.assertEqual(g.takes, 1)

    def test_ref_and_practice_never_count(self):
        g = self.game()
        g.observe(kept("ref"))
        g.observe(kept("practice"))
        self.assertEqual(g.takes, 0)

    def test_group_bonus_only_when_finished(self):
        g = self.game()
        g.group_done("quit", 3)
        g.group_done("no hands", 3)
        self.assertEqual(g.points, 0)
        g.group_done("finished", 4)
        self.assertEqual((g.points, g.groups), (gm.GROUP_DONE, 1))

    def test_breakdown_sentences(self):
        g = self.game()
        g.observe(kept("a"))
        self.assertEqual(g.breakdown(), "+32 points. Clean take. New pose. Spot 7.")
        g.group_done("finished", 1, "1")
        g.observe(kept("b"))
        self.assertEqual(g.breakdown(), "+36 points. Clean take. New pose. Spot 7. Visit x1.2.")

    def test_points_never_negative_and_no_finder_inputs(self):
        g = self.game()
        g.observe(dict(phase="kept", shot="a", group="1"))      # no ok/failed keys: still scores the base
        self.assertEqual(g.points, gm.BASE + gm.SPOT_FLOOR + gm.NEW_POSE)


class Bonuses(Base):
    def test_new_room_and_light_are_paid_when_the_group_is_finished_not_per_take(self):
        self.store.mark_seen("p1", "1:a@bed+C")
        g = self.game(ctx="kit+A")
        g.observe(kept("a"))
        self.assertEqual(g.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR)         # a take pays no room bonus
        g.group_done("finished", 1, "1")
        self.assertEqual(g.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR + gm.GROUP_DONE + gm.NEW_ROOM + gm.NEW_LIGHT)
        self.assertEqual([t for t, _ in g.group_bonus], ["Group done", "New room", "New light"])
        h = self.game(ctx="kit+A")                       # the same room and light again: nothing new
        h.observe(kept("a"))
        h.group_done("finished", 1, "1")
        self.assertEqual(h.points, gm.SEEN_BASE + gm.CLEAN + gm.SPOT_FLOOR + gm.GROUP_DONE)

    def test_new_light_in_a_known_room_pays_the_light_only_once_per_run(self):
        self.store.mark_seen("p1", "1:a@bed+C")
        g = self.game(ctx="bed+A")
        g.observe(kept("a"))
        g.group_done("finished", 1, "1")
        self.assertEqual([t for t, _ in g.group_bonus], ["Group done", "New light"])
        g.group_done("finished", 1, "2")
        self.assertEqual([t for t, _ in g.group_bonus], ["Group done"])        # not paid again

    def test_light_cap_per_room(self):
        for light in "CAS":
            self.store.mark_seen("p1", f"1:a@bed+{light}")
        g = self.game(ctx="bed+D")
        g.observe(kept("a"))
        g.group_done("finished", 1, "1")
        self.assertEqual([t for t, _ in g.group_bonus], ["Group done"])

    def test_changing_the_label_mid_group_earns_nothing(self):
        g = self.game(ctx="bed+C")
        g.observe(kept("a"))
        self.assertEqual(g.group_done("quit", 1, "1"), [])
        self.assertEqual(g.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR + gm.NEW_POSE)

    def test_weekly_goal_bonus_on_the_third_group(self):
        for i in range(2):
            self.store.add_run("p1", "Trolli", dict(ts=f"t{i}", mode="stars", points=50, takes=4, groups=1,
                                                    week=gm.iso_week(2000.0), scoring=2))
        g = self.game("stars", key="p1", now=2000.0)
        g.observe(kept("a"))
        g.group_done("finished", 1, "1")
        self.assertIn(("Weekly goal", gm.WEEK_BONUS), g.group_bonus)
        self.assertIn("Weekly goal · 3 of 3 groups ✓", "\n".join(g.summary()))

    def test_variety_badges(self):
        self.store.mark_seen("p1", "1:a@bed+C")
        self.store.mark_seen("p1", "1:a@liv+C")
        g = self.game("stars", key="p1", ctx="kit+C")
        g.observe(kept("a"))
        g.group_done("finished", 1, "1")
        self.assertEqual(g.new_badges, ["3 rooms"])
        self.assertIn("New badge · 3 rooms", "\n".join(g.summary()))
        g.finish(now=2000.0)
        h = self.game("stars", key="p1", ctx="kit+C")
        h.observe(kept("b"))
        h.group_done("finished", 1, "1")
        self.assertEqual(h.new_badges, [])               # a badge comes once


class SpotTests(Base):
    def st(self, step, shot="a"):
        return dict(group="1", shot=shot, since=float(step))

    def looks(self, g, step, oks, t0=100.0, shot="a"):
        """One staged step: a list of ok-dicts, one per look (2 Hz). Returns all tones."""
        ev = []
        for i, ok in enumerate(oks):
            ev += g.spot_tick(self.st(step, shot), ok, True, t0 + i * 0.5)
        return ev

    def test_pling_climbs_one_note_per_look_in_place_and_drops_silently(self):
        g = self.game("stars")
        ev = self.looks(g, 1, [dict(left=True)] * 3 + [dict(left=False)] + [dict(left=True)] * 2)
        freqs = [t[1][0][0] for t in ev]
        self.assertEqual(freqs, [523, 587, 659, 659, 784])        # the miss made no sound and went one step down

    def test_climb_stops_at_the_top_note(self):
        g = self.game("stars")
        ev = self.looks(g, 1, [dict(left=True)] * 8)
        self.assertEqual([t[1][0][0] for t in ev][-3:], [880, 880, 880])

    def test_blind_pose_makes_no_sound_no_popup_and_no_extra(self):
        g = self.game("stars")
        self.assertEqual(self.looks(g, 1, [{}] * 6), [])
        g.spot_tick(self.st(2), {}, True, 200.0)
        g.observe(kept("a"))
        self.assertEqual(g.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR + gm.NEW_POSE)
        self.assertEqual(g.spot.live(200.1), [])

    def test_a_step_held_pays_one_per_hand_with_a_popup_and_ka_ling(self):
        g = self.game("stars")
        self.looks(g, 1, [dict(left=True, right=True)] * 3)
        ev = g.spot_tick(self.st(2), {}, False, 105.0)             # the next cue closes step 1
        self.assertEqual(ev, [("tone", gm.SPOT_DONE)])
        self.assertEqual(sorted((s, t) for s, t, _ in g.spot.live(105.1)), [("left", "+1"), ("right", "+1")])
        self.assertEqual(g.spot.live(105.0 + gm.POPUP_S + 0.1), [])           # gone after a second

    def test_one_false_look_is_not_a_spot(self):
        g = self.game("stars")
        self.looks(g, 1, [dict(left=True)])
        g.spot_tick(self.st(2), {}, False, 105.0)
        self.assertEqual(g.spot.live(105.1), [])

    def test_extra_is_the_mean_of_the_hands_steps_capped_at_three(self):
        g = self.game("stars")
        for step in range(1, 6):                                    # five steps, the left hand held every one
            self.looks(g, step, [dict(left=True, right=(step <= 2))] * 3, t0=10.0 * step)
        g.observe(kept("a"))
        self.assertEqual(g.spot.last_pts, {"left": 5, "right": 2})
        self.assertEqual(g.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR + 3 + gm.NEW_POSE)     # (5+2)/2 = 3.5 -> capped 3
        self.assertIn("Spot 10.", g.breakdown())
        self.assertIn("Left 5, right 2.", g.breakdown())

    def test_score_mode_stays_quiet(self):
        g = self.game("score")
        self.assertEqual(self.looks(g, 1, [dict(left=True)] * 3), [])

    def test_fatigue_after_forty_plings(self):
        g = self.game("stars")
        g.spot.plings = gm.FATIGUE_PLINGS
        ev = self.looks(g, 1, [dict(left=True)] * 4)
        self.assertEqual([t[1][0][0] for t in ev], [523, 659])       # steps 1 and 3 only

    def test_sounds_off(self):
        g = self.game("stars", sounds=False)
        self.assertEqual(self.looks(g, 1, [dict(left=True)] * 3), [])


class Understandable(Base):
    """Dec 18, Trolli's first try: nothing visible during takes, a song at the end, "40" without a meaning."""

    def test_every_mode_shows_points_on_the_saved_bar_and_card(self):
        for k, mode in enumerate(gm.MODES):
            g = self.game(mode, key=f"p{k + 5}")
            g.observe(kept("a"))
            self.assertEqual(g.bar_text(kept("a")), "Saved ✓ · +32")
            self.assertTrue(g.breakdown().startswith("+32 points."))

    def test_visit_multiplier_shows_on_the_bar_and_chip(self):
        g = self.game("stars")
        g.observe(kept("a"))
        self.assertEqual(g.chip(), "32 pts")
        g.group_done("finished", 1, "1")
        g.observe(kept("b"))
        self.assertEqual(g.bar_text(kept("b")), "Saved ✓ · +36 · x1.2")
        self.assertEqual(g.chip(), "x1.2 · 98 pts")

    def test_group_is_paid_once_when_the_recorder_says_finished(self):
        g = self.game("stars")
        g.observe(kept("a"))
        ev = g.observe(dict(phase="finished", group="2", kept=1))
        self.assertEqual(ev, [("tone", gm.CHIME_GROUP)])
        self.assertEqual(g.points, 32 + gm.GROUP_DONE)
        self.assertEqual(g.bar_text(dict(phase="finished")), "Group done · +30")
        self.assertEqual(g.group_text(), "Group bonus: 30 points. 62 points in all.")
        self.assertEqual(g.group_done("finished", 1, "2"), [])          # the app's later call pays nothing more
        self.assertEqual(g.points, 62)

    def test_intro_and_bar_for_every_mode(self):
        for mode in gm.MODES:
            g = self.game(mode)
            self.assertIn("points", gm.INTRO[mode].lower())
            self.assertEqual(g.intro_bar(), "First run · set a score")
        self.store.add_run("p1", "Alex", dict(ts="x", mode="stars", points=500, takes=3, groups=1, week="w"))
        self.assertEqual(self.game().intro_bar(), "First run · set a score")       # an old-scale run is "Before"
        self.store.add_run("p1", "Alex", dict(ts="y", mode="stars", points=62, takes=3, groups=1, week="w", scoring=2))
        self.assertEqual(self.game().intro_bar(), "Best to beat · 62")

    def test_summary_says_what_the_score_means(self):
        self.store.add_run("p1", "Alex", dict(ts="old", mode="score", points=70, takes=3, groups=1, week="w", scoring=2))
        self.store.add_run("p2", "Trolli", dict(ts="old", mode="score", points=118, takes=5, groups=1, week="w", scoring=2))
        for t in "abc":
            self.store.mark_seen("p2", f"1:{t}@x+C")
        g = self.game("stars", key="p1")
        g.observe(kept("a"))
        g.observe(dict(phase="finished", group="2", kept=1))
        g.finish(now=2000.0)
        lines = g.summary()
        self.assertEqual(lines[0], "Stars mode · 62 points · 1 take")
        self.assertEqual(lines[1], "Your best is 70 points. 9 more to beat it.")
        self.assertEqual(lines[2], "Grid cells · 1 · 1 new")
        self.assertEqual(lines[3], "Place 2 of 2 on the board.")          # by grid cells: Trolli has 3, Alex 1
        h = self.game("stars", key="p1", now=3000.0)
        for i in range(8):
            h.observe(kept(f"x{i}"))
        h.observe(dict(phase="finished", group="2", kept=8))
        h.ts = "later"
        h.finish(now=3000.0)
        self.assertTrue(h.summary()[1].startswith("New best!"))
        self.assertEqual(h.summary()[3], "Place 1 of 2 on the board.")

    def test_first_run_line(self):
        g = self.game("score", key="p7")
        g.observe(kept("a"))
        g.finish(now=2000.0)
        self.assertEqual(g.summary()[1], "First run. This is your best so far.")

    def test_howto_fits_the_fonts_characters(self):
        import theme
        for text in list(gm.INTRO.values()) + [gm.HOWTO]:
            self.assertTrue(set(text) <= set(theme.CHARS), text)


class Coverage(Base):
    REC = [dict(person="p1", place="bedroom", light="C", position="sitting", group="1", takes=["a", "b"]),
           dict(person="p1", place="bedroom", light="C", position="sitting", group="2", takes=["c"]),
           dict(person="p1", place="living", light="C", position="sitting", group="1", takes=["a"]),
           dict(person="p2", place="bedroom", light="A", position="sitting", group="1", takes=["a"])]

    def test_recorded_before_is_not_new_again(self):
        self.store.import_records("p1", self.REC)
        g = self.game(key="p1", ctx="bedroom+C")
        g.observe(kept("a"))                                   # group 1, take a: recorded in this room and light
        self.assertEqual(g.points, gm.SEEN_BASE + gm.CLEAN + gm.SPOT_FLOOR)
        h = self.game(key="p1", ctx="bedroom+A")
        h.observe(kept("a", group="1"))                        # same take, new light: new again
        self.assertEqual(h.points, gm.BASE + gm.CLEAN + gm.SPOT_FLOOR)
        self.assertIn("New room or light.", h.breakdown())

    def test_import_ignores_other_people_and_repeats(self):
        self.store.import_records("p1", self.REC)
        n = len(self.store.person("p1")["seen"])
        self.store.import_records("p1", self.REC)
        self.assertEqual(len(self.store.person("p1")["seen"]), n)
        self.assertFalse(any("A" == e.split("+")[-1] for e in self.store.person("p1")["seen"]))

    def test_best_setting_is_the_least_recorded_room_and_light(self):
        places, lights = ["bedroom", "living"], ["C", "A"]
        self.assertEqual(gm.best_setting(self.REC, "p1", places, lights), ("bedroom", "A", 0))
        self.assertEqual(gm.best_setting([], "p1", places, lights), ("bedroom", "C", 0))
        full = [dict(person="p1", place=p, light=l, position="sitting", group="1") for p in places for l in lights]
        self.assertEqual(gm.best_setting(full + full[:1], "p1", places, lights), ("bedroom", "A", 1))
        self.assertEqual(gm.best_setting(self.REC, "p1", places, lights, "standing"), ("bedroom", "C", 0))
        self.assertIsNone(gm.best_setting(self.REC, "p1", [], lights))

    def test_tip_replaces_the_mode_line_but_not_a_badge(self):
        g = self.game("stars", key="p9")
        g.observe(kept("a"))
        tip = "Most points next time · Living room · Natural light only"
        self.assertIn(tip, g.summary(tip=tip)[:4])
        self.assertNotIn(tip, g.summary())


class Sounds(Base):
    def test_stars_one_sound_per_take_new_clean_plain(self):
        self.store.mark_seen("p1", "1:a@")
        self.store.mark_seen("p1", "1:b@")
        g = self.game("stars")
        self.assertEqual(g.observe(kept("a")), [("tone", gm.CHIME_CLEAN)])
        self.assertEqual(g.observe(kept("b", ok=False, failed=["view"])), [("tone", gm.CHIME)])
        self.assertEqual(g.observe(kept("c")), [("tone", gm.CHIME_NEW)])
        self.assertEqual(g.group_done("finished", 2), [("tone", gm.CHIME_GROUP)])

    def test_every_tone_is_in_the_pentatonic_scale_and_not_shrill(self):
        scale = {523, 587, 659, 784, 880, 1047, 1175, 1319, 1568}
        for seq in (gm.CHIME, gm.CHIME_CLEAN, gm.CHIME_NEW, gm.CHIME_GROUP):
            for f, ms in seq:
                self.assertIn(f, scale)
                self.assertLessEqual(f, 1568)

    def test_sounds_off_gives_no_events(self):
        g = self.game("stars", sounds=False)
        self.assertEqual(g.observe(kept("a")), [])
        self.assertEqual(g.group_done("finished", 2), [])


class Rotation(Base):
    def play(self, mode, key="p2"):
        g = self.game(mode, key=key)
        g.observe(kept("a"))
        g.finish(now=2000.0)

    def test_rotates_through_all_modes_then_starts_over(self):
        seen = []
        for _ in range(4):
            m = gm.resolve("rotate", self.store, "p2")
            seen.append(m)
            self.play(m)
        self.assertEqual(seen, ["stars", "score", "stars", "score"])

    def test_people_rotate_separately(self):
        self.play("stars", "p2")
        self.assertEqual(gm.resolve("rotate", self.store, "p3"), "stars")
        self.assertEqual(gm.resolve("rotate", self.store, "p2"), "score")

    def test_fixed_and_off(self):
        self.assertEqual(gm.resolve("score", self.store, "p1"), "score")
        self.assertIsNone(gm.resolve("beat", self.store, "p1"))          # dropped: an old setting means no game
        self.assertIsNone(gm.resolve("off", self.store, "p1"))
        self.assertIsNone(gm.resolve("nonsense", self.store, "p1"))

    def test_empty_run_is_not_saved(self):
        g = self.game("stars", key="p9")
        self.assertFalse(g.finish())
        self.assertEqual(gm.resolve("rotate", self.store, "p9"), "stars")


class Stored(Base):
    def test_round_trip_and_privacy(self):
        g = self.game("score", key="p2", name="Alex")
        g.observe(kept("a"))
        g.finish(now=2000.0)
        again = gm.Store(self.store.path)
        self.assertEqual(again.board(), [("Alex", 1, 32)])
        again.forget_name("p2")             # Delete my recording: the name goes, the score stays (consent v3)
        self.assertEqual(again.board(), [("Person 2", 1, 32)])
        with open(self.store.path) as f:
            text = f.read()
        for word in ("cam", "raw", "frames", "consent"):
            self.assertNotIn(word, text)
        self.assertEqual(set(json.loads(text)), {"version", "people", "ratings", "favourite"})

    def test_board_ranks_by_grid_cells_then_points(self):
        for key, name, pts, cells in (("p1", "Trolli", 90, 2), ("p2", "Alex", 140, 1), ("p3", "Mia", 200, 2)):
            self.store.add_run(key, name, dict(ts="t1", mode="score", points=pts, takes=5, groups=1, week="x", scoring=2))
            for c in range(cells):
                self.store.mark_seen(key, f"1:{c}@r+C")
        self.store.add_run("p1", "Trolli", dict(ts="t2", mode="score", points=60, takes=5, groups=1, week="x", scoring=2))
        self.assertEqual(self.store.board(), [("Mia", 2, 200), ("Trolli", 2, 90), ("Alex", 1, 140)])
        self.assertEqual(self.store.board(limit=1)[0][0], "Mia")
        self.store.add_run("p4", "Old", dict(ts="t1", mode="score", points=999, takes=5, groups=1, week="x"))   # before
        self.assertEqual(len(self.store.board()), 3)

    def test_ratings_and_favourite(self):
        self.store.add_rating("p2", "stars", 5)
        self.store.add_rating("p2", "stars", 3)
        self.store.add_rating("p2", "score", 4)
        self.store.add_rating("p2", "score", 9)           # out of range: ignored
        self.store.add_rating("p2", "off", 5)             # not a mode: ignored
        self.store.set_favourite("p2", "stars")
        self.store.set_favourite("p2", "nonsense")
        again = gm.Store(self.store.path)
        av = again.averages("p2")
        self.assertEqual(av["stars"], (4.0, 2))
        self.assertEqual(av["score"], (4.0, 1))
        self.assertEqual(av["score"], (4.0, 1))
        self.assertEqual(again.d["favourite"], {"p2": "stars"})

    def test_same_visit_saved_twice_counts_once(self):
        g = self.game("score", key="p2")
        g.observe(kept("a"))
        g.finish(now=2000.0)
        g.observe(kept("b"))
        g.finish(now=2100.0)
        runs = gm.Store(self.store.path).person("p2")["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0]["takes"], 2)

    def test_broken_file_starts_fresh(self):
        with open(self.store.path, "w") as f:
            f.write("{not json")
        s = gm.Store(self.store.path)
        self.assertEqual(s.board(), [])

    def test_summary_text_uses_only_the_fonts_characters(self):
        import theme
        ok = set(theme.CHARS)
        for mode in gm.MODES:
            g = self.game(mode)
            g.observe(kept("a"))
            g.group_done("finished", 1)
            for line in g.summary() + [g.breakdown(), g.chip(), g.bar_text(kept("a")) or ""]:
                self.assertTrue(set(line) <= ok, (mode, line))


if __name__ == "__main__":
    unittest.main()
