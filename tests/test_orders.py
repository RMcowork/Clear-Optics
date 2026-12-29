"""Request 2: the order-status assistant (R-36 to R-41). Simulated chat, no network."""

import json
import re
import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import db, importer, orders  # noqa: E402
from test_web import CODES, Browser  # noqa: E402

AS_OF = date(2026, 12, 29)
CASES = json.loads((ROOT / "evals" / "order_questions.json").read_text(encoding="utf-8"))["cases"]
QUESTION = "איפה המשקפיים שלי?"
HAS_WEB = all(find_spec(name) for name in ("fastapi", "jinja2", "multipart"))


class OrdersTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        importer.import_data(self.conn, ROOT / "data", AS_OF)

    def phone(self, order_id):
        return self.conn.execute(
            "SELECT phone FROM customers JOIN lab_orders USING (customer_id)"
            " WHERE order_id = ?", (order_id,)).fetchone()[0]

    def ask(self, text=QUESTION, order="O-10001", phone=None, store="S01", today=AS_OF):
        return orders.handle(self.conn, store, phone or self.phone(order), text, today)

    def handoffs(self):
        return self.conn.execute("SELECT * FROM handoffs ORDER BY handoff_id").fetchall()

    def change(self, sql, *values):
        with self.conn:
            self.conn.execute(sql, values)


class SampleQuestions(OrdersTest):
    def test_every_sample_question_ends_as_expected(self):
        for case in CASES:
            with self.subTest(case["text"], expect=case["expect"]):
                self.change("DELETE FROM handoffs")
                result = self.ask(case["text"], case.get("order"), case.get("phone"))
                if case["expect"] == "answer":
                    self.assertFalse(result.handed_off)
                    self.assertEqual(self.handoffs(), [])
                else:
                    self.assertTrue(result.handed_off)
                    self.assertEqual([h["reason"] for h in self.handoffs()], [case["expect"]])


class Answers(OrdersTest):
    def test_answer_gives_stage_expected_date_and_the_date_of_the_file(self):
        reply = self.ask().reply
        for part in ("O-10001", "בציפוי", "1.1.2027", "נכון ל-29.12.2026"):
            self.assertIn(part, reply)

    def test_ready_order_says_where_to_collect(self):
        reply = self.ask(order="O-10010").reply
        self.assertIn("מוכנה לאיסוף", reply)
        self.assertIn("באר שבע", reply)

    def test_the_date_of_the_file_is_the_one_in_the_export(self):
        self.change("UPDATE lab_orders SET last_update = '2026-12-27'")
        self.assertIn("נכון ל-27.12.2026", self.ask().reply)

    def test_phone_may_be_written_in_international_form(self):
        phone = self.phone("O-10001")
        result = self.ask(phone="+972" + phone[1:].replace("-", " "))
        self.assertFalse(result.handed_off)

    def test_expected_today_is_not_yet_late(self):
        self.change("UPDATE lab_orders SET expected_date = '2026-12-29'")
        self.assertFalse(self.ask().handed_off)


class FailClosed(OrdersTest):
    def reason(self, **kwargs):
        self.assertTrue(self.ask(**kwargs).handed_off)
        return self.handoffs()[-1]["reason"]

    def test_unknown_stage(self):
        self.change("UPDATE lab_orders SET stage = 'אצל ספק' WHERE order_id = 'O-10001'")
        self.assertEqual(self.reason(), "unknown_stage")

    def test_no_date_for_the_file(self):
        self.change("UPDATE lab_orders SET last_update = ''")
        self.assertEqual(self.reason(), "no_file_date")

    def test_one_late_order_sends_the_whole_question_to_staff(self):
        # C017 has two open orders: O-10002 is late, O-10059 is on time.
        self.assertEqual(self.reason(order="O-10059"), "delayed")
        self.assertEqual(self.handoffs()[-1]["order_id"], "O-10002")

    def test_very_long_message(self):
        self.assertEqual(self.reason(text=(QUESTION + " ") * 20), "not_status")

    def test_empty_message_does_nothing(self):
        self.assertIsNone(orders.handle(self.conn, "S01", "050-000-0001", "   ", AS_OF))
        self.assertEqual(self.handoffs(), [])


class Privacy(OrdersTest):
    def test_another_phone_learns_nothing_about_the_order(self):
        other = self.ask("מה מצב ההזמנה O-10010", order="O-10001").reply
        missing = self.ask("מה מצב ההזמנה O-99999", order="O-10001").reply
        self.assertEqual(other, missing)
        for part in ("O-10010", "מוכנה", "באר שבע", "2026"):
            self.assertNotIn(part, other)

    def test_handoff_goes_to_the_store_of_the_order_else_to_this_store(self):
        self.ask("מה מצב ההזמנה O-10010", order="O-10001", store="S01")   # order of S05
        self.ask(phone="050-000-9999", store="S01")
        self.assertEqual([(h["store_id"], h["order_id"]) for h in self.handoffs()],
                         [("S05", "O-10010"), ("S01", "")])

    def test_action_log_holds_no_phone_and_no_message_text(self):
        phone = self.phone("O-10001")
        self.ask()
        self.ask("כואב לי הראש")
        rows = self.conn.execute("SELECT * FROM audit_log").fetchall()
        self.assertEqual([r["action"] for r in rows],
                         ["order_status_answered", "handoff_created"])
        logged = " ".join(str(value) for r in rows for value in tuple(r))
        for secret in (phone, "כואב", "המשקפיים"):
            self.assertNotIn(secret, logged)

    def test_eyesight_question_is_never_answered(self):
        reply = self.ask("המשקפיים מוכנים? יש לי טשטוש").reply
        self.assertIn("אופטומטריסט", reply)
        self.assertNotIn("O-10001", reply)

    def test_removal_request_is_recorded_at_once(self):
        self.ask("הסר")
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM unsubscribes WHERE customer_id = 'C013'").fetchone())


class Handoffs(OrdersTest):
    def test_the_same_message_twice_makes_one_open_handoff(self):
        self.ask("כואב לי הראש")
        self.ask("כואב לי הראש")
        self.assertEqual(len(self.handoffs()), 1)

    def test_summary_carries_what_staff_need(self):
        self.ask("למה זה מתעכב", order="O-10005")
        summary = self.handoffs()[0]["summary"]
        for part in ("למה זה מתעכב", "O-10005", "בחיתוך עדשות", "22.12.2026"):
            self.assertIn(part, summary)

    def test_only_the_owning_store_sees_and_closes_it(self):
        self.ask(order="O-10005", store="S03")          # an S01 order
        self.assertEqual(orders.handoffs(self.conn, "S03"), [])
        item, = orders.handoffs(self.conn, "S01")
        self.assertEqual((item["status"], item["reason"]), ("open", "הזמנה מתעכבת"))
        self.assertFalse(orders.close(self.conn, "manager-S03", "S03", item["handoff_id"]))
        self.assertTrue(orders.close(self.conn, "manager-S01", "S01", item["handoff_id"]))
        self.assertTrue(orders.close(self.conn, "manager-S01", "S01", item["handoff_id"]))
        self.assertEqual(orders.handoffs(self.conn, "S01")[0]["status"], "done")
        closed = self.conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action = 'handoff_done'").fetchone()[0]
        self.assertEqual(closed, 1)

    def test_a_new_import_keeps_handoffs(self):
        self.ask("כואב לי הראש")
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        self.assertEqual(len(self.handoffs()), 1)


class Samples(OrdersTest):
    def test_samples_behave_as_their_notes_say(self):
        notes = set()
        for store in ("S01", "S02", "S03", "S04", "S05"):
            for sample in orders.samples(self.conn, store, AS_OF):
                notes.add(sample["note"])
                result = orders.handle(self.conn, store, sample["phone"],
                                       f"מה מצב ההזמנה {sample['order_id']}", AS_OF)
                expected = sample["note"] in (orders.LATE, orders.OTHER_PHONE)
                self.assertEqual(result.handed_off, expected, (store, sample))
        self.assertEqual(notes, {orders.READY, orders.IN_PROGRESS, orders.LATE,
                                 orders.OTHER_PHONE})


@unittest.skipUnless(HAS_WEB, "needs: pip install -r requirements.txt")
class Routes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "app.db"
        conn = db.connect(self.path)
        importer.import_data(conn, ROOT / "data", AS_OF)
        conn.close()
        from app.main import create_app
        self.browser = Browser(create_app(self.path, CODES, AS_OF))

    def login(self, store="S01"):
        self.browser.post("/login", store_id=store, code=CODES[store])
        page = self.browser.get("/chat")[2]
        return re.search(r'name="csrf" value="([^"]+)"', page).group(1)

    def test_pages_need_a_login(self):
        for method, url in [("GET", "/chat"), ("POST", "/chat"), ("GET", "/handoffs"),
                            ("POST", "/handoffs/1/done")]:
            status, headers, _ = self.browser.request(method, url, {})
            self.assertEqual((status, headers["location"]), (303, "/login"), url)

    def test_forms_need_the_token(self):
        self.login()
        for url in ("/chat", "/handoffs/1/done"):
            self.assertEqual(self.browser.post(url, text=QUESTION)[0], 403, url)

    def test_ask_hand_off_and_mark_done(self):
        csrf = self.login()
        status, _, page = self.browser.post("/chat", csrf=csrf, phone="050-000-9999",
                                            text="יש לי שאלה על המרשם שלי")
        self.assertEqual(status, 200)
        self.assertIn("אופטומטריסט", page)
        page = self.browser.get("/handoffs")[2]
        self.assertIn("לאופטומטריסט", page)
        url = re.search(r'action="(/handoffs/\d+/done)"', page).group(1)

        self.login("S02")
        other = re.search(r'name="csrf" value="([^"]+)"',
                          self.browser.get("/chat")[2]).group(1)
        self.assertEqual(self.browser.post(url, csrf=other)[0], 404)

        csrf = self.login()
        self.assertEqual(self.browser.post(url, csrf=csrf)[0], 303)
        self.assertNotIn(url, self.browser.get("/handoffs")[2])
        self.assertIn("פנייה הועברה לצוות", self.browser.get("/log")[2])


class OldDatabase(unittest.TestCase):
    def test_a_database_from_before_the_file_date_keeps_working(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "old.db"
            conn = db.connect(path)
            importer.import_data(conn, ROOT / "data", AS_OF)
            conn.close()
            old = sqlite3.connect(path)
            old.execute("ALTER TABLE lab_orders DROP COLUMN last_update")
            old.execute("DROP TABLE handoffs")
            old.commit()
            old.close()

            conn = db.connect(path)
            self.addCleanup(conn.close)
            self.assertEqual(importer.fill_lab_dates(conn, ROOT / "data", AS_OF), 60)
            self.assertEqual(importer.fill_lab_dates(conn, ROOT / "data", AS_OF), 0)
            dates = {r[0] for r in conn.execute("SELECT last_update FROM lab_orders")}
            self.assertEqual(dates, {"2026-12-29"})

    def test_a_row_that_differs_from_the_file_gets_no_date(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        importer.import_data(conn, ROOT / "data", AS_OF)
        with conn:
            conn.execute("UPDATE lab_orders SET last_update = ''")
            conn.execute("UPDATE lab_orders SET stage = 'בציפוי' WHERE order_id = 'O-10010'")
        self.assertEqual(importer.fill_lab_dates(conn, ROOT / "data", AS_OF), 59)


if __name__ == "__main__":
    unittest.main()
