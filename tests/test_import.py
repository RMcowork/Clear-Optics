"""Subtask 2: import and validation (R-24, R-28 to R-31)."""

import contextlib
import csv
import io
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, importer  # noqa: E402

AS_OF = date(2026, 12, 29)


class ImportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = self.tmp / "data"
        shutil.copytree(ROOT / "data", self.data)
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)

    def run_import(self):
        return importer.import_data(self.conn, self.data, AS_OF)

    def append(self, filename, *lines):
        with (self.data / filename).open("a", encoding="utf-8", newline="") as handle:
            handle.write("".join(line + "\n" for line in lines))

    def one(self, sql, *args):
        return self.conn.execute(sql, args).fetchone()[0]

    def add_bad_customers(self):
        fixture = ROOT / "tests" / "fixtures" / "customers_bad_rows.csv"
        self.append("customers.csv", *fixture.read_text(encoding="utf-8-sig").splitlines()[1:])


class CleanData(ImportTest):
    def test_everything_loads_and_counts_match(self):
        results = self.run_import()
        for name, result in results.items():
            self.assertEqual(result.rows_in, result.loaded + len(result.rejected), name)
            self.assertEqual(result.rejected, [], name)
        for table, expected in [("customers", 150), ("lab_orders", 60), ("frames", 120),
                                ("stores", 5), ("unsubscribes", 5), ("inventory", 600), ("message_history", 11)]:
            self.assertEqual(self.one(f"SELECT COUNT(*) FROM {table}"), expected, table)
        self.assertEqual(self.conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_no_prescription_is_stored(self):
        self.run_import()
        columns = {row[1] for table in db.SOURCE_TABLES
                   for row in self.conn.execute(f"PRAGMA table_info({table})")}
        self.assertFalse(columns & {"r_sphere", "r_cyl", "r_axis",
                                    "l_sphere", "l_cyl", "l_axis", "pd"})

    def test_importing_twice_gives_the_same_database(self):
        self.run_import()
        first = list(self.conn.iterdump())
        self.run_import()
        self.assertEqual(sorted(first), sorted(self.conn.iterdump()))


class BadRows(ImportTest):
    def test_fixture_rows_are_rejected_each_with_a_reason(self):
        self.add_bad_customers()
        result = self.run_import()["customers.csv"]
        self.assertEqual((result.rows_in, result.loaded, len(result.rejected)), (158, 151, 7))
        self.assertEqual([reason for _, _, reason in result.rejected],
                         ["missing customer_id", "duplicate customer_id", "bad last_exam_date",
                          "bad phone", "unknown home_store", "last_exam_date is in the future",
                          "bad marketing_consent"])

    def test_rejects_file_has_reasons_and_no_personal_data(self):
        self.add_bad_customers()
        path = self.tmp / "rejects.csv"
        self.assertEqual(importer.write_rejects(path, self.run_import()), 7)
        content = path.read_text(encoding="utf-8-sig")
        self.assertNotIn("050-", content)
        self.assertEqual(len(list(csv.DictReader(content.splitlines()))), 7)

    def test_formula_in_an_id_is_neutralised(self):
        self.assertEqual(importer.safe_cell("=1+1"), "'=1+1")

    def test_consent_yes_without_a_date_is_rejected(self):
        self.append("customers.csv", "X100,א,ב,050-000-9100,S01,yes,,2024-01-01,0,0,0,0,0,0,60")
        rejected = self.run_import()["customers.csv"].rejected
        self.assertEqual(rejected[0][2], "missing consent_date")

    def test_duplicate_rows_that_disagree_remove_consent(self):
        self.assertEqual(self.run_import()["customers.csv"].loaded, 150)
        first = self.conn.execute("SELECT customer_id FROM customers WHERE consent = 'yes'"
                                  " ORDER BY customer_id").fetchone()[0]
        self.append("customers.csv",
                    f"{first},א,ב,050-000-9101,S01,no,,2024-01-01,0,0,0,0,0,0,60")
        self.run_import()
        self.assertEqual(self.one("SELECT consent FROM customers WHERE customer_id = ?", first), "")

    def test_row_with_extra_columns_is_rejected(self):
        self.append("unsubscribes.csv", "C020,2026-01-01,extra")
        rejected = self.run_import()["unsubscribes.csv"].rejected
        self.assertEqual(rejected[0][2], "too many columns")


class FailTowardsNoContact(ImportTest):
    def blocks(self):
        return {tuple(r) for r in self.conn.execute("SELECT * FROM contact_blocks")}

    def test_unreadable_blocking_rows_still_block_the_customer(self):
        self.append("unsubscribes.csv", "C020,not-a-date")
        self.append("message_history.csv", "C021,31/12/2026,renewal")
        self.append("lab_orders.csv", "O-99999,C022,S01,2026-12-20,בציפוי,soon")
        self.run_import()
        self.assertEqual(self.blocks(), {("C020", "unsubscribe_unreadable"),
                                         ("C021", "history_unreadable"),
                                         ("C022", "order_unreadable")})

    def test_a_newer_export_never_removes_an_unsubscribe_or_a_sent_message(self):
        self.append("unsubscribes.csv", "C020,not-a-date")
        self.run_import()
        with self.conn:  # what the app will record in subtask 5
            self.conn.execute("INSERT INTO unsubscribes VALUES ('C030', '2026-12-29')")
            self.conn.execute("INSERT INTO message_history VALUES ('C031', '2026-12-29', 'renewal')")
        shutil.copy(ROOT / "data" / "unsubscribes.csv", self.data / "unsubscribes.csv")
        self.run_import()
        self.assertEqual(self.one("SELECT COUNT(*) FROM unsubscribes WHERE customer_id='C030'"), 1)
        self.assertEqual(self.one("SELECT COUNT(*) FROM message_history"
                                  " WHERE customer_id='C031' AND sent_date='2026-12-29'"), 1)
        self.assertIn(("C020", "unsubscribe_unreadable"), self.blocks())


class AbortedImport(ImportTest):
    def assert_aborts_and_keeps_data(self, message):
        with self.assertRaisesRegex(importer.ImportAborted, message):
            self.run_import()
        self.assertEqual(self.one("SELECT COUNT(*) FROM customers"), 150)

    def test_missing_file(self):
        self.run_import()
        (self.data / "purchases.csv").unlink()
        self.assert_aborts_and_keeps_data("file not found")

    def test_missing_column(self):
        self.run_import()
        (self.data / "customers.csv").write_text("customer_id,phone\n", encoding="utf-8")
        self.assert_aborts_and_keeps_data("missing columns")

    def test_empty_customer_file_does_not_wipe_the_data(self):
        self.run_import()
        path = self.data / "customers.csv"
        path.write_text(path.read_text(encoding="utf-8-sig").splitlines()[0] + "\n",
                        encoding="utf-8")
        self.assert_aborts_and_keeps_data("no usable rows")

    def test_wrong_encoding(self):
        self.run_import()
        (self.data / "stores.csv").write_bytes("store_id,name\nS01,צלול\n".encode("cp1255"))
        self.assert_aborts_and_keeps_data("not UTF-8")

    def test_command_line_reports_the_problem(self):
        (self.data / "frames.csv").unlink()
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            code = importer.main(["--data", str(self.data), "--db", str(self.tmp / "x.db"),
                                  "--rejects", str(self.tmp / "r.csv")])
        self.assertEqual(code, 1)
        self.assertIn("nothing was changed", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
