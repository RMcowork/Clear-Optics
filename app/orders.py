"""Order-status assistant (request 2), rules only (R-36 to R-41).

Used by the simulated chat and by the WhatsApp webhook (R-46); no model is called
and nothing is sent from here. It answers only when the message is clearly a status question from the phone on the order; everything
else goes to a person. "Clearly" means every word is a known status-question
word, so an unexpected word sends the message to staff. The eyesight and
complaint lists only choose who it goes to; safety does not depend on them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime

from app import importer, review

STAGES_IN_PROGRESS = ("התקבלה במעבדה", "בחיתוך עדשות", "בציפוי", "בבקרת איכות", "בדרך לחנות")
STAGE_READY = "מוכנה לאיסוף"
MAX_QUESTION = 200           # longer is not a plain status question
MAX_KEPT = 500               # of a message kept for staff
ASSISTANT = "order-assistant"

# Why a message went to a person, as staff read it.
REASONS = {
    "removal_request": "בקשת הסרה מדיוור",
    "eyesight_question": "שאלה על הראייה או המרשם: לאופטומטריסט",
    "complaint": "תלונה",
    "order_not_on_phone": "מספר הזמנה שלא רשום על הטלפון הזה",
    "unknown_phone": "מספר טלפון לא מזוהה",
    "not_status": "לא שאלה ברורה על מצב הזמנה",
    "no_open_order": "אין הזמנה פתוחה על המספר",
    "delayed": "הזמנה מתעכבת",
    "unknown_stage": "שלב לא מוכר בקובץ המעבדה",
    "no_file_date": "לא ידוע לאיזה יום נכון קובץ המעבדה",
    "not_text": "הודעה שאינה טקסט (תמונה, קול או קובץ)",
    "awaiting_reply": "שאלה על מצב הזמנה: ממתינה למענה",
    "reply_failed": "התשובה ללקוח לא נשלחה, או שלא ברור אם הגיעה",
}

# Replies to a handed-off message. They depend on the text only, never on whether
# an order exists, so they reveal nothing to someone who is not on the order.
HANDED_OFF = "העברנו את הפנייה לצוות, ויחזרו אליך."
REPLIES = {
    "eyesight_question": "שאלה על הראייה או על המרשם עוברת לאופטומטריסט. " + HANDED_OFF,
    "complaint": "מצטערים לשמוע. " + HANDED_OFF,
    "removal_request": "קיבלנו את בקשת ההסרה. " + HANDED_OFF,   # also when the phone is unknown
}

READY, IN_PROGRESS, LATE = "מוכנה לאיסוף", "בתהליך", "באיחור"
OTHER_PHONE = "מספר שאינו על ההזמנה"
UNUSED_PHONE = "050-000-9999"        # in the fictional range, not in the sample data

_ORDER_NUMBER = re.compile(r"(?<![0-9A-Za-z])(?:[Oo]-?)?([0-9]{5})(?![0-9A-Za-z])")
_NUMBER_PHRASE = re.compile(r"מספר ה?הזמנה|ה?הזמנה מספר")
_PUNCTUATION = re.compile(r"[?!.,;:…\"'״׳()\-–־]")
_ORDER_MARK = "№"

_CUES = set("איפה היכן מתי מצב סטטוס קורה עומד עומדת עומדים מוכן מוכנה מוכנים מוכנות"
            " יגיע תגיע יגיעו הגיע הגיעה הגיעו לאסוף".split())
_OBJECTS = set("משקפיים המשקפיים משקפים המשקפים הזמנה ההזמנה".split()) | {_ORDER_MARK}
_OTHER_WORDS = set("היי הי שלום בוקר ערב טוב צהריים טובים תודה רבה בבקשה אשמח רציתי רוצה לדעת"
                   " לבדוק לשאול אפשר תוכלו לעדכן אותי עדכון יש מה עם של על את שלי כבר זה הם הן"
                   " אם האם לי נמצא נמצאת נמצאים נמצאות יהיה תהיה יהיו".split())
_REMOVAL = {"הסר", "הסרה", "להסיר", "הסירו", "תסירו"}
_POLITE = {"היי", "הי", "שלום", "בבקשה", "תודה", "רבה", "אותי"}      # may surround a removal
_EYESIGHT = re.compile(r"ראיי|ראיה|רואה|לראות|עין|עיני|מרשם|מספר|צילינדר|דיופטר|מולטיפוקל|"
                       r"כאב|כואב|טשטוש|מטושטש|סחרחור|בדיקה")
_COMPLAINT = re.compile(r"תלונה|גרוע|מאוכזב|כועס|שבור|נשבר|סדוק|שרוט|פגום|החזר|לבטל|ביטול|"
                        r"איחור|מאחר|מתעכב|מחכה|עדיין לא|עוד לא|למה|לא הגיע|לא מרוצה|מנהל")


@dataclass
class Exchange:
    question: str
    reply: str
    handed_off: bool
    store_id: str = ""
    customer_id: str = ""
    topic: str = ""          # the order ids answered, or why it went to a person
    new: bool = True         # False: the same case is already waiting for staff


def _day(value: str) -> str:
    d = date.fromisoformat(value)
    return f"{d.day}.{d.month}.{d.year}"


def normalize_phone(phone: str) -> str:
    """The form the customer table holds (050-000-0000), or "" if unreadable."""
    digits = re.sub(r"[ \-().]", "", phone or "")
    digits = re.sub(r"^\+?972", "0", digits)
    match = importer.PHONE.match(digits)
    return "-".join(match.groups()) if match else ""


def _read(text: str) -> tuple:
    """Return (order numbers mentioned, the words without them)."""
    text = text.replace(_ORDER_MARK, "?" + _ORDER_MARK + "x")     # typed by the sender
    numbers = list(dict.fromkeys(f"O-{n}" for n in _ORDER_NUMBER.findall(text)))
    text = _ORDER_NUMBER.sub(f" {_ORDER_MARK} ", text)
    text = _NUMBER_PHRASE.sub("הזמנה", text)
    return numbers, _PUNCTUATION.sub(" ", text).split()


def _topic(text: str, words: list) -> str:
    """"" for a clear status question, otherwise why it goes to a person."""
    plain = " ".join(words)
    core = [w for w in words if w not in _POLITE]
    if len(core) == 1 and core[0] in _REMOVAL:
        return "removal_request"
    if _EYESIGHT.search(plain):
        return "eyesight_question"
    if _COMPLAINT.search(plain):
        return "complaint"
    asks = any(w in _CUES for w in words) or "מה עם" in plain
    known = all(w in _CUES or w in _OBJECTS or w in _OTHER_WORDS for w in words)
    if len(text) <= MAX_QUESTION and known and asks and any(w in _OBJECTS for w in words):
        return ""
    return "not_status"


def _order_problem(order, today: date) -> str:
    if order["stage"] != STAGE_READY and order["stage"] not in STAGES_IN_PROGRESS:
        return "unknown_stage"
    if order["stage"] != STAGE_READY and date.fromisoformat(order["expected_date"]) < today:
        return "delayed"
    if not order["last_update"]:
        return "no_file_date"
    return ""


def _status_line(order) -> str:
    as_of = f"המידע נכון ל-{_day(order['last_update'])}."
    if order["stage"] == STAGE_READY:
        return (f"ההזמנה {order['order_id']} מוכנה לאיסוף. אוספים מ: {order['store_name']}."
                f" {as_of}")
    return (f"ההזמנה {order['order_id']}: {order['stage']}. מועד צפוי:"
            f" {_day(order['expected_date'])}. {as_of}")


def _orders(conn, where: str, values: tuple) -> list:
    return conn.execute(
        "SELECT o.*, c.phone, c.first_name, c.last_name, s.name AS store_name"
        " FROM lab_orders o JOIN customers c USING (customer_id)"
        " JOIN stores s ON s.store_id = o.store_id"
        f" WHERE {where} ORDER BY o.order_date, o.order_id", values).fetchall()


def _summary(text: str, mine: list, mentioned: list, foreign) -> str:
    lines = [f"ההודעה: {text[:MAX_KEPT]}"]
    if foreign is not None:
        lines.append(f"ההזמנה {foreign['order_id']} רשומה על מספר אחר."
                     " לא למסור פרטים לפני זיהוי.")
    elif mentioned and not {o["order_id"] for o in mine}.issuperset(mentioned):
        lines.append("מספר ההזמנה שנכתב לא נמצא.")
    for order in mine:
        lines.append(f"{order['first_name']} {order['last_name']} · {order['order_id']} ·"
                     f" {order['stage']} · מועד צפוי {_day(order['expected_date'])}")
    return "\n".join(lines)


def handle(conn, store_id: str, phone: str, text: str, today: date, can_reply: bool = True,
           kind: str = "text", simulated: bool = True) -> Exchange | None:
    """Answer one message, or hand it to a person. None for an empty message.

    `store_id` is the logged-in store, or the fallback store of the real channel,
    used only when the order is unknown (R-40). Without `can_reply` (R-46) no
    answer will go out, so a status question waits for staff. With `simulated`
    False the caller sends the reply and logs what happened.
    """
    text = (text or "").strip()
    if kind != "text":
        text = f"({kind})"
    if not text:
        return None
    number = normalize_phone(phone)
    mentioned, words = _read(text)
    mine = _orders(conn, "c.phone = ?", (number,)) if number else []
    by_id = {o["order_id"]: o for o in mine}
    strangers = [n for n in mentioned if n not in by_id]
    found = _orders(conn, "o.order_id = ?", (strangers[0],)) if strangers else []
    foreign = found[0] if found else None
    known = bool(number) and conn.execute(
        "SELECT 1 FROM customers WHERE phone = ?", (number,)).fetchone() is not None

    reason = _topic(text, words) if kind == "text" else "not_text"
    if reason in ("", "not_status"):
        if strangers:
            reason = "order_not_on_phone"
        elif not known:
            reason = "unknown_phone"
    wanted = [by_id[n] for n in mentioned if n in by_id] or mine
    problem = None
    if not reason:
        if not wanted:
            reason = "no_open_order"
        for order in wanted:
            found_problem = _order_problem(order, today)
            if found_problem:
                reason, problem = found_problem, order
                break

    suggested = ""
    if not reason and not can_reply:
        reason, suggested = "awaiting_reply", "\n".join(_status_line(o) for o in wanted)
        problem = wanted[0]

    if not reason:
        ids = ", ".join(o["order_id"] for o in wanted)
        first = wanted[0]
        if simulated:
            with conn:
                review.log(conn, ASSISTANT, first["store_id"], first["customer_id"],
                           "order_status_answered", ids)
        return Exchange(text, "\n".join(_status_line(o) for o in wanted), False,
                        first["store_id"], first["customer_id"], ids)

    # The order in question, which also decides whose handoff it is (R-40).
    subject = problem or foreign or (wanted[0] if wanted else None)
    owner = subject["store_id"] if subject is not None else store_id
    order_id = subject["order_id"] if subject is not None else ""
    customer = "" if subject is None or foreign is not None else subject["customer_id"]
    kept = number or (phone or "").strip()[:20]
    summary = _summary(text, [] if foreign is not None else wanted, mentioned, foreign)
    if suggested:
        summary += f"\nתשובה מוצעת: {suggested}"
    with conn:
        if reason == "removal_request":                                    # R-15
            for row in conn.execute("SELECT customer_id, home_store FROM customers"
                                    " WHERE phone = ?", (number,)).fetchall():
                conn.execute("INSERT OR IGNORE INTO unsubscribes VALUES (?, ?)",
                             (row["customer_id"], today.isoformat()))
                review.log(conn, ASSISTANT, row["home_store"], row["customer_id"],
                           "unsubscribed")
        repeated = conn.execute(
            "SELECT 1 FROM handoffs WHERE status = 'open' AND store_id = ? AND phone = ?"
            " AND reason = ? AND summary = ?", (owner, kept, reason, summary)).fetchone()
        if not repeated:
            conn.execute(
                "INSERT INTO handoffs (created_at, store_id, reason, order_id, phone,"
                " summary, status) VALUES (?, ?, ?, ?, ?, ?, 'open')",
                (datetime.now().isoformat(timespec="seconds"), owner, reason, order_id,
                 kept, summary))
            review.log(conn, ASSISTANT, owner, customer, "handoff_created", reason)
    return Exchange(text, REPLIES.get(reason, HANDED_OFF), True, owner, customer, reason,
                    not repeated)


def reply_failed(conn, exchange: Exchange, phone: str) -> None:
    """A status answer that did not go out: a person has to answer."""
    summary = f"ההודעה: {exchange.question[:MAX_KEPT]}\nתשובה מוצעת: {exchange.reply}"
    conn.execute(
        "INSERT INTO handoffs (created_at, store_id, reason, order_id, phone, summary, status)"
        " VALUES (?, ?, 'reply_failed', ?, ?, ?, 'open')",
        (datetime.now().isoformat(timespec="seconds"), exchange.store_id,
         exchange.topic.split(",")[0], normalize_phone(phone), summary))


def samples(conn, store_id: str, today: date) -> list:
    """Phones to try in the simulated chat: one order of each kind in this store."""
    all_orders = _orders(conn, "1 = 1", ())
    per_phone: dict = {}
    for order in all_orders:
        per_phone[order["phone"]] = per_phone.get(order["phone"], 0) + 1
    found: dict = {}
    for order in all_orders:
        # One order per phone, so asking about it behaves as the note says.
        if order["store_id"] != store_id or per_phone[order["phone"]] > 1:
            continue
        problem = _order_problem(order, today)
        note = {"delayed": LATE,
                "": READY if order["stage"] == STAGE_READY else IN_PROGRESS}.get(problem)
        if note:
            found.setdefault(note, {"phone": order["phone"], "order_id": order["order_id"],
                                    "note": note})
    result = [found[note] for note in (IN_PROGRESS, READY, LATE) if note in found]
    if result:
        result.append({"phone": UNUSED_PHONE, "order_id": result[0]["order_id"],
                       "note": OTHER_PHONE})
    return result


def handoffs(conn, store_id: str) -> list:
    """This store's handoffs, open ones first, newest first."""
    rows = conn.execute(
        "SELECT * FROM handoffs WHERE store_id = ?"
        " ORDER BY status = 'done', handoff_id DESC", (store_id,))
    return [{"handoff_id": r["handoff_id"], "created": r["created_at"],
             "reason": REASONS.get(r["reason"], r["reason"]), "order_id": r["order_id"],
             "phone": r["phone"], "summary": r["summary"], "status": r["status"]}
            for r in rows]


def close(conn, actor: str, store_id: str, handoff_id: int) -> bool:
    """Mark as handled. False if this store has no such handoff (R-12)."""
    with conn:
        row = conn.execute("SELECT status FROM handoffs WHERE handoff_id = ? AND store_id = ?",
                           (handoff_id, store_id)).fetchone()
        if not row:
            return False
        if row["status"] == "open":
            conn.execute("UPDATE handoffs SET status = 'done' WHERE handoff_id = ?",
                         (handoff_id,))
            review.log(conn, actor, store_id, "", "handoff_done")
    return True
