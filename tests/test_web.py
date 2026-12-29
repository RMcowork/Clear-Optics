"""Subtask 5: the pages over HTTP. Calls the app directly, so no server or port."""

import asyncio
import re
import sys
import tempfile
import unittest
from datetime import date
from http.cookies import SimpleCookie
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

HAS_WEB = all(find_spec(name) for name in ("fastapi", "jinja2", "multipart"))
AS_OF = date(2026, 12, 29)
CODES = {"S01": "111111", "S02": "222222"}     # made up for these tests only


class Browser:
    """A tiny cookie-keeping client that speaks ASGI to the app."""

    def __init__(self, app):
        self.app, self.cookies = app, {}

    def request(self, method, url, form=None):
        parts = urlsplit(url)
        body = urlencode(form or {}).encode()
        headers = [(b"host", b"testserver"),
                   (b"content-type", b"application/x-www-form-urlencoded"),
                   (b"content-length", str(len(body)).encode())]
        if self.cookies:
            cookie = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            headers.append((b"cookie", cookie.encode()))
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
                 "method": method, "scheme": "http", "path": unquote(parts.path),
                 "raw_path": parts.path.encode(), "query_string": parts.query.encode(),
                 "root_path": "", "headers": headers, "client": ("127.0.0.1", 1),
                 "server": ("testserver", 80)}
        messages = [{"type": "http.request", "body": body, "more_body": False}]
        sent = []

        async def receive():
            if messages:
                return messages.pop(0)
            await asyncio.sleep(3600)

        async def send(message):
            sent.append(message)

        asyncio.run(self.app(scope, receive, send))
        status = sent[0]["status"]
        response_headers = {}
        for key, value in sent[0]["headers"]:
            if key == b"set-cookie":
                jar = SimpleCookie(value.decode())
                for name, morsel in jar.items():
                    self.cookies[name] = morsel.value
                response_headers["set-cookie"] = value.decode()
            else:
                response_headers[key.decode()] = value.decode()
        text = b"".join(m.get("body", b"") for m in sent[1:]).decode("utf-8")
        return status, response_headers, text

    def get(self, url):
        return self.request("GET", url)

    def post(self, url, **form):
        return self.request("POST", url, form)


class Colors(unittest.TestCase):
    def test_text_colors_are_readable(self):
        css = (ROOT / "app/web/static/style.css").read_text(encoding="utf-8")
        colors = dict(re.findall(r"--([\w-]+): (#[0-9a-f]+);", css))

        def luminance(value):
            digits = value[1:] if len(value) == 7 else "".join(c * 2 for c in value[1:])
            channels = [int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                       for c in channels]
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        pairs = [(text, back) for text in ("ink", "soft", "brand", "navy")
                 for back in ("page", "card")]
        pairs += [("ink", "lens"), ("ink", "ok"), ("ink", "warn"), ("bad-ink", "bad"),
                  ("on-navy", "navy"), ("on-navy-soft", "navy"), ("card", "brand"),
                  ("card", "bad-ink"), ("bad-ink", "card")]
        for text, back in pairs:
            low, high = sorted((luminance(colors[text]), luminance(colors[back])))
            self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5, f"{text} on {back}")


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Web(unittest.TestCase):
    def test_whatsapp_test_mode_says_so_and_sends_on_approval_only(self):
        from app import main

        sent = []

        class Phone:
            send = staticmethod(sent.append)

        self.browser = Browser(main.create_app(self.path, CODES, AS_OF, sender=Phone()))
        self.login()
        page = self.browser.get("/")[2]
        self.assertIn("מצב בדיקה", page)
        self.assertNotIn("שום הודעה לא נשלחת באמת", page)
        self.assertEqual(sent, [])
        item = re.search(r'action="/items/(\d+)/approve">.*?name="csrf" value="([^"]+)".*?'
                         r'name="seen" value="(\w+)"', page, re.S)
        headers = self.browser.post(f"/items/{item[1]}/approve", csrf=item[2], seen=item[3])[1]
        self.assertIn("done=sent_test", headers["location"])
        self.assertEqual(len(sent), 1)

    def test_live_mode_cannot_be_mistaken_for_the_demo(self):
        from app import db, main

        sent = []

        class Meta:
            mode = "live"
            send = staticmethod(lambda phone, variant, params: sent.append(phone))

        conn = db.connect(self.path)        # sample numbers are blocked in live mode
        with conn:
            conn.execute("UPDATE customers SET phone = replace(phone, '050-000', '050-999')")
        conn.close()
        self.browser = Browser(main.create_app(self.path, CODES, AS_OF, sender=Meta()))
        self.login()
        page = self.browser.get("/")[2]
        for warning in ("זו לא הדגמה", "שליחה אמיתית ללקוחות", "אישור ושליחה ללקוח"):
            self.assertIn(warning, page)
        item, csrf, seen = self.first_form()
        headers = self.browser.post(f"/items/{item}/approve", csrf=csrf, seen=seen)[1]
        self.assertIn("done=sent_live", headers["location"])
        self.assertEqual(len(sent), 1)
        for url in ("/?done=sent_live", "/chat", "/handoffs", "/log"):
            html = self.browser.get(url)[2]
            for claim in ("שום הודעה לא נשלחת באמת", "הדמיה", "לא אושרו ב-Meta"):
                self.assertNotIn(claim, html, url)

    def test_handled_cards_fold_the_message_and_the_header_counts_progress(self):
        self.login()
        total = len(re.findall(r"<h3 ", self.page()))
        item, csrf, _ = self.first_form()
        self.browser.post(f"/items/{item}/skip", csrf=csrf)
        html = self.page()
        self.assertIn(f"נשארו <strong>{total - 1}</strong> מתוך {total}", html)
        self.assertIn(f'<progress max="{total}" value="1"', html)
        card = re.search(rf'id="item-{item}">(.*?)</article>', html, re.S)[1]
        self.assertIn("<summary>ההודעה</summary>", card)
        self.assertIn("הסכמה לדיוור", card)          # R-25: on every row, handled or not

    def test_list_is_grouped_by_category_lenses_first(self):
        self.login()
        page = self.browser.get("/")[2]
        parts = re.split(r'<h2 class="group">(.*?) <span>\((\d+)\)</span></h2>', page)
        groups = list(zip(parts[1::3], parts[2::3], parts[3::3]))
        self.assertEqual([title for title, _, _ in groups], ["עדשות מגע", "בדיקת ראייה"])
        for title, count, body in groups:
            self.assertEqual(len(re.findall(r"<h3 ", body)), int(count), title)

    def test_login_page_names_the_business_and_each_branch(self):
        page = Browser(self.app).get("/login")[2]
        self.assertIn("<h1>אופטיקה צלול</h1>", page)
        for city in ("חיפה", "נתניה", "תל אביב", "ראשון לציון", "באר שבע"):
            self.assertIn(f">אופטיקה צלול, סניף {city}</option>", page)

    # Request 2: the simulated chat and the list of cases passed to staff.

    def chat_form(self, browser=None):
        """The CSRF token and the sample phones the chat page offers."""
        html = (browser or self.browser).get("/chat")[2]
        csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
        return csrf, re.findall(r'type="radio" name="phone" value="([^"]+)"', html)

    def test_chat_and_handoffs_need_a_login(self):
        for url in ("/chat", "/handoffs"):
            status, headers, html = self.browser.get(url)
            self.assertEqual((status, headers["location"], html), (303, "/login", ""))
        for url in ("/chat", "/handoffs/1/done"):
            status, headers, _ = self.browser.post(url, csrf="x", phone="y", text="z")
            self.assertEqual((status, headers["location"]), (303, "/login"))

    def test_every_screen_links_to_the_four_screens_and_marks_itself(self):
        self.login()
        for url in ("/", "/chat", "/transfers", "/handoffs"):
            html = self.browser.get(url)[2]
            for target in ("/", "/chat", "/transfers", "/handoffs"):
                self.assertIn(f'<a href="{target}"', html)
            self.assertEqual(re.findall(r'<a href="([^"]+)" aria-current="page"', html), [url])

    def test_chat_offers_samples_and_answers_one_tap(self):
        self.login()
        csrf, phones = self.chat_form()
        self.assertTrue(phones)
        html = self.browser.get("/chat")[2]
        self.assertIn("מהמסך הזה לא נשלחת שום הודעה", html)
        # A one-tap button adds a second "text" after the empty text box; it must win.
        status, _, html = self.browser.request("POST", "/chat", [
            ("csrf", csrf), ("phone", phones[-1]), ("text", ""), ("text", "אני לא מרוצה מהשירות")])
        self.assertEqual(status, 200)
        self.assertIn('class="bubble asked detail">אני לא מרוצה מהשירות</p>', html)
        self.assertIn("הפנייה הועברה לצוות", html)
        self.assertIn(f'value="{phones[-1]}" required checked', html)

    def test_customer_text_is_escaped_in_chat_and_handoffs(self):
        self.login()
        csrf, phones = self.chat_form()
        for html in (self.browser.post("/chat", csrf=csrf, phone=phones[0],
                                       text="<script>alert(1)</script>")[2],
                     self.browser.get("/handoffs")[2]):
            self.assertNotIn("<script>alert", html)
            self.assertIn("&lt;script&gt;alert(1)", html)

    def test_handled_button_is_for_the_own_store_only(self):
        self.login()
        csrf, phones = self.chat_form()
        self.browser.post("/chat", csrf=csrf, phone=phones[0], text="אני לא מרוצה מהשירות")
        html = self.browser.get("/handoffs")[2]
        action = re.search(r'action="(/handoffs/\d+/done)"', html).group(1)

        other = Browser(self.app)
        other.post("/login", store_id="S02", code=CODES["S02"])
        other_csrf, _ = self.chat_form(other)
        self.assertNotIn(action, other.get("/handoffs")[2])
        self.assertEqual(other.post(action, csrf=other_csrf)[0], 404)
        self.assertEqual(self.browser.post(action, csrf="forged")[0], 403)
        self.assertIn(action, self.browser.get("/handoffs")[2])

        status, headers, _ = self.browser.post(action, csrf=csrf)
        self.assertEqual((status, headers["location"]), (303, "/handoffs"))
        html = self.browser.get("/handoffs")[2]
        self.assertNotIn(action, html)
        self.assertIn("✓ טופל", html)

    # Request 3: the transfer chat and its tasks.

    def all_stocked(self):
        """Every sample frame is in every branch, so a task can always be opened."""
        from app import db

        conn = db.connect(self.path)
        with conn:
            conn.execute("UPDATE inventory SET quantity = 2")
        conn.close()

    def test_transfer_page_says_what_it_is_and_whether_voice_works(self):
        from app import main

        self.login()
        html = self.browser.get("/transfers")[2]
        for text in ("בלי AI", "לא נשלחת שום הודעה", "שמות של לקוחות", "תמלול הקלטות לא זמין"):
            self.assertIn(text, html)
        self.assertNotIn('type="file"', html)

        class Voice:
            transcribe = staticmethod(lambda audio: "")

        self.browser = Browser(main.create_app(self.path, CODES, AS_OF, voice=Voice()))
        self.login()
        html = self.browser.get("/transfers")[2]
        self.assertIn('enctype="multipart/form-data"', html)
        self.assertIn('type="file" accept="audio/*', html)

    def test_one_tap_from_a_sample_to_a_task_and_on_to_the_next_branch(self):
        from app import main, transfers

        self.all_stocked()
        codes = {f"S0{n}": f"{n}" * 6 for n in range(1, 6)}     # every branch can sign in
        self.app = main.create_app(self.path, codes, AS_OF)
        self.browser = Browser(self.app)
        self.browser.post("/login", store_id="S01", code=codes["S01"])
        html = self.browser.get("/transfers")[2]
        csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
        # The sample button adds a second "message" after the empty box; it must win.
        self.browser.request("POST", "/transfers", [
            ("csrf", csrf), ("message", ""), ("message", transfers.SAMPLES[0])])
        html = self.browser.get("/transfers")[2]
        self.assertIn(f">{transfers.SAMPLES[0]}</p>", html)
        frame = re.search(r'name="frame_id" value="([^"]+)"', html).group(1)
        branch = re.search(r'name="from_store" value="([^"]+)"', html).group(1)
        self.browser.post("/transfers/create", csrf=csrf, frame_id=frame, from_store=branch)
        html = self.browser.get("/transfers")[2]
        self.assertRegex(html, r'href="https://wa\.me/[^"]*" target="_blank" rel="noopener')
        self.assertNotIn("/confirm", html)          # only the sending branch decides

        sending = Browser(self.app)
        sending.post("/login", store_id=branch, code=codes[branch])
        html = sending.get("/transfers")[2]
        self.assertIn("מחכות לאישור שלכם: 1", html)
        action = re.search(r'action="(/transfers/\d+/missing)"', html).group(1)
        their_csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
        sending.post(action, csrf=their_csrf)
        html = self.browser.get("/transfers")[2]
        self.assertIn('action="/transfers/create#outgoing"', html)
        self.assertIn("לבקש מהסניף הבא: ", html)

    def setUp(self):
        from app import db, importer, main

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "web.db"
        conn = db.connect(self.path)
        importer.import_data(conn, ROOT / "data", AS_OF)
        conn.close()
        self.app = main.create_app(self.path, CODES, AS_OF)
        self.browser = Browser(self.app)

    def login(self, store="S01"):
        status, headers, _ = self.browser.post("/login", store_id=store, code=CODES[store])
        self.assertEqual((status, headers["location"]), (303, "/"))
        return headers

    def page(self):
        status, _, html = self.browser.get("/")
        self.assertEqual(status, 200)
        return html

    def first_form(self):
        html = self.page()
        item = re.search(r'action="/items/(\d+)/approve"', html).group(1)
        csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
        seen = re.search(r'name="seen" value="([^"]+)"', html).group(1)
        return item, csrf, seen

    def test_without_login_there_is_no_data_and_no_action(self):
        for url in ("/", "/log"):
            status, headers, html = self.browser.get(url)
            self.assertEqual((status, headers["location"], html), (303, "/login", ""))
        status, headers, _ = self.browser.post("/items/1/approve", csrf="x", seen="y")
        self.assertEqual((status, headers["location"]), (303, "/login"))

    def test_wrong_code_then_lock(self):
        for _ in range(5):
            status, _, _ = self.browser.post("/login", store_id="S01", code="000000")
            self.assertEqual(status, 401)
        status, _, _ = self.browser.post("/login", store_id="S01", code=CODES["S01"])
        self.assertEqual(status, 429)

    def test_cookie_and_security_headers(self):
        headers = self.login()
        self.assertIn("HttpOnly", headers["set-cookie"])
        self.assertIn("samesite=strict", headers["set-cookie"].lower())
        _, headers, _ = self.browser.get("/")
        self.assertIn("default-src 'none'", headers["content-security-policy"])
        self.assertEqual(headers["cache-control"], "no-store")

    def test_page_is_hebrew_for_a_phone_and_says_it_is_a_demo(self):
        self.login()
        html = self.page()
        self.assertIn('dir="rtl"', html)
        self.assertIn("width=device-width", html)
        self.assertIn("שום הודעה לא נשלחת באמת", html)
        self.assertIn("לא אושרו ב-Meta", html)
        self.assertIn("לא נכללו השבוע", html)
        self.assertNotIn("אשר הכל", html)

    def test_approve_then_the_screen_agrees(self):
        self.login()
        item, csrf, seen = self.first_form()
        status, headers, _ = self.browser.post(f"/items/{item}/approve", csrf=csrf, seen=seen)
        self.assertEqual((status, headers["location"]), (303, "/?done=sent#top"))
        _, _, html = self.browser.get("/?done=sent")
        self.assertIn("נשלחה (הדמיה)", html)
        self.assertNotIn(f'action="/items/{item}/approve"', html)
        _, _, history = self.browser.get("/log")
        self.assertIn("מנהלת הסניף", history)
        self.assertNotIn("manager-S01", history)

    def test_action_without_the_form_token_is_refused(self):
        self.login()
        item, _, seen = self.first_form()
        status, _, _ = self.browser.post(f"/items/{item}/approve", csrf="forged", seen=seen)
        self.assertEqual(status, 403)
        self.assertIn(f'action="/items/{item}/approve"', self.page())

    def test_other_store_gets_404(self):
        self.login()
        item, _, seen = self.first_form()
        other = Browser(self.app)
        other.post("/login", store_id="S02", code=CODES["S02"])
        _, _, html = other.get("/")
        csrf = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
        status, _, _ = other.post(f"/items/{item}/approve", csrf=csrf, seen=seen)
        self.assertEqual(status, 404)

    def test_refused_edit_keeps_the_typed_text_and_escapes_it(self):
        self.login()
        item, csrf, _ = self.first_form()
        status, _, html = self.browser.post(f"/items/{item}/edit", csrf=csrf,
                                            sentence="<script>alert(1)</script>")
        self.assertEqual(status, 422)
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;alert(1)", html)

    def test_logout(self):
        self.login()
        self.browser.post("/logout")
        status, headers, _ = self.browser.get("/")
        self.assertEqual((status, headers["location"]), (303, "/login"))


if __name__ == "__main__":
    unittest.main()
