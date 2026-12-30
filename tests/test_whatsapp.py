"""WhatsApp settings, test and live sending, and the incoming webhook (R-35, R-42 to R-46).

No network: every HTTP call to Meta is replaced.
"""

import asyncio
import hashlib
import hmac
import io
import json
import re
import socket
import sys
import tempfile
import unittest
import urllib.error
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import db, importer, orders, review, templates, webhook, whatsapp  # noqa: E402
from app.slots import Slot  # noqa: E402
from test_review import AS_OF, WHO, ReviewTest  # noqa: E402

HAS_WEB = all(find_spec(name) for name in ("fastapi", "jinja2", "multipart"))
MINE = "972500000001"       # made up for these tests only
TEST = {"WHATSAPP_MODE": "test", "WHATSAPP_TOKEN": "made-up-token",
        "WHATSAPP_PHONE_NUMBER_ID": "123456", "WHATSAPP_TEST_RECIPIENT": MINE}
LIVE = {"WHATSAPP_MODE": "live", "WHATSAPP_TOKEN": "made-up-token",
        "WHATSAPP_PHONE_NUMBER_ID": "123456", "WHATSAPP_BUSINESS_ACCOUNT_ID": "777",
        "WHATSAPP_TEMPLATE_GLASSES": "optics_glasses",
        "WHATSAPP_TEMPLATE_LENSES": "optics_lenses", "WHATSAPP_TEMPLATE_LANGUAGE": "he"}
HOOK = {"WHATSAPP_VERIFY_TOKEN": "made-up-verify", "WHATSAPP_APP_SECRET": "made-up-secret",
        "WHATSAPP_FALLBACK_STORE": "S01"}


class Network:
    """Stands in for urlopen. Records requests; answers or raises."""

    def __init__(self, fail=None, answer=None):
        self.requests, self.fail = [], fail
        self.answer = answer or {"messages": [{"id": "wamid.TEST"}]}

    def __call__(self, request, timeout):
        self.requests.append(request)
        if self.fail:
            raise self.fail
        answer = self.answer(request) if callable(self.answer) else self.answer
        return io.BytesIO(json.dumps(answer).encode())


def phone_sender(network):
    return whatsapp.TestSender("made-up-token", "123456", MINE, opener=network)


def live_sender(network):
    return whatsapp.load(LIVE, opener=network).sender


def refused_by_meta(status=401):
    body = io.BytesIO(json.dumps({"error": {"code": 190, "message": "bad token"}}).encode())
    return urllib.error.HTTPError("https://example.invalid", status, "no", {}, body)


class Settings(unittest.TestCase):
    def test_nothing_set_means_simulated(self):
        for environ in ({}, {key: "" for key in {**LIVE, **HOOK}}, {"WHATSAPP_MODE": "off"}):
            config = whatsapp.load(environ)
            self.assertEqual((config.mode, config.sender, config.webhook), ("off", None, None))

    def test_credentials_alone_never_switch_sending_on(self):
        everything = {**LIVE, "WHATSAPP_TEST_RECIPIENT": MINE, "WHATSAPP_MODE": ""}
        self.assertIsNone(whatsapp.load(everything).sender)

    def test_complete_settings_are_accepted(self):
        self.assertEqual(whatsapp.load(TEST).sender.mode, "test")
        self.assertEqual(whatsapp.load(LIVE).sender.mode, "live")
        self.assertEqual(whatsapp.load(HOOK).webhook.fallback_store, "S01")

    def test_a_missing_or_bad_setting_is_named_and_not_echoed(self):
        for base, change in [
                (TEST, {"WHATSAPP_MODE": "production"}), (TEST, {"WHATSAPP_TOKEN": ""}),
                (TEST, {"WHATSAPP_TOKEN": "two words"}),
                (TEST, {"WHATSAPP_PHONE_NUMBER_ID": "abc"}),
                (TEST, {"WHATSAPP_TEST_RECIPIENT": "050-000-0001"}),
                (TEST, {"WHATSAPP_API_VERSION": "../x"}),
                (LIVE, {"WHATSAPP_BUSINESS_ACCOUNT_ID": ""}),
                (LIVE, {"WHATSAPP_TEMPLATE_GLASSES": "Has Spaces"}),
                (LIVE, {"WHATSAPP_TEMPLATE_LENSES": ""}),
                (LIVE, {"WHATSAPP_TEMPLATE_LANGUAGE": "hebrew!"}),
                (HOOK, {"WHATSAPP_APP_SECRET": ""}),
                (HOOK, {"WHATSAPP_VERIFY_TOKEN": ""}),
                (HOOK, {"WHATSAPP_FALLBACK_STORE": ""})]:
            name, value = next(iter(change.items()))
            with self.subTest(name, value=value):
                with self.assertRaises(whatsapp.WhatsAppMisconfigured) as caught:
                    whatsapp.load({**base, **change})
                self.assertIn(name, str(caught.exception))
                if value:
                    self.assertNotIn(value, str(caught.exception))

    def test_env_file_is_read_and_the_real_environment_wins(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text("# note\nexport WHATSAPP_MODE=test\nWHATSAPP_TOKEN=\"quoted\"\n"
                            "WHATSAPP_PHONE_NUMBER_ID=12 # the id\nPORT=9\n\n", encoding="utf-8")
            self.assertEqual(whatsapp.environment(path, {"WHATSAPP_MODE": "off"}),
                             {"WHATSAPP_MODE": "off", "WHATSAPP_TOKEN": "quoted",
                              "WHATSAPP_PHONE_NUMBER_ID": "12"})
            self.assertEqual(whatsapp.environment(Path(folder) / "none", {}), {})


class TestMode(ReviewTest):
    def approve_with(self, network, item):
        return review.approve(self.conn, WHO, "S01", item.item_id, item.token, AS_OF,
                              phone_sender(network))

    def test_the_message_goes_to_the_test_phone_never_to_the_customer(self):
        network, item = Network(), self.items()[0]
        self.approve_with(network, item)
        request, = network.requests
        body = json.loads(request.data)
        self.assertEqual((body["to"], body["type"], body["text"]["body"]),
                         (MINE, "text", item.message))
        self.assertEqual(request.full_url,
                         "https://graph.facebook.com/v27.0/123456/messages")
        phone = self.conn.execute("SELECT phone FROM customers WHERE customer_id = ?",
                                  (item.customer_id,)).fetchone()[0]
        self.assertNotIn(phone.replace("-", "")[1:], request.data.decode())
        self.assertEqual(self.item(item.item_id).status, "sent")
        self.assertEqual(self.actions()[-1], "approved_and_sent_test")

    def test_a_second_tap_does_not_send_twice(self):
        network, item = Network(), self.items()[0]
        self.approve_with(network, item)
        self.refused("already_handled", self.approve_with, network, item)
        self.assertEqual(len(network.requests), 1)

    def test_a_refusal_leaves_the_card_pending_and_is_logged(self):
        item = self.items()[0]
        self.refused("send_failed", self.approve_with, Network(refused_by_meta()), item)
        self.assertEqual((self.item(item.item_id).status, self.sent(item.customer_id)),
                         ("pending", 0))
        row = self.conn.execute(
            "SELECT action, detail FROM audit_log ORDER BY entry_id DESC").fetchone()
        self.assertEqual(tuple(row), ("send_failed", "HTTP 401, code 190"))

    def test_no_answer_is_reported_as_unknown(self):
        item = self.items()[0]
        for network in (Network(TimeoutError()), Network(answer={"unexpected": 1}),
                        Network(refused_by_meta(503))):
            self.refused("send_unknown", self.approve_with, network, item)
        self.assertEqual(self.item(item.item_id).status, "pending")


class LiveMode(ReviewTest):
    def setUp(self):
        super().setUp()
        # Numbers outside the fictional range, so that live mode will take them.
        with self.conn:
            self.conn.execute("UPDATE customers SET phone = '052-999-' || substr(phone, -4)")

    def approve_with(self, network, item):
        return review.approve(self.conn, WHO, "S01", item.item_id, item.token, AS_OF,
                              live_sender(network))

    def test_a_template_goes_to_the_customer_and_reads_as_approved(self):
        for item in self.items():
            network = Network()
            self.approve_with(network, item)
            body = json.loads(network.requests[0].data)
            phone = self.conn.execute("SELECT phone FROM customers WHERE customer_id = ?",
                                      (item.customer_id,)).fetchone()[0]
            self.assertEqual(body["to"], "+972" + phone.replace("-", "")[1:])
            self.assertEqual(body["type"], "template")
            self.assertNotIn("text", body)
            template = body["template"]
            self.assertEqual(template["language"], {"code": "he"})
            params = [p["text"] for p in template["components"][0]["parameters"]]
            self.assertNotIn("", params)
            suffix = template["name"].split(f"optics_{item.reason}_")[1]
            delivered = templates.meta_body(f"renewal_{item.reason}_{suffix}")
            for number, value in enumerate(params, 1):
                delivered = delivered.replace("{{%d}}" % number, value)
            self.assertEqual(delivered, item.message)
        self.assertEqual(self.actions()[-1], "approved_and_sent_live")

    def test_an_empty_sentence_uses_the_template_without_one(self):
        item = self.items()[0]
        review.edit(self.conn, WHO, "S01", item.item_id, "", AS_OF)
        network = Network()
        self.approve_with(network, self.item(item.item_id))
        template = json.loads(network.requests[0].data)["template"]
        self.assertFalse(template["name"].endswith("_note"))
        self.assertNotIn("", [p["text"] for p in template["components"][0]["parameters"]])

    def test_a_fictional_number_is_never_sent_to(self):
        item = self.items()[0]
        with self.conn:
            self.conn.execute("UPDATE customers SET phone = '050-000-0001'")
        network = Network()
        self.refused("fictional_number", self.approve_with, network, item)
        self.assertEqual(network.requests, [])
        self.assertEqual(self.item(item.item_id).status, "pending")
        with self.assertRaises(whatsapp.SendFailed):
            live_sender(network).send("050-000-0001", "renewal_glasses_open", ["a", "b"])
        self.assertEqual(network.requests, [])

    def test_consent_and_removal_are_still_checked_at_send(self):
        first, second = self.items()[:2]
        with self.conn:
            self.conn.execute("INSERT INTO unsubscribes VALUES (?, '2026-12-29')",
                              (first.customer_id,))
            self.conn.execute("UPDATE customers SET consent = 'no' WHERE customer_id = ?",
                              (second.customer_id,))
        network = Network()
        for item in (first, second):
            self.refused("blocked", self.approve_with, network, item)
        self.assertEqual(network.requests, [])

    def test_an_unanswered_send_is_not_offered_again(self):
        item = self.items()[0]
        network = Network(TimeoutError())
        self.refused("send_unknown_live", self.approve_with, network, item)
        self.assertEqual((self.item(item.item_id).status, self.sent(item.customer_id)),
                         ("sent", 1))
        self.refused("already_handled", self.approve_with, network, item)
        self.assertEqual(len(network.requests), 1)
        self.assertEqual(self.actions()[-1], "send_unknown")

    def test_a_send_that_never_left_keeps_the_card_pending(self):
        item = self.items()[0]
        offline = urllib.error.URLError(socket.gaierror(8, "no such host"))
        self.refused("send_failed", self.approve_with, Network(offline), item)
        self.assertEqual(self.item(item.item_id).status, "pending")

    def test_a_refused_template_leaves_the_card_pending(self):
        item = self.items()[0]
        self.refused("send_failed", self.approve_with, Network(refused_by_meta(400)), item)
        self.assertEqual(self.item(item.item_id).status, "pending")


class TemplateBodies(unittest.TestCase):
    def test_no_body_starts_or_ends_with_a_variable(self):
        for name in templates.META_VARIANTS:
            body = templates.meta_body(name)
            self.assertFalse(body.startswith("{{") or body.endswith("}}"), name)
            numbers = [int(n) for n in re.findall(r"\{\{(\d)\}\}", body)]
            self.assertEqual(numbers, list(range(1, len(numbers) + 1)), name)

    def test_call_and_body_give_the_approved_message(self):
        slot = Slot("x", "2027-01-04", "10:00")
        for reason in ("glasses", "lenses"):
            for sentence in ("", "נשמח   לראות אותך"):
                for chosen in (None, slot):
                    variant, params, message = templates.call(reason, "דנה", "צלול", sentence, chosen)
                    text = templates.meta_body(variant)
                    for number, value in enumerate(params, 1):
                        text = text.replace("{{%d}}" % number, value)
                    self.assertEqual(text, message)
                    self.assertEqual(
                        message,
                        templates.render(reason, "דנה", "צלול", sentence, chosen)[1])
                    self.assertNotIn("  ", message)

    def test_the_client_document_matches_the_code(self):
        document = (ROOT / "docs" / "whatsapp-templates.md").read_text(encoding="utf-8")
        for name in templates.META_VARIANTS:
            self.assertIn(f"```\n{templates.meta_body(name)}\n```", document, name)

    def test_startup_check_compares_every_template_with_meta(self):
        def approved(change=lambda name, entry: entry):
            def answer(request):
                name = re.search(r"name=([a-z0-9_]+)", request.full_url)[1]
                reason, suffix = name.split("_", 2)[1:]
                entry = {"name": name, "language": "he", "status": "APPROVED",
                         "components": [{"type": "BODY",
                                         "text": templates.meta_body(f"renewal_{reason}_{suffix}")}]}
                return {"data": [change(name, entry)]}
            return Network(answer=answer)

        network = approved()
        live_sender(network).verify_templates()
        self.assertEqual(len(network.requests), 8)
        self.assertTrue(all("/777/message_templates" in r.full_url for r in network.requests))

        for change in (
                lambda n, e: {**e, "status": "PENDING"},
                lambda n, e: {**e, "language": "en"},
                lambda n, e: {**e, "name": n + "x"},
                lambda n, e: {**e, "components": [{"type": "BODY", "text": "other words"}]},
                lambda n, e: {**e, "components": e["components"] + [{"type": "FOOTER",
                                                                     "text": "extra"}]}):
            with self.assertRaisesRegex(whatsapp.WhatsAppMisconfigured,
                                        "WHATSAPP_TEMPLATE_GLASSES"):
                live_sender(approved(change)).verify_templates()
        with self.assertRaisesRegex(whatsapp.WhatsAppMisconfigured, "WHATSAPP_TOKEN"):
            live_sender(Network(refused_by_meta())).verify_templates()
        with self.assertRaisesRegex(whatsapp.WhatsAppMisconfigured, "reach Meta"):
            live_sender(Network(TimeoutError())).verify_templates()


def inbound(*messages, number_id="123456"):
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{
        "field": "messages", "value": {"metadata": {"phone_number_id": number_id},
                                       "messages": list(messages)}}]}]}


def text_message(sender, body, message_id="wamid.1"):
    return {"from": sender, "id": message_id, "type": "text", "text": {"body": body}}


class Incoming(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        # O-10001 is an S03 order, on time.
        phone = self.conn.execute(
            "SELECT phone FROM customers JOIN lab_orders USING (customer_id)"
            " WHERE order_id = 'O-10001'").fetchone()[0]
        self.phone = "972" + phone.replace("-", "")[1:]

    def receive(self, payload, number_id="123456"):
        return webhook.process(self.conn, payload, "S01", number_id, AS_OF)

    def handoffs(self):
        return self.conn.execute("SELECT * FROM handoffs ORDER BY handoff_id").fetchall()

    def test_a_status_question_waits_for_staff_and_nothing_is_replied(self):
        self.receive(inbound(text_message(self.phone, "איפה המשקפיים שלי?")))
        row, = self.handoffs()
        self.assertEqual((row["reason"], row["store_id"], row["order_id"]),
                         ("awaiting_reply", "S03", "O-10001"))
        self.assertIn("תשובה מוצעת", row["summary"])
        self.assertIn("בציפוי", row["summary"])
        actions = [r["action"] for r in self.conn.execute("SELECT action FROM audit_log")]
        self.assertEqual(actions, ["handoff_created"])

    def test_a_repeated_message_id_is_ignored(self):
        payload = inbound(text_message(self.phone, "כואב לי הראש"))
        self.assertEqual(self.receive(payload), 1)
        self.assertEqual(self.receive(payload), 0)
        self.assertEqual(len(self.handoffs()), 1)

    def test_a_failure_leaves_the_message_to_be_delivered_again(self):
        payload = inbound(text_message(self.phone, "כואב לי הראש"))
        self.conn.execute("ALTER TABLE handoffs RENAME TO moved")
        with self.assertRaises(Exception):
            self.receive(payload)
        self.conn.execute("ALTER TABLE moved RENAME TO handoffs")
        self.assertEqual(self.receive(payload), 1)

    def test_non_text_goes_to_staff_and_unknown_orders_to_the_fallback_store(self):
        self.receive(inbound({"from": "972529999999", "id": "a", "type": "audio", "audio": {}},
                             {"id": "b", "type": "text", "text": {"body": "איפה המשקפיים?"}}))
        self.assertEqual([(h["reason"], h["store_id"], h["phone"]) for h in self.handoffs()],
                         [("not_text", "S01", "052-999-9999"), ("unknown_phone", "S01", "")])

    def test_removal_is_recorded_at_once(self):
        self.receive(inbound(text_message(self.phone, "הסר")))
        self.assertIsNotNone(self.conn.execute(
            "SELECT 1 FROM unsubscribes WHERE customer_id = 'C013'").fetchone())

    def test_no_phone_or_message_text_in_the_log(self):
        self.receive(inbound(text_message(self.phone, "כואב לי הראש")))
        logged = " ".join(str(v) for r in self.conn.execute("SELECT * FROM audit_log")
                          for v in tuple(r))
        self.assertNotIn("כואב", logged)
        self.assertNotIn(self.phone[3:], logged.replace("-", ""))

    def test_other_numbers_statuses_and_odd_shapes_are_ignored(self):
        for payload in (inbound(text_message(self.phone, "הסר"), number_id="999"),
                        {"entry": [{"changes": [{"field": "messages",
                                                 "value": {"statuses": [{}]}}]}]},
                        {"entry": "?"}, [], {"entry": [None]}, inbound({"type": "text"}, "x")):
            self.assertEqual(self.receive(payload), 0)
        self.assertEqual(self.handoffs(), [])


class Replies(unittest.TestCase):
    """R-46: a customer's own message is answered with fixed wording."""

    setUp = Incoming.setUp
    handoffs = Incoming.handoffs

    def real_number(self):
        with self.conn:
            self.conn.execute("UPDATE customers SET phone = '052-999-0001' WHERE phone = ?",
                              ("0" + self.phone[3:5] + "-" + self.phone[5:8] + "-" + self.phone[8:],))
        self.phone = "972529990001"

    def receive(self, replier, *items):
        return webhook.process(self.conn, inbound(*items), "S01", "123456", AS_OF, replier)

    def said(self, network):
        bodies = [json.loads(r.data) for r in network.requests]
        self.assertTrue(all(b["type"] == "text" for b in bodies))
        return [(b["to"], b["text"]["body"]) for b in bodies]

    def actions(self):
        return [tuple(r) for r in self.conn.execute("SELECT action, detail FROM audit_log")]

    def test_a_status_question_is_answered_once(self):
        self.real_number()
        network = Network()
        message = text_message(self.phone, "איפה המשקפיים שלי?")
        self.receive(live_sender(network), message)
        self.receive(live_sender(network), message)
        (to, body), = self.said(network)
        self.assertEqual(to, "+" + self.phone)
        self.assertIn("ההזמנה O-10001: בציפוי.", body)
        self.assertEqual(self.handoffs(), [])
        self.assertEqual(self.actions(), [("reply_sent", "O-10001")])

    def test_a_case_for_staff_gets_the_fixed_text_once(self):
        network = Network()
        for message_id in ("a", "b"):
            self.receive(live_sender(network),
                         text_message("972529999999", "אני לא מרוצה", message_id))
        self.assertEqual(self.said(network), [("+972529999999", orders.REPLIES["complaint"])])
        self.assertEqual(len(self.handoffs()), 1)
        self.assertEqual(self.actions()[-1], ("reply_sent", "complaint"))

    def test_media_is_acknowledged_and_a_reaction_is_not(self):
        network = Network()
        self.receive(live_sender(network),
                     {"from": "972529999999", "id": "a", "type": "reaction"},
                     {"from": "972529999998", "id": "b", "type": "audio"})
        self.assertEqual(self.said(network), [("+972529999998", orders.HANDED_OFF)])
        self.assertEqual(len(self.handoffs()), 2)

    def test_test_mode_answers_the_test_phone_only(self):
        network = Network()
        self.receive(phone_sender(network), text_message(self.phone, "איפה המשקפיים שלי?", "a"))
        self.assertEqual(network.requests, [])
        self.assertEqual(self.handoffs()[0]["reason"], "awaiting_reply")
        self.receive(phone_sender(network), text_message(MINE, "שלום", "b"))
        self.assertEqual([to for to, _ in self.said(network)], [MINE])

    def test_nothing_is_sent_when_off_or_to_a_fictional_number(self):
        network = Network()
        self.receive(None, text_message(self.phone, "איפה המשקפיים שלי?", "a"))
        self.receive(live_sender(network), text_message(self.phone, "מתי המשקפיים יגיעו", "b"))
        self.assertEqual(network.requests, [])
        self.assertEqual({h["reason"] for h in self.handoffs()}, {"awaiting_reply"})

    def test_a_reply_that_fails_goes_to_staff_and_is_not_retried(self):
        self.real_number()
        network = Network(refused_by_meta())
        message = text_message(self.phone, "איפה המשקפיים שלי?")
        self.assertEqual(self.receive(live_sender(network), message), 1)
        self.assertEqual(self.receive(live_sender(network), message), 0)
        self.assertEqual(len(network.requests), 1)
        row, = self.handoffs()
        self.assertEqual((row["reason"], row["store_id"]), ("reply_failed", "S03"))
        self.assertIn("בציפוי", row["summary"])
        self.assertIn(("reply_failed", "HTTP 401, code 190"), self.actions())
        self.assertNotIn("reply_sent", [a for a, _ in self.actions()])

    def test_the_readme_lists_every_text_a_customer_can_get(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for text in [orders.HANDED_OFF, *orders.REPLIES.values()]:
            self.assertIn(f"\n{text}\n", readme)
        for stage in (orders.STAGE_READY, "בציפוי"):
            line = orders._status_line({"order_id": "<מספר>", "stage": stage,
                                        "store_name": "<סניף>", "expected_date": "2027-01-02",
                                        "last_update": "2026-12-29"})
            line = line.replace("2.1.2027", "<מועד>").replace("29.12.2026", "<תאריך הקובץ>")
            self.assertIn(f"\n{line.replace('בציפוי', '<שלב>')}\n", readme)


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class OverHttp(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "app.db"
        conn = db.connect(self.path)
        importer.import_data(conn, ROOT / "data", AS_OF)
        conn.close()

    def app(self, environ, sender=None):
        from app.main import create_app
        return create_app(self.path, {"S01": "111111"}, AS_OF, sender=sender,
                          webhook=whatsapp.load(environ).webhook)

    def call(self, app, method, url, body=b"", headers=()):
        parts = urlsplit(url)
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                 "method": method, "scheme": "http", "path": parts.path,
                 "raw_path": parts.path.encode(), "query_string": parts.query.encode(),
                 "root_path": "", "client": ("127.0.0.1", 1), "server": ("testserver", 80),
                 "headers": [(b"host", b"testserver"),
                             (b"content-length", str(len(body)).encode()), *headers]}
        sent = []

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            sent.append(message)

        asyncio.run(app(scope, receive, send))
        return sent[0]["status"], b"".join(m.get("body", b"") for m in sent[1:])

    def signed(self, body, secret="made-up-secret"):
        digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return [(b"x-hub-signature-256", f"sha256={digest}".encode())]

    def test_there_is_no_webhook_unless_it_is_configured(self):
        app = self.app({})
        for method in ("GET", "POST"):
            self.assertEqual(self.call(app, method, "/webhook/whatsapp")[0], 404)

    def test_verification_returns_the_challenge_for_the_right_token_only(self):
        app = self.app(HOOK)
        url = "/webhook/whatsapp?hub.mode=subscribe&hub.challenge=12345&hub.verify_token="
        self.assertEqual(self.call(app, "GET", url + "made-up-verify"), (200, b"12345"))
        self.assertEqual(self.call(app, "GET", url + "wrong")[0], 403)

    def test_a_signed_message_is_answered_through_the_app(self):
        network = Network()
        app = self.app(HOOK, live_sender(network))
        body = json.dumps(inbound(text_message("972529999999", "שלום"))).encode()
        self.assertEqual(
            self.call(app, "POST", "/webhook/whatsapp", body, self.signed(body))[0], 200)
        self.assertEqual(len(network.requests), 1)

    def test_only_a_correctly_signed_post_is_processed(self):
        app = self.app(HOOK)
        body = json.dumps(inbound(text_message("972529999999", "שלום"))).encode()
        for headers in ([], self.signed(body, "other"), self.signed(body + b" ")):
            self.assertEqual(self.call(app, "POST", "/webhook/whatsapp", body, headers)[0], 403)
        conn = db.connect(self.path)
        self.addCleanup(conn.close)
        count = "SELECT COUNT(*) FROM handoffs"
        self.assertEqual(conn.execute(count).fetchone()[0], 0)
        self.assertEqual(
            self.call(app, "POST", "/webhook/whatsapp", body, self.signed(body))[0], 200)
        self.assertEqual(conn.execute(count).fetchone()[0], 1)
        self.assertEqual(
            self.call(app, "POST", "/webhook/whatsapp", b"{", self.signed(b"{"))[0], 400)


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Startup(unittest.TestCase):
    def run_main(self, text: str, environ=None):
        import contextlib
        from unittest import mock

        from app import main

        with tempfile.TemporaryDirectory() as folder:
            env = Path(folder) / ".env"
            env.write_text(text, encoding="utf-8")
            errors, served = io.StringIO(), mock.Mock()
            with mock.patch.dict("os.environ", environ or {}, clear=True), \
                    mock.patch("uvicorn.run", served), \
                    contextlib.redirect_stderr(errors), \
                    contextlib.redirect_stdout(io.StringIO()):
                code = main.main(["--db", str(Path(folder) / "a.db"), "--data",
                                  str(ROOT / "data"), "--as-of", "2026-12-29",
                                  "--env-file", str(env)])
            return code, errors.getvalue(), served.called

    def test_a_bad_setting_stops_startup(self):
        code, errors, served = self.run_main("WHATSAPP_MODE=test\n")
        self.assertEqual((code, served), (1, False))
        self.assertIn("WHATSAPP_TOKEN", errors)

    def test_a_fallback_store_that_does_not_exist_stops_startup(self):
        code, errors, served = self.run_main(
            "".join(f"{k}={v}\n" for k, v in HOOK.items()).replace("=S01", "=S99"))
        self.assertEqual((code, served), (1, False))
        self.assertIn("WHATSAPP_FALLBACK_STORE", errors)

    def test_real_drafts_are_off_unless_switched_on(self):
        from unittest import mock

        from app import drafting
        for value, calls in ((None, 0), ("", 0), ("0", 0), ("1", 1)):
            with mock.patch.object(drafting, "ClaudeAdapter",
                                   return_value=drafting.FakeAdapter()) as claude:
                code = self.run_main("", {} if value is None
                                     else {"CLEAR_OPTICS_REAL_DRAFTS": value})[0]
            self.assertEqual((code, claude.call_count), (0, calls), value)

    def test_the_env_file_switches_real_drafts_on_and_the_environment_wins(self):
        from unittest import mock

        from app import agent, drafting
        text = ("CLEAR_OPTICS_REAL_DRAFTS=1\nCLEAR_OPTICS_MODEL=claude-from-file\n"
                "ANTHROPIC_API_KEY=made-up-key\n")
        for environ, drafts in (({}, 1), ({"CLEAR_OPTICS_REAL_DRAFTS": "0"}, 0)):
            with mock.patch.object(drafting, "ClaudeAdapter",
                                   return_value=drafting.FakeAdapter()) as claude, \
                    mock.patch.object(agent, "TransferAgent") as chat:
                code = self.run_main(text, environ)[0]
            self.assertEqual((code, claude.call_count), (0, drafts), environ)
            chat.assert_called_once_with("made-up-key", model="claude-from-file")
            if drafts:
                claude.assert_called_once_with(model="claude-from-file", api_key="made-up-key")

    def test_empty_settings_start_the_simulated_app(self):
        self.assertEqual(self.run_main("WHATSAPP_MODE=\nWHATSAPP_TOKEN=\n"), (0, "", True))


if __name__ == "__main__":
    unittest.main()
