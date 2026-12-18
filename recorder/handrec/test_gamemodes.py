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
        self.assertEqual(g.points, gm.BASE + gm.CLEAN + gm.NEW_POSE)      # 20, no combo yet
        self.assertEqual(g.takes, 1)

    def test_seen_pose_is_not_new(self):
        self.store.mark_seen("p1", "1:l_palm@")
        g = self.game()
        g.observe(kept("l_palm"))
        self.assertEqual(g.points, gm.BASE + gm.CLEAN)

    def test_same_take_in_a_new_room_or_light_is_new_again(self):
        a = self.game(ctx="bedroom+C")
        a.observe(kept("l_palm"))
        b = self.game(ctx="living+A")
        b.observe(kept("l_palm"))
        self.assertEqual(b.points, gm.BASE + gm.CLEAN + gm.NEW_POSE)
        self.assertIn("New room or light.", b.breakdown())
        c = self.game(ctx="living+A")
        c.observe(kept("l_palm"))
        self.assertEqual(c.points, gm.BASE + gm.CLEAN)           # the third time there: nothing new

    def test_failed_checks_still_score_and_never_lose(self):
        g = self.game()
        g.observe(kept("a", ok=False, failed=["view"]))
        self.assertEqual(g.points, gm.BASE + gm.NEW_POSE)
        g.observe(kept("b", ok=False, failed=["hand seen"], attempt=1))
        self.assertGreater(g.points, gm.BASE + gm.NEW_POSE)
        self.assertEqual(g.streak, 0)

    def test_retaken_take_is_not_clean(self):
        g = self.game()
        g.observe(kept("a", ok=True, attempt=1))
        self.assertEqual(g.clean, 0)

    def test_combo_grows_to_the_cap_and_breaks_quietly(self):
        g = self.game()
        got = []
        for i in range(8):
            before = g.points
            g.observe(kept(f"t{i}"))
            got.append(g.points - before)
        self.assertEqual(got[0], 20)
        self.assertEqual(got[1], round(20 * 1.1))
        self.assertEqual(got[-1], round(20 * (1 + gm.COMBO_MAX)))
        ev = g.observe(kept("x", ok=False, failed=["view"]))
        self.assertEqual(g.streak, 0)
        self.assertEqual(ev, [("tone", gm.CHIME)] if g.mode == "stars" else ev)   # no special sound for a break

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
        self.assertEqual(g.breakdown(), "+20 points. Clean take. New pose.")
        g.observe(kept("b"))
        self.assertEqual(g.breakdown(), "+22 points. Clean take. New pose. Combo x1.1.")

    def test_points_never_negative_and_no_finder_inputs(self):
        # the status carries no finder field, and a take without ok/failed keys still scores the base
        g = self.game()
        g.observe(dict(phase="kept", shot="a", group="1"))
        self.assertEqual(g.points, gm.BASE + gm.NEW_POSE)


class Understandable(Base):
    """Dec 18, Trolli's first try: nothing visible during takes, a song at the end, "40" without a meaning."""

    def test_every_mode_shows_points_on_the_saved_bar_and_card(self):
        for k, mode in enumerate(gm.MODES):
            g = self.game(mode, key=f"p{k + 5}")
            g.observe(kept("a"))
            self.assertEqual(g.bar_text(kept("a")), "Saved ✓ · +20")
            self.assertTrue(g.breakdown().startswith("+20 points."))

    def test_streak_shows_on_the_bar(self):
        g = self.game("stars")
        g.observe(kept("a"))
        g.observe(kept("b"))
        self.assertEqual(g.bar_text(kept("b")), "Saved ✓ · +22 · streak 2")

    def test_group_is_paid_once_when_the_recorder_says_finished(self):
        g = self.game("stars")
        g.observe(kept("a"))
        ev = g.observe(dict(phase="finished", group="2", kept=1))
        self.assertEqual(ev, [("tone", gm.CHIME_GROUP)])
        self.assertEqual(g.points, 20 + gm.GROUP_DONE)
        self.assertEqual(g.bar_text(dict(phase="finished")), "Group done · +20")
        self.assertEqual(g.group_text(), "Group bonus: 20 points. 40 points in all.")
        self.assertEqual(g.group_done("finished", 1, "2"), [])          # the app's later call pays nothing more
        self.assertEqual(g.points, 40)

    def test_intro_and_bar_for_every_mode(self):
        for mode in gm.MODES:
            g = self.game(mode)
            self.assertIn("points", gm.INTRO[mode].lower())
            self.assertEqual(g.intro_bar(), "First run · set a score")
        self.store.add_run("p1", "Philipp", dict(ts="x", mode="beat", points=62, takes=3, groups=1, week="w"))
        self.assertEqual(self.game().intro_bar(), "Best to beat · 62")

    def test_summary_says_what_the_score_means(self):
        self.store.add_run("p1", "Philipp", dict(ts="old", mode="beat", points=62, takes=3, groups=1, week="w"))
        self.store.add_run("p2", "Trolli", dict(ts="old", mode="score", points=118, takes=5, groups=1, week="w"))
        g = self.game("stars", key="p1")
        g.observe(kept("a"))
        g.observe(dict(phase="finished", group="2", kept=1))
        g.finish(now=2000.0)
        lines = g.summary()
        self.assertEqual(lines[0], "Stars mode · 40 points · 1 take")
        self.assertEqual(lines[1], "Your best is 62 points. 23 more to beat it.")
        self.assertEqual(lines[2], "Place 2 of 2 on the board.")
        h = self.game("stars", key="p1", now=3000.0)
        for i in range(8):
            h.observe(kept(f"x{i}"))
        h.observe(dict(phase="finished", group="2", kept=8))
        h.ts = "later"
        h.finish(now=3000.0)
        self.assertTrue(h.summary()[1].startswith("New best!"))
        self.assertEqual(h.summary()[2], "Place 1 of 2 on the board.")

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
        self.assertEqual(g.points, gm.BASE + gm.CLEAN)
        h = self.game(key="p1", ctx="bedroom+A")
        h.observe(kept("a", group="1"))                        # same take, new light: new again
        self.assertEqual(h.points, gm.BASE + gm.CLEAN + gm.NEW_POSE)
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
    def test_stars_chimes_clean_and_plain(self):
        g = self.game("stars")
        self.assertEqual(g.observe(kept("a")), [("tone", gm.CHIME_CLEAN)])
        self.assertEqual(g.observe(kept("b", ok=False, failed=["view"])), [("tone", gm.CHIME)])
        self.assertEqual(g.group_done("finished", 2), [("tone", gm.CHIME_GROUP)])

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
        self.assertEqual(again.board(), [("Alex", 20, "score")])
        again.forget_name("p2")             # Delete my recording: the name goes, the score stays (consent v3)
        self.assertEqual(again.board(), [("Person 2", 20, "score")])
        with open(self.store.path) as f:
            text = f.read()
        for word in ("cam", "raw", "frames", "consent"):
            self.assertNotIn(word, text)
        self.assertEqual(set(json.loads(text)), {"version", "people", "ratings", "favourite"})

    def test_board_is_best_run_per_person_sorted(self):
        for key, name, pts in (("p1", "Trolli", 90), ("p2", "Alex", 140)):
            self.store.add_run(key, name, dict(ts="t1", mode="score", points=pts, takes=5, groups=1, week="x"))
        self.store.add_run("p1", "Trolli", dict(ts="t2", mode="score", points=60, takes=5, groups=1, week="x"))
        self.assertEqual([r[:2] for r in self.store.board()], [("Alex", 140), ("Trolli", 90)])
        self.assertEqual(self.store.board(limit=1)[0][0], "Alex")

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

    def test_weekly_goal_and_badges(self):
        for i in range(3):
            self.store.add_run("p1", "Trolli", dict(ts=f"t{i}", mode="stars", points=50, takes=4, groups=1, week=gm.iso_week(2000.0)))
        g = self.game("stars", key="p1", now=2000.0)
        self.assertEqual(g.week_before, 3)
        for i in range(9):                    # total before = 12 takes: the 25 badge comes at take 13
            pass
        for i in range(13):
            g.observe(kept(f"t{i}"))
        self.assertEqual(g.new_badges, [25])
        text = "\n".join(g.summary())
        self.assertIn("New badge · 25 takes", text)
        self.assertIn("Weekly goal · 3 of 3 groups ✓", text)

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
