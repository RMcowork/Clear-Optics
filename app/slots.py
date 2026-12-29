"""Suggest exam times from the store's own calendar (R-20)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Slot:
    slot_id: str
    date: str
    time: str


def free_slots(conn, store_id: str, as_of: date) -> list:
    """Free slots of one store, from tomorrow on, earliest first."""
    rows = conn.execute(
        "SELECT slot_id, date, time FROM calendar_slots"
        " WHERE store_id = ? AND status = 'free' AND date > ?"
        " ORDER BY date, time, slot_id",
        (store_id, as_of.isoformat()))
    return [Slot(r["slot_id"], r["date"], r["time"]) for r in rows]


def assign_slots(candidates: list, slots: list) -> None:
    """Give each listed customer a different slot. Exam (glasses) rows go first.

    Customers left over when the slots run out get none.
    """
    remaining = iter(slots)
    # sorted() is stable, so the list's own ranking holds within each group.
    for candidate in sorted(candidates, key=lambda c: c.reason != "glasses"):
        candidate.slot = next(remaining, None)
