"""The free-text transfer agent (R-47, R-48). Claude is replaced: no network."""

import json
import sys
import tempfile
import unittest
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import agent, db, importer, transfers  # noqa: E402

AS_OF = date(2026, 12, 29)
HAS_WEB = all(find_spec(name) for name in ("fastapi", "jinja2", "multipart"))


def thinking():
    return SimpleNamespace(type="thinking")


def says(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop,
                           content=[thinking(), SimpleNamespace(type="text", text=text)])


def uses(*calls):
    return SimpleNamespace(stop_reason="tool_use", content=[thinking(), *(
        SimpleNamespace(type="tool_use", id=f"t{i}", name=name, input=given)
        for i, (name, given) in enumerate(calls))])


class FakeClient:
    """Stands in for anthropic.Anthropic. A reply may be a function of the request."""

    def __init__(self, *replies):
        self.requests, self.replies = [], list(replies)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.requests.append(request)
        answer = self.replies.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer(request) if callable(answer) else answer


def results(request):
    """The tool results in the last message of a request, decoded where they are JSON."""
    return [(r.get("is_error", False),
             r["content"] if r.get("is_error") else json.loads(r["content"]))
            for r in request["messages"][-1]["content"]]


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        self.catalog = transfers.Catalog.load(self.conn)
        self.frame = self.catalog.by_label["צוקית 102, כסף, מידה 54"]["frame_id"]

    def ask(self, message, *replies, chat=(), store="S01"):
        self.client = FakeClient(*replies)
        helper = agent.TransferAgent(client=self.client)
        return helper.reply(self.conn, store, list(chat), message, self.catalog)


class Conversation(Base):
    def test_free_text_is_answered_after_looking_things_up(self):
        turn = self.ask(
            "יש משהו כסוף ועדין לאבא שלה?",
            uses(("find_frames", {"brand": "צוקית", "model": "צוקית 102", "color": "כסף",
                                  "size": None})),
            uses(("check_stock", {"frame_id": self.frame}),
                 ("show_frames", {"frame_ids": [self.frame]})),
            says("יש **צוקית 102** בכסף. בחרו סניף."))
        self.assertEqual((turn.text, turn.shown), ("יש צוקית 102 בכסף. בחרו סניף.", [self.frame]))
        (error, found), = results(self.client.requests[1])
        self.assertFalse(error)
        self.assertIn(self.frame, [f["frame_id"] for f in found["frames"]])
        stock, shown = results(self.client.requests[2])
        self.assertEqual([b["qty"] for b in stock[1]["other_branches"]],
                         [b["qty"] for b in transfers.branches(self.conn, self.frame, "S01")])
        self.assertEqual(shown[1], {"shown": ["צוקית 102, כסף, מידה 54"]})

    def test_the_turn_with_tool_calls_goes_back_unchanged(self):
        first = uses(("my_transfers", {}))
        self.ask("מה קורה עם הבקשות?", first, says("אין בקשות."))
        sent = self.client.requests[1]["messages"]
        self.assertIs(sent[-2]["content"], first.content)
        self.assertEqual(sent[-1]["content"][0]["tool_use_id"], "t0")
        self.assertEqual(len(self.client.requests[0]["messages"]), 1)

    def test_the_request_names_the_store_and_offers_only_reading_tools(self):
        self.ask("שלום", says("שלום, מה מחפשים?"))
        request = self.client.requests[0]
        self.assertEqual(request["model"], "claude-sonnet-5-6")
        self.assertIn("סניף חיפה", request["system"])
        self.assertEqual([t["name"] for t in request["tools"]],
                         ["find_frames", "check_stock", "my_transfers", "show_frames"])
        self.assertTrue(all(t["strict"] for t in request["tools"]))

    def test_a_follow_up_sends_the_talk_so_far(self):
        chat = [{"who": "agent", "text": "תמלול לא זמין"},
                {"who": "me", "text": "צוקית 102 כסף"},
                {"who": "agent", "text": "איזו מידה?"}]
        self.ask("הגדולה", says("מידה 54?"), chat=chat)
        self.assertEqual([(m["role"], m["content"]) for m in self.client.requests[0]["messages"]],
                         [("user", "צוקית 102 כסף"), ("assistant", "איזו מידה?"),
                          ("user", "הגדולה")])

    def test_names_phones_and_values_are_not_sent(self):
        secret = "מאיה צריכה צוקית 102, טלפון 052-555-1234, מספר -2.25"
        self.ask(secret, says("איזה צבע?"), chat=[{"who": "me", "text": secret},
                                                  {"who": "agent", "text": "איזה צבע?"}])
        sent = json.dumps(self.client.requests[0]["messages"], ensure_ascii=False)
        for value in ("מאיה", "052", "1234", "2.25"):
            self.assertNotIn(value, sent)
        self.assertIn("צוקית 102", sent)

    def test_no_customer_appears_in_any_tool_result(self):
        transfers.create(self.conn, "test", "S01", self.frame,
                         transfers.branches(self.conn, self.frame, "S01")[0]["store_id"])
        lookups = agent._Lookups(self.conn, "S01", self.catalog)
        everything = json.dumps([
            lookups.run("find_frames", dict.fromkeys(("brand", "model", "color", "size"))),
            lookups.run("check_stock", {"frame_id": self.frame}),
            lookups.run("my_transfers", {})], ensure_ascii=False)
        for row in self.conn.execute("SELECT first_name, last_name, phone FROM customers"):
            self.assertNotIn(f"{row['first_name']} {row['last_name']}", everything)
            self.assertNotIn(row["phone"], everything)

    def test_a_wide_search_is_summarised(self):
        found = agent._Lookups(self.conn, "S01", self.catalog).find({})
        self.assertEqual((found["count"], found["too_many_to_list"], len(found["models"])),
                         (120, True, 20))

    def test_bad_tool_input_is_reported_back_and_shows_nothing(self):
        turn = self.ask(
            "תראו לי",
            uses(("show_frames", {"frame_ids": ["F-none"]}), ("check_stock", {"frame_id": 5}),
                 ("open_transfer", {})),
            says("לא מצאתי."))
        self.assertEqual(turn.shown, [])
        self.assertEqual([error for error, _ in results(self.client.requests[1])], [True] * 3)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM transfers").fetchone()[0], 0)


class Failures(Base):
    def test_anything_but_an_answer_is_a_failure(self):
        for bad in (says("", "end_turn"), says("x", "refusal"), says("x", "max_tokens"),
                    OSError("network"), uses(("my_transfers", {}))):
            replies = [bad] * agent.MAX_STEPS
            with self.assertRaises(agent.AgentFailed, msg=str(bad)):
                self.ask("צוקית", *replies)

    def test_daily_limit(self):
        client = FakeClient(says("כן"))
        helper = agent.TransferAgent(client=client)
        helper._day, helper._calls = date.today(), agent.DAILY_CALL_LIMIT
        with self.assertRaises(agent.AgentFailed):
            helper.reply(self.conn, "S01", [], "צוקית", self.catalog)
        self.assertEqual(client.requests, [])

    def test_what_the_shown_frames_share_is_kept_for_the_rules(self):
        ids = [f["frame_id"] for f in self.catalog.frames if f["model"] == "צוקית 102"][:3]
        self.assertEqual(agent.known_about(ids, self.catalog).model, "צוקית 102")
        self.assertEqual(agent.known_about([], self.catalog), transfers.Request())


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Page(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "app.db"
        conn = db.connect(self.path)
        importer.import_data(conn, ROOT / "data", AS_OF)
        with conn:
            conn.execute("UPDATE inventory SET quantity = 2")
        self.catalog = transfers.Catalog.load(conn)
        self.frame = self.catalog.by_label["צוקית 102, כסף, מידה 54"]["frame_id"]
        conn.close()

    def browser(self, *replies):
        from app import main
        from test_web import Browser

        self.client = FakeClient(*replies)
        app = main.create_app(self.path, {"S01": "111111"}, AS_OF,
                              claude=agent.TransferAgent(client=self.client))
        browser = Browser(app)
        browser.post("/login", store_id="S01", code="111111")
        self.csrf = browser.get("/transfers")[2].split('name="csrf" value="')[1].split('"')[0]
        return browser

    def say(self, browser, text):
        self.assertEqual(browser.post("/transfers", csrf=self.csrf, message=text)[0], 303)
        return browser.get("/transfers")[2]

    def test_the_answer_and_the_buttons_it_chose_are_on_the_page(self):
        browser = self.browser(uses(("show_frames", {"frame_ids": [self.frame]})),
                               says("מצאתי את מה שחיפשתם."), says("בשמחה."))
        page = self.say(browser, "משהו כסוף לאבא שלה")
        self.assertIn("מצאתי את מה שחיפשתם.", page)
        self.assertIn('action="/transfers/create#outgoing"', page)
        self.assertNotIn('action="/transfers/create#outgoing"', self.say(browser, "תודה"))

    def test_a_frame_button_is_handled_without_claude(self):
        browser = self.browser()
        page = self.say(browser, "צוקית 102, כסף, מידה 54")
        self.assertIn('action="/transfers/create#outgoing"', page)
        self.assertEqual(self.client.requests, [])

    def test_when_claude_fails_the_rules_answer(self):
        page = self.say(self.browser(OSError("down")), "צוקית 102 כסף 54")
        self.assertIn("מצאתי: צוקית 102, כסף, מידה 54.", page)
        self.assertIn("Claude לא היה זמין", page)


if __name__ == "__main__":
    unittest.main()
