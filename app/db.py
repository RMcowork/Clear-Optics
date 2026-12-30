"""SQLite schema.

Source tables are replaced on every import. Tables that record a reason not to
contact someone (unsubscribes, message_history, contact_blocks) are only added
to, so a newer export can never erase them. They have no foreign key to
customers for the same reason.

There are deliberately no prescription columns (R-29).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

# Order matters: a table comes after the tables it references.
SOURCE_TABLES = ["stores", "frames", "inventory", "customers", "purchases", "lab_orders", "calendar_slots"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS stores (
    store_id      TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    city          TEXT NOT NULL,
    km_from_north INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS frames (
    frame_id  TEXT PRIMARY KEY,
    brand     TEXT NOT NULL,
    model     TEXT NOT NULL,
    color     TEXT NOT NULL,
    size      INTEGER NOT NULL,
    price_ils INTEGER NOT NULL CHECK (price_ils > 0)
);
CREATE TABLE IF NOT EXISTS inventory (
    frame_id  TEXT NOT NULL REFERENCES frames(frame_id),
    store_id  TEXT NOT NULL REFERENCES stores(store_id),
    quantity  INTEGER NOT NULL CHECK (quantity >= 0),
    stock_time TEXT NOT NULL,               -- when the stock file was written
    PRIMARY KEY (frame_id, store_id)
);
CREATE TABLE IF NOT EXISTS customers (
    customer_id    TEXT PRIMARY KEY,
    first_name     TEXT NOT NULL,
    last_name      TEXT NOT NULL,
    phone          TEXT NOT NULL,
    home_store     TEXT NOT NULL REFERENCES stores(store_id),
    consent        TEXT NOT NULL CHECK (consent IN ('yes', 'no', '')),
    consent_date   TEXT NOT NULL,
    last_exam_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS purchases (
    purchase_id   TEXT PRIMARY KEY,
    customer_id   TEXT NOT NULL REFERENCES customers(customer_id),
    purchase_date TEXT NOT NULL,
    product_type  TEXT NOT NULL CHECK (product_type IN ('glasses', 'lenses')),
    frame_id      TEXT REFERENCES frames(frame_id),
    amount_ils    INTEGER NOT NULL CHECK (amount_ils >= 0),
    supply_days   INTEGER CHECK (supply_days > 0)
);
CREATE TABLE IF NOT EXISTS lab_orders (
    order_id      TEXT PRIMARY KEY,
    customer_id   TEXT NOT NULL REFERENCES customers(customer_id),
    store_id      TEXT NOT NULL REFERENCES stores(store_id),
    order_date    TEXT NOT NULL,
    stage         TEXT NOT NULL,
    expected_date TEXT NOT NULL,
    last_update   TEXT NOT NULL DEFAULT ''   -- the day the lab's file is correct for
);
CREATE TABLE IF NOT EXISTS calendar_slots (
    slot_id  TEXT PRIMARY KEY,
    store_id TEXT NOT NULL REFERENCES stores(store_id),
    date     TEXT NOT NULL,
    time     TEXT NOT NULL,
    status   TEXT NOT NULL CHECK (status IN ('free', 'taken'))
);
CREATE TABLE IF NOT EXISTS unsubscribes (
    customer_id TEXT PRIMARY KEY,
    date        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS message_history (
    customer_id  TEXT NOT NULL,
    sent_date    TEXT NOT NULL,
    message_type TEXT NOT NULL,
    UNIQUE (customer_id, sent_date, message_type)
);
CREATE TABLE IF NOT EXISTS contact_blocks (
    customer_id TEXT NOT NULL,
    reason      TEXT NOT NULL,
    UNIQUE (customer_id, reason)
);
CREATE TABLE IF NOT EXISTS draft_attempts (
    attempt_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    week_start  TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    model       TEXT NOT NULL,
    attempt     INTEGER NOT NULL,
    sentence    TEXT NOT NULL,
    problem     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drafts (
    customer_id TEXT NOT NULL,
    week_start  TEXT NOT NULL,
    reason      TEXT NOT NULL,
    sentence    TEXT NOT NULL,
    model       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (customer_id, week_start)
);
CREATE TABLE IF NOT EXISTS weekly_lists (
    week_start TEXT NOT NULL,
    store_id   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    left_out   TEXT NOT NULL,
    PRIMARY KEY (week_start, store_id)
);
CREATE TABLE IF NOT EXISTS list_items (
    item_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    week_start  TEXT NOT NULL,
    store_id    TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    reason      TEXT NOT NULL,
    due_date    TEXT NOT NULL,
    sentence    TEXT NOT NULL,
    model       TEXT NOT NULL,
    slot_id     TEXT NOT NULL,
    slot_date   TEXT NOT NULL,
    slot_time   TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('pending', 'sent', 'skipped', 'unsubscribed')),
    message     TEXT NOT NULL,
    wording     TEXT NOT NULL DEFAULT 'standard',   -- chosen by the manager (R-63)
    UNIQUE (week_start, customer_id)
);
CREATE TABLE IF NOT EXISTS handoffs (
    handoff_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    store_id   TEXT NOT NULL,
    reason     TEXT NOT NULL,
    order_id   TEXT NOT NULL,
    phone      TEXT NOT NULL,
    summary    TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('open', 'done'))
);
CREATE TABLE IF NOT EXISTS inbound_messages (
    message_id  TEXT PRIMARY KEY,           -- WhatsApp's, to ignore repeats
    received_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS transfers (
    transfer_id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    frame_id    TEXT NOT NULL,              -- no foreign key: an import keeps tasks
    frame_label TEXT NOT NULL,
    from_store  TEXT NOT NULL,
    to_store    TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('waiting', 'confirmed', 'not_found')),
    decided_at  TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS shop_edits (         -- shops the admin added or changed (R-60)
    store_id      TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    city          TEXT NOT NULL,
    km_from_north INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS last_import (        -- the admin's latest upload (R-62)
    id      INTEGER PRIMARY KEY CHECK (id = 1),
    at      TEXT NOT NULL,
    counts  TEXT NOT NULL,
    rejects TEXT NOT NULL                       -- file, line and reason only
);
CREATE TABLE IF NOT EXISTS users (
    user_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    role      TEXT NOT NULL CHECK (role IN ('admin', 'manager', 'seller')),
    store_id  TEXT NOT NULL,                -- '' for the chain's management
    salt      TEXT NOT NULL,
    code_hash TEXT NOT NULL,                -- scrypt; the code itself is not kept
    active    INTEGER NOT NULL DEFAULT 1,
    version   INTEGER NOT NULL DEFAULT 1,   -- raised to end the user's sessions
    UNIQUE (store_id, name)
);
CREATE TABLE IF NOT EXISTS audit_log (
    entry_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    actor       TEXT NOT NULL,
    store_id    TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL
);
"""


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _upgrade(conn)
    return conn


def _upgrade(conn) -> None:
    """Add columns that databases made by earlier versions do not have."""
    if "last_update" not in {row[1] for row in conn.execute("PRAGMA table_info(lab_orders)")}:
        conn.execute("ALTER TABLE lab_orders ADD COLUMN last_update TEXT NOT NULL DEFAULT ''")
    if "wording" not in {row[1] for row in conn.execute("PRAGMA table_info(list_items)")}:
        conn.execute("ALTER TABLE list_items ADD COLUMN wording TEXT NOT NULL DEFAULT 'standard'")
