"""Subtask 3: who is listed, in what order, with which slot."""

import csv
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, eligibility, importer  # noqa: E402

AS_OF = date(2026, 12, 29)


def ago(days):
    return (AS_OF - timedelta(days=days)).isoformat()


class SampleData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = db.connect(":memory:")
        importer.import_data(cls.conn, ROOT / "data", AS_OF)
        cls.assessed = {a.customer_id: a for a in eligibility.assess(cls.conn, AS_OF)}
        cls.lists = eligibility.build_weekly_lists(cls.conn, AS_OF)

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_every_edge_case(self):
        with (ROOT / "data" / "edge_cases.csv").open(encoding="utf-8-sig", newline="") as handle:
            cases = list(csv.DictReader(handle))
        self.assertEqual(len(cases), 16)
        for case in cases:
            with self.subTest(case["case"], rule=case["rule"]):
                result = self.assessed[case["customer_id"]]
                if case["expected"] == "eligible":
                    self.assertEqual((result.excluded, result.candidate.reason),
                                     ("", case["reason"]))
                else:
                    self.assertEqual(result.excluded, case["reason"])

    def test_every_customer_is_counted_once_in_the_home_store(self):
        seen = []
        for store_id, store in self.lists.items():
            listed = store.selected + store.over_cap + store.control
            self.assertTrue(all(c.store_id == store_id for c in listed))
            seen += [c.customer_id for c in listed]
        self.assertEqual(len(seen), len(set(seen)))
        excluded = sum(sum(s.excluded.values()) for s in self.lists.values())
        self.assertEqual(len(seen) + excluded, 150)

    def test_listed_customers_have_documented_consent(self):
        for store in self.lists.values():
            for candidate in store.selected:
                self.assertTrue(candidate.consent_date)

    def test_slots_are_free_future_distinct_and_from_the_same_store(self):
        for store_id, store in self.lists.items():
            ids = [c.slot.slot_id for c in store.selected if c.slot]
            self.assertEqual(len(ids), len(set(ids)))
            for slot_id in ids:
                row = self.conn.execute("SELECT * FROM calendar_slots WHERE slot_id = ?",
                                        (slot_id,)).fetchone()
                self.assertEqual((row["store_id"], row["status"]), (store_id, "free"))
                self.assertGreater(row["date"], AS_OF.isoformat())

    def test_every_exclusion_has_a_readable_reason(self):
        for store in self.lists.values():
            self.assertTrue(set(store.excluded) <= set(eligibility.REASONS))


class Scenario(unittest.TestCase):
    """A tiny database built row by row."""

    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.insert("stores", "S01", "Test", "Test", 0)
        self.insert("frames", "F001", "brand", "brand 1", "black", 50, 500)
        self.purchases = 0

    def insert(self, table, *values):
        self.conn.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(values))})", values)

    def customer(self, cid, exam_days_ago=900, amount=1000, lens_end=None):
        self.insert("customers", cid, "a", "b", "050-000-0000", "S01", "yes", ago(900),
                    ago(exam_days_ago))
        self.purchases += 1
        if lens_end is None:
            self.insert("purchases", f"P{self.purchases}", cid, ago(exam_days_ago), "glasses",
                        "F001", amount, None)
        else:
            self.insert("purchases", f"P{self.purchases}", cid, ago(90 - lens_end), "lenses",
                        None, amount, 90)

    def lists(self, **options):
        options.setdefault("control_percent", 0)
        return eligibility.build_weekly_lists(self.conn, AS_OF, **options)["S01"]

    def listed(self, **options):
        return [c.customer_id for c in self.lists(**options).selected]

    def test_ranking(self):
        self.customer("old", exam_days_ago=1500, amount=9000)
        self.customer("recent_cheap", exam_days_ago=800, amount=500)
        self.customer("recent_dear", exam_days_ago=800, amount=2000)
        self.customer("lens_ran_out_long_ago", exam_days_ago=100, lens_end=-50)
        self.customer("lens_in_two_days", exam_days_ago=100, lens_end=2)
        self.assertEqual(self.listed(), ["lens_in_two_days", "lens_ran_out_long_ago",
                                         "recent_dear", "recent_cheap", "old"])

    def test_cap_of_40_and_what_is_left_over(self):
        for n in range(45):
            self.customer(f"C{n:02d}")
        store = self.lists()
        self.assertEqual((len(store.selected), len(store.over_cap)), (40, 5))

    def test_messages_sent_this_week_use_up_the_cap(self):
        for cid in ["a", "b", "c", "d"]:
            self.customer(cid)
        self.insert("message_history", "a", ago(2), "renewal")       # Sunday 27.12
        self.assertEqual(self.listed(cap=3), ["b", "c"])

    def test_last_weeks_messages_do_not_use_up_the_cap(self):
        for cid in ["a", "b", "c"]:
            self.customer(cid)
        self.insert("message_history", "a", ago(3), "renewal")       # Saturday 26.12
        self.assertEqual(self.listed(cap=2), ["b", "c"])

    def test_a_message_exactly_12_months_ago_still_counts(self):
        self.customer("a")
        self.insert("message_history", "a", "2025-12-29", "renewal")
        self.insert("message_history", "a", ago(100), "renewal")
        self.assertEqual(self.lists().excluded["yearly_limit"], 1)

    def test_blocked_by_an_unreadable_record(self):
        self.customer("a")
        self.insert("contact_blocks", "a", "order_unreadable")
        self.assertEqual(self.lists().excluded["unreadable_record"], 1)

    def test_no_free_slot_means_no_suggestion(self):
        self.customer("a")
        self.insert("calendar_slots", "A1", "S01", "2026-12-30", "10:00", "taken")
        self.insert("calendar_slots", "A2", "S01", AS_OF.isoformat(), "17:00", "free")
        self.assertIsNone(self.lists().selected[0].slot)

    def test_exam_rows_get_slots_before_lens_rows(self):
        self.customer("lens", exam_days_ago=100, lens_end=2)
        self.customer("exam")
        self.insert("calendar_slots", "A1", "S01", "2026-12-30", "10:00", "free")
        slot_of = {c.customer_id: c.slot for c in self.lists().selected}
        self.assertIsNone(slot_of["lens"])
        self.assertEqual(slot_of["exam"].slot_id, "A1")

    def test_control_group_is_never_listed(self):
        for n in range(40):
            self.customer(f"C{n:02d}")
        store = self.lists(control_percent=15)
        self.assertTrue(store.control)
        self.assertEqual(len(store.selected) + len(store.control), 40)
        self.assertFalse({c.customer_id for c in store.control} & {c.customer_id
                                                                   for c in store.selected})


class Calculations(unittest.TestCase):
    def test_control_group_is_stable_and_about_15_percent(self):
        ids = [f"C{n:05d}" for n in range(10000)]
        first = [i for i in ids if eligibility.in_control_group(i)]
        self.assertEqual(first, [i for i in ids if eligibility.in_control_group(i)])
        self.assertAlmostEqual(len(first) / len(ids), 0.15, delta=0.01)

    def test_two_years_from_a_leap_day(self):
        self.assertEqual(eligibility.add_months(date(2028, 2, 29), -24), date(2026, 2, 28))

    def test_week_starts_on_sunday(self):
        self.assertEqual(eligibility.week_start(AS_OF), date(2026, 12, 27))
        self.assertEqual(eligibility.week_start(date(2026, 12, 27)), date(2026, 12, 27))


if __name__ == "__main__":
    unittest.main()
