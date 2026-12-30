"""Request 3: the transfer agent (R-47 to R-53). Nothing here calls the network."""

import asyncio
import csv
import io
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import db, importer, settings, transfers, voice  # noqa: E402
from evals import run_evals  # noqa: E402

AS_OF = date(2026, 12, 29)
HAS_WEB = all(find_spec(name) for name in ("fastapi", "jinja2", "multipart"))
NOTHING = transfers.Request()


def messages() -> list:
    with (ROOT / "data" / "transfer_messages.csv").open(encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


class Base(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        self.catalog = transfers.Catalog.load(self.conn)

    def read(self, text, previous=NOTHING):
        return transfers.parse_rules(text, previous, self.catalog)[0]

    def wanted(self, text, previous=NOTHING):
        r = self.read(text, previous)
        return r.model, r.color, r.size


class Rules(Base):
    def test_a_full_request(self):
        self.assertEqual(self.wanted("צוקית 102 כסף 54"), ("צוקית 102", "כסף", 54))
        self.assertEqual(self.wanted("את השקוף של דוכיפת 114 ב-56 יש למישהו?"),
                         ("דוכיפת 114", "שקוף", 56))

    def test_missing_details_stay_missing(self):
        self.assertEqual(self.read("צוקית 102 כסף").missing(), ["מידה"])
        self.assertEqual(self.read("צוקית 102 במידה 50").missing(), ["צבע"])
        self.assertEqual(self.read("הדגם הכסף של חצב במידה 50").missing(), ["דגם"])

    def test_two_values_are_a_question_not_a_guess(self):
        request, ambiguous = transfers.parse_rules("צוקית 102 כסף או זהב 54 או 56",
                                                   NOTHING, self.catalog)
        self.assertEqual(ambiguous, {"color", "size"})
        self.assertEqual(request.missing(), ["צבע", "מידה"])

    def test_brand_that_does_not_match_the_number(self):
        self.assertEqual(self.read("חצב 102 כסף 54").model, "")

    def test_a_negated_value_is_not_used(self):
        self.assertEqual(self.wanted("צוקית 102 לא בצבע כסף, זהב 54"),
                         ("צוקית 102", "זהב", 54))

    def test_ages_prices_times_and_phones_are_not_sizes(self):
        for text in ["לקוח בן 52 רוצה צוקית 102 כסף", "צוקית 102 כסף, תוך 50 דקות",
                     "צוקית 102 כסף עד 16:50", "צוקית 102 כסף 052-555-5054"]:
            self.assertEqual(self.read(text).size, 0, text)

    def test_numbers_written_as_words(self):
        for spoken, written in [("מאה ושתיים", "102"), ("מאה ושתים עשרה", "112"),
                                ("מאה ועשר", "110"), ("מאה ועשרים", "120"),
                                ("חמישים וארבע", "54"), ("ארבעים ושמונה", "48"),
                                ("במידה חמישים", "במידה 50"), ("בחמישים ושש", "ב-56"),
                                ("שתים עשרה, חמישים", "12, 50")]:
            self.assertEqual(transfers.numerals(spoken), written, spoken)
        self.assertEqual(self.wanted("צריכים צעוקית מאה ושתיים כסף מידה חמישים וארבע"),
                         ("צוקית 102", "כסף", 54))
        for row in messages():          # written messages are left alone
            self.assertEqual(transfers.numerals(row["text"]), row["text"])

    def test_a_follow_up_adds_or_corrects(self):
        first = self.read("צוקית 102 כסף")
        second = self.read("54", first)
        self.assertEqual((second.model, second.color, second.size), ("צוקית 102", "כסף", 54))
        self.assertEqual(self.wanted("ובזהב?", second), ("צוקית 102", "זהב", 54))
        self.assertEqual(self.read("לא זהב", self.read("ובזהב?", second)).color, "")

    def test_a_new_request_starts_over(self):
        first = self.read("צוקית 102 כסף 54")
        self.assertEqual(self.wanted("צריך גם חצב 118", first), ("חצב 118", "", 0))
        self.assertEqual(self.read("יש לכם נחלית?", first).model, "")

    def test_every_candidate_button_means_exactly_that_frame(self):
        for frame in self.catalog.frames:
            request, _, source = transfers.understand(frame["label"], NOTHING,
                                                      self.catalog)
            found = transfers.result(self.conn, "S01", request, self.catalog)
            self.assertEqual((source, found["frame_id"]), ("label", frame["frame_id"]))

    def test_the_30_sample_messages(self):
        score = run_evals.score_transfers()
        self.assertEqual((score["cases"], score["correct"], score["wrong"]), (30, 30, []))


class Questions(Base):
    PREVIOUS = transfers.Request(color="שחור", size=54, brand="נחלית")

    def reply(self, text, previous=None):
        previous = previous or self.PREVIOUS
        request, ambiguous, source = transfers.understand(text, previous, self.catalog)
        found = transfers.result(self.conn, "S01", request, self.catalog)
        asked = transfers.question(text, self.catalog)
        return request, source, transfers.answer(request, ambiguous, found, asked, self.catalog)

    def test_which_models_lists_them_for_what_is_known(self):
        for text in ("איזו דגמים יש?", "מה הדגמים שיש?", "אילו עוד דגמים יש", "יש דגמים אחרים?"):
            request, source, reply = self.reply(text)
            self.assertEqual((request, source), (self.PREVIOUS, "question"), text)
            self.assertEqual(reply,
                             "דגמים בקטלוג (נחלית, שחור, מידה 54): נחלית 108. איזה דגם?", text)

    def test_with_nothing_known_every_model_is_listed(self):
        _, _, reply = self.reply("איזה דגמים יש?", transfers.Request())
        for model in self.catalog.brand_of:
            self.assertIn(model.split()[1], reply)
        self.assertIn("צוקית 101, 102, 103, 104 · ", reply)

    def test_which_colours_and_sizes(self):
        previous = transfers.Request("צוקית 102", "כסף", 54, "צוקית")
        for text, field, start in (("איזה צבעים יש?", "color", "צבעים בקטלוג (צוקית 102, מידה 54): "),
                                   ("באילו מידות יש?", "size", "מידות בקטלוג (צוקית 102, כסף): ")):
            request, _, reply = self.reply(text, previous)
            self.assertFalse(getattr(request, field))
            self.assertTrue(reply.startswith(start), reply)

    def test_a_request_is_not_taken_for_a_question(self):
        for text in [*transfers.SAMPLES, "צוקית 102, איזה דגם זה?", "מה עם מידה 54?"]:
            self.assertEqual(transfers.question(text, self.catalog), "", text)
        for row in messages():
            self.assertEqual(transfers.question(row["text"], self.catalog), "", row["text"])

    def test_a_message_with_nothing_new_says_so_and_names_the_brand_as_a_brand(self):
        found = transfers.result(self.conn, "S01", self.PREVIOUS, self.catalog)
        reply = transfers.answer(self.PREVIOUS, set(), found, nothing_new=True)
        self.assertEqual(reply, "לא זיהיתי בהודעה פרט חדש. הבנתי: מותג נחלית, שחור, מידה 54."
                                " חסר: דגם. מה?")


class Privacy(Base):
    def test_phones_dates_values_and_names_are_removed(self):
        text = ("[29/12/2026, 10:15] דנה לוי: שלום, מאיה צריכה צוקית 102 כסף 54, "
                "טלפון 052-555-1234 או +972 52 555 1234, נולדה 3.4.1990, מספר -2.25 ו +3, a@b.co")
        clean = transfers.scrub(text, transfers.customer_names(self.conn, self.catalog))
        for secret in ["דנה", "לוי", "מאיה", "052", "1234", "972", "1990", "2.25", "+3", "@",
                       "10:15"]:
            self.assertNotIn(secret, clean)
        for kept in ["צוקית 102", "כסף", "54"]:
            self.assertIn(kept, clean)

    def test_spoken_phone_numbers_and_values_are_removed(self):
        spoken = ("צוקית מאה ושתיים, טלפון אפס חמש שתיים חמש חמש חמש אחת שתיים שלוש ארבע, "
                  "מרשם מינוס שתיים וחצי")
        self.assertEqual(transfers.scrub(transfers.numerals(spoken)), "צוקית 102, טלפון , מרשם")

    def test_more_ways_speech_is_written_are_removed(self):
        for said, left in [
                ("טלפון 050, 123, 4567", "טלפון"),
                ("טלפון אפס חמישים, חמש מאות ארבעים ושלוש, עשרים ואחת", "טלפון"),
                ("תעודת זהות שלוש אחת שתיים ארבע חמש שש שבע שמונה תשע", "תעודת זהות"),
                ("מינוס חצי בשתי העיניים", "בשתי העיניים"),
                ("שתיים וחצי בשתי העיניים", "בשתי העיניים"),
                ("צילינדר אפס שבעים וחמש, ציר מאה ושמונים", ","),
                ("ספרה שלוש בעין ימין", "בעין ימין"),
                ("נולד בחמישה במרץ 1980", "נולד"),
                ("נולדה בחמישי במרץ", "נולדה")]:
            self.assertEqual(transfers.scrub(transfers.numerals(said)), left, said)

    def test_frames_and_sizes_are_never_removed(self):
        labels = [frame["label"] for frame in self.catalog.frames]
        for text in labels + ["דוכיפת 113, 54, ויש גם 110 ו-52", "חסרות לנו 2 מסגרות של 102"]:
            self.assertEqual(transfers.scrub(text), text)

    def test_nothing_needed_is_lost_from_the_sample_messages(self):
        names = transfers.customer_names(self.conn, self.catalog)
        for row in messages():
            self.assertEqual(self.read(transfers.scrub(row["text"], names)),
                             self.read(row["text"]), row["text"])


class Stock(Base):
    FRAME = "F001"

    def setUp(self):
        super().setUp()
        with self.conn:
            self.conn.execute("UPDATE inventory SET quantity = 2 WHERE frame_id = ?", (self.FRAME,))

    def qty(self, store="S03"):
        return transfers.available(self.conn, self.FRAME, store)

    def open(self, to="S01", frm="S03"):
        transfers.create(self.conn, "test", to, self.FRAME, frm)
        return self.conn.execute("SELECT MAX(transfer_id) FROM transfers").fetchone()[0]

    def test_nearest_first_without_the_asking_store(self):
        stores = [b["store_id"] for b in transfers.branches(self.conn, self.FRAME, "S02")]
        self.assertEqual(stores, ["S03", "S04", "S01", "S05"])   # 30, 43, 65, 140 km

    def test_open_and_confirmed_tasks_come_off_stock(self):
        first = self.open()
        self.assertEqual(self.qty(), 1)
        self.open(to="S02")
        self.assertEqual(self.qty(), 0)
        with self.assertRaises(transfers.TransferError):
            self.open(to="S04")
        self.assertTrue(transfers.decide(self.conn, "test", "S03", first, "confirmed"))
        self.assertEqual(self.qty(), 0)

    def test_the_same_press_twice_opens_one_task(self):
        self.assertEqual(self.open(), self.open())
        self.assertEqual(self.qty(), 1)

    def test_own_store_and_unknown_frame_are_refused(self):
        for frame, source in [(self.FRAME, "S01"), ("F999", "S03")]:
            with self.assertRaises(transfers.TransferError):
                transfers.create(self.conn, "test", "S01", frame, source)

    def test_only_the_sending_store_decides_and_only_once(self):
        task = self.open()
        for store in ["S01", "S02"]:
            self.assertFalse(transfers.decide(self.conn, "test", store, task, "confirmed"))
        self.assertTrue(transfers.decide(self.conn, "test", "S03", task, "confirmed"))
        self.assertFalse(transfers.decide(self.conn, "test", "S03", task, "not_found"))

    def test_not_on_the_shelf_offers_the_next_branch_once(self):
        task = self.open()
        transfers.decide(self.conn, "test", "S03", task, "not_found")
        self.assertEqual(self.qty(), 0)
        offered = transfers.tasks(self.conn, "S01")[1][0]["next_store"]
        self.assertEqual(offered["store_id"], "S02")        # 65 km; S03 is out
        self.open(frm="S02")
        newest, older = transfers.tasks(self.conn, "S01")[1]
        self.assertEqual((newest["status"], older["next_store"]), ("waiting", None))

    def test_a_reimport_keeps_tasks_and_deductions(self):
        task = self.open()
        transfers.decide(self.conn, "test", "S03", task, "confirmed")
        before = self.conn.execute("SELECT quantity FROM inventory WHERE frame_id = ?"
                                   " AND store_id = 'S03'", (self.FRAME,)).fetchone()[0]
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        self.assertEqual(len(transfers.tasks(self.conn, "S03")[0]), 1)
        listed = self.conn.execute("SELECT quantity FROM inventory WHERE frame_id = ?"
                                   " AND store_id = 'S03'", (self.FRAME,)).fetchone()[0]
        self.assertEqual((before, self.qty()), (2, max(0, listed - 1)))

    def test_a_newer_stock_file_already_counts_decided_tasks(self):
        task = self.open()
        transfers.decide(self.conn, "test", "S03", task, "confirmed")
        later = (datetime.now() + timedelta(minutes=1)).isoformat()
        with self.conn:
            self.conn.execute("UPDATE inventory SET stock_time = ?", (later,))
        self.assertEqual(self.qty(), 2)

    def test_share_link_has_no_number_and_the_log_has_no_message(self):
        self.open()
        task = transfers.tasks(self.conn, "S01")[1][0]
        self.assertTrue(task["share_url"].startswith("https://wa.me/?text="))
        self.assertIn("סניף תל אביב", unquote(task["share_url"]))
        row = self.conn.execute("SELECT * FROM audit_log ORDER BY entry_id DESC").fetchone()
        self.assertEqual((row["action"], row["detail"]), ("transfer_opened", "F001 S03>S01"))


class Loading(Base):
    def test_bad_stock_rows_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            for name in (ROOT / "data").glob("*.csv"):
                (data / name.name).write_bytes(name.read_bytes())
            with (data / "inventory.csv").open("a", encoding="utf-8") as handle:
                handle.write("F999,S01,1\nF001,S09,1\nF001,S01,-1\nF001,S01,7\n")
            results = importer.import_data(self.conn, data, AS_OF)
        self.assertEqual((results["inventory.csv"].loaded, len(results["inventory.csv"].rejected)),
                         (600, 4))

    def test_a_database_from_an_earlier_version_gets_stock(self):
        with self.conn:
            self.conn.execute("DELETE FROM inventory")
        self.assertEqual(importer.fill_inventory(self.conn, ROOT / "data"), 600)
        self.assertEqual(importer.fill_inventory(self.conn, ROOT / "data"), 0)


class Voice(unittest.TestCase):
    @unittest.skipIf(find_spec("faster_whisper"), "faster-whisper is installed here")
    def test_without_the_package_voice_is_off(self):
        self.assertIsNone(voice.WhisperVoice.load("small", ROOT / "var" / "models"))

    def test_hebrew_is_requested_and_segments_are_joined(self):
        seen = {}

        def transcribe(audio, **kwargs):
            seen.update(kwargs, data=audio.read())
            return iter([SimpleNamespace(text=" צוקית 102 "), SimpleNamespace(text="כסף")]), None

        whisper = voice.WhisperVoice("unused")
        whisper._model = SimpleNamespace(transcribe=transcribe)
        self.assertEqual(whisper.transcribe(b"x"), "צוקית 102 כסף")
        self.assertEqual((seen["language"], seen["data"]), ("he", b"x"))

    def test_settings_take_only_their_own_names_and_the_environment_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text('ANTHROPIC_API_KEY="from file"\nWHISPER_MODEL=tiny\nOTHER=1\n')
            found = settings.read(env, {"WHISPER_MODEL": "base"}, ("ANTHROPIC_", "WHISPER_"))
        self.assertEqual(found, {"ANTHROPIC_API_KEY": "from file", "WHISPER_MODEL": "base"})


class FakeVoice:
    def __init__(self):
        self.heard, self.text = [], "צוקית 102 כסף 54"

    def transcribe(self, audio):
        self.heard.append(audio)
        if self.text is None:
            raise voice.VoiceFailed("broken")
        return self.text


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Web(unittest.TestCase):
    def setUp(self):
        from app import main
        from test_web import CODES, Browser

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "web.db"
        conn = db.connect(self.path)
        importer.import_data(conn, ROOT / "data", AS_OF)
        with conn:                      # the sample frame: in every other store
            conn.execute("UPDATE inventory SET quantity = 2")
        self.frame = conn.execute("SELECT frame_id FROM frames WHERE model = 'צוקית 102'"
                                  " AND color = 'כסף' AND size = 54").fetchone()
        conn.close()
        self.voice = FakeVoice()
        self.app = main.create_app(self.path, CODES, AS_OF, voice=self.voice)
        self.stores = {}
        for store in CODES:
            browser = Browser(self.app)
            browser.post("/login", store_id=store, code=CODES[store])
            self.stores[store] = browser
        self.a, self.b = self.stores["S01"], self.stores["S02"]

    def page(self, browser):
        status, _, html = browser.get("/transfers")
        self.assertEqual(status, 200)
        return html

    def csrf(self, browser):
        return self.page(browser).split('name="csrf" value="')[1].split('"')[0]

    def test_a_question_and_an_empty_follow_up_are_answered_on_the_page(self):
        csrf = self.csrf(self.a)
        for text in ("יש לנו לקוחה שרוצה נחלית שחור 54", "איזה דגמים יש?", "תודה"):
            self.assertEqual(self.a.post("/transfers", csrf=csrf, message=text)[0], 303)
        page = self.page(self.a)
        self.assertIn("דגמים בקטלוג (נחלית, שחור, מידה 54): נחלית 108. איזה דגם?", page)
        self.assertIn("לא זיהיתי בהודעה פרט חדש. הבנתי: מותג נחלית", page)
        self.assertEqual(page.count("לא זיהיתי בהודעה פרט חדש"), 1)

    def upload(self, browser, data, csrf=None, declared=None):
        csrf = csrf or self.csrf(browser)
        mark = b"--XX"
        body = (mark + b'\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n' + csrf.encode()
                + b"\r\n" + mark + b'\r\nContent-Disposition: form-data; name="audio";'
                b' filename="a.ogg"\r\nContent-Type: audio/ogg\r\n\r\n' + data + b"\r\n"
                + mark + b"--\r\n")
        cookie = "; ".join(f"{k}={v}" for k, v in browser.cookies.items())
        headers = [(b"host", b"testserver"), (b"cookie", cookie.encode()),
                   (b"content-type", b"multipart/form-data; boundary=XX"),
                   (b"content-length", str(declared or len(body)).encode())]
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                 "method": "POST", "scheme": "http", "path": "/transfers/voice",
                 "raw_path": b"/transfers/voice", "query_string": b"", "root_path": "",
                 "headers": headers, "client": ("127.0.0.1", 1), "server": ("testserver", 80)}
        incoming = [{"type": "http.request", "body": body, "more_body": False}]
        sent = []

        async def receive():
            if incoming:
                return incoming.pop(0)
            await asyncio.sleep(3600)

        async def send(message):
            sent.append(message)

        asyncio.run(self.app(scope, receive, send))
        return sent[0]["status"], dict(sent[0]["headers"])

    def test_sign_in_and_csrf_are_required(self):
        from test_web import Browser
        stranger = Browser(self.app)
        self.assertEqual(stranger.get("/transfers")[0], 303)
        for url in ["/transfers", "/transfers/reset", "/transfers/create",
                    "/transfers/1/confirm"]:
            self.assertEqual(stranger.post(url, csrf="x")[0], 303, url)
            self.assertEqual(self.a.post(url, csrf="x")[0], 403, url)
        self.assertEqual(self.upload(self.a, b"x", csrf="x")[0], 403)
        self.assertEqual(self.voice.heard, [])

    def test_from_a_message_to_a_confirmed_task(self):
        a, b = self.csrf(self.a), self.csrf(self.b)
        self.a.post("/transfers", csrf=a, message="צוקית 102 כסף")
        self.assertIn("חסר: מידה", self.page(self.a))
        self.a.post("/transfers", csrf=a, message="54")
        self.assertIn('action="/transfers/create', self.page(self.a))
        status, headers, _ = self.a.post("/transfers/create", csrf=a,
                                         frame_id=self.frame["frame_id"], from_store="S02")
        self.assertEqual((status, headers["location"]), (303, "/transfers#outgoing"))
        self.assertIn("פתחתי בקשה", self.page(self.a))
        task = self.page(self.b).split('action="/transfers/')[1:]
        url = "/transfers/1/confirm"
        self.assertIn(url, self.page(self.b))
        self.assertTrue(task)
        self.assertEqual(self.a.post(url, csrf=a)[0], 404)      # the asking store
        self.assertEqual(self.b.post(url, csrf=b)[0], 303)
        self.assertIn(transfers.STATUS_LABELS["confirmed"], self.page(self.a))
        for path in ["/transfers/1/missing", "/transfers/1/other"]:
            self.assertEqual(self.b.post(path, csrf=b)[0], 404)
        status, _, log = self.a.get("/log")
        self.assertIn("נפתחה בקשת העברה", log)
        self.assertNotIn("צוקית 102 כסף", log)

    def test_reset_clears_the_chat_and_chats_are_private(self):
        a = self.csrf(self.a)
        self.a.post("/transfers", csrf=a, message="צוקית 101 זהב")
        self.assertIn("צוקית 101 זהב", self.page(self.a))
        self.assertNotIn("צוקית 101 זהב</p>", self.page(self.b))
        self.a.post("/transfers/reset", csrf=a)
        self.assertNotIn("צוקית 101 זהב</p>", self.page(self.a))

    def test_text_is_shown_as_text(self):
        self.a.post("/transfers", csrf=self.csrf(self.a), message="<script>x</script>")
        self.assertNotIn("<script>", self.page(self.a))

    def test_a_voice_note_fills_the_box_once_and_is_not_processed(self):
        status, _ = self.upload(self.a, b"OggS-sound")
        self.assertEqual((status, self.voice.heard), (303, [b"OggS-sound"]))
        html = self.page(self.a)
        self.assertIn(">צוקית 102 כסף 54</textarea>", html)
        self.assertNotIn("מצאתי", html)
        self.assertNotIn(">צוקית 102 כסף 54</textarea>", self.page(self.a))

    def test_a_long_voice_note_is_cut_and_the_employee_is_told(self):
        from app import main
        self.voice.text = "א" * transfers.MAX_MESSAGE
        self.upload(self.a, b"x")
        self.assertNotIn(main.VOICE_CUT, self.page(self.a))
        self.voice.text = "א" * (transfers.MAX_MESSAGE + 1)
        self.upload(self.a, b"x")
        html = self.page(self.a)
        self.assertIn(main.VOICE_CUT, html)
        self.assertIn(">" + "א" * transfers.MAX_MESSAGE + "</textarea>", html)

    def test_voice_problems(self):
        self.voice.text = None
        self.upload(self.a, b"x")
        self.assertIn("התמלול נכשל", self.page(self.a))
        status, headers = self.upload(self.a, b"x", declared=voice.MAX_AUDIO + 20_000)
        self.assertEqual(status, 413)
        self.assertIn(b"content-security-policy", headers)
        self.voice.heard.clear()
        self.upload(self.a, b"x" * (voice.MAX_AUDIO + 1))
        self.assertEqual(self.voice.heard, [])


if __name__ == "__main__":
    unittest.main()
