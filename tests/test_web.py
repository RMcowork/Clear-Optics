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
                  ("on-navy", "navy"), ("on-navy-soft", "navy"), ("card", "brand")]
        for text, back in pairs:
            low, high = sorted((luminance(colors[text]), luminance(colors[back])))
            self.assertGreaterEqual((high + 0.05) / (low + 0.05), 4.5, f"{text} on {back}")


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Web(unittest.TestCase):
    def test_list_is_grouped_by_category_lenses_first(self):
        self.login()
        page = self.browser.get("/")[2]
        parts = re.split(r'<h2 class="group">(.*?) <span>\((\d+)\)</span></h2>', page)
        groups = list(zip(parts[1::3], parts[2::3], parts[3::3]))
        self.assertEqual([title for title, _, _ in groups], ["עדשות מגע", "בדיקת ראייה"])
        for title, count, body in groups:
            chips = re.findall(r'<span class="chip">(.*?)</span>', body)
            self.assertEqual(chips, [title] * int(count))

    def test_login_page_names_the_business_and_each_branch(self):
        page = Browser(self.app).get("/login")[2]
        self.assertIn("<h1>אופטיקה צלול</h1>", page)
        for city in ("חיפה", "נתניה", "תל אביב", "ראשון לציון", "באר שבע"):
            self.assertIn(f">אופטיקה צלול, סניף {city}</option>", page)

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
        self.assertIn("manager-S01", history)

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
