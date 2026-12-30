"""The store manager's phone screen.

    python3 -m app.main --as-of 2026-12-29             # simulated drafts
    python3 -m app.main --as-of 2026-12-29 --real      # drafts from Claude

WhatsApp is set in .env (see .env.example): WHATSAPP_MODE off, test or live.

Everyone signs in with a shop (or the chain's management) and a personal code
(app/users.py). The first start prints the admin's code; the admin issues the
rest. There is no HTTPS, so this is still a demo login.
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import (admin, agent, db, drafting, eligibility, importer, orders, review, settings, templates, transfers,
                 users, voice as speech, webhook as hooks, whatsapp)

WEB = Path(__file__).resolve().parent / "web"
SESSION_SECONDS = 8 * 3600
MAX_WRONG_CODES, LOCK_SECONDS = 5, 60
MAX_WEBHOOK_BYTES = 3_000_000
MAX_CHAT_LINES = 20
TRANSFER_REFUSED = {
    "no_stock": "לפי המלאי, בסניף הזה כבר אין מסגרת פנויה. בחרו סניף אחר.",
    "unknown": "לא הצלחתי לפתוח את הבקשה. נסו שוב.",
}
VOICE_PROBLEMS = {
    "too_large": "ההקלטה גדולה מדי (עד 5 מגה).",
    "empty": "לא שמעתי מילים בהקלטה. נסו שוב או כתבו.",
    "failed": "התמלול נכשל. כתבו את ההודעה.",
    "unavailable": "תמלול הקלטות לא זמין. כתבו את ההודעה.",
}
VOICE_CUT = "ההקלטה ארוכה מדי: בתיבה מופיעה רק ההתחלה. בדקו והשלימו לפני השליחה."
ENV_FILE = settings.ENV_FILE

# Who may open what. A path that is not listed here is refused (R-55).
PUBLIC = ("/login", "/logout", "/static", "/webhook/whatsapp")
STAFF = ("manager", "seller")
ACCESS = (("/admin", ("admin",)), ("/log", ("admin", "manager")), ("/items", ("manager",)),
          ("/chat", STAFF), ("/handoffs", STAFF), ("/transfers", STAFF))
HOME = {"admin": "/admin", "manager": "/", "seller": "/chat"}
SHELF_ANSWER = re.compile(r"/transfers/[^/]+/(confirm|missing)/?")


async def whole_form(request: Request):
    """Form() reads an empty value as absent, and "" means "no suggested time"."""
    return await request.form()


def under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def roles_for(path: str) -> tuple:
    if SHELF_ANSWER.fullmatch(path):
        return ("manager",)             # R-57: a seller does not answer for the shelf
    if path == "/":
        return ("manager",)
    return next((roles for prefix, roles in ACCESS if under(path, prefix)), ())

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
    "sent_test": "ההודעה אושרה והועברה ל-WhatsApp לטלפון הבדיקה. בדקו שהגיעה.",
    "sent_live": "ההודעה אושרה והועברה ל-WhatsApp אל הלקוח.",
    "skipped": "הלקוח דולג השבוע.",
    "restored": "הלקוח הוחזר לרשימה.",
    "edited": "ההודעה עודכנה. בדקו אותה ואשרו.",
    "unsubscribed": "בקשת ההסרה נרשמה. לא תישלח יותר הודעה.",
}
ERRORS = {
    "expired": "הרשימה הזו כבר לא בתוקף. זו הרשימה של השבוע.",
    "already_handled": "כבר טיפלו בלקוח הזה.",
    "blocked": "אי אפשר לשלוח ללקוח הזה כרגע. הסיבה מופיעה בכרטיס.",
    "changed": "ההודעה השתנתה מאז שנפתח המסך. קראו אותה שוב ואשרו.",
    "slot_taken": "המועד הזה כבר לא פנוי. בחרו מועד אחר. שום דבר לא נשמר.",
    "bad_wording": "הנוסח הזה לא זמין. שום דבר לא נשמר.",
    "no_room": "ההודעה ארוכה מדי עם המשפט הזה. קצרו אותו או בחרו נוסח אחר.",
    "send_failed": "ההודעה לא נשלחה: WhatsApp דחה אותה או שלא היה חיבור. הפרטים ביומן הפעולות.",
    "send_unknown": "לא ברור אם ההודעה נשלחה. בדקו בטלפון לפני ניסיון נוסף.",
    "send_unknown_live": "לא ברור אם ההודעה הגיעה ללקוח. כדי לא לשלוח פעמיים, היא לא תוצע שוב.",
    "fictional_number": "המספר הזה בדוי (מנתוני הדוגמה), ולא שולחים אליו.",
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
    "user_added": "נוסף משתמש",
    "user_code": "הונפק קוד חדש",
    "user_disabled": "משתמש הושבת",
    "user_enabled": "משתמש הופעל",
    "shop_added": "נוסף סניף",
    "shop_edited": "פרטי סניף עודכנו",
    "data_imported": "נטענו קבצים מ-Comax",
    "import_refused": "טעינת קבצים נדחתה",
    "login_locked": "הכניסה ננעלה לדקה (קוד שגוי)",
    "approved_and_sent_simulated": "אושרה ונשלחה (הדמיה)",
    "approved_and_sent_test": "אושרה ונשלחה לטלפון הבדיקה",
    "approved_and_sent_live": "אושרה ונשלחה ללקוח",
    "send_unknown": "אושרה, לא ידוע אם הגיעה",
    "send_failed": "השליחה נכשלה",
    "send_blocked": "שליחה נחסמה",
    "skipped": "דולג",
    "restored": "הוחזר לרשימה",
    "edited": "ההודעה נערכה",
    "edit_refused": "עריכה נדחתה",
    "unsubscribed": "ביקש הסרה",
    "order_status_answered": "נענתה שאלה על מצב הזמנה (הדמיה)",
    "handoff_created": "פנייה הועברה לצוות",
    "handoff_done": "פנייה סומנה כטופלה",
    "reply_sent": "נשלחה תשובה ב-WhatsApp",
    "reply_failed": "התשובה לא נשלחה",
    "transfer_opened": "נפתחה בקשת העברה",
    "transfer_confirmed": "אושר: המסגרת על המדף",
    "transfer_not_found": "המסגרת לא נמצאה על המדף",
}


UPLOAD_LIMITS = {"/transfers/voice": (speech.MAX_AUDIO, VOICE_PROBLEMS["too_large"]),
                 "/admin/data": (admin.MAX_UPLOAD, admin.TOO_LARGE)}

def day(value) -> str:
    """2026-12-29 -> 29.12.2026"""
    value = date.fromisoformat(value) if isinstance(value, str) else value
    return f"{value.day}.{value.month}.{value.year}"


def create_app(db_path: Path, codes: dict | None = None, as_of: date | None = None,
               adapter=None, sender=None, webhook=None, claude=None, voice=None) -> FastAPI:
    """Users are in the database. No `sender`: sending is simulated.

    `codes` is for tests: {store_id: code} signs in as a manager of that shop,
    {"admin": code} as the admin (users.seed).

    `webhook` (whatsapp.Webhook) adds the address Meta sends incoming messages to.
    `claude` (agent.TransferAgent) and `voice` (voice.WhisperVoice) are optional
    helpers of the transfer agent.
    """
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")
    pages = Jinja2Templates(                # every template gets `user`, or None
        directory=WEB / "templates",
        context_processors=[lambda request: {"user": getattr(request.state, "user", None)}])
    pages.env.filters["day"] = day
    app.state.pages = pages
    adapter = adapter or drafting.FakeAdapter()
    sessions: dict = {}
    wrong: dict = {}
    mode = getattr(sender, "mode", "test") if sender else "off"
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

    if codes:
        with database() as conn:
            users.seed(conn, codes)

    def session(request: Request):
        """The signed-in user, checked against the database on every request."""
        token = request.cookies.get("session", "")
        found = sessions.get(token)
        if not found or found["expires"] <= time.time():
            return None
        with database() as conn:
            row = conn.execute("SELECT * FROM users WHERE user_id = ? AND version = ?"
                               " AND active = 1", (found["user_id"], found["version"])).fetchone()
            shop = row and conn.execute("SELECT name FROM stores WHERE store_id = ?",
                                        (row["store_id"],)).fetchone()
        if not row or (row["role"] != "admin" and not shop):
            sessions.pop(token, None)       # disabled, or a new code was issued
            return None
        found.update(name=row["name"], role=row["role"], store_id=row["store_id"],
                     actor=f"user-{row['user_id']}",
                     store_name=shop["name"] if shop else users.ADMIN_NAME)
        request.state.user = {key: found[key] for key in ("name", "role", "store_name")}
        return found

    @app.middleware("http")
    async def permissions(request: Request, call_next):
        path = request.scope["path"]
        if any(under(path, prefix) for prefix in PUBLIC):
            return await call_next(request)
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        if user["role"] not in roles_for(path):
            if path == "/" and request.method == "GET":
                return RedirectResponse(HOME[user["role"]], status_code=303)
            return HTMLResponse("<p dir='rtl'>אין לך הרשאה למסך הזה.</p>", status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        length = request.headers.get("content-length", "")
        limit, message = UPLOAD_LIMITS.get(request.url.path, (0, ""))
        if (request.method == "POST" and limit                      # the body is not read yet
                and (not length.isdigit() or int(length) > limit + 10_000)):
            response = HTMLResponse(f"<p dir='rtl'>{message}</p>", status_code=413)
        else:
            response = await call_next(request)
        # Scripts: our own files only, never inline (the recording button, R-53). No
        # connect-src, so a script can send data only through a form to this app.
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; form-action 'self';"
            " base-uri 'none'; frame-ancestors 'none'")
        response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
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
        wrong_code = "הקוד לא נכון. בדקו את הסניף ואת הקוד."
        with database() as conn:
            known = store_id == users.ADMIN_LOGIN or conn.execute(
                "SELECT 1 FROM stores WHERE store_id = ?", (store_id,)).fetchone()
        if not known:                   # do not remember made-up store names
            return login_page(request, wrong_code, 401)
        with guessing:
            count, locked_until = wrong.get(store_id, (0, 0.0))
            if locked_until > time.time():
                return login_page(request, "יותר מדי ניסיונות. נסו שוב בעוד דקה.", 429)
            with database() as conn:
                found = users.authenticate(conn, store_id, code.strip())
            locked = not found and count + 1 >= MAX_WRONG_CODES
            if found:
                wrong.pop(store_id, None)
            else:
                wrong[store_id] = (0 if locked else count + 1,
                                   time.time() + LOCK_SECONDS if locked else 0.0)
        if found or locked:
            with database() as conn, conn:
                review.log(conn, f"user-{found['user_id']}" if found else "system",
                           "" if store_id == users.ADMIN_LOGIN else store_id, "",
                           "login" if found else "login_locked")
        if not found:
            return login_page(request, wrong_code, 401)
        token = secrets.token_urlsafe(32)
        sessions[token] = {"user_id": found["user_id"], "version": found["version"],
                           "csrf": secrets.token_urlsafe(16),
                           "expires": time.time() + SESSION_SECONDS}
        response = RedirectResponse(HOME[found["role"]], status_code=303)
        response.set_cookie("session", token, max_age=SESSION_SECONDS, httponly=True,
                            samesite="strict")
        return response

    @app.post("/logout")
    def logout(request: Request):
        sessions.pop(request.cookies.get("session", ""), None)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie("session")
        return response

    def list_page(request, user, done="", error="", typed=None, status=200, picked=None):
        with database() as conn:
            with building:
                review.ensure_list(conn, user["store_id"], today(), adapter)
            data = review.view(conn, user["store_id"], today(), sender)
        for item in data["items"] if picked else []:    # keep what the manager picked (U-08)
            if item.item_id == picked[0]:
                if picked[1] in [w["id"] for w in item.wordings]:
                    item.wording = picked[1]
                if picked[2] in [s["value"] for s in item.slots]:
                    item.slot = picked[2]
        return pages.TemplateResponse(request, "index.html", {
            **data, "csrf": user["csrf"], "done": DONE.get(done, ""),
            "error": ERRORS.get(error, ""), "typed": typed or {}, "reasons": REASONS,
            "blocked_reasons": BLOCKED, "left_out_labels": LEFT_OUT,
            "approved_by_meta": templates.META_APPROVED or mode == "live",
            "simulated_model": "fake" in (data["drafted_by"] or {adapter.model}),
            "whatsapp_mode": mode,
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
            seen: str = Form(""), sentence: str = Form(""), form=Depends(whole_form)):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        if not hmac.compare_digest(csrf.encode(), user["csrf"].encode()):
            return HTMLResponse("Forbidden", status_code=403)
        actor, store = user["actor"], user["store_id"]
        with database() as conn:
            try:
                if action == "approve":
                    review.approve(conn, actor, store, item_id, seen, today(), sender)
                    done = "sent" if mode == "off" else f"sent_{mode}"
                elif action == "skip":
                    review.skip(conn, actor, store, item_id, today())
                    done = "skipped"
                elif action == "restore":
                    review.restore(conn, actor, store, item_id, today())
                    done = "restored"
                elif action == "edit":
                    review.edit(conn, actor, store, item_id, sentence, today(),
                                form.get("wording"), form.get("slot"), sender)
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
                                     typed={item_id: sentence}, status=422,
                                     picked=(item_id, form.get("wording"), form.get("slot")))
                return RedirectResponse(f"/?error={refused.code}#top", status_code=303)
        anchor = "top" if action != "edit" else f"item-{item_id}"
        return RedirectResponse(f"/?done={done}#{anchor}", status_code=303)

    def chat_page(request, user, conn, phone="", text="", exchange=None):
        return pages.TemplateResponse(request, "chat.html", {
            "store_name": review.store_name(conn, user["store_id"]), "csrf": user["csrf"],
            "samples": orders.samples(conn, user["store_id"], today()),
            "phone": phone, "text": text, "exchange": exchange, "whatsapp_mode": mode})

    @app.get("/chat", response_class=HTMLResponse)
    def chat(request: Request):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        with database() as conn:
            return chat_page(request, user, conn)

    @app.post("/chat", response_class=HTMLResponse)
    def chat_send(request: Request, csrf: str = Form(""), phone: str = Form(""),
                  text: str = Form("")):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        if not hmac.compare_digest(csrf.encode(), user["csrf"].encode()):
            return HTMLResponse("Forbidden", status_code=403)
        with database() as conn:
            exchange = orders.handle(conn, user["store_id"], phone, text, today())
            return chat_page(request, user, conn, phone, text, exchange)

    @app.get("/handoffs", response_class=HTMLResponse)
    def handoff_list(request: Request):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        with database() as conn:
            found = orders.handoffs(conn, user["store_id"])
            name = review.store_name(conn, user["store_id"])
        return pages.TemplateResponse(request, "handoffs.html", {
            "store_name": name, "csrf": user["csrf"], "handoffs": found, "whatsapp_mode": mode,
            "open_count": sum(h["status"] == "open" for h in found)})

    @app.post("/handoffs/{handoff_id}/done")
    def handoff_done(request: Request, handoff_id: int, csrf: str = Form("")):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        if not hmac.compare_digest(csrf.encode(), user["csrf"].encode()):
            return HTMLResponse("Forbidden", status_code=403)
        with database() as conn:
            if not orders.close(conn, user["actor"], user["store_id"], handoff_id):
                return HTMLResponse("Not found", status_code=404)
        return RedirectResponse("/handoffs", status_code=303)

    @app.get("/log", response_class=HTMLResponse)
    def history(request: Request):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        with database() as conn:            # the admin's log: entries of no shop
            entries = review.audit_entries(conn, user["store_id"])
        return pages.TemplateResponse(request, "log.html", {
            "entries": entries, "store_name": user["store_name"], "actions": ACTIONS,
            "details": {**BLOCKED, **ERRORS, **orders.REASONS}})

    add_transfers(app, pages, database, session, claude, voice)
    admin.add_admin(app, pages, database, session, today, Path(db_path).parent)
    if webhook:
        add_webhook(app, webhook, database, today, sender)
    return app


def add_transfers(app: FastAPI, pages, database, session, claude, voice) -> None:
    """Request 3's page and buttons (R-47 to R-53). The chat lives in the session."""

    def state(user) -> dict:
        return user.setdefault("transfer", {"chat": [], "shown": None,
                                            "request": transfers.Request(),
                                            "message": ""})

    def say(user, who: str, text: str) -> None:
        chat = state(user)["chat"]
        chat.append({"who": who, "text": text})
        del chat[:-MAX_CHAT_LINES]

    def signed_in(request: Request, csrf: str):
        """Return (user, None), or (None, the response that refuses)."""
        user = session(request)
        if not user:
            return None, RedirectResponse("/login", status_code=303)
        if not hmac.compare_digest(csrf.encode(), user["csrf"].encode()):
            return None, HTMLResponse("Forbidden", status_code=403)
        return user, None

    def card_of(conn, user, talk, catalog):
        if talk["shown"] is not None:                       # Claude picked the frames
            return transfers.card(conn, user["store_id"], talk["shown"], catalog)
        return transfers.result(conn, user["store_id"], talk["request"], catalog)

    def by_rules(conn, user, talk, message, catalog) -> str:
        understood, ambiguous, source = transfers.understand(message, talk["request"], catalog)
        found = transfers.result(conn, user["store_id"], understood, catalog)
        asked = transfers.question(message, catalog) if source == "question" else ""
        repeated = (source != "label" and not ambiguous and understood == talk["request"]
                    and understood != transfers.Request())
        talk["request"], talk["shown"] = understood, None
        return transfers.answer(understood, ambiguous, found, asked, catalog, repeated)

    def back(anchor: str = "latest"):
        return RedirectResponse(f"/transfers#{anchor}", status_code=303)

    @app.get("/transfers", response_class=HTMLResponse)
    def page(request: Request):
        user = session(request)
        if not user:
            return RedirectResponse("/login", status_code=303)
        talk = state(user)
        with database() as conn:
            found = card_of(conn, user, talk, transfers.Catalog.load(conn))
            incoming, outgoing = transfers.tasks(conn, user["store_id"])
            name = review.store_name(conn, user["store_id"])
        message, talk["message"] = talk["message"], ""      # a transcript is offered once
        return pages.TemplateResponse(request, "transfers.html", {
            "store_name": name, "csrf": user["csrf"],
            "agent_mode": "claude" if claude else "rules", "voice_available": voice is not None,
            "chat": talk["chat"], "message": message, "result": found,
            "max_message": transfers.MAX_MESSAGE,
            "samples": [{"text": text} for text in transfers.SAMPLES],
            "incoming": incoming, "outgoing": outgoing,
            "waiting_count": sum(t["status"] == "waiting" for t in incoming)})

    @app.post("/transfers")
    def send(request: Request, csrf: str = Form(""), message: str = Form("")):
        user, refused = signed_in(request, csrf)
        if refused:
            return refused
        message = message.strip()[:transfers.MAX_MESSAGE]
        if not message:
            return back()
        talk = state(user)
        with database() as conn:
            catalog = transfers.Catalog.load(conn)
            turn, failed = None, False
            if claude and message not in catalog.by_label:      # a button needs no model
                try:
                    turn = claude.reply(conn, user["store_id"], talk["chat"], message, catalog)
                except agent.AgentFailed:
                    failed = True
            if turn:
                talk["shown"] = turn.shown
                talk["request"] = agent.known_about(turn.shown, catalog)
                reply = turn.text
            else:
                reply = by_rules(conn, user, talk, message, catalog)
                if failed:
                    reply += " (Claude לא היה זמין: ענינו לפי כללים קבועים.)"
        say(user, "me", message)
        say(user, "agent", reply)
        return back()

    @app.post("/transfers/voice")
    def recording(request: Request, csrf: str = Form(""), audio: UploadFile = File(None)):
        user, refused = signed_in(request, csrf)
        if refused:
            return refused
        data = audio.file.read(speech.MAX_AUDIO + 1) if audio else b""
        problem, text = "", ""
        if voice is None:
            problem = "unavailable"
        elif len(data) > speech.MAX_AUDIO:
            problem = "too_large"
        else:
            try:
                text = voice.transcribe(data) if data else ""
                problem = "" if text else "empty"
            except speech.VoiceFailed:
                problem = "failed"
        if problem:
            say(user, "agent", VOICE_PROBLEMS[problem])
        else:               # record.js sends a mic recording on; an uploaded file waits (R-53)
            text = transfers.numerals(text)
            if len(text) > transfers.MAX_MESSAGE:           # never cut without saying so
                say(user, "agent", VOICE_CUT)
            state(user)["message"] = text[:transfers.MAX_MESSAGE]
        return back()

    @app.post("/transfers/reset")
    def reset(request: Request, csrf: str = Form("")):
        user, refused = signed_in(request, csrf)
        if refused:
            return refused
        user.pop("transfer", None)
        return back()

    @app.post("/transfers/create")
    def create(request: Request, csrf: str = Form(""), frame_id: str = Form(""),
               from_store: str = Form("")):
        user, refused = signed_in(request, csrf)
        if refused:
            return refused
        with database() as conn:
            try:
                label = transfers.create(conn, user["actor"], user["store_id"], frame_id,
                                         from_store)
            except transfers.TransferError as error:
                say(user, "agent", TRANSFER_REFUSED[str(error)])
                return back()
        asked = state(user)["request"]
        if transfers.frame_label(asked.model, asked.color, asked.size) == label:
            state(user)["request"] = transfers.Request()
        say(user, "agent", f"פתחתי בקשה: {label}. מחכים לאישור הסניף.")
        return back("outgoing")

    @app.post("/transfers/{transfer_id}/{action}")
    def decide(request: Request, transfer_id: int, action: str, csrf: str = Form("")):
        user, refused = signed_in(request, csrf)
        if refused:
            return refused
        status = {"confirm": "confirmed", "missing": "not_found"}.get(action)
        with database() as conn:
            if not status or not transfers.decide(conn, user["actor"], user["store_id"],
                                                  transfer_id, status):
                return HTMLResponse("Not found", status_code=404)
        return back("incoming")


def add_webhook(app: FastAPI, settings, database, today, sender=None) -> None:
    """Meta's address (R-45). No login: each request proves itself instead."""

    @app.get("/webhook/whatsapp")
    def verify(request: Request):
        query = request.query_params
        given = query.get("hub.verify_token", "")
        if (query.get("hub.mode") != "subscribe"
                or not hmac.compare_digest(given.encode(), settings.verify_token.encode())):
            return PlainTextResponse("Forbidden", status_code=403)
        return PlainTextResponse(query.get("hub.challenge", ""))

    def store_messages(payload) -> None:
        with database() as conn:
            hooks.process(conn, payload, settings.fallback_store, settings.phone_number_id,
                          today(), sender)

    @app.post("/webhook/whatsapp")
    async def receive(request: Request):
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_WEBHOOK_BYTES:
                return PlainTextResponse("Too large", status_code=413)
        if not hooks.signature_ok(bytes(body), request.headers.get("x-hub-signature-256", ""),
                                  settings.app_secret):
            return PlainTextResponse("Forbidden", status_code=403)
        try:
            payload = json.loads(bytes(body))
        except ValueError:
            return PlainTextResponse("Bad request", status_code=400)
        await run_in_threadpool(store_messages, payload)    # an error: Meta tries again
        return PlainTextResponse("ok")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the store manager's screen.")
    parser.add_argument("--db", type=Path, default=Path("var/clear_optics.db"))
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=None)
    parser.add_argument("--host", default="127.0.0.1",
                        help="0.0.0.0 lets a phone on the same Wi-Fi connect (no HTTPS)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--real", action="store_true", help="draft with Claude (costs money)")
    parser.add_argument("--env-file", type=Path, default=ENV_FILE,
                        help="where the settings are read from")
    args = parser.parse_args(argv)

    try:
        config = whatsapp.load(whatsapp.environment(args.env_file, os.environ))
        if config.mode == "live":
            if args.as_of:          # real customers: dates must be real too
                print(f"Live mode uses today's date, not --as-of {args.as_of}.")
                args.as_of = None
            config.sender.verify_templates()
    except whatsapp.WhatsAppMisconfigured as error:
        print(error, file=sys.stderr)
        return 1

    # Claude and voice settings: .env or the environment, which wins.
    extra = settings.read(args.env_file, os.environ, (*drafting.CLAUDE_SETTINGS, "WHISPER_"))
    conn = db.connect(args.db)
    try:
        if not conn.execute("SELECT 1 FROM stores").fetchone():
            importer.import_data(conn, args.data, args.as_of or date.today())
        # A database from an earlier version has no date on its lab orders.
        importer.fill_lab_dates(conn, args.data, args.as_of or date.today())
        importer.fill_inventory(conn, args.data)
        admin_code = users.ensure_admin(conn)
        stores = conn.execute("SELECT store_id, name FROM stores ORDER BY store_id").fetchall()
        # Docker has no command line to add --real to: a setting switches it on.
        real = args.real or extra.get("CLEAR_OPTICS_REAL_DRAFTS") == "1"
        adapter = drafting.claude_from(extra) if real else drafting.FakeAdapter()
    except (importer.ImportAborted, drafting.AdapterMisconfigured) as error:
        print(error, file=sys.stderr)
        return 1
    finally:
        conn.close()

    if config.webhook and config.webhook.fallback_store not in {s["store_id"] for s in stores}:
        print("WHATSAPP_FALLBACK_STORE is not a store in the data", file=sys.stderr)
        return 1

    if admin_code:
        print(f"First start. Admin code, shown once: {admin_code}")
        print("Sign in as הנהלת הרשת and create the other users.")
    else:
        print("Sign in with your personal code. Admin code lost: python -m app.users"
              " --new-admin-code")
    if config.mode == "test":
        print("WhatsApp TEST MODE: approved messages go to WHATSAPP_TEST_RECIPIENT only.")
    if config.mode == "live":
        print("WhatsApp LIVE MODE: approved messages go to real customers.")
    if real:
        print("Renewal sentences: Claude writes them when a list is first opened. Billed.")
    if config.webhook:
        print("Incoming WhatsApp messages: /webhook/whatsapp (needs a public HTTPS address).")
        if config.sender:
            who = "customers" if config.mode == "live" else "the test phone only"
            print(f"Their questions are answered automatically with fixed texts ({who}).")
    claude = None
    if extra.get("ANTHROPIC_API_KEY"):
        try:
            claude = agent.TransferAgent(extra["ANTHROPIC_API_KEY"],
                                         model=drafting.model_from(extra))
            print("Transfer agent: Claude holds the chat. Each message is billed.")
        except ImportError:
            print("ANTHROPIC_API_KEY is set but 'anthropic' is not installed: using rules.")
    voice = speech.WhisperVoice.load(extra.get("WHISPER_MODEL") or speech.DEFAULT_MODEL,
                                     args.db.parent / "models")
    print(f"Open http://127.0.0.1:{args.port}", flush=True)

    import uvicorn
    uvicorn.run(create_app(args.db, None, args.as_of, adapter, config.sender, config.webhook,
                           claude, voice),
                host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
