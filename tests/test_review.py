"""Subtask 5: approval, sending, removal and the audit log (R-11 to R-16, R-23)."""

import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, drafting, eligibility, importer, review, templates  # noqa: E402

AS_OF = date(2026, 12, 29)
WHO = "manager-S01"


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        review.ensure_list(self.conn, "S01", AS_OF, drafting.FakeAdapter())

    def items(self, as_of=AS_OF):
        return review.view(self.conn, "S01", as_of)["items"]

    def item(self, item_id):
        return next(i for i in self.items() if i.item_id == item_id)

    def approve(self, item, as_of=AS_OF):
        return review.approve(self.conn, WHO, "S01", item.item_id, item.token, as_of)

    def sent(self, customer_id):
        return self.conn.execute(
            "SELECT COUNT(*) FROM message_history WHERE customer_id = ? AND sent_date = ?",
            (customer_id, AS_OF.isoformat())).fetchone()[0]

    def actions(self):
        return [r["action"] for r in self.conn.execute("SELECT * FROM audit_log ORDER BY entry_id")]

    def refused(self, code, call, *args):
        with self.assertRaises(review.ActionError) as caught:
            call(*args)
        self.assertEqual(caught.exception.code, code)


class TheList(ReviewTest):
    def test_nothing_is_sent_by_opening_the_list(self):
        self.assertEqual(len(self.items()), 9)
        for item in self.items():
            self.assertEqual((item.status, self.sent(item.customer_id)), ("pending", 0))

    def test_the_view_says_who_wrote_the_saved_sentences(self):
        self.assertEqual(review.view(self.conn, "S01", AS_OF)["drafted_by"], {"fake"})
        self.assertEqual(review.view(self.conn, "S02", AS_OF)["drafted_by"], set())

    def test_list_is_saved_and_does_not_change_after_a_send(self):
        before = [(i.item_id, i.message) for i in self.items()[1:]]
        self.approve(self.items()[0])
        review.ensure_list(self.conn, "S01", AS_OF, drafting.FakeAdapter())
        self.assertEqual([(i.item_id, i.message) for i in self.items()[1:]], before)

    def test_counts_match_cards_when_a_removal_arrives_during_drafting(self):
        listed = eligibility.build_weekly_lists(self.conn, AS_OF)["S02"].selected
        conn, leaving = self.conn, listed[0].customer_id

        class RemovalWhileDrafting(drafting.FakeAdapter):
            def generate(self, data):
                with conn:
                    conn.execute("INSERT OR IGNORE INTO unsubscribes VALUES (?, ?)",
                                 (leaving, AS_OF.isoformat()))
                return super().generate(data)

        review.ensure_list(conn, "S02", AS_OF, RemovalWhileDrafting())
        data = review.view(conn, "S02", AS_OF)
        customers = conn.execute(
            "SELECT COUNT(*) FROM customers WHERE home_store = 'S02'").fetchone()[0]
        self.assertEqual(len(data["items"]) + sum(data["left_out"].values()), customers)
        card = next(i for i in data["items"] if i.customer_id == leaving)
        self.assertEqual(card.blocked, "unsubscribed")

    def test_phone_is_masked_and_consent_shown(self):
        for item in self.items():
            self.assertIn("•••", item.masked_phone)
            self.assertTrue(item.consent_date)


class Approving(ReviewTest):
    def test_approve_sends_exactly_the_text_on_screen_and_logs_who(self):
        item = self.items()[0]
        self.approve(item)
        after = self.item(item.item_id)
        self.assertEqual((after.status, after.message), ("sent", item.message))
        self.assertEqual(self.sent(item.customer_id), 1)
        entry = self.conn.execute("SELECT * FROM audit_log ORDER BY entry_id DESC").fetchone()
        self.assertEqual((entry["actor"], entry["action"], entry["detail"]),
                         (WHO, "approved_and_sent_simulated", item.message))
        self.assertTrue(entry["at"])

    def test_second_tap_does_not_send_twice(self):
        item = self.items()[0]
        self.approve(item)
        self.refused("already_handled", self.approve, item)
        self.assertEqual(self.sent(item.customer_id), 1)

    def test_text_other_than_the_one_seen_is_not_sent(self):
        item = self.items()[0]
        review.edit(self.conn, WHO, "S01", item.item_id, "מחכים לך בשמחה.", AS_OF)
        self.refused("changed", self.approve, item)
        self.assertEqual(self.sent(item.customer_id), 0)

    def test_slot_taken_after_the_screen_opened(self):
        item = next(i for i in self.items() if "בשעה" in i.message)
        with self.conn:
            self.conn.execute("UPDATE calendar_slots SET status = 'taken'")
        self.refused("changed", self.approve, item)
        self.assertNotIn("בשעה", self.item(item.item_id).message)

    def test_consent_removal_and_open_order_are_checked_again_at_send(self):
        changes = [
            "UPDATE customers SET consent = 'no' WHERE customer_id = ?",
            "INSERT INTO unsubscribes VALUES (?, '2026-12-29')",
            "INSERT INTO lab_orders VALUES ('O-x', ?, 'S01', '2026-12-29', 'x', '2027-01-07', '2026-12-29')",
            "INSERT INTO message_history VALUES (?, '2026-12-01', 'renewal')",
        ]
        for item, sql in zip(self.items(), changes):
            with self.subTest(sql[:30]):
                with self.conn:
                    self.conn.execute(sql, (item.customer_id,))
                self.refused("blocked", self.approve, item)
                self.assertEqual(self.sent(item.customer_id), 0)
                self.assertTrue(self.item(item.item_id).blocked)
        self.assertEqual(self.actions().count("send_blocked"), 4)

    def test_last_weeks_list_cannot_be_approved(self):
        item = self.items()[0]
        next_week = AS_OF + timedelta(days=7)
        self.refused("expired", self.approve, item, next_week)
        self.assertEqual(self.items(next_week), [])


class OtherActions(ReviewTest):
    def test_edit_is_checked_and_shown(self):
        item = self.items()[0]
        self.refused("price_or_offer", review.edit, self.conn, WHO, "S01", item.item_id,
                     "יש הנחה", AS_OF)
        self.assertEqual(self.item(item.item_id).sentence, item.sentence)
        review.edit(self.conn, WHO, "S01", item.item_id, "מחכים לך בשמחה", AS_OF)
        self.assertIn("מחכים לך בשמחה.", self.item(item.item_id).message)
        self.assertEqual(self.actions()[-2:], ["edit_refused", "edited"])

    def test_empty_sentence_gives_the_plain_template(self):
        item = self.items()[0]
        review.edit(self.conn, WHO, "S01", item.item_id, "  ", AS_OF)
        after = self.item(item.item_id)
        self.assertNotIn(item.sentence, after.message)
        self.assertIn(templates.UNSUBSCRIBE_LINE, after.message)
        self.approve(after)

    def test_skip_and_restore(self):
        item = self.items()[0]
        review.skip(self.conn, WHO, "S01", item.item_id, AS_OF)
        self.refused("already_handled", self.approve, item)
        review.restore(self.conn, WHO, "S01", item.item_id, AS_OF)
        self.approve(self.item(item.item_id))

    def test_unsubscribe_is_immediate_and_survives_a_new_import(self):
        item = self.items()[0]
        review.unsubscribe(self.conn, WHO, "S01", item.item_id, AS_OF)
        self.assertEqual(self.item(item.item_id).status, "unsubscribed")
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        self.refused("already_handled", self.approve, item)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM unsubscribes WHERE customer_id = ?",
            (item.customer_id,)).fetchone()[0], 1)

    def test_unsubscribe_after_sending_keeps_the_record(self):
        item = self.items()[0]
        self.approve(item)
        review.unsubscribe(self.conn, WHO, "S01", item.item_id, AS_OF)
        after = self.item(item.item_id)
        self.assertEqual((after.status, after.unsubscribed), ("sent", True))


class OwnStoreOnly(ReviewTest):
    def test_another_stores_manager_cannot_touch_an_item(self):
        item = self.items()[0]
        for call in (
                lambda: review.approve(self.conn, "manager-S02", "S02", item.item_id,
                                       item.token, AS_OF),
                lambda: review.skip(self.conn, "manager-S02", "S02", item.item_id, AS_OF),
                lambda: review.edit(self.conn, "manager-S02", "S02", item.item_id, "שלום", AS_OF),
                lambda: review.unsubscribe(self.conn, "manager-S02", "S02", item.item_id, AS_OF)):
            with self.assertRaises(review.NotFound):
                call()
        self.assertEqual(self.item(item.item_id).status, "pending")
        self.assertEqual(review.audit_entries(self.conn, "S02"), [])


if __name__ == "__main__":
    unittest.main()
