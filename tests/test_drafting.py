"""Subtask 4: templates, drafting and output validation. No network is used."""

import json
import sys
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, drafting, eligibility, importer, templates  # noqa: E402
from app.slots import Slot  # noqa: E402

AS_OF = date(2026, 12, 29)
SLOT = Slot("A1", "2026-12-30", "10:00")
GLASSES = drafting.DraftInput("glasses", "אופטיקה צלול, סניף חיפה", "צוקית", "שחור")
LENSES = drafting.DraftInput("lenses", "אופטיקה צלול, סניף חיפה")
BRANDS = {"צוקית", "נחלית"}


class Templates(unittest.TestCase):
    def test_every_template_names_the_store_and_offers_removal(self):
        for reason in ("glasses", "lenses"):
            for slot in (SLOT, None):
                _, text = templates.render(reason, "נועה", "אופטיקה צלול, סניף חיפה", "משפט.", slot)
                self.assertIn("אופטיקה צלול, סניף חיפה", text)
                self.assertIn(templates.UNSUBSCRIBE_LINE, text)
                self.assertNotIn("{", text)

    def test_longest_sentence_still_fits_in_400(self):
        for reason in ("glasses", "lenses"):
            _, text = templates.render(reason, "א" * 20, "אופטיקה צלול, סניף ראשון לציון",
                                       "ב" * drafting.MAX_SENTENCE, SLOT)
            self.assertLessEqual(len(text), templates.MAX_MESSAGE)
            self.assertIn("ב" * 20, text)

    def test_templates_contain_no_price_or_offer(self):
        for text in templates.TEMPLATES.values():
            self.assertIsNone(drafting._PRICE.search(text))

    def test_slot_is_written_in_hebrew(self):
        self.assertEqual(templates.when_text(SLOT), "רביעי, 30.12 בשעה 10:00")

    def test_templates_are_marked_as_not_approved(self):
        self.assertFalse(templates.META_APPROVED)


class Validation(unittest.TestCase):
    def test_bad_sentences(self):
        cases = {
            "": "empty",
            "א" * 121: "too_long",
            "שורה\nשנייה": "multi_line",
            "מחכים לך עם 2 הפתעות": "digits",
            "פרטים באתר www.example": "latin_or_link",
            "שלום {name}": "latin_or_link",
            "!!!": "not_hebrew",
            "יש הנחה מיוחדת": "price_or_offer",
            "מתנה מחכה לך": "price_or_offer",
            "הראייה שלך חשובה לנו": "clinical",
            "כדאי לבדוק את העיניים": "clinical",
            "ייתכן שהמספר שלך השתנה": "clinical",
            "אולי כדאי לעבור לעדשות יומיות": "clinical",
            "אם יש טשטוש, בואו": "clinical",
            "הגיעו מסגרות של נחלית": "unknown_product",
        }
        for sentence, problem in cases.items():
            with self.subTest(sentence[:30]):
                self.assertEqual(drafting.check_sentence(sentence, GLASSES, BRANDS), problem)

    def test_good_sentences(self):
        for sentence in ["נשמח לראות אותך שוב.", "מקווים שהמסגרת של צוקית משרתת אותך.",
                         "מעניין לשמוע מה שלומך."]:
            self.assertEqual(drafting.check_sentence(sentence, GLASSES, BRANDS), "", sentence)

    def test_lens_message_cannot_mention_glasses(self):
        self.assertEqual(drafting.check_sentence("מה שלום המשקפיים?", LENSES, BRANDS),
                         "glasses_in_lens_message")


class Database(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        importer.import_data(self.conn, ROOT / "data", AS_OF)

    def attempts(self):
        return [tuple(r) for r in self.conn.execute(
            "SELECT customer_id, attempt, problem FROM draft_attempts ORDER BY attempt_id")]


class Scripted:
    """Returns the given outputs in turn; an exception instance is raised."""

    model = "scripted"

    def __init__(self, *outputs):
        self.outputs, self.calls = list(outputs), 0

    def generate(self, data):
        output = self.outputs[min(self.calls, len(self.outputs) - 1)]
        self.calls += 1
        if isinstance(output, Exception):
            raise output
        return output, self.model


class Retries(Database):
    def draft(self, adapter, limit=500):
        candidate = eligibility.build_weekly_lists(self.conn, AS_OF)["S01"].selected[0]
        return drafting.draft_for(self.conn, candidate, "אופטיקה צלול, סניף חיפה", adapter, BRANDS,
                                  "2026-12-27", limit)[0]

    def test_rejected_then_accepted(self):
        adapter = Scripted({"sentence": "יש מבצע"}, {"sentence": "נשמח לראות אותך."})
        self.assertEqual(self.draft(adapter), "נשמח לראות אותך.")
        self.assertEqual([(a, p) for _, a, p in self.attempts()],
                         [(1, "price_or_offer"), (2, "")])

    def test_three_failures_give_the_plain_template(self):
        adapter = Scripted({"sentence": "הראייה שלך"})
        self.assertEqual(self.draft(adapter), "")
        self.assertEqual(adapter.calls, 3)
        self.assertEqual(len(self.attempts()), 3)

    def test_wrong_shape_is_rejected(self):
        for output in [{"sentence": "טוב", "note": "x"}, ["טוב"], {"sentence": 5}]:
            self.assertEqual(self.draft(Scripted(output)), "")

    def test_provider_outage_gives_the_plain_template(self):
        self.assertEqual(self.draft(Scripted(drafting.AdapterUnavailable("down"))), "")
        self.assertEqual({p for _, _, p in self.attempts()}, {"unavailable"})

    def test_wrong_setup_stops_instead_of_hiding(self):
        with self.assertRaises(drafting.AdapterMisconfigured):
            self.draft(Scripted(drafting.AdapterMisconfigured("no sign-in")))

    def test_daily_call_limit(self):
        adapter = Scripted({"sentence": "הראייה שלך"})
        self.draft(adapter, limit=2)
        self.assertEqual(adapter.calls, 2)


class WeeklyDrafts(Database):
    def test_every_listed_customer_gets_a_valid_message(self):
        drafts = drafting.draft_lists(self.conn, AS_OF, drafting.FakeAdapter())
        items = [d for store in drafts.values() for d in store]
        self.assertEqual(len(items), 34)
        for d in items:
            self.assertTrue(d.sentence, d.candidate.customer_id)
            self.assertIn(d.candidate.first_name, d.text)
            self.assertLessEqual(len(d.text), templates.MAX_MESSAGE)
        self.assertEqual(len(self.attempts()), 34)

    def test_reopening_the_list_does_not_call_again(self):
        first = drafting.draft_lists(self.conn, AS_OF, drafting.FakeAdapter())
        second = drafting.draft_lists(self.conn, AS_OF, drafting.FakeAdapter())
        self.assertEqual([d.text for d in first["S01"]], [d.text for d in second["S01"]])
        self.assertEqual(len(self.attempts()), 34)

    def test_drafts_survive_a_new_import(self):
        drafting.draft_lists(self.conn, AS_OF, drafting.FakeAdapter(), "S01")
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        self.assertEqual(len(self.attempts()), 9)

    def test_drafting_sends_nothing(self):
        before = self.conn.execute("SELECT COUNT(*) FROM message_history").fetchone()[0]
        drafting.draft_lists(self.conn, AS_OF, drafting.FakeAdapter())
        after = self.conn.execute("SELECT COUNT(*) FROM message_history").fetchone()[0]
        self.assertEqual(before, after)


def stub_client(requests, stop_reason="end_turn", text='{"sentence": "נשמח לראות אותך."}'):
    def create(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(stop_reason=stop_reason, model=kwargs["model"],
                               content=[SimpleNamespace(type="text", text=text)])

    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


class WhatLeavesForTheModel(Database):
    def test_no_personal_field_is_in_any_request(self):
        requests = []
        adapter = drafting.ClaudeAdapter(client=stub_client(requests))
        drafting.draft_lists(self.conn, AS_OF, adapter)
        self.assertEqual(len(requests), 34)
        for request in requests:
            self.assertEqual(request["system"], drafting.SYSTEM_PROMPT)
            content = request["messages"][0]["content"]
            self.assertLessEqual(set(json.loads(content)),
                                 {"reminder_about", "store", "frame_brand", "frame_color"})
            self.assertFalse(any(ch.isdigit() for ch in content), content)

    def test_marked_values_never_appear(self):
        candidate = eligibility.Candidate(
            customer_id="SECRET-ID", first_name="SECRET-FIRST", last_name="SECRET-LAST",
            phone="SECRET-PHONE", store_id="S01", reason="lenses",
            consent_date="SECRET-CONSENT", exam_date=date(2001, 2, 3),
            supply_end=date(2004, 5, 6), last_amount=987654,
            frame_brand="SECRET-BRAND", frame_color="SECRET-COLOR", slot=SLOT)
        requests = []
        drafting.ClaudeAdapter(client=stub_client(requests)).generate(
            drafting.DraftInput.from_candidate(candidate, "אופטיקה צלול, סניף חיפה"))
        sent = json.dumps(requests, ensure_ascii=False, default=str)
        for secret in ["SECRET", "2001", "2004", "987654", "2026-12-30"]:
            self.assertNotIn(secret, sent)

    def test_request_shape(self):
        requests = []
        drafting.ClaudeAdapter(client=stub_client(requests)).generate(GLASSES)
        request = requests[0]
        self.assertEqual(request["model"], drafting.MODEL)
        self.assertEqual(request["fallbacks"], "default")
        self.assertEqual(request["output_config"]["effort"], "low")

    def test_refusal_and_broken_json_are_bad_output(self):
        for client in [stub_client([], stop_reason="refusal"), stub_client([], text="not json")]:
            with self.assertRaises(drafting.BadOutput):
                drafting.ClaudeAdapter(client=client).generate(GLASSES)


if __name__ == "__main__":
    unittest.main()
