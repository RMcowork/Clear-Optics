"""The admin area: roles, accounts, shops and data uploads (R-54 to R-62)."""

import asyncio
import contextlib
import io
import re
import sys
import tempfile
import unittest
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from app import db, drafting, importer, review, transfers, users  # noqa: E402

AS_OF = date(2026, 12, 29)
HAS_WEB = all(find_spec(name) for name in ("fastapi", "jinja2", "multipart"))
HAS_FASTAPI = find_spec("fastapi") is not None
if HAS_FASTAPI:                 # app.admin holds the routes, so importing it needs FastAPI
    from app import admin
needs_admin = unittest.skipUnless(HAS_FASTAPI, "web packages are not installed")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.path = self.tmp / "admin.db"
        self.conn = db.connect(self.path)
        self.addCleanup(self.conn.close)
        importer.import_data(self.conn, ROOT / "data", AS_OF)

    def one(self, sql, *args):
        return self.conn.execute(sql, args).fetchone()[0]


class Accounts(Base):
    def test_only_a_hash_is_stored_and_the_code_signs_in_one_shop(self):
        _, code = users.add(self.conn, "test", "דנה", "seller", "S01")
        self.assertRegex(code, r"^\d{8}$")
        stored = " ".join(str(v) for row in self.conn.execute("SELECT * FROM users") for v in row)
        self.assertNotIn(code, stored)
        self.assertNotIn(code, " ".join(self.conn.iterdump()))
        self.assertEqual(users.authenticate(self.conn, "S01", code)["name"], "דנה")
        for login in ["S02", "admin", ""]:
            self.assertIsNone(users.authenticate(self.conn, login, code), login)

    def test_first_start_makes_one_admin_and_recovery_replaces_its_code(self):
        first = users.ensure_admin(self.conn)
        self.assertIsNone(users.ensure_admin(self.conn))
        self.assertEqual(self.one("SELECT COUNT(*) FROM users"), 1)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(users.main(["--new-admin-code", "--db", str(self.path)]), 0)
        second = re.search(r"\d{8}", out.getvalue())[0]
        self.assertIsNone(users.authenticate(self.conn, "admin", first))
        self.assertIsNotNone(users.authenticate(self.conn, "admin", second))

    def test_the_last_admin_stays(self):
        users.ensure_admin(self.conn)
        first = self.one("SELECT user_id FROM users")
        with self.assertRaises(users.UserError):
            users.set_active(self.conn, "test", first, False)
        other, _ = users.add(self.conn, "test", "רון", "admin", "")
        users.set_active(self.conn, "test", first, False)
        with self.assertRaises(users.UserError):
            users.set_active(self.conn, "test", other, False)
        users.recover_admin(self.conn)                  # enables the first one again
        self.assertEqual(self.one("SELECT active FROM users WHERE user_id = ?", first), 1)

    def test_bad_accounts_are_refused(self):
        users.add(self.conn, "test", "דנה", "seller", "S01")
        for name, role, store, why in [
                ("", "seller", "S01", "bad_name"), ("<b>", "seller", "S01", "bad_name"),
                ("דנה", "boss", "S01", "bad_role"), ("נועה", "seller", "S99", "bad_store"),
                ("דנה", "manager", "S01", "duplicate")]:
            with self.assertRaises(users.UserError) as refused:
                users.add(self.conn, "test", name, role, store)
            self.assertEqual(refused.exception.code, why, (name, role, store))

    def test_the_log_names_the_change_and_never_the_code(self):
        user_id, code = users.add(self.conn, "test", "דנה", "seller", "S01")
        _, new = users.reissue(self.conn, "test", user_id)
        users.set_active(self.conn, "test", user_id, False)
        users.set_active(self.conn, "test", user_id, True)
        entries = review.audit_entries(self.conn, "")
        self.assertEqual([e["action"] for e in entries],
                         ["user_enabled", "user_disabled", "user_code", "user_added"])
        for entry in entries:
            self.assertIn("דנה, מוכרת", entry["detail"])
            self.assertNotIn(code, entry["detail"])
            self.assertNotIn(new, entry["detail"])


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Overview(Base):
    def shop(self, data, store_id):
        return next(s for s in data["shops"] if s["store_id"] == store_id)

    def test_counts_only_and_no_list_is_drafted(self):
        data = admin.overview(self.conn, AS_OF)
        self.assertEqual([s["list_total"] for s in data["shops"]], [None] * 5)
        self.assertIsNone(data["totals"]["list_total"])
        self.assertEqual(self.one("SELECT COUNT(*) FROM weekly_lists"), 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM drafts"), 0)

        review.ensure_list(self.conn, "S01", AS_OF, drafting.FakeAdapter())
        items = review.view(self.conn, "S01", AS_OF)["items"]
        review.skip(self.conn, "test", "S01", items[0].item_id, AS_OF)
        review.approve(self.conn, "test", "S01", items[1].item_id, items[1].token, AS_OF)
        users.add(self.conn, "test", "דנה", "seller", "S01")
        with self.conn:
            self.conn.execute(
                "INSERT INTO transfers (created_at, frame_id, frame_label, from_store, to_store,"
                " status) VALUES ('2026-12-29T10:00:00', 'F001', 'x', 'S01', 'S02', 'waiting')")
        data = admin.overview(self.conn, AS_OF)
        first = self.shop(data, "S01")
        self.assertEqual((first["list_total"], first["list_waiting"], first["list_sent"],
                          first["list_skipped"], first["to_confirm"], first["users_active"]),
                         (len(items), len(items) - 2, 1, 1, 1, 1))
        self.assertEqual(self.shop(data, "S02")["requested_waiting"], 1)
        self.assertEqual(data["totals"]["list_total"], len(items))
        names = {r[0] for r in self.conn.execute("SELECT last_name FROM customers")}
        self.assertFalse([n for n in names if n in str(data)])

    def test_stock_is_searchable_and_matches_the_transfer_screen(self):
        data = admin.stock(self.conn)
        self.assertEqual((len(data["rows"]), data["limited"], len(data["shops"])), (100, True, 5))
        row = data["rows"][0]
        self.assertEqual(row["total"], sum(row["qty"].values()))
        frame = self.conn.execute("SELECT * FROM frames ORDER BY frame_id").fetchone()
        data = admin.stock(self.conn, frame["model"], frame["color"], str(frame["size"]))
        self.assertIn(frame["frame_id"], [r["frame_id"] for r in data["rows"]])
        self.assertFalse(data["limited"])
        for row in data["rows"]:
            for store_id, qty in row["qty"].items():
                self.assertEqual(qty, transfers.available(self.conn, row["frame_id"], store_id))
        self.assertEqual(admin.stock(self.conn, "אין כזה")["rows"], [])
        self.assertEqual(admin.stock(self.conn, frame["frame_id"].lower())["rows"][0]["frame_id"],
                         frame["frame_id"])


@needs_admin
class Shops(Base):
    def test_admin_changes_survive_a_new_import(self):
        new = admin.save_shop(self.conn, "test", None, "אופטיקה צלול, סניף אילת", "אילת", "420")
        admin.save_shop(self.conn, "test", "S01", "אופטיקה צלול, סניף הקריון", "קריית ביאליק", "8.4")
        self.assertEqual(new, "A01")
        importer.import_data(self.conn, ROOT / "data", AS_OF)
        shops = {s["store_id"]: s for s in admin.shops_page(self.conn)}
        self.assertEqual(len(shops), 6)
        self.assertEqual((shops["S01"]["name"], shops["S01"]["km"]),
                         ("אופטיקה צלול, סניף הקריון", 8))
        self.assertEqual(shops["A01"]["city"], "אילת")
        self.assertEqual([e["action"] for e in review.audit_entries(self.conn, "")],
                         ["shop_edited", "shop_added"])

    def test_bad_shop_details_are_refused(self):
        good = {"name": "סניף אילת", "city": "אילת", "km": "400"}
        for field, value, why in [
                ("name", "", "bad_name"), ("name", "http://bad.example", "bad_name"),
                ("name", "אופטיקה צלול, סניף חיפה", "duplicate"), ("city", "<b>", "bad_city"),
                ("km", "nan", "bad_km"), ("km", "-1", "bad_km"), ("km", "רחוק", "bad_km")]:
            with self.assertRaises(admin.ShopError) as refused:
                admin.save_shop(self.conn, "test", None, **{**good, field: value})
            self.assertEqual(refused.exception.code, why, (field, value))
        with self.assertRaises(admin.ShopError):
            admin.save_shop(self.conn, "test", "S99", **good)
        self.assertEqual(self.one("SELECT COUNT(*) FROM stores"), 5)


def exported(change=None) -> list:
    """The nine exported files as (name, file) pairs. `change` edits {name: text}."""
    files = {name: (ROOT / "data" / name).read_text(encoding="utf-8-sig") for name in admin.FILES}
    if change:
        change(files)
    return [(name, io.BytesIO(text.encode())) for name, text in files.items()]


@needs_admin
class Upload(Base):
    def upload(self, files):
        admin.import_upload(self.conn, "test", files, self.tmp, AS_OF)

    def left_over(self):
        return [p.name for p in self.tmp.iterdir() if p.name.startswith("upload-")]

    def test_a_full_set_is_imported_reported_and_deleted(self):
        def change(files):
            files["customers.csv"] += "C999,דנה,כהן,12,S01,yes,2026-01-01,2024-01-01\n"

        self.upload(exported(change))
        self.assertEqual(self.left_over(), [])
        data = admin.data_page(self.conn)
        counts = {c["label"]: c["n"] for c in data["last_import"]["counts"]}
        self.assertEqual(counts["לקוחות"], self.one("SELECT COUNT(*) FROM customers"))
        self.assertIn(("customers.csv", "ערך לא תקין: phone"),
                      [(r["file"], r["reason"]) for r in data["rejects"]])
        self.assertNotIn("כהן", str(data))
        self.assertEqual(review.audit_entries(self.conn, "")[0]["action"], "data_imported")

    def test_anything_wrong_changes_nothing_and_leaves_no_file(self):
        def broken(files):
            files["frames.csv"] = "not,these,columns\n"

        def empty(files):
            files["customers.csv"] = files["customers.csv"].splitlines()[0] + "\n"

        def data():                 # everything but the action log
            return [line for line in self.conn.iterdump()
                    if "audit_log" not in line and "sqlite_sequence" not in line]

        before = data()
        for files, why in [
                (exported()[:-1], "unsubscribes.csv"),
                (exported() + [("notes.csv", io.BytesIO(b"x"))], "notes.csv"),
                (exported() + [("../stores.csv", io.BytesIO(b"x"))], "../stores.csv"),
                (exported() + exported()[:1], "פעמיים"),
                (exported(broken), "חסרות עמודות"), (exported(empty), "אין בקובץ")]:
            with self.assertRaises(admin.UploadError) as refused:
                self.upload(files)
            self.assertIn(why, str(refused.exception))
            self.assertEqual(self.left_over(), [])
        with mock.patch.object(admin, "MAX_UPLOAD", 100):
            with self.assertRaises(admin.UploadError):
                self.upload(exported())
        self.assertTrue(data() == before, "the database changed")
        self.assertEqual(review.audit_entries(self.conn, "")[0]["action"], "import_refused")

    def test_removals_and_the_admins_changes_outlive_an_upload(self):
        customer = self.one("SELECT customer_id FROM customers ORDER BY customer_id DESC")
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO unsubscribes VALUES (?, '2026-12-29')",
                              (customer,))
        admin.save_shop(self.conn, "test", None, "סניף אילת", "אילת", "420")
        users.add(self.conn, "test", "דנה", "seller", "S01")

        def no_removals(files):
            files["unsubscribes.csv"] = "customer_id,date\n"

        self.upload(exported(no_removals))
        self.assertEqual(self.one("SELECT COUNT(*) FROM unsubscribes WHERE customer_id = ?",
                                  customer), 1)
        self.assertEqual(self.one("SELECT name FROM stores WHERE store_id = 'A01'"), "סניף אילת")
        self.assertEqual(self.one("SELECT COUNT(*) FROM users"), 1)

    def test_the_same_stock_uploaded_again_does_not_bring_back_a_moved_frame(self):
        frame, store = self.conn.execute(
            "SELECT frame_id, store_id FROM inventory WHERE quantity > 0").fetchone()
        have = transfers.available(self.conn, frame, store)
        with self.conn:
            self.conn.execute(
                "INSERT INTO transfers (created_at, frame_id, frame_label, from_store, to_store,"
                " status, decided_at) VALUES ('x', ?, 'x', ?, 'S05', 'confirmed',"
                " '2099-01-01T00:00:00')", (frame, store))
        self.upload(exported())
        self.assertEqual(transfers.available(self.conn, frame, store), have - 1)


@needs_admin
class LabFile(Base):
    """The lab's file arrives daily and may be uploaded alone."""

    def upload(self, change=None):
        lab = [pair for pair in exported(change) if pair[0] == admin.LAB_FILE]
        admin.import_upload(self.conn, "test", lab, self.tmp, AS_OF)

    def everything_else(self):
        return [line for line in self.conn.iterdump()
                if not re.search(r'INTO "(lab_orders|contact_blocks|audit_log|last_import|'
                                 'sqlite_sequence)"', line)]

    def blocks(self):
        return {tuple(r) for r in self.conn.execute("SELECT * FROM contact_blocks")}

    def test_only_the_orders_are_replaced(self):
        with self.conn:
            for reason in ("history_unreadable", "unsubscribe_unreadable"):
                self.conn.execute("INSERT INTO contact_blocks VALUES ('C100', ?)", (reason,))
        rest, kept = self.everything_else(), self.blocks()

        def change(files):
            lines = files[admin.LAB_FILE].splitlines()
            columns = lines[1].split(",")
            columns[4] = "שלב חדש"
            bad = "O999,C101,S01,not-a-date,x,2026-12-30,2026-12-29"
            files[admin.LAB_FILE] = "\n".join([lines[0], ",".join(columns), bad]) + "\n"

        self.upload(change)
        self.assertEqual([r[0] for r in self.conn.execute("SELECT stage FROM lab_orders")],
                         ["שלב חדש"])
        self.assertEqual(self.blocks(), kept | {("C101", "order_unreadable")})
        self.assertEqual(self.everything_else(), rest)
        data = admin.data_page(self.conn)
        self.assertEqual([(c["label"], c["n"]) for c in data["last_import"]["counts"]],
                         [("הזמנות מעבדה", 1), ("שורות שנדחו", 1)])

        self.upload()                                   # the bad row is gone: so is its block
        self.assertNotIn(("C101", "order_unreadable"), self.blocks())
        self.assertLessEqual(kept, self.blocks())
        self.assertEqual(self.one("SELECT COUNT(*) FROM lab_orders"), 60)

    def test_an_empty_or_older_file_is_refused_and_changes_nothing(self):
        def empty(files):
            files[admin.LAB_FILE] = files[admin.LAB_FILE].splitlines()[0] + "\n"

        def older(files):
            files[admin.LAB_FILE] = re.sub(r",\d{4}-\d\d-\d\d(\r?\n)", r",2026-01-01\1",
                                           files[admin.LAB_FILE])

        with self.conn:         # so that an older date is still a valid row
            self.conn.execute("UPDATE lab_orders SET order_date = '2025-12-01'")
        before = self.everything_else(), self.blocks(), self.one("SELECT COUNT(*) FROM lab_orders")

        def older_orders(files):
            older(files)
            files[admin.LAB_FILE] = re.sub(r"(,S\d\d,)\d{4}-\d\d-\d\d", r"\g<1>2025-12-01",
                                           files[admin.LAB_FILE])

        for change, why in [(empty, "אין בקובץ"), (older_orders, "ישן")]:
            with self.assertRaises(admin.UploadError) as refused:
                self.upload(change)
            self.assertIn(why, str(refused.exception))
            self.assertEqual((self.everything_else(), self.blocks(),
                              self.one("SELECT COUNT(*) FROM lab_orders")), before)


def multipart(browser, url, csrf, files):
    """What a browser sends from the upload form."""
    mark = "xxBOUNDARYxx"
    body = f'--{mark}\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n{csrf}\r\n'.encode()
    for name, source in files:
        body += (f'--{mark}\r\nContent-Disposition: form-data; name="files"; filename="{name}"'
                 "\r\nContent-Type: text/csv\r\n\r\n").encode() + source.read() + b"\r\n"
    body += f"--{mark}--\r\n".encode()
    cookie = "; ".join(f"{k}={v}" for k, v in browser.cookies.items())
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": url, "raw_path": url.encode(), "query_string": b"",
             "root_path": "", "client": ("127.0.0.1", 1), "server": ("testserver", 80),
             "headers": [(b"host", b"testserver"), (b"cookie", cookie.encode()),
                         (b"content-type", f"multipart/form-data; boundary={mark}".encode()),
                         (b"content-length", str(len(body)).encode())]}
    messages, sent = [{"type": "http.request", "body": body, "more_body": False}], []

    async def receive():
        if messages:
            return messages.pop(0)
        await asyncio.sleep(3600)

    async def send(message):
        sent.append(message)

    asyncio.run(browser.app(scope, receive, send))
    return sent[0]["status"]


@unittest.skipUnless(HAS_WEB, "web packages are not installed")
class Web(Base):
    """One admin, a manager and a seller of S01, a manager of S02."""

    def setUp(self):
        from app import main

        super().setUp()
        self.main = main
        self.app = main.create_app(self.path, None, AS_OF)
        self.codes, self.ids = {}, {}
        for key, name, role, store in [("admin", "רון", "admin", ""),
                                       ("manager", "מיכל", "manager", "S01"),
                                       ("seller", "דנה", "seller", "S01"),
                                       ("other", "נועה", "manager", "S02")]:
            self.ids[key], code = users.add(self.conn, "test", name, role, store)
            self.codes[key] = (store or "admin", code)

    def browser(self, who=None):
        from test_web import Browser

        browser = Browser(self.app)
        if who:
            store, code = self.codes[who]
            status, headers, _ = browser.post("/login", store_id=store, code=code)
            self.assertEqual(status, 303, who)
            browser.home = headers["location"]
        return browser

    def test_the_admin_screens_render_and_name_no_customer(self):
        manager = self.browser("manager")
        manager.get("/")                                # this week's list now has names in it
        browser = self.browser("admin")
        names = {f"{r[0]} {r[1]}" for r in
                 self.conn.execute("SELECT first_name, last_name FROM customers")}
        for url in ("/admin", "/admin/stock", "/admin/stock?q=x&color=&size=54"):
            status, _, html = browser.get(url)
            self.assertEqual(status, 200, url)
            self.assertIn("רון", html)                   # every template gets `user`
            self.assertFalse([n for n in names if n in html], url)

    def csrf(self, browser, url="/admin/users"):
        return re.search(r'name="csrf" value="([^"]+)"', browser.get(url)[2])[1]

    def test_the_admin_adds_a_seller_and_the_code_is_shown_once(self):
        browser = self.browser("admin")
        csrf = self.csrf(browser)
        status, headers, _ = browser.post("/admin/users", csrf=csrf, name="יעל", role="seller",
                                          store_id="S02")
        self.assertEqual((status, headers["location"]), (303, "/admin/users"))
        html = browser.get("/admin/users")[2]
        code = re.search(r"\b\d{8}\b", html)[0]
        self.assertNotIn(code, browser.get("/admin/users")[2])
        self.assertNotIn(code, browser.get("/log")[2])
        seller = self.browser()
        self.assertEqual(seller.post("/login", store_id="S02", code=code)[1]["location"], "/chat")

        user_id = self.one("SELECT user_id FROM users WHERE name = 'יעל'")
        browser.post(f"/admin/users/{user_id}/code", csrf=csrf)
        new = re.search(r"\b\d{8}\b", browser.get("/admin/users")[2])[0]
        self.assertNotEqual(new, code)
        self.assertEqual(seller.get("/chat")[0], 303)           # the old session ended
        browser.post(f"/admin/users/{user_id}/disable", csrf=csrf)
        self.assertEqual(self.browser().post("/login", store_id="S02", code=new)[0], 401)
        browser.post(f"/admin/users/{user_id}/enable", csrf=csrf)
        self.assertEqual(self.browser().post("/login", store_id="S02", code=new)[0], 303)

    def test_refusals_are_explained_and_change_nothing(self):
        browser = self.browser("admin")
        csrf = self.csrf(browser)
        browser.post(f"/admin/users/{self.ids['admin']}/disable", csrf=csrf)
        self.assertIn("אי אפשר להשבית", browser.get("/admin/users")[2])
        self.assertEqual(browser.post("/admin/users", csrf="forged", name="x", role="admin")[0], 403)
        self.assertEqual(browser.post(f"/admin/users/{self.ids['seller']}/disable",
                                      csrf="forged")[0], 403)
        self.assertEqual(browser.post("/admin/shops", csrf="forged", name="x", city="y",
                                      km="1")[0], 403)
        self.assertEqual(self.one("SELECT COUNT(*) FROM users WHERE active = 1"), 4)
        self.assertEqual(self.one("SELECT COUNT(*) FROM stores"), 5)

    def test_a_new_shop_can_get_a_manager_who_signs_in(self):
        browser = self.browser("admin")
        csrf = self.csrf(browser)
        browser.post("/admin/shops", csrf=csrf, name="סניף אילת", city="אילת", km="420")
        self.assertIn("הסניף נוסף", browser.get("/admin/shops")[2])
        browser.post("/admin/shops/A01", csrf=csrf, name="סניף אילת מרכז", city="אילת", km="421")
        self.assertIn("סניף אילת מרכז", browser.get("/admin/shops")[2])
        self.assertIn(">סניף אילת מרכז</option>", self.browser().get("/login")[2])
        browser.post("/admin/users", csrf=csrf, name="עדי", role="manager", store_id="A01")
        code = re.search(r"\b\d{8}\b", browser.get("/admin/users")[2])[0]
        manager = self.browser()
        self.assertEqual(manager.post("/login", store_id="A01", code=code)[1]["location"], "/")
        for url in ("/", "/chat", "/transfers", "/handoffs", "/log"):
            self.assertEqual(manager.get(url)[0], 200, url)

    def test_the_admin_uploads_the_files_from_the_screen(self):
        browser = self.browser("admin")
        csrf = self.csrf(browser, "/admin/data")
        self.assertEqual(multipart(browser, "/admin/data", csrf, exported()), 303)
        html = browser.get("/admin/data")[2]
        self.assertIn("הקבצים נטענו", html)
        self.assertIn("אין חיבור חי ל-Comax", html)
        self.assertEqual(multipart(browser, "/admin/data", csrf, exported()[:2]), 303)
        self.assertIn("חסרים", browser.get("/admin/data")[2])
        self.assertEqual(multipart(browser, "/admin/data", csrf, [("", io.BytesIO(b""))]), 303)
        self.assertEqual(multipart(browser, "/admin/data", "forged", exported()), 403)
        self.assertEqual(multipart(self.browser("manager"), "/admin/data", csrf, exported()), 403)
        with mock.patch.dict(self.main.UPLOAD_LIMITS, {"/admin/data": (100, "גדול")}):
            self.assertEqual(multipart(browser, "/admin/data", csrf, exported()), 413)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith("upload-")], [])

    def test_each_role_lands_on_its_own_screen(self):
        self.assertEqual([self.browser(who).home for who in ("admin", "manager", "seller")],
                         ["/admin", "/", "/chat"])

    def test_who_may_open_what(self):
        """Every route of the app, for every role."""
        allowed = {
            "/": {"manager"}, "/items/{item_id}/{action}": {"manager"},
            "/log": {"admin", "manager"},
            "/chat": {"manager", "seller"}, "/handoffs": {"manager", "seller"},
            "/handoffs/{handoff_id}/done": {"manager", "seller"},
            "/transfers": {"manager", "seller"}, "/transfers/voice": {"manager", "seller"},
            "/transfers/reset": {"manager", "seller"},
            "/transfers/create": {"manager", "seller"},
            "/transfers/{transfer_id}/{action}": {"manager"},
        }
        browsers = {who: self.browser(who) for who in ("admin", "manager", "seller")}
        stranger = self.browser()
        seen = set()
        for route in self.app.routes:
            path = getattr(route, "path", "")
            if not getattr(route, "methods", None) or path in ("/login", "/logout"):
                continue
            url = (path.replace("{item_id}", "1").replace("{handoff_id}", "1")
                   .replace("{transfer_id}", "1").replace("{action}", "confirm")
                   .replace("{user_id}", "1").replace("{store_id}", "S01"))
            roles = allowed.get(path, {"admin"} if path.startswith("/admin") else None)
            self.assertIsNotNone(roles, f"no rule for the new route {path}")
            seen.add(path)
            for method in route.methods - {"HEAD"}:
                status, headers, _ = stranger.request(method, url)
                self.assertEqual((status, headers.get("location")), (303, "/login"), url)
                for who, browser in browsers.items():
                    if who in roles:
                        continue
                    status, headers, _ = browser.request(method, url)
                    if url == "/" and method == "GET":
                        self.assertEqual(status, 303, who)
                    else:
                        self.assertEqual(status, 403, f"{who} {method} {url}")
        self.assertLessEqual(set(allowed), seen)
        self.assertEqual(stranger.get("/nothing-here")[0], 303)
        self.assertEqual(browsers["manager"].get("/nothing-here")[0], 403)

    def test_a_seller_asks_for_a_frame_but_cannot_answer_for_the_shelf(self):
        with self.conn:
            self.conn.execute("UPDATE inventory SET quantity = 2")
        self.conn.execute("INSERT INTO transfers (created_at, frame_id, frame_label, from_store,"
                          " to_store, status) VALUES ('2026-12-29T10:00:00', 'F001', 'x', 'S01',"
                          " 'S02', 'waiting')")
        self.conn.commit()
        seller = self.browser("seller")
        for url in ("/chat", "/handoffs", "/transfers"):
            self.assertEqual(seller.get(url)[0], 200, url)
        csrf = re.search(r'name="csrf" value="([^"]+)"', seller.get("/transfers")[2])[1]
        status, headers, _ = seller.post("/transfers/create", csrf=csrf, frame_id="F001",
                                         from_store="S02")
        self.assertEqual((status, headers["location"]), (303, "/transfers#outgoing"))
        self.assertEqual(seller.post("/transfers/1/confirm", csrf=csrf)[0], 403)
        self.assertEqual(self.one("SELECT status FROM transfers WHERE transfer_id = 1"), "waiting")

    def test_disabling_or_a_new_code_ends_the_session_at_once(self):
        seller, manager = self.browser("seller"), self.browser("manager")
        users.set_active(self.conn, "test", self.ids["seller"], False)
        users.reissue(self.conn, "test", self.ids["manager"])
        for browser in (seller, manager):
            status, headers, _ = browser.get("/chat")
            self.assertEqual((status, headers["location"]), (303, "/login"))
        for who in ("seller", "manager"):
            store, code = self.codes[who]
            self.assertEqual(self.browser().post("/login", store_id=store, code=code)[0], 401)

    def test_codes_survive_a_restart(self):
        self.app = self.main.create_app(self.path, None, AS_OF)
        self.assertEqual(self.browser("manager").home, "/")

    def test_the_log_shows_names_and_the_admins_log_shows_admin_actions(self):
        manager, admin = self.browser("manager"), self.browser("admin")
        log = manager.get("/log")[2]
        self.assertIn("מיכל", log)
        self.assertNotIn("user-", log)
        self.assertNotIn("נוסף משתמש", log)
        log = admin.get("/log")[2]
        for text in ("נוסף משתמש", "דנה, מוכרת", "רון"):
            self.assertIn(text, log)
        self.assertNotIn(self.codes["seller"][1], log)

    def test_the_lock_is_per_shop_and_for_the_admin_too(self):
        stranger = self.browser()
        for _ in range(5):
            self.assertEqual(stranger.post("/login", store_id="admin", code="x")[0], 401)
        self.assertEqual(stranger.post("/login", store_id="admin",
                                       code=self.codes["admin"][1])[0], 429)
        self.assertEqual(self.browser("manager").home, "/")


if __name__ == "__main__":
    unittest.main()
