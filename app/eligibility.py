"""Decide who is on each store's weekly renewal list. Plain rules, no AI.

    python3 -m app.eligibility --db var/clear_optics.db --as-of 2026-12-29

Rules: qa/business-rules.md, R-01 to R-10, R-25 and R-28.
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from app import db, slots

WEEKLY_CAP = 40              # R-08
CONTROL_PERCENT = 15         # R-10
EXAM_DUE_MONTHS = 24         # R-02
OLD_EXAM_MONTHS = 36         # R-09
LENS_DAYS_PAST = 60          # R-03
LENS_DAYS_AHEAD = 14         # R-03
QUIET_DAYS = 90              # R-04
MAX_PER_YEAR = 2             # R-04

# Why a customer is not listed, in the words the manager will read.
REASONS = {
    "not_due": "עדיין לא הגיע המועד",
    "unsubscribed": "ביקשו הסרה",
    "no_consent": "אין הסכמה מתועדת לדיוור",
    "unreadable_record": "רשומה פגומה בייצוא",
    "open_order": "הזמנה פתוחה במעבדה",
    "recently_contacted": "קיבלו הודעה ב-90 הימים האחרונים",
    "yearly_limit": "כבר קיבלו שתי הודעות השנה",
}


@dataclass
class Candidate:
    customer_id: str
    first_name: str
    last_name: str
    phone: str
    store_id: str
    reason: str                  # "glasses" or "lenses"
    consent_date: str
    exam_date: date
    supply_end: date | None
    last_amount: int
    frame_brand: str             # of the latest glasses, for drafting (R-21)
    frame_color: str
    slot: slots.Slot | None = None


@dataclass
class Assessment:
    customer_id: str
    store_id: str
    excluded: str                # key of REASONS, or "" when eligible
    candidate: Candidate | None = None


@dataclass
class StoreList:
    store_id: str
    selected: list = field(default_factory=list)
    over_cap: list = field(default_factory=list)
    control: list = field(default_factory=list)
    excluded: Counter = field(default_factory=Counter)


def add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def week_start(day: date) -> date:
    """The Sunday that starts the Israeli working week."""
    return day - timedelta(days=(day.weekday() + 1) % 7)


def in_control_group(customer_id: str, percent: int = CONTROL_PERCENT) -> bool:
    """A fixed share of customers, the same ones every week (R-10)."""
    digest = hashlib.sha256(f"renewal-control:{customer_id}".encode()).digest()
    return int.from_bytes(digest[:4], "big") % 100 < percent


def _grouped(conn, sql: str) -> dict:
    groups: dict = {}
    for row in conn.execute(sql):
        groups.setdefault(row["customer_id"], []).append(row)
    return groups


def assess(conn, as_of: date) -> list:
    """One Assessment per customer. Control group and cap are applied later."""
    purchases = _grouped(conn,
        "SELECT p.*, f.brand, f.color FROM purchases p LEFT JOIN frames f USING (frame_id)"
        " ORDER BY purchase_date, purchase_id")
    renewals = _grouped(conn,
        "SELECT customer_id, sent_date FROM message_history WHERE message_type = 'renewal'")
    unsubscribed = {r[0] for r in conn.execute("SELECT customer_id FROM unsubscribes")}
    blocked = {r[0] for r in conn.execute("SELECT customer_id FROM contact_blocks")}
    ordering = {r[0] for r in conn.execute("SELECT customer_id FROM lab_orders")}
    year_ago = add_months(as_of, -12)

    results = []
    for c in conn.execute("SELECT * FROM customers ORDER BY customer_id"):
        cid = c["customer_id"]
        history = purchases.get(cid, [])
        exam = date.fromisoformat(c["last_exam_date"])

        supply_end = None
        lenses = [p for p in history if p["product_type"] == "lenses"]
        if lenses:
            latest = lenses[-1]["purchase_date"]
            supply_end = max(date.fromisoformat(latest) + timedelta(days=p["supply_days"])
                             for p in lenses if p["purchase_date"] == latest)
        lenses_due = supply_end is not None and (
            -LENS_DAYS_PAST <= (supply_end - as_of).days <= LENS_DAYS_AHEAD)
        exam_due = exam <= add_months(as_of, -EXAM_DUE_MONTHS)
        sent = [date.fromisoformat(r["sent_date"]) for r in renewals.get(cid, [])]

        # "Not due" comes first, so the other counts mean: due, but held back.
        if not (lenses_due or exam_due):
            excluded = "not_due"
        elif cid in unsubscribed:
            excluded = "unsubscribed"
        elif c["consent"] != "yes" or not c["consent_date"]:
            excluded = "no_consent"
        elif cid in blocked:
            excluded = "unreadable_record"
        elif cid in ordering:
            excluded = "open_order"
        elif any((as_of - d).days < QUIET_DAYS for d in sent):
            excluded = "recently_contacted"
        elif sum(d >= year_ago for d in sent) >= MAX_PER_YEAR:
            excluded = "yearly_limit"
        else:
            excluded = ""

        candidate = None
        if not excluded:
            glasses = [p for p in history if p["product_type"] == "glasses"]
            candidate = Candidate(
                customer_id=cid, first_name=c["first_name"], last_name=c["last_name"],
                phone=c["phone"], store_id=c["home_store"],
                reason="lenses" if lenses_due else "glasses",       # R-06
                consent_date=c["consent_date"], exam_date=exam, supply_end=supply_end,
                last_amount=history[-1]["amount_ils"] if history else 0,
                frame_brand=(glasses[-1]["brand"] or "") if glasses else "",
                frame_color=(glasses[-1]["color"] or "") if glasses else "")
        results.append(Assessment(cid, c["home_store"], excluded, candidate))
    return results


def rank_key(candidate: Candidate, as_of: date) -> tuple:
    """R-09: lenses closest to run-out, then 24-36 month exams, then older."""
    if candidate.reason == "lenses":
        group, distance = 0, abs((candidate.supply_end - as_of).days)
    else:
        older = candidate.exam_date < add_months(as_of, -OLD_EXAM_MONTHS)
        group, distance = (2 if older else 1), 0
    return (group, distance, -candidate.last_amount, candidate.customer_id)


def sent_this_week(conn, store_id: str, as_of: date) -> int:
    return conn.execute(
        "SELECT COUNT(DISTINCT m.customer_id) FROM message_history m"
        " JOIN customers c USING (customer_id)"
        " WHERE c.home_store = ? AND m.message_type = 'renewal'"
        " AND m.sent_date BETWEEN ? AND ?",
        (store_id, week_start(as_of).isoformat(), as_of.isoformat())).fetchone()[0]


def build_weekly_lists(conn, as_of: date, cap: int = WEEKLY_CAP,
                       control_percent: int = CONTROL_PERCENT) -> dict:
    """Return {store_id: StoreList}. Reads the database, changes nothing."""
    lists = {r[0]: StoreList(r[0])
             for r in conn.execute("SELECT store_id FROM stores ORDER BY store_id")}
    for result in assess(conn, as_of):
        store = lists[result.store_id]                      # R-07: home store only
        if result.excluded:
            store.excluded[result.excluded] += 1
        elif in_control_group(result.customer_id, control_percent):
            store.control.append(result.candidate)
        else:
            store.selected.append(result.candidate)

    for store_id, store in lists.items():
        ranked = sorted(store.selected, key=lambda c: rank_key(c, as_of))
        room = max(cap - sent_this_week(conn, store_id, as_of), 0)
        store.selected, store.over_cap = ranked[:room], ranked[room:]
        slots.assign_slots(store.selected, slots.free_slots(conn, store_id, as_of))
    return lists


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show this week's renewal lists.")
    parser.add_argument("--db", type=Path, default=Path("var/clear_optics.db"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)
    if not args.db.exists():
        print(f"No database at {args.db}. Run: python3 -m app.importer", file=sys.stderr)
        return 1

    conn = db.connect(args.db)
    try:
        lists = build_weekly_lists(conn, args.as_of)
    finally:
        conn.close()
    for store_id, store in lists.items():
        lens_rows = sum(c.reason == "lenses" for c in store.selected)
        with_slot = sum(c.slot is not None for c in store.selected)
        print(f"{store_id}: {len(store.selected)} on the list ({lens_rows} lenses, "
              f"{len(store.selected) - lens_rows} glasses; {with_slot} with a slot), "
              f"{len(store.control)} control, {len(store.over_cap)} over cap")
        print("     left out: " + ", ".join(f"{k} {v}" for k, v in sorted(store.excluded.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
