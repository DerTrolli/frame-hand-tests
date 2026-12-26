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


class StillOpen(unittest.TestCase):
    """The "Still open" list (Trolli, Dec 20): room + light + posture + the groups nobody has recorded there."""

    def rec(self, place, light, position, group, person="p1", n=[0]):
        n[0] += 1
        return dict(session=f"s{n[0]}", person=person, place=place, light=light, position=position, group=group,
                    takes=["x"], date="2026-12-20")

    def test_nothing_recorded_everything_open_standing_has_no_lap_groups(self):
        rows, n_open, n_all = coverage.still_open([], ["bedroom", "livingroom"])
        self.assertEqual((n_open, n_all), (16, 16))
        stand = next(r for r in rows if r["position"] == "standing")
        self.assertFalse({"5", "6"} & set(stand["groups"]), "lap groups can't run standing")
        for r in rows:
            self.assertTrue(all(rs.group_available(g, r["position"]) for g in r["groups"]))
            self.assertNotIn("16", r["groups"])         # free play is test-set only
            self.assertLessEqual(len(r["groups"]), coverage.MOST)

    def test_done_groups_drop_out_and_a_finished_setting_is_not_listed(self):
        gs = [g for g, _, _ in rs.GROUPS if g not in rs.TEST_ONLY_GROUPS and rs.group_available(g, "sitting")]
        recs = [self.rec("bedroom", "D", "sitting", g) for g in gs] + [self.rec("bedroom", "C", "sitting", "1")]
        rows, n_open, n_all = coverage.still_open(recs, ["bedroom"])
        self.assertEqual(n_all, 8)
        self.assertEqual(n_open, 7)         # bedroom, dark, sitting is complete
        self.assertFalse([r for r in rows if (r["light"], r["position"]) == ("D", "sitting")])
        c = next(r for r in rows if (r["light"], r["position"]) == ("C", "sitting"))
        self.assertNotIn("1", c["groups"])
        self.assertEqual(c["runs"], 1)

    def test_old_light_codes_count_as_their_state_and_the_test_set_never_counts(self):
        recs = [self.rec("bedroom", "B", "sitting", "5"), self.rec("benchelternschlafzimmer", "C", "sitting", "5"),
                self.rec("bedroom", "E", "sitting", "5")]
        rows, _, _ = coverage.still_open(recs, ["bedroom", "elternschlafzimmer"], focus={"5"})
        a = next(r for r in rows if (r["place"], r["light"], r["position"]) == ("bedroom", "A", "sitting"))
        c = next(r for r in rows if (r["place"], r["light"], r["position"]) == ("bedroom", "C", "sitting"))
        self.assertNotIn("5", a["groups"])      # B = daylight only
        self.assertNotIn("5", c["groups"])      # E = lamps only
        e = next(r for r in rows if (r["place"], r["light"], r["position"]) == ("elternschlafzimmer", "C", "sitting"))
        self.assertIn("5", e["groups"])         # the bench session in that room's slug does not count

    def test_focus_first_least_recorded_setting_first(self):
        recs = [self.rec("bedroom", "C", "sitting", "1"), self.rec("bedroom", "C", "sitting", "2")]
        rows, _, _ = coverage.still_open(recs, ["bedroom"], focus={"9"})
        self.assertEqual(rows[-1]["runs"], 2)      # the most recorded setting is last
        self.assertEqual(rows[0]["runs"], 0)
        self.assertIn("9", rows[0]["groups"])      # a focus group is always among those shown

    def test_scan_writes_the_date_it_was_made(self):
        with tempfile.TemporaryDirectory() as td:
            write(td, "s1", man())
            out = os.path.join(td, "c.json")
            coverage.main(["scan", td, "--out", out])
            d = json.load(open(out))
            self.assertRegex(d["made"], r"^\d{4}-\d\d-\d\d$")
            self.assertEqual(len(coverage.load(out)), 1)


class LegacyRoom(unittest.TestCase):
    def test_room1_is_the_bedroom_in_new_and_old_lists(self):
        with tempfile.TemporaryDirectory() as td:
            write(td, "s1", man(place="room1"))
            self.assertEqual(coverage.scan([td])[0]["place"], "bedroom")
            f = os.path.join(td, "c.json")
            json.dump(dict(version=1, records=[dict(session="a", place="room1", person="p1", light="C",
                                                    position="sitting", group="1")]), open(f, "w"))
            self.assertEqual(coverage.load(f)[0]["place"], "bedroom")
            rows, _, _ = coverage.still_open(coverage.load(f), ["bedroom"])
            c = next(r for r in rows if (r["light"], r["position"]) == ("C", "sitting"))
            self.assertNotIn("1", c["groups"])
