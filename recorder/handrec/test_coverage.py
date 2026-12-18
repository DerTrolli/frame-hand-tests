"""What is still missing for a person, room, light and posture (coverage.py) and how the group screen offers it."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import coverage  # noqa: E402
import record_shots as rs  # noqa: E402


def man(person="p2", place="livingroom", light="A", position="sitting", group="1", takes=("quick_palms_1",),
        finished=True):
    m = dict(person=person, place=place, light=light, position=position, group=group, started="2026-12-17T18:00:00",
             poses=[dict(id="ref")] + [dict(id=t) for t in takes])
    if finished:
        m["finished"] = "2026-12-17T18:05:00"
    return m


def write(root, name, m):
    d = os.path.join(root, name)
    os.makedirs(os.path.join(d, "ref"), exist_ok=True)
    json.dump(m, open(os.path.join(d, "manifest.json"), "w"))
    return d


class Records(unittest.TestCase):
    def test_scan_keeps_finished_runs_with_takes_and_no_names(self):
        with tempfile.TemporaryDirectory() as td:
            write(td, "s1", man())
            write(td, "s2", man(takes=()))                    # stopped before the first take: nothing recorded
            write(td, "s3", man(finished=False))              # still running or crashed
            write(os.path.join(td, "nas", "20261217_lightA_livingroom"), "s4", man(group="5", takes=("both_lap_rest_1",)))
            recs = coverage.scan([td])
            self.assertEqual([r["session"] for r in recs], ["s1", "s4"])
            self.assertEqual(set(recs[0]), {"session", "person", "place", "light", "position", "group", "takes", "date"})
            out = os.path.join(td, "coverage.json")
            self.assertEqual(coverage.main(["scan", td, "--out", out]), 0)
            self.assertEqual(len(coverage.load(out)), 2)
            with self.assertRaises(SystemExit):              # never a file named after a flag
                coverage.main(["scan", td, "--out", "--help"])

    def test_merge_prefers_the_later_list_per_session(self):
        a = [dict(session="s1", group="1")]
        b = [dict(session="s1", group="2"), dict(session="s2", group="3")]
        self.assertEqual(sorted((r["session"], r["group"]) for r in coverage.merge(a, b)), [("s1", "2"), ("s2", "3")])

    def test_light_families(self):
        self.assertEqual({coverage.light_family(c) for c in "SAB"}, {"natural"})
        self.assertEqual(coverage.light_family("C"), "artificial")
        self.assertEqual(coverage.light_family("D"), "dark")


class Suggest(unittest.TestCase):
    def rec(self, g, **kw):
        m = man(group=g, **kw)
        return coverage.record_of(f"s{g}{sorted(kw.items())}", m)

    def test_never_done_here_first_then_focus(self):
        recs = [self.rec(g) for g in ("1", "2", "3")]           # p2 did the quick session here in daylight
        pick, c = coverage.suggest(recs, "p2", "livingroom", "S", "sitting", focus={"7", "9"},
                                   minutes=lambda g: 3.0)
        self.assertTrue(pick)
        self.assertFalse(set(pick) & {"1", "2", "3"})           # done here
        self.assertTrue({"7", "9"} <= set(pick))                 # the model needs these most
        self.assertEqual(c["1"]["here"], 1)
        self.assertLessEqual(len(pick), coverage.MOST)

    def test_other_room_or_light_or_person_counts_as_missing(self):
        recs = [self.rec(g) for g in ("1", "2", "3")]
        for person, place, light in (("p2", "bedroom", "A"), ("p2", "livingroom", "C"), ("p3", "livingroom", "A")):
            pick, c = coverage.suggest(recs, person, place, light, "sitting", minutes=lambda g: 3.0)
            self.assertEqual(c.get("1", {}).get("here", 0), 0, (person, place, light))

    def test_lamps_on_or_off_with_daylight_is_the_same_spot(self):
        recs = [self.rec("1", light="S")]
        _, c = coverage.suggest(recs, "p2", "livingroom", "A", "sitting")
        self.assertEqual(c["1"]["here"], 1)

    def test_standing_only_offers_standing_groups(self):
        pick, _ = coverage.suggest([], "p2", "livingroom", "A", "standing", minutes=lambda g: 3.0)
        self.assertTrue(pick)
        self.assertTrue(all(rs.group_available(g, "standing") for g in pick))

    def test_everything_done_still_suggests_the_least_recorded(self):
        recs = [self.rec(g, position="sitting") for g, _, _ in rs.GROUPS if rs.group_available(g, "sitting")]
        pick, _ = coverage.suggest(recs, "p2", "livingroom", "A", "sitting", minutes=lambda g: 3.0)
        self.assertEqual(len(pick), 1)

    def test_fills_about_ten_minutes(self):
        pick, _ = coverage.suggest([], "p9", "x", "C", "sitting", minutes=lambda g: 4.0)
        self.assertGreaterEqual(len(pick) * 4.0, coverage.TARGET_MIN - 4.0)
        self.assertLessEqual(len(pick) * 4.0, coverage.TARGET_MIN + 4.0)


if __name__ == "__main__":
    unittest.main()
