"""The chain management's screens (R-58 to R-62).

Read across all shops, manage users and shops, and upload the exported files.
The admin approves nothing and sees no customer names or prescription data.
Every route here is under /admin, which only the admin may open (app.main).
"""

from __future__ import annotations

import hmac
import json
import math
import sqlite3
import tempfile
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from app import eligibility, importer, review, transfers, users

STOCK_ROWS = 100
SHOP_COUNTS = ("list_waiting", "list_sent", "list_skipped", "open_cases", "to_confirm",
               "requested_waiting", "users_active")
ADDED_PREFIX = "A"      # ids the export does not use, so a new export cannot take one over
USER_ERRORS = {
    "bad_name": "שם: אותיות, רווחים ומקפים, עד 30 תווים.",
    "bad_role": "בחרו רמה.",
    "bad_store": "בחרו סניף. רק להנהלת הרשת אין סניף.",
    "duplicate": "כבר יש בסניף הזה משתמש בשם הזה.",
    "last_admin": "אי אפשר להשבית את המנהל/ת האחרון/ה של ההנהלה.",
    "unknown": "המשתמש לא נמצא.",
}
SHOP_ERRORS = {
    "bad_name": "שם הסניף: אותיות, ספרות, רווחים, פסיקים, מקפים וסוגריים, עד 80 תווים.",
    "bad_city": "עיר: אותיות, רווחים ומקפים, עד 40 תווים.",
    "bad_km": "המרחק: מספר בין 0 ל-1000.",
    "duplicate": "כבר יש סניף בשם הזה.",
    "unknown": "הסניף לא נמצא.",
}


MAX_UPLOAD = 20_000_000         # all the files of one upload together
SHOWN_REJECTS = 50
FILES = {"stores.csv": "סניפים", "frames.csv": "מסגרות", "inventory.csv": "שורות מלאי",
         "customers.csv": "לקוחות", "purchases.csv": "רכישות",
         "lab_orders.csv": "הזמנות מעבדה", "calendar_slots.csv": "תורים",
         "message_history.csv": "הודעות קודמות", "unsubscribes.csv": "בקשות הסרה"}
LAB_FILE = "lab_orders.csv"     # arrives daily, so it may also be uploaded alone
TOO_LARGE = "הקבצים גדולים מדי (עד 20 מגה ביחד). שום דבר לא השתנה."


class UploadError(Exception):
    """The upload was refused and nothing changed. The message is shown to the admin."""


class ShopError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def clean(value: str, limit: int, extra: str) -> str:
    """A shop's name goes into customer messages, so no links or symbols (R-32)."""
    value = " ".join(value.split())
    if not value or len(value) > limit or not all(
            ch in extra or unicodedata.category(ch)[0] in "LM" for ch in value):
        return ""
    return value


def save_shop(conn, actor: str, store_id: str | None, name: str, city: str, km: str) -> str:
    """Add a shop (`store_id` None) or change one. There is no delete."""
    name = clean(name, 80, " -'\"׳״,()0123456789")
    city = clean(city, 40, " -'\"׳״")
    if not name:
        raise ShopError("bad_name")
    if not city:
        raise ShopError("bad_city")
    try:
        distance = float(km)
    except ValueError:
        raise ShopError("bad_km") from None
    if not math.isfinite(distance) or not 0 <= distance <= 1000:
        raise ShopError("bad_km")
    conn.execute("BEGIN IMMEDIATE")             # two new shops must not get one id
    try:
        ids = {r[0] for r in conn.execute("SELECT store_id FROM stores")}
        if store_id is not None and store_id not in ids:
            raise ShopError("unknown")
        action = "shop_edited" if store_id else "shop_added"
        if store_id is None:
            number = 1
            while f"{ADDED_PREFIX}{number:02d}" in ids:
                number += 1
            store_id = f"{ADDED_PREFIX}{number:02d}"
        if conn.execute("SELECT 1 FROM stores WHERE name = ? AND store_id <> ?",
                        (name, store_id)).fetchone():
            raise ShopError("duplicate")
        row = (store_id, name, city, round(distance))
        for table in ("shop_edits", "stores"):     # names from this line, not from input
            conn.execute(
                f"INSERT INTO {table} VALUES (?, ?, ?, ?) ON CONFLICT(store_id) DO UPDATE SET"
                " name = excluded.name, city = excluded.city,"
                " km_from_north = excluded.km_from_north", row)
        review.log(conn, actor, "", "", action, f"{name}, {city}, {round(distance)} ק״מ")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return store_id


def reason_he(reason: str) -> str:
    """The importer's reason in Hebrew. Column names stay as in the file."""
    fixed = {"too many columns": "יותר מדי עמודות",
             "expected_date is before order_date": "תאריך הצפי לפני תאריך ההזמנה",
             "file not found": "הקובץ חסר", "no usable rows": "אין בקובץ אף שורה תקינה",
             "older than the loaded file": "הקובץ ישן מזה שכבר טעון"}
    if reason in fixed:
        return fixed[reason]
    for start, text in (("missing columns ", "חסרות עמודות: "), ("missing ", "חסר ערך: "),
                        ("bad ", "ערך לא תקין: "), ("unknown ", "ערך לא מוכר: "),
                        ("duplicate ", "שורה כפולה: "), ("not UTF-8", "הקידוד אינו UTF-8"),
                        ("not a valid CSV", "קובץ CSV לא תקין")):
        if reason.startswith(start):
            rest = "" if start.startswith("not ") else reason[len(start):]
            return text + rest.replace(" and ", ", ")
    if reason.endswith(" is in the future"):
        return "תאריך עתידי: " + reason.split()[0]
    return reason


def import_upload(conn, actor: str, uploads: list, folder: Path, as_of) -> None:
    """Import all the exported files, or the lab's alone: all of it, or nothing (R-61).

    `uploads` is (filename, binary file) pairs. The copies are deleted afterwards.
    """
    try:
        with tempfile.TemporaryDirectory(prefix="upload-", dir=folder) as received:
            seen, size = set(), 0
            for name, source in uploads:
                if name not in FILES:                   # also keeps the path ours
                    raise UploadError(f"שם קובץ לא מוכר: {name[:60]}")
                if name in seen:
                    raise UploadError(f"אותו קובץ נבחר פעמיים: {name}")
                seen.add(name)
                content = source.read(MAX_UPLOAD - size + 1)
                size += len(content)
                if size > MAX_UPLOAD:
                    raise UploadError(TOO_LARGE)
                (Path(received) / name).write_bytes(content)
            missing = [name for name in FILES if name not in seen]
            if seen == {LAB_FILE}:
                results = importer.import_lab_orders(conn, Path(received), as_of)
            elif missing:
                raise UploadError(f"צריך להעלות את כל הקבצים יחד, או את {LAB_FILE} לבדו."
                                  " חסרים: " + ", ".join(missing))
            else:
                results = importer.import_data(conn, Path(received), as_of, uploaded=True)
    except importer.ImportAborted as error:
        name, _, reason = str(error).partition(": ")
        refused = f"{name}: {reason_he(reason.split('. ')[0])}"
    except sqlite3.Error:
        refused = "שגיאה בשמירה במסד הנתונים. נסו שוב."
    except UploadError as error:
        refused = str(error)
    else:
        rejects = [{"file": name, "row": line, "reason": reason_he(reason)}
                   for name, result in results.items() for line, _, reason in result.rejected]
        counts = [{"label": FILES[name], "n": result.loaded} for name, result in results.items()]
        counts.append({"label": "שורות שנדחו", "n": len(rejects)})
        with conn:
            conn.execute("INSERT OR REPLACE INTO last_import VALUES (1, ?, ?, ?)",
                         (datetime.now().isoformat(timespec="seconds"), json.dumps(counts),
                          json.dumps(rejects[:SHOWN_REJECTS])))
            loaded = sum(result.loaded for result in results.values())
            review.log(conn, actor, "", "", "data_imported",
                       f"{loaded} שורות נטענו, {len(rejects)} נדחו")
        return
    with conn:
        review.log(conn, actor, "", "", "import_refused", refused)
    raise UploadError(refused)


def data_page(conn) -> dict:
    row = conn.execute("SELECT * FROM last_import").fetchone()
    return {"last_import": {"at": row["at"], "counts": json.loads(row["counts"])} if row else None,
            "rejects": json.loads(row["rejects"]) if row else [],
            "allowed": list(FILES)}


def shops_page(conn) -> list:
    return [dict(r) for r in conn.execute(
        "SELECT s.store_id, s.name, s.city, s.km_from_north AS km,"
        " (SELECT COUNT(*) FROM users u WHERE u.store_id = s.store_id AND u.active = 1)"
        " AS users_active FROM stores s ORDER BY s.store_id")]


def users_page(conn) -> dict:
    return {
        "users": [{"user_id": r["user_id"], "name": r["name"], "role": r["role"],
                   "role_label": users.ROLES[r["role"]], "store_name": r["store_name"] or "",
                   "active": bool(r["active"])} for r in users.everyone(conn)],
        "shops": shop_list(conn),
        "roles": [{"id": key, "label": label} for key, label in users.ROLES.items()],
    }


def shop_list(conn) -> list:
    return [dict(r) for r in conn.execute("SELECT store_id, name FROM stores ORDER BY store_id")]


def overview(conn, as_of) -> dict:
    """Counts per shop. Reads only: a list that nobody opened is not drafted."""
    week = eligibility.week_start(as_of).isoformat()

    def counted(sql, *values) -> Counter:
        return Counter(dict(conn.execute(sql, values).fetchall()))

    opened = {r[0] for r in conn.execute(
        "SELECT store_id FROM weekly_lists WHERE week_start = ?", (week,))}
    items = {(r[0], r[1]): r[2] for r in conn.execute(
        "SELECT store_id, status, COUNT(*) FROM list_items WHERE week_start = ?"
        " GROUP BY store_id, status", (week,))}
    cases = counted("SELECT store_id, COUNT(*) FROM handoffs WHERE status = 'open'"
                    " GROUP BY store_id")
    to_confirm = counted("SELECT from_store, COUNT(*) FROM transfers WHERE status = 'waiting'"
                         " GROUP BY from_store")
    requested = counted("SELECT to_store, COUNT(*) FROM transfers WHERE status = 'waiting'"
                        " GROUP BY to_store")
    active = counted("SELECT store_id, COUNT(*) FROM users WHERE active = 1 GROUP BY store_id")

    shops = []
    for shop in shop_list(conn):
        sid = shop["store_id"]
        total = sum(n for (store, _), n in items.items() if store == sid)
        shops.append({
            **shop,
            "list_total": total if sid in opened else None,
            "list_waiting": items.get((sid, "pending"), 0),
            "list_sent": items.get((sid, "sent"), 0),
            "list_skipped": items.get((sid, "skipped"), 0),
            "open_cases": cases[sid], "to_confirm": to_confirm[sid],
            "requested_waiting": requested[sid], "users_active": active[sid],
        })
    totals = {key: sum(s[key] for s in shops) for key in SHOP_COUNTS}
    listed = [s["list_total"] for s in shops if s["list_total"] is not None]
    totals["list_total"] = sum(listed) if listed else None
    return {"shops": shops, "totals": totals}


def stock(conn, q: str = "", color: str = "", size: str = "") -> dict:
    """What each shop can offer of each frame: the figures the transfer screen uses."""
    catalog = transfers.Catalog.load(conn)
    shops = shop_list(conn)
    words = q.lower().split()
    found = []
    for frame in catalog.frames:
        text = f"{frame['brand']} {frame['label']} {frame['frame_id']}".lower()
        if ((not color or frame["color"] == color) and (not size or str(frame["size"]) == size)
                and all(word in text for word in words)):
            found.append(frame)
    found.sort(key=lambda f: (f["model"], f["color"], f["size"], f["frame_id"]))
    rows = []
    for frame in found[:STOCK_ROWS]:
        qty = {s["store_id"]: transfers.available(conn, frame["frame_id"], s["store_id"])
               for s in shops}
        rows.append({"frame_id": frame["frame_id"], "label": frame["label"], "qty": qty,
                     "total": sum(qty.values())})
    return {"q": q, "color": color, "size": size, "colors": sorted(catalog.colors),
            "sizes": sorted(catalog.sizes), "shops": shops, "rows": rows,
            "limited": len(found) > STOCK_ROWS}


def add_admin(app: FastAPI, pages, database, session, today, folder: Path) -> None:
    def page(request: Request, template: str, context: dict, status: int = 200):
        return pages.TemplateResponse(request, template,
                                      {**context, "csrf": session(request)["csrf"]},
                                      status_code=status)

    def forged(request: Request, csrf: str):
        if hmac.compare_digest(csrf.encode(), session(request)["csrf"].encode()):
            return None
        return HTMLResponse("<p dir='rtl'>הטופס אינו תקף. רעננו את הדף.</p>", status_code=403)

    def back(request: Request, url: str, **once):
        """Show the outcome on the next page load only: a code is never in a URL."""
        session(request)["once"] = once
        return RedirectResponse(url, status_code=303)

    def once(request: Request, *names) -> dict:
        kept = session(request).pop("once", {})
        return {name: kept.get(name) for name in names}

    @app.get("/admin", response_class=HTMLResponse)
    def admin_overview(request: Request):
        with database() as conn:
            data = overview(conn, today())
        return page(request, "admin_overview.html", data)

    @app.get("/admin/stock", response_class=HTMLResponse)
    def admin_stock(request: Request, q: str = "", color: str = "", size: str = ""):
        with database() as conn:
            data = stock(conn, q.strip()[:60], color, size)
        return page(request, "admin_stock.html", data)

    @app.get("/admin/users", response_class=HTMLResponse)
    def admin_users(request: Request):
        with database() as conn:
            data = users_page(conn)
        return page(request, "admin_users.html",
                    {**data, **once(request, "new_code", "message", "error")})

    @app.post("/admin/users")
    def add_user(request: Request, csrf: str = Form(""), name: str = Form(""),
                 role: str = Form(""), store_id: str = Form("")):
        if refused := forged(request, csrf):
            return refused
        try:
            with database() as conn:
                user_id, code = users.add(conn, session(request)["actor"], name, role, store_id)
                name = users.get(conn, user_id)["name"]
        except users.UserError as error:
            return back(request, "/admin/users", error=USER_ERRORS[error.code])
        return back(request, "/admin/users", new_code={"name": name, "code": code},
                    message="המשתמש נוסף.")

    @app.post("/admin/users/{user_id}/{action}")
    def change_user(request: Request, user_id: int, action: str, csrf: str = Form("")):
        if refused := forged(request, csrf):
            return refused
        if action not in ("code", "disable", "enable"):
            return HTMLResponse("<p dir='rtl'>הפעולה לא נמצאה.</p>", status_code=404)
        actor = session(request)["actor"]
        try:
            with database() as conn:
                if action == "code":
                    name, code = users.reissue(conn, actor, user_id)
                    return back(request, "/admin/users", new_code={"name": name, "code": code},
                                message="הונפק קוד חדש. הקוד הקודם כבר לא עובד.")
                users.set_active(conn, actor, user_id, action == "enable")
        except users.UserError as error:
            return back(request, "/admin/users", error=USER_ERRORS[error.code])
        return back(request, "/admin/users",
                    message="המשתמש הופעל." if action == "enable" else "המשתמש הושבת.")

    @app.get("/admin/shops", response_class=HTMLResponse)
    def admin_shops(request: Request):
        with database() as conn:
            shops = shops_page(conn)
        return page(request, "admin_shops.html",
                    {"shops": shops, **once(request, "message", "error")})

    def shop_form(request: Request, csrf: str, store_id: str | None, name: str, city: str,
                  km: str):
        if refused := forged(request, csrf):
            return refused
        try:
            with database() as conn:
                save_shop(conn, session(request)["actor"], store_id, name, city, km)
        except ShopError as error:
            return back(request, "/admin/shops", error=SHOP_ERRORS[error.code])
        return back(request, "/admin/shops",
                    message="השינוי נשמר." if store_id else "הסניף נוסף.")

    @app.post("/admin/shops")
    def add_shop(request: Request, csrf: str = Form(""), name: str = Form(""),
                 city: str = Form(""), km: str = Form("")):
        return shop_form(request, csrf, None, name, city, km)

    @app.post("/admin/shops/{store_id}")
    def edit_shop(request: Request, store_id: str, csrf: str = Form(""), name: str = Form(""),
                  city: str = Form(""), km: str = Form("")):
        return shop_form(request, csrf, store_id, name, city, km)

    @app.get("/admin/data", response_class=HTMLResponse)
    def admin_data(request: Request):
        with database() as conn:
            data = data_page(conn)
        return page(request, "admin_data.html", {**data, **once(request, "message", "error")})

    @app.post("/admin/data")
    def upload_data(request: Request, csrf: str = Form(""),
                    files: list[UploadFile] = File(default=[])):
        try:
            if refused := forged(request, csrf):
                return refused
            with database() as conn:
                import_upload(conn, session(request)["actor"],
                              [(f.filename or "", f.file) for f in files], folder, today())
        except UploadError as error:
            return back(request, "/admin/data", error=str(error))
        finally:
            for f in files:
                f.file.close()
        return back(request, "/admin/data", message="הקבצים נטענו. הקבצים שהועלו נמחקו.")
