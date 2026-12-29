"""The store manager's phone screen.

    python3 -m app.main --as-of 2026-12-29             # simulated drafts
    python3 -m app.main --as-of 2026-12-29 --real      # drafts from Claude

Login codes are made up at start-up and printed in the terminal. This is a demo
login, not production authentication.
"""

from __future__ import annotations

import argparse
import hmac
import secrets
import sys
import threading
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import db, drafting, eligibility, importer, review, templates

WEB = Path(__file__).resolve().parent / "web"
SESSION_SECONDS = 8 * 3600
MAX_WRONG_CODES, LOCK_SECONDS = 5, 60

REASONS = {"glasses": "בדיקת ראייה", "lenses": "עדשות מגע"}
BLOCKED = {
    **eligibility.REASONS,
    "gone": "הלקוח כבר לא מופיע בייצוא",
    "reason_changed": "הסיבה לפנייה השתנתה מאז שנבנתה הרשימה",
    "bad_sentence": "המשפט האישי לא עובר את הבדיקה. ערכו או מחקו אותו",
}
LEFT_OUT = {
    **eligibility.REASONS,
    "control": "קבוצת ביקורת (לא שולחים להם בכוונה, למדידה)",
    "over_cap": "מעבר ל-40 בשבוע",
}
DONE = {
    "sent": "ההודעה אושרה ונשלחה (הדמיה).",
    "skipped": "הלקוח דולג השבוע.",
    "restored": "הלקוח הוחזר לרשימה.",
    "edited": "המשפט עודכן. בדקו את ההודעה ואשרו.",
    "unsubscribed": "בקשת ההסרה נרשמה. לא תישלח יותר הודעה.",
}
ERRORS = {
    "expired": "הרשימה הזו כבר לא בתוקף. זו הרשימה של השבוע.",
    "already_handled": "כבר טיפלו בלקוח הזה.",
    "blocked": "אי אפשר לשלוח ללקוח הזה כרגע. הסיבה מופיעה בכרטיס.",
    "changed": "ההודעה השתנתה מאז שנפתח המסך. קראו אותה שוב ואשרו.",
    "empty": "המשפט ריק.",
    "too_long": "המשפט ארוך מדי (עד 120 תווים).",
    "multi_line": "כתבו שורה אחת בלבד.",
    "digits": "אין להשתמש בספרות במשפט האישי.",
    "latin_or_link": "כתבו בעברית, בלי קישורים או אותיות באנגלית.",
    "not_hebrew": "כתבו את המשפט בעברית.",
    "price_or_offer": "אין להזכיר מחיר, הנחה או מתנה.",
    "clinical": "אין להזכיר ראייה, מרשם, סוג עדשה או טיפול. שאלה מקצועית עוברת לאופטומטריסט.",
    "time_claim": "אין להזכיר כמה זמן עבר.",
    "unknown_product": "המשפט מזכיר מותג שהלקוח לא קנה.",
    "glasses_in_lens_message": "זו הודעה על עדשות מגע: אל תזכירו משקפיים או מסגרת.",
}
ACTIONS = {
    "list_created": "נוצרה רשימה",
    "login": "כניסה למערכת",
    "login_locked": "הכניסה ננעלה לדקה (קוד שגוי)",
    "approved_and_sent_simulated": "אושרה ונשלחה (הדמיה)",
    "send_blocked": "שליחה נחסמה",
    "skipped": "דולג",
    "restored": "הוחזר לרשימה",
    "edited": "המשפט נערך",
    "edit_refused": "עריכה נדחתה",
    "unsubscribed": "ביקש הסרה",
}


def day(value) -> str:
    """2026-12-29 -> 29.12.2026"""
    value = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{value.day}.{value.month}.{value.year}"


def create_app(db_path: Path, codes: dict, as_of: date | None = None, adapter=None) -> FastAPI:
    """`codes` maps store_id to its login code."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
    pages = Jinja2Templates(directory=WEB / "templates")
    pages.env.filters["day"] = day
    adapter = adapter or drafting.FakeAdapter()
    sessions: dict = {}
    wrong: dict = {}
    building = threading.Lock()
    guessing = threading.Lock()     # count wrong codes one request at a time

    def today() -> date:
        return as_of or date.today()

    @contextmanager
    def database():
        conn = db.connect(db_path)
        try:
            yield conn
        finally:
            conn.close()

    def session(request: Request):
        found = sessions.get(request.cookies.get("session", ""))
        return found if found and found["expires"] > time.time() else None

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; form-action 'self';"
            " base-uri 'none'; frame-ancestors 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    def login_page(request, error="", status=200):
        with database() as conn:
            stores = conn.execute("SELECT store_id, name FROM stores ORDER BY store_id").fetchall()
        return pages.TemplateResponse(request, "login.html",
                                      {"stores": stores, "error": error}, status_code=status)

    @app.get("/login", response_class=HTMLResponse)
    def login_form(request: Request):
        return login_page(request)

    @app.post("/login")
    def login(request: Request, store_id: str = Form(""), code: str = Form("")):
        if store_id not in codes:       # do not remember made-up store names
            return login_page(request, "הקוד לא נכון. בדקו את הסניף ואת הקוד.", 401)
        with guessing:
            count, locked_until = wrong.get(store_id, (0, 0.0))
            if locked_until > time.time():
                return login_page(request, "יותר מדי ניסיונות. נסו שוב בעוד דקה.", 429)
            right = hmac.compare_digest(codes[store_id].encode(), code.strip().encode())
            locked = not right and count + 1 >= MAX_WRONG_CODES
            if right:
                wrong.pop(store_id, None)
            else:
                wrong[store_id] = (0 if locked else count + 1,
                                   time.time() + LOCK_SECONDS if locked else 0.0)
        if right or locked:
            with database() as conn, conn:
                review.log(conn, f"manager-{store_id}", store_id, "",
                           "login" if right else "login_locked")
        if not right:
            return login_page(request, "הקוד לא נכון. בדקו את הסניף ואת הקוד.", 401)
        token = secrets.token_urlsafe(32)
        sessions[token] = {"store_id": store_id, "actor": f"manager-{store_id}",
                           "csrf": secrets.token_urlsafe(16),
                           "expires": time.time() + SESSION_SECONDS}
        response = RedirectResponse("/", status_code=303)
        response.set_cookie("session", token, max_age=SESSION_SECONDS, httponly=True,
                            samesite="strict")
        return response

    @app.post("/logout")
    def logout(request: Request):
        sessions.pop(request.cookies.get("session", ""), None)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie("session")
        return response

    def list_page(request, user, done="", error="", typed=None, status=200):
        with database() as conn:
            with building:
                review.ensure_list(conn, user["store_id"], today(), adapter)
            data = review.view(conn, user["store_id"], today())
        return pages.TemplateResponse(request, "index.html", {
            **data, "csrf": user["csrf"], "done": DONE.get(done, ""),
            "error": ERRORS.get(error, ""), "typed": typed or {}, "reasons": REASONS,
            "blocked_reasons": BLOCKED, "left_out_labels": LEFT_OUT,
            "approved_by_meta": templates.META_APPROVED,
            "simulated_model": adapter.model == "fake",
        }, status_code=status)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request, done: str = "", error: str = ""):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        try:
            return list_page(request, user, done, error)
        except drafting.AdapterMisconfigured:
            return HTMLResponse("<p dir='rtl'>לא ניתן להתחבר לשירות הניסוח. פנו למנהל המערכת.</p>",
                                status_code=503)

    @app.post("/items/{item_id}/{action}")
    def act(request: Request, item_id: int, action: str, csrf: str = Form(""),
            seen: str = Form(""), sentence: str = Form("")):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        if not hmac.compare_digest(csrf.encode(), user["csrf"].encode()):
            return HTMLResponse("Forbidden", status_code=403)
        actor, store = user["actor"], user["store_id"]
        with database() as conn:
            try:
                if action == "approve":
                    review.approve(conn, actor, store, item_id, seen, today())
                    done = "sent"
                elif action == "skip":
                    review.skip(conn, actor, store, item_id, today())
                    done = "skipped"
                elif action == "restore":
                    review.restore(conn, actor, store, item_id, today())
                    done = "restored"
                elif action == "edit":
                    review.edit(conn, actor, store, item_id, sentence, today())
                    done = "edited"
                elif action == "unsubscribe":
                    review.unsubscribe(conn, actor, store, item_id, today())
                    done = "unsubscribed"
                else:
                    raise review.NotFound(action)
            except review.NotFound:
                return HTMLResponse("Not found", status_code=404)
            except review.ActionError as refused:
                if action == "edit":            # keep what the manager typed (U-08)
                    return list_page(request, user, error=refused.code,
                                     typed={item_id: sentence}, status=422)
                return RedirectResponse(f"/?error={refused.code}#top", status_code=303)
        anchor = "top" if action != "edit" else f"item-{item_id}"
        return RedirectResponse(f"/?done={done}#{anchor}", status_code=303)

    @app.get("/log", response_class=HTMLResponse)
    def history(request: Request):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        with database() as conn:
            entries = review.audit_entries(conn, user["store_id"])
            name = review.store_name(conn, user["store_id"])
        return pages.TemplateResponse(request, "log.html", {
            "entries": entries, "store_name": name, "actions": ACTIONS,
            "details": {**BLOCKED, **ERRORS}})

    return app


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the store manager's screen.")
    parser.add_argument("--db", type=Path, default=Path("var/clear_optics.db"))
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=None)
    parser.add_argument("--host", default="127.0.0.1",
                        help="0.0.0.0 lets a phone on the same Wi-Fi connect (no HTTPS)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--real", action="store_true", help="draft with Claude (costs money)")
    args = parser.parse_args(argv)

    conn = db.connect(args.db)
    try:
        if not conn.execute("SELECT 1 FROM stores").fetchone():
            importer.import_data(conn, args.data, args.as_of or date.today())
        stores = conn.execute("SELECT store_id, name FROM stores ORDER BY store_id").fetchall()
        adapter = drafting.ClaudeAdapter() if args.real else drafting.FakeAdapter()
    except (importer.ImportAborted, drafting.AdapterMisconfigured) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        conn.close()

    codes = {s["store_id"]: f"{secrets.randbelow(1_000_000):06d}" for s in stores}
    print("Login codes for this run:")
    for s in stores:
        print(f"  {s['store_id']}  {codes[s['store_id']]}  {s['name']}")
    print(f"Open http://127.0.0.1:{args.port}", flush=True)

    import uvicorn
    uvicorn.run(create_app(args.db, codes, args.as_of, adapter), host=args.host, port=args.port,
                log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
