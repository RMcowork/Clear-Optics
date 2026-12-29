"""Incoming WhatsApp events (R-45, R-46).

A customer's own message may be answered, with the fixed wording in
`app/orders.py`. Nothing here starts a conversation: a send needs a new incoming
message, and goes only to the number it came from.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import date, datetime

from app import orders, review, whatsapp

# Kinds a person wrote or recorded. A reaction or a system notice gets no reply.
ANSWERED_KINDS = ("text", "audio", "image", "video", "document")


def signature_ok(body: bytes, header: str, app_secret: str) -> bool:
    """Meta signs the raw body with the app secret."""
    expected = "sha256=" + hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), header.encode("utf-8", "replace"))


def _list(value) -> list:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def messages(payload, phone_number_id: str = ""):
    """Yield (message id, sender, type, text) for each incoming message."""
    for entry in _list(_dict(payload).get("entry")):
        for change in _list(entry.get("changes")):
            value = _dict(change.get("value"))
            number = str(_dict(value.get("metadata")).get("phone_number_id", ""))
            if change.get("field") != "messages" or (phone_number_id and number
                                                     != phone_number_id):
                continue
            for message in _list(value.get("messages")):
                message_id, kind = message.get("id"), message.get("type")
                if isinstance(message_id, str) and message_id and isinstance(kind, str):
                    body = _dict(message.get("text")).get("body")
                    sender = message.get("from")      # absent for some users
                    yield (message_id[:200], sender if isinstance(sender, str) else "",
                           kind[:30], body if isinstance(body, str) else "")


def process(conn, payload, fallback_store: str, phone_number_id: str, today: date,
            replier=None) -> int:
    """Handle new messages. Returns how many were new.

    `replier` is the sender of the current mode, or None when nothing may go out.
    The message id and its handoff are saved together, so a message that could
    not be handled is handled when Meta delivers it again. The reply is sent after
    that, once, so a repeat never sends twice.
    """
    handled = 0
    for message_id, sender, kind, text in messages(payload, phone_number_id):
        can_reply = bool(replier and sender and kind in ANSWERED_KINDS
                         and replier.answers(sender))
        phone = "+" + sender if sender else ""
        exchange = None
        try:
            new = conn.execute("INSERT OR IGNORE INTO inbound_messages VALUES (?, ?)",
                               (message_id, datetime.now().isoformat(timespec="seconds"))
                               ).rowcount
            if new:
                exchange = orders.handle(conn, fallback_store, phone, text, today,
                                         can_reply=can_reply, kind=kind, simulated=False)
                handled += 1
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        if can_reply and exchange and exchange.new:
            _reply(conn, replier, sender, exchange)
    return handled


def _reply(conn, replier, sender: str, exchange) -> None:
    who = (orders.ASSISTANT, exchange.store_id, exchange.customer_id)
    try:
        replier.reply(sender, exchange.reply)
    except whatsapp.SendFailed as failed:
        with conn:
            review.log(conn, *who, "reply_failed", failed.reason)
            if not exchange.handed_off:          # a handed-off case is already waiting
                orders.reply_failed(conn, exchange, "+" + sender)
    else:
        with conn:
            review.log(conn, *who, "reply_sent", exchange.topic)
