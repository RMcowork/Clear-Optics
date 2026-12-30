"""The manager picks a wording and a suggested time (R-63, R-64). No network."""

import json
import re
import sqlite3
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import db, drafting, importer, review, templates, whatsapp  # noqa: E402
from app.slots import Slot  # noqa: E402
from test_review import AS_OF, WHO, ReviewTest  # noqa: E402
from test_whatsapp import LIVE, Network  # noqa: E402

HAS_WEB = all(find_spec(name) for name in ("fastapi", "jinja2", "multipart"))


class Choosing(ReviewTest):
    def choose(self, item, wording=None, slot=None, sentence=None, sender=None):
        review.edit(self.conn, WHO, "S01", item.item_id,
                    item.sentence if sentence is None else sentence, AS_OF,
                    wording, slot, sender)
        return self.item(item.item_id)

    def detail(self):
        return self.conn.execute(
            "SELECT detail FROM audit_log ORDER BY entry_id DESC").fetchone()[0]

    def test_each_item_offers_the_contract(self):
        for item in self.items():
            self.assertEqual(item.wording, "standard")
            self.assertEqual([w["id"] for w in item.wordings],
                             list(templates.WORDINGS[item.reason]))
            self.assertGreaterEqual(len(item.wordings), 2)
            self.assertEqual(item.slots[0], {"value": "", "label": review.NO_TIME})
            self.assertIn(item.slot, [s["value"] for s in item.slots])

    def test_another_wording_and_time_are_shown_sent_and_logged(self):
        item = self.items()[0]
        other = next(s for s in item.slots[1:] if s["value"] != item.slot)
        after = self.choose(item, "short", other["value"])
        self.assertEqual((after.wording, after.slot), ("short", other["value"]))
        self.assertIn(other["label"], after.message)
        self.assertIn("סניף חיפה", after.message)
        self.assertIn(templates.UNSUBSCRIBE_LINE, after.message)
        self.assertNotEqual(after.token, item.token)
        self.assertIn("נוסח: הנוסח הרגיל -> קצר", self.detail())
        self.assertIn(f"-> {other['label']}", self.detail())
        self.refused("changed", self.approve, item)
        self.approve(after)
        self.assertEqual(self.item(item.item_id).message, after.message)
        self.assertEqual((self.item(item.item_id).wordings, self.item(item.item_id).slots), ([], []))

    def test_no_time_reads_well_and_stays_that_way(self):
        for item in self.items():
            for wording in templates.WORDINGS[item.reason]:
                after = self.choose(item, wording, "")
                self.assertEqual(after.slot, "")
                self.assertNotIn("בשעה", after.message)
                self.assertNotIn("{", after.message)
        self.approve(self.item(self.items()[0].item_id))

    def test_leaving_a_choice_out_keeps_it(self):
        item = self.choose(self.items()[0], "short", "")
        after = self.choose(item, sentence="מחכים לך בשמחה.")
        self.assertEqual((after.wording, after.slot), ("short", ""))

    def test_an_unknown_wording_or_a_taken_time_changes_nothing(self):
        item = self.items()[0]
        self.refused("bad_wording", self.choose, item, "free text")
        other = next(s["value"] for s in item.slots[1:] if s["value"] != item.slot)
        with self.conn:
            self.conn.execute("UPDATE calendar_slots SET status = 'taken' WHERE slot_id = ?",
                              (other,))
        self.refused("slot_taken", self.choose, item, "short", other)
        another_store = self.conn.execute(
            "SELECT slot_id FROM calendar_slots WHERE store_id = 'S02'"
            " AND status = 'free' AND date > ?", (AS_OF.isoformat(),)).fetchone()[0]
        self.refused("slot_taken", self.choose, item, None, another_store)
        self.assertEqual(self.item(item.item_id).message, item.message)

    def test_a_chosen_time_that_is_taken_before_approval_is_not_sent(self):
        item = self.items()[0]
        picked = self.choose(item, "short", item.slots[-1]["value"])
        with self.conn:
            self.conn.execute("UPDATE calendar_slots SET status = 'taken' WHERE slot_id = ?",
                              (picked.slot,))
        self.refused("changed", self.approve, picked)
        self.assertEqual((self.item(item.item_id).slot, self.sent(item.customer_id)), ("", 0))

    def test_the_longest_sentence_fits_every_wording(self):
        store = "אופטיקה צלול, סניף ראשון לציון"
        for reason, wordings in templates.WORDINGS.items():
            for wording in wordings:
                variant, _, message = templates.call(
                    reason, "א" * 20, store, "ב" * drafting.MAX_SENTENCE,
                    Slot("x", "2027-01-06", "10:00"), wording)
                self.assertTrue(variant.endswith("_note"), wording)
                self.assertLessEqual(len(message), templates.MAX_MESSAGE)

    def test_an_older_database_gets_the_new_column(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "old.db"
        before = [(i.item_id, i.message) for i in self.items()]
        old = sqlite3.connect(path)
        self.conn.backup(old)
        old.execute("ALTER TABLE list_items DROP COLUMN wording")
        old.commit()
        old.close()
        upgraded = db.connect(path)
        self.addCleanup(upgraded.close)
        items = review.view(upgraded, "S01", AS_OF)["items"]
        self.assertEqual([(i.item_id, i.message) for i in items], before)
        self.assertEqual({i.wording for i in items}, {"standard"})


class Live(ReviewTest):
    def setUp(self):
        super().setUp()
        with self.conn:
            self.conn.execute("UPDATE customers SET phone = '052-999-' || substr(phone, -4)")

    def sender(self, network, **extra):
        return whatsapp.load({**LIVE, **extra}, network).sender

    def shown(self, sender):
        return review.view(self.conn, "S01", AS_OF, sender)["items"]

    def test_only_wordings_with_a_template_are_offered(self):
        for item in self.shown(self.sender(Network())):
            self.assertEqual([w["id"] for w in item.wordings], ["standard"])
        configured = self.sender(Network(), WHATSAPP_TEMPLATE_LENSES_ORDER="optics_order")
        for item in self.shown(configured):
            self.assertEqual([w["id"] for w in item.wordings],
                             ["standard", "order"] if item.reason == "lenses" else ["standard"])

    def test_a_configured_wording_is_sent_as_its_own_template(self):
        network = Network()
        sender = self.sender(network, WHATSAPP_TEMPLATE_LENSES_ORDER="optics_order")
        item = next(i for i in self.shown(sender) if i.reason == "lenses")
        for slot in ("", item.slots[-1]["value"]):
            review.edit(self.conn, WHO, "S01", item.item_id, item.sentence, AS_OF,
                        "order", slot, sender)
        after = next(i for i in self.shown(sender) if i.item_id == item.item_id)
        review.approve(self.conn, WHO, "S01", after.item_id, after.token, AS_OF, sender)
        template = json.loads(network.requests[-1].data)["template"]
        self.assertEqual(template["name"], "optics_order_slot_note")
        delivered = templates.meta_body("renewal_lenses_order_slot_note")
        for number, value in enumerate(template["components"][0]["parameters"], 1):
            delivered = delivered.replace("{{%d}}" % number, value["text"])
        self.assertEqual(delivered, after.message)

    def test_a_wording_with_no_template_is_never_sent(self):
        item = self.shown(None)[0]
        review.edit(self.conn, WHO, "S01", item.item_id, item.sentence, AS_OF, "short")
        saved = next(i for i in self.shown(None) if i.item_id == item.item_id)
        network = Network()
        sender = self.sender(network)
        with self.assertRaisesRegex(review.ActionError, "bad_wording"):
            review.edit(self.conn, WHO, "S01", item.item_id, "", AS_OF, "short", None, sender)
        with self.assertRaisesRegex(review.ActionError, "changed"):     # seen before live mode
            review.approve(self.conn, WHO, "S01", item.item_id, saved.token, AS_OF, sender)
        shown = next(i for i in self.shown(sender) if i.item_id == item.item_id)
        self.assertEqual((shown.wording, shown.message), ("standard", item.message))
        self.assertEqual(network.requests, [])
        with self.assertRaises(whatsapp.SendFailed):
            sender.send("052-999-0001", f"renewal_{item.reason}_short_open", ["a", "b"])
        self.assertEqual(network.requests, [])

    def test_startup_checks_the_extra_templates_too(self):
        def answer(request):
            name = re.search(r"name=([a-z0-9_]+)", request.full_url)[1]
            base, suffix = re.fullmatch(r"(.+?)_((?:slot|open)(?:_note)?)", name).groups()
            key = {"optics_glasses": "glasses", "optics_lenses": "lenses",
                   "optics_warm": "glasses_warm"}[base]
            body = templates.meta_body(f"renewal_{key}_{suffix}")
            if name == "optics_warm_open":
                body = "other words"
            return {"data": [{"name": name, "language": "he", "status": "APPROVED",
                              "components": [{"type": "BODY", "text": body}]}]}

        network = Network(answer=answer)
        sender = self.sender(network, WHATSAPP_TEMPLATE_GLASSES_WARM="optics_warm")
        with self.assertRaisesRegex(whatsapp.WhatsAppMisconfigured,
                                    "<WHATSAPP_TEMPLATE_GLASSES_WARM>_open:"):
            sender.verify_templates()
        self.assertEqual(len(network.requests), 12)

    def test_a_bad_extra_name_stops_startup(self):
        with self.assertRaisesRegex(whatsapp.WhatsAppMisconfigured, "GLASSES_SHORT"):
            self.sender(Network(), WHATSAPP_TEMPLATE_GLASSES_SHORT="Has Spaces")


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class OverHttp(ReviewTest):
    def setUp(self):
        super().setUp()
        from app import main
        from test_web import Browser

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "app.db"
        self.conn = db.connect(path)                        # the app opens the same file
        self.addCleanup(self.conn.close)
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        self.browser = Browser(main.create_app(path, {"S01": "111111"}, AS_OF))
        self.browser.post("/login", store_id="S01", code="111111")
        self.csrf = re.search(r'name="csrf" value="([^"]+)"', self.browser.get("/")[2])[1]

    def save(self, item, **fields):
        return self.browser.post(f"/items/{item.item_id}/edit", csrf=self.csrf,
                                 sentence=item.sentence, **fields)

    def test_an_empty_slot_means_no_time(self):
        item = self.items()[0]
        status, headers, _ = self.save(item, wording="short", slot="")
        self.assertEqual(status, 303, headers)
        after = self.item(item.item_id)
        self.assertEqual((after.wording, after.slot), ("short", ""))
        page = self.browser.get("/")[2]
        self.assertIn(after.message.split("\n")[0], page)

    def test_a_refusal_keeps_what_was_picked_and_saves_nothing(self):
        item = self.items()[0]
        status, _, html = self.browser.post(
            f"/items/{item.item_id}/edit", csrf=self.csrf, sentence="יש הנחה",
            wording="short", slot="")
        self.assertEqual(status, 422)
        self.assertRegex(html, r'value="short" checked')
        self.assertEqual(self.item(item.item_id).message, item.message)

    def test_no_form_field_can_change_the_fixed_words(self):
        item = self.items()[0]
        self.save(item, message="טקסט אחר", template="טקסט אחר")
        self.assertEqual(self.item(item.item_id).message, item.message)


if __name__ == "__main__":
    unittest.main()
