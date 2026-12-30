"""The manager's decisions on a weekly list (R-11 to R-16, R-23, R-25).

The list is saved when it is first opened and stays the same all week, so a
customer's slot does not move after another message is sent. Every action is
checked here, on the server; the screen is not trusted.

Sending is simulated unless a sender is given (R-35, R-43): the message is only
recorded and nothing leaves the computer.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app import drafting, eligibility, templates, whatsapp
from app.slots import Slot, free_slots


class ActionError(Exception):
    """The action was refused. `code` picks the sentence shown to the manager."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class NotFound(Exception):
    """No such item in this manager's store (R-12)."""


@dataclass
class Item:
    item_id: int
    customer_id: str
    status: str
    reason: str
    first_name: str
    last_name: str
    masked_phone: str
    consent_date: str
    due_date: str            # exam date, or the day the lenses run out
    sentence: str
    model: str
    message: str             # exactly what would be, or was, sent
    token: str               # fingerprint of `message`
    blocked: str             # why it cannot be sent now, or ""
    unsubscribed: bool
    wording: str             # id of the chosen wording (R-63)
    wordings: list           # [{id, label}] the manager may pick
    slot: str                # id of the suggested time, "" for none (R-64)
    slots: list              # [{value, label}], "no time" first


NO_TIME = "בלי מועד מוצע"


def offered(reason: str, sender=None) -> list:
    """The wordings that may be picked. Live: only those with a template at Meta."""
    every = list(templates.WORDINGS[reason])
    if getattr(sender, "mode", None) != "live":
        return every
    extra = getattr(sender, "extra", ())
    return [w for w in every if w == templates.STANDARD or (reason, w) in extra]


def _wording(row, sender) -> str:
    """The saved choice, unless it may no longer be sent."""
    return row["wording"] if row["wording"] in offered(row["reason"], sender) else templates.STANDARD


def log(conn, actor, store_id, customer_id, action, detail="") -> None:
    conn.execute(
        "INSERT INTO audit_log (at, actor, store_id, customer_id, action, detail)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (datetime.now().isoformat(timespec="seconds"), actor, store_id, customer_id,
         action, detail))


def fingerprint(message: str) -> str:
    return hashlib.sha256(message.encode()).hexdigest()[:16]


def store_name(conn, store_id: str) -> str:
    row = conn.execute("SELECT name FROM stores WHERE store_id = ?", (store_id,)).fetchone()
    if not row:
        raise NotFound(store_id)
    return row["name"]


def ensure_list(conn, store_id: str, as_of: date, adapter) -> str:
    """Build and save this week's list for one store, once. Returns the week."""
    week = eligibility.week_start(as_of).isoformat()
    if conn.execute("SELECT 1 FROM weekly_lists WHERE week_start = ? AND store_id = ?",
                    (week, store_id)).fetchone():
        return week
    # One computation: drafting is slow with a real model, and a removal may arrive meanwhile.
    lists = eligibility.build_weekly_lists(conn, as_of)
    store = lists[store_id]
    drafts = drafting.draft_lists(conn, as_of, adapter, store_id, lists=lists)[store_id]
    left_out = Counter(store.excluded)
    left_out["control"] = len(store.control)
    left_out["over_cap"] = len(store.over_cap)
    with conn:
        for draft in drafts:
            c = draft.candidate
            due = c.supply_end if c.reason == "lenses" else c.exam_date
            conn.execute(
                "INSERT OR IGNORE INTO list_items (week_start, store_id, customer_id, reason,"
                " due_date, sentence, model, slot_id, slot_date, slot_time, status, message)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', '')",
                (week, store_id, c.customer_id, c.reason, due.isoformat(), draft.sentence,
                 draft.model,
                 c.slot.slot_id if c.slot else "", c.slot.date if c.slot else "",
                 c.slot.time if c.slot else ""))
        conn.execute("INSERT OR IGNORE INTO weekly_lists VALUES (?, ?, ?, ?)",
                     (week, store_id, datetime.now().isoformat(timespec="seconds"),
                      json.dumps(left_out)))
        log(conn, "system", store_id, "", "list_created", f"{len(drafts)} לקוחות")
    return week


def _current_slot(conn, row, as_of: date):
    """The saved slot, only while it is still free and in the future (R-20)."""
    if not row["slot_id"]:
        return None
    free = conn.execute(
        "SELECT 1 FROM calendar_slots WHERE slot_id = ? AND store_id = ? AND date = ?"
        " AND time = ? AND status = 'free' AND date > ?",
        (row["slot_id"], row["store_id"], row["slot_date"], row["slot_time"],
         as_of.isoformat())).fetchone()
    return Slot(row["slot_id"], row["slot_date"], row["slot_time"]) if free else None


def _blocked(assessment, reason: str) -> str:
    """Why a saved row may not be sent now, or "" (R-14)."""
    if assessment is None:
        return "gone"
    if assessment.excluded:
        return assessment.excluded
    return "" if assessment.candidate.reason == reason else "reason_changed"


def _item(conn, row, name_of_store, assessment, unsubscribed, as_of, sender, free) -> Item:
    customer = conn.execute("SELECT * FROM customers WHERE customer_id = ?",
                            (row["customer_id"],)).fetchone()
    first = customer["first_name"] if customer else ""
    message, wording, slot_id = row["message"], row["wording"], row["slot_id"]
    blocked = ""
    if row["status"] in ("pending", "skipped"):
        blocked = _blocked(assessment, row["reason"])
        wording = _wording(row, sender)
        slot = _current_slot(conn, row, as_of)
        slot_id = slot.slot_id if slot else ""
        if customer:
            _, message = templates.render(row["reason"], first, name_of_store, row["sentence"],
                                          slot, wording)
    choosing = row["status"] == "pending"
    phone = customer["phone"] if customer else ""
    return Item(
        item_id=row["item_id"], customer_id=row["customer_id"], status=row["status"],
        reason=row["reason"], first_name=first,
        last_name=customer["last_name"] if customer else "",
        masked_phone=f"{phone[:3]}-•••-{phone[-4:]}" if phone else "",
        consent_date=customer["consent_date"] if customer else "",
        due_date=row["due_date"], sentence=row["sentence"], model=row["model"],
        message=message, token=fingerprint(message), blocked=blocked,
        unsubscribed=row["customer_id"] in unsubscribed,
        wording=wording, slot=slot_id,
        wordings=[{"id": w, "label": templates.WORDINGS[row["reason"]][w]}
                  for w in offered(row["reason"], sender)] if choosing else [],
        slots=[{"value": "", "label": NO_TIME},
               *({"value": s.slot_id, "label": templates.when_text(s)} for s in free)]
        if choosing else [])


def _assessments(conn, as_of: date) -> dict:
    return {a.customer_id: a for a in eligibility.assess(conn, as_of)}


def view(conn, store_id: str, as_of: date, sender=None) -> dict:
    """Everything the screen shows for one store this week."""
    week = eligibility.week_start(as_of)
    name = store_name(conn, store_id)
    assessed = _assessments(conn, as_of)
    unsubscribed = {r[0] for r in conn.execute("SELECT customer_id FROM unsubscribes")}
    rows = conn.execute(
        "SELECT * FROM list_items WHERE week_start = ? AND store_id = ? ORDER BY item_id",
        (week.isoformat(), store_id)).fetchall()
    free = free_slots(conn, store_id, as_of)
    items = [_item(conn, r, name, assessed.get(r["customer_id"]), unsubscribed, as_of, sender, free)
             for r in rows]
    saved = conn.execute("SELECT left_out FROM weekly_lists WHERE week_start = ? AND store_id = ?",
                         (week.isoformat(), store_id)).fetchone()
    return {
        "store_name": name,
        "week_start": week,
        "week_end": week + timedelta(days=6),
        "today": as_of.isoformat(),
        "items": items,
        "left_out": json.loads(saved["left_out"]) if saved else {},
        "drafted_by": {r["model"] for r in rows},
        "counts": Counter(i.status for i in items),
    }


def _row(conn, store_id: str, item_id: int, as_of: date):
    row = conn.execute("SELECT * FROM list_items WHERE item_id = ? AND store_id = ?",
                       (item_id, store_id)).fetchone()
    if not row:
        raise NotFound(item_id)
    if row["week_start"] != eligibility.week_start(as_of).isoformat():
        raise ActionError("expired")                       # R-16
    return row


def _change(conn, row, allowed: tuple, **values) -> None:
    """Update only if the item is still in an allowed state (double taps, two tabs)."""
    columns = ", ".join(f"{name} = ?" for name in values)    # names come from this file
    marks = ", ".join("?" * len(allowed))
    changed = conn.execute(
        f"UPDATE list_items SET {columns} WHERE item_id = ? AND status IN ({marks})",
        (*values.values(), row["item_id"], *allowed)).rowcount
    if changed != 1:
        raise ActionError("already_handled")


def approve(conn, actor: str, store_id: str, item_id: int, seen: str, as_of: date,
            sender=None) -> str:
    """Approve and send one message. `seen` is the token shown on screen.

    Without a `sender` the send is simulated. In test mode (R-35) the text goes to
    the tester's phone. In live mode (R-43) a template goes to the customer. A
    refused send leaves the item pending. An unanswered live send does not: it
    may have arrived, so it is never offered again.
    """
    row = _row(conn, store_id, item_id, as_of)
    if row["status"] != "pending":
        raise ActionError("already_handled")
    name = store_name(conn, store_id)
    assessment = _assessments(conn, as_of).get(row["customer_id"])
    blocked = _blocked(assessment, row["reason"])          # R-14: checked again now
    if not blocked and row["sentence"]:
        data = drafting.DraftInput.from_candidate(assessment.candidate, name)
        brands = {r[0] for r in conn.execute("SELECT DISTINCT brand FROM frames")}
        if drafting.check_sentence(row["sentence"], data, brands):     # R-13
            blocked = "bad_sentence"
    if blocked:
        with conn:
            log(conn, actor, store_id, row["customer_id"], "send_blocked", blocked)
        raise ActionError("blocked")

    customer = conn.execute("SELECT first_name, phone FROM customers WHERE customer_id = ?",
                            (row["customer_id"],)).fetchone()
    variant, params, message = templates.call(
        row["reason"], customer["first_name"], name, row["sentence"],
        _current_slot(conn, row, as_of), _wording(row, sender))
    mode = getattr(sender, "mode", "test") if sender else "off"
    if mode == "live" and customer["phone"].startswith(whatsapp.FICTIONAL_PREFIX):
        with conn:
            log(conn, actor, store_id, row["customer_id"], "send_blocked", "fictional_number")
        raise ActionError("fictional_number")
    if fingerprint(message) != seen:
        raise ActionError("changed")                       # approval is of an exact text
    unanswered = None
    try:
        with conn:          # an error inside undoes the status change
            _change(conn, row, ("pending",), status="sent", message=message)
            conn.execute("INSERT OR IGNORE INTO message_history VALUES (?, ?, 'renewal')",
                         (row["customer_id"], as_of.isoformat()))
            try:
                if mode == "live":
                    sender.send(customer["phone"], variant, params)
                elif sender:
                    sender.send(message)
            except whatsapp.SendFailed as failed:
                if not (mode == "live" and failed.code == "send_unknown"):
                    raise
                unanswered = failed
            if unanswered:
                log(conn, actor, store_id, row["customer_id"], "send_unknown", unanswered.reason)
            else:
                sent_as = {"off": "simulated"}.get(mode, mode)
                log(conn, actor, store_id, row["customer_id"], f"approved_and_sent_{sent_as}",
                    message)
    except whatsapp.SendFailed as failed:
        with conn:
            log(conn, actor, store_id, row["customer_id"], "send_failed", failed.reason)
        raise ActionError(failed.code) from None
    if unanswered:
        raise ActionError("send_unknown_live")
    return customer["first_name"]


def skip(conn, actor: str, store_id: str, item_id: int, as_of: date) -> None:
    row = _row(conn, store_id, item_id, as_of)
    with conn:
        _change(conn, row, ("pending",), status="skipped")
        log(conn, actor, store_id, row["customer_id"], "skipped")


def restore(conn, actor: str, store_id: str, item_id: int, as_of: date) -> None:
    row = _row(conn, store_id, item_id, as_of)
    with conn:
        _change(conn, row, ("skipped",), status="pending")
        log(conn, actor, store_id, row["customer_id"], "restored")


def edit(conn, actor: str, store_id: str, item_id: int, sentence: str, as_of: date,
         wording: str | None = None, slot_id: str | None = None, sender=None) -> None:
    """Change the personal sentence, the wording and the suggested time.

    An empty sentence means the plain template; `slot_id` "" means no time. None
    leaves that choice as it is. The fixed words are never taken from the screen.
    """
    row = _row(conn, store_id, item_id, as_of)
    sentence = sentence.strip()
    name = store_name(conn, store_id)
    before_wording = _wording(row, sender)
    before = _current_slot(conn, row, as_of)
    wording = before_wording if wording is None else wording
    if wording not in offered(row["reason"], sender):
        raise ActionError("bad_wording")
    slot = before
    if slot_id is not None:
        slot = next((s for s in free_slots(conn, store_id, as_of) if s.slot_id == slot_id), None)
        if slot_id and not slot:
            raise ActionError("slot_taken")
    if sentence:
        assessment = _assessments(conn, as_of).get(row["customer_id"])
        if assessment is None or assessment.candidate is None:
            raise ActionError("blocked")
        data = drafting.DraftInput.from_candidate(assessment.candidate, name)
        brands = {r[0] for r in conn.execute("SELECT DISTINCT brand FROM frames")}
        problem = drafting.check_sentence(sentence, data, brands)          # R-13
        if not problem:     # a sentence that does not fit would be dropped without a word
            first = conn.execute("SELECT first_name FROM customers WHERE customer_id = ?",
                                 (row["customer_id"],)).fetchone()["first_name"]
            variant, _, _ = templates.call(row["reason"], first, name, sentence, slot, wording)
            problem = "" if variant.endswith("_note") else "no_room"
        if problem:
            with conn:
                log(conn, actor, store_id, row["customer_id"], "edit_refused", problem)
            raise ActionError(problem)

    changes = []
    if sentence != row["sentence"]:
        changes.append(f"{row['sentence']} -> {sentence}")
    labels = templates.WORDINGS[row["reason"]]
    if wording != before_wording:
        changes.append(f"נוסח: {labels[before_wording]} -> {labels[wording]}")
    if slot != before:
        said = [templates.when_text(s) if s else NO_TIME for s in (before, slot)]
        changes.append(f"מועד: {said[0]} -> {said[1]}")
    values = {"sentence": sentence, "wording": wording}
    if slot_id is not None:
        values.update(slot_id=slot.slot_id if slot else "", slot_date=slot.date if slot else "",
                      slot_time=slot.time if slot else "")
    with conn:
        _change(conn, row, ("pending",), **values)
        log(conn, actor, store_id, row["customer_id"], "edited", " · ".join(changes))


def unsubscribe(conn, actor: str, store_id: str, item_id: int, as_of: date) -> None:
    """Record a removal request: immediately and for good (R-15).

    Allowed for any item of the store, including last week's and already sent ones.
    """
    row = conn.execute("SELECT * FROM list_items WHERE item_id = ? AND store_id = ?",
                       (item_id, store_id)).fetchone()
    if not row:
        raise NotFound(item_id)
    with conn:
        conn.execute("INSERT OR IGNORE INTO unsubscribes VALUES (?, ?)",
                     (row["customer_id"], as_of.isoformat()))
        conn.execute("UPDATE list_items SET status = 'unsubscribed'"
                     " WHERE item_id = ? AND status IN ('pending', 'skipped')", (item_id,))
        log(conn, actor, store_id, row["customer_id"], "unsubscribed")


def audit_entries(conn, store_id: str, limit: int = 200) -> list:
    """Newest first. `actor` is the person's name where there is an account."""
    rows = conn.execute(
        "SELECT a.*, c.first_name, c.last_name, u.name AS person FROM audit_log a"
        " LEFT JOIN customers c USING (customer_id)"
        " LEFT JOIN users u ON a.actor = 'user-' || u.user_id"
        " WHERE a.store_id = ? ORDER BY entry_id DESC LIMIT ?", (store_id, limit)).fetchall()
    return [{**dict(row), "actor": row["person"] or row["actor"]} for row in rows]
