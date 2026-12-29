"""Subtask 1: the synthetic data has the required shape and edge cases."""

import csv
import re
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import generate_data as gen  # noqa: E402

DATA = ROOT / "data"


def read(name):
    with (DATA / name).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


class RequiredCounts(unittest.TestCase):
    def test_counts_from_the_assignment(self):
        self.assertEqual(len(read("customers.csv")), 150)
        self.assertEqual(len(read("lab_orders.csv")), 60)
        self.assertEqual(len(read("frames.csv")), 120)
        self.assertEqual(len(read("transfer_messages.csv")), 30)

    def test_stock_for_every_frame_in_five_stores(self):
        inventory = read("inventory.csv")
        self.assertEqual(len(read("stores.csv")), 5)
        self.assertEqual(len({(r["frame_id"], r["store_id"]) for r in inventory}), 600)

    def test_every_customer_has_exam_date_prescription_and_purchase(self):
        buyers = {r["customer_id"] for r in read("purchases.csv")}
        for c in read("customers.csv"):
            self.assertTrue(c["last_exam_date"] and c["r_sphere"] and c["l_sphere"])
            self.assertIn(c["customer_id"], buyers)


class Consistency(unittest.TestCase):
    def test_ids_are_unique_and_references_resolve(self):
        customers = [c["customer_id"] for c in read("customers.csv")]
        frames = {f["frame_id"] for f in read("frames.csv")}
        stores = {s["store_id"] for s in read("stores.csv")}
        orders = read("lab_orders.csv")
        self.assertEqual(len(customers), len(set(customers)))
        self.assertEqual(len(orders), len({o["order_id"] for o in orders}))
        for name in ["purchases.csv", "lab_orders.csv", "message_history.csv",
                     "unsubscribes.csv", "edge_cases.csv"]:
            for row in read(name):
                self.assertIn(row["customer_id"], customers, name)
        for c in read("customers.csv"):
            self.assertIn(c["home_store"], stores)
        for p in read("purchases.csv"):
            if p["frame_id"]:
                self.assertIn(p["frame_id"], frames)

    def test_no_date_in_the_past_data_is_after_as_of(self):
        for name, field in [("customers.csv", "last_exam_date"),
                            ("purchases.csv", "purchase_date"),
                            ("lab_orders.csv", "order_date"),
                            ("message_history.csv", "sent_date")]:
            for row in read(name):
                self.assertLessEqual(date.fromisoformat(row[field]), gen.AS_OF, name)

    def test_phones_are_obviously_fake(self):
        for c in read("customers.csv"):
            self.assertRegex(c["phone"], re.compile(r"^050-000-\d{4}$"))

    def test_generation_is_repeatable_and_matches_the_committed_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            gen.generate(Path(tmp))
            made = sorted(p.name for p in Path(tmp).glob("*.csv"))
            self.assertEqual(made, sorted(p.name for p in DATA.glob("*.csv")))
            for name in made:
                self.assertEqual((Path(tmp) / name).read_bytes(), (DATA / name).read_bytes(), name)


class EdgeCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.customers = {c["customer_id"]: c for c in read("customers.csv")}
        cls.cases = {c["case"]: c["customer_id"] for c in read("edge_cases.csv")}

    def customer(self, case):
        return self.customers[self.cases[case]]

    def supply_end(self, case):
        rows = [p for p in read("purchases.csv")
                if p["customer_id"] == self.cases[case] and p["product_type"] == "lenses"]
        last = max(rows, key=lambda p: p["purchase_date"])
        return date.fromisoformat(last["purchase_date"]) + timedelta(int(last["supply_days"]))

    def test_exactly_24_months_and_one_day_short(self):
        self.assertEqual(self.customer("exam exactly 24 months ago")["last_exam_date"], "2024-12-29")
        self.assertEqual(self.customer("exam one day short of 24 months")["last_exam_date"],
                         "2024-12-30")

    def test_lens_window_boundaries(self):
        expected = {"lenses ran out exactly 60 days ago": -60, "lenses ran out 61 days ago": -61,
                    "lenses run out in exactly 14 days": 14, "lenses run out in 15 days": 15}
        for case, days in expected.items():
            self.assertEqual((self.supply_end(case) - gen.AS_OF).days, days, case)

    def test_consent_values(self):
        self.assertEqual(self.customer("due, consent refused")["marketing_consent"], "no")
        self.assertEqual(self.customer("due, consent not recorded")["marketing_consent"], "")
        unsubscribed = {r["customer_id"] for r in read("unsubscribes.csv")}
        self.assertIn(self.cases["due, unsubscribed although export says yes"], unsubscribed)

    def test_open_order_case_and_delayed_orders_exist(self):
        orders = read("lab_orders.csv")
        self.assertIn(self.cases["due but has an open order"], {o["customer_id"] for o in orders})
        delayed = [o for o in orders if o["stage"] != gen.STAGE_READY
                   and date.fromisoformat(o["expected_date"]) < gen.AS_OF]
        self.assertGreaterEqual(len(delayed), 5)
        self.assertTrue(any(o["stage"] == gen.STAGE_READY for o in orders))


class TransferMessages(unittest.TestCase):
    def test_complete_messages_point_to_stock_in_another_store(self):
        stock = {(r["frame_id"], r["store_id"]): int(r["quantity"]) for r in read("inventory.csv")}
        frames = {f["frame_id"]: f for f in read("frames.csv")}
        complete = [m for m in read("transfer_messages.csv") if m["expected_frame_id"]]
        self.assertEqual(len(complete), 22)
        for m in complete:
            frame = frames[m["expected_frame_id"]]
            for part in (frame["model"], frame["color"], frame["size"]):
                self.assertIn(part, m["text"])
            self.assertEqual(stock[(m["expected_frame_id"], m["store_id"])], 0)
            self.assertTrue(any(q > 0 for (f, _), q in stock.items() if f == frame["frame_id"]))


class BrokenRowsFixture(unittest.TestCase):
    def test_fixture_is_ready_for_the_importer(self):
        path = ROOT / "tests" / "fixtures" / "customers_bad_rows.csv"
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
        self.assertEqual(reader.fieldnames, gen.CUSTOMER_FIELDS)
        self.assertEqual(len(rows), 8)


if __name__ == "__main__":
    unittest.main()
