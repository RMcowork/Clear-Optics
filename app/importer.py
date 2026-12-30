"""Load the exported CSV files into SQLite, rejecting bad rows with a reason.

    python3 -m app.importer --data data --db var/clear_optics.db --as-of 2026-12-29

For every file: rows in = rows loaded + rows rejected (R-24). The whole import
is one transaction: if a file is unusable, nothing changes (R-31).
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from app import db

PHONE = re.compile(r"^(05\d)-?(\d{3})-?(\d{4})$")
PERMANENT_BLOCK = "unsubscribe_unreadable"


class ImportAborted(Exception):
    """A file is missing or unusable; the database was not changed."""


class Reject(Exception):
    """One row is bad. The message is the reason."""


@dataclass
class FileResult:
    rows_in: int = 0
    loaded: int = 0
    rejected: list = field(default_factory=list)  # (line, record_id, reason)


# --- field checks -----------------------------------------------------------

def text(row: dict, name: str) -> str:
    value = (row.get(name) or "").strip()
    if not value:
        raise Reject(f"missing {name}")
    return value


def person_name(row: dict, name: str) -> str:
    """Letters, marks, spaces, hyphens and apostrophes: no links, digits or symbols."""
    value = text(row, name)
    if len(value) > 30 or not all(
            ch in " -'\"׳״" or unicodedata.category(ch)[0] in "LM" for ch in value):
        raise Reject(f"bad {name}")
    return value


def number(row: dict, name: str, low: int, high: int) -> int:
    value = text(row, name)
    if not (value.isascii() and value.isdigit()) or not low <= int(value) <= high:
        raise Reject(f"bad {name}")
    return int(value)


def day(row: dict, name: str, not_after: date | None = None) -> str:
    try:
        value = date.fromisoformat(text(row, name))
    except ValueError:
        raise Reject(f"bad {name}") from None
    if not_after and value > not_after:
        raise Reject(f"{name} is in the future")
    return value.isoformat()


def choice(row: dict, name: str, allowed: tuple) -> str:
    value = (row.get(name) or "").strip()
    if value not in allowed:
        raise Reject(f"bad {name}")
    return value


def known(row: dict, name: str, ids: set) -> str:
    value = text(row, name)
    if value not in ids:
        raise Reject(f"unknown {name}")
    return value


# --- one parser per file: returns the values to insert ------------------------

def store_row(row, ctx):
    return (text(row, "store_id"), text(row, "name"), text(row, "city"),
            number(row, "km_from_north", 0, 1000))


def frame_row(row, ctx):
    return (text(row, "frame_id"), text(row, "brand"), text(row, "model"), text(row, "color"),
            number(row, "size", 30, 70), number(row, "price_ils", 1, 100000))


def file_time(path: Path) -> str:
    """When a stock file was written: later transfer tasks are not in its figures."""
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).isoformat()
    except FileNotFoundError:
        return ""           # read_rows reports the missing file


def inventory_row(row, ctx):
    return (known(row, "frame_id", ctx["frames"]), known(row, "store_id", ctx["stores"]),
            number(row, "quantity", 0, 1000), ctx["stock_time"])


def customer_row(row, ctx):
    customer_id = text(row, "customer_id")
    phone = PHONE.match(text(row, "phone"))
    if not phone:
        raise Reject("bad phone")
    consent = choice(row, "marketing_consent", ("yes", "no", ""))
    # Consent counts only when it is documented with a date (R-01).
    consent_date = day(row, "consent_date", ctx["as_of"]) if consent == "yes" else (
        (row.get("consent_date") or "").strip())
    return (customer_id, person_name(row, "first_name"), person_name(row, "last_name"), "-".join(phone.groups()),
            known(row, "home_store", ctx["stores"]), consent, consent_date,
            day(row, "last_exam_date", ctx["as_of"]))


def purchase_row(row, ctx):
    kind = choice(row, "product_type", ("glasses", "lenses"))
    return (text(row, "purchase_id"), known(row, "customer_id", ctx["customers"]),
            day(row, "purchase_date", ctx["as_of"]), kind,
            known(row, "frame_id", ctx["frames"]) if kind == "glasses" else None,
            number(row, "amount_ils", 0, 100000),
            number(row, "supply_days", 1, 400) if kind == "lenses" else None)


def order_row(row, ctx):
    ordered = day(row, "order_date", ctx["as_of"])
    expected = day(row, "expected_date")
    if expected < ordered:
        raise Reject("expected_date is before order_date")
    # The stage is the lab's own wording, so any non-empty value is accepted.
    return (text(row, "order_id"), known(row, "customer_id", ctx["customers"]),
            known(row, "store_id", ctx["stores"]), ordered, text(row, "stage"), expected,
            day(row, "last_update", ctx["as_of"]))


def slot_row(row, ctx):
    time = text(row, "time")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", time):
        raise Reject("bad time")
    return (text(row, "slot_id"), known(row, "store_id", ctx["stores"]), day(row, "date"), time,
            choice(row, "status", ("free", "taken")))


def history_row(row, ctx):
    return (known(row, "customer_id", ctx["customers"]), day(row, "sent_date", ctx["as_of"]),
            text(row, "message_type"))


def unsubscribe_row(row, ctx):
    # Kept even for a customer who is no longer in the export.
    return (text(row, "customer_id"), day(row, "date", ctx["as_of"]))


@dataclass(frozen=True)
class Source:
    filename: str
    table: str
    columns: tuple        # required CSV columns
    parse: object
    block_reason: str = ""  # set when a bad row must still block contact (R-28)
    key_length: int = 1     # how many first columns identify a row

    @property
    def is_source_table(self) -> bool:
        return self.table in db.SOURCE_TABLES


SOURCES = [
    Source("stores.csv", "stores", ("store_id", "name", "city", "km_from_north"), store_row),
    Source("frames.csv", "frames",
           ("frame_id", "brand", "model", "color", "size", "price_ils"), frame_row),
    Source("inventory.csv", "inventory", ("frame_id", "store_id", "quantity"), inventory_row,
           key_length=2),
    Source("customers.csv", "customers",
           ("customer_id", "first_name", "last_name", "phone", "home_store",
            "marketing_consent", "consent_date", "last_exam_date"), customer_row),
    Source("purchases.csv", "purchases",
           ("purchase_id", "customer_id", "purchase_date", "product_type", "frame_id",
            "amount_ils", "supply_days"), purchase_row),
    Source("lab_orders.csv", "lab_orders",
           ("order_id", "customer_id", "store_id", "order_date", "stage", "expected_date",
            "last_update"),
           order_row, block_reason="order_unreadable"),
    Source("calendar_slots.csv", "calendar_slots",
           ("slot_id", "store_id", "date", "time", "status"), slot_row),
    Source("message_history.csv", "message_history",
           ("customer_id", "sent_date", "message_type"), history_row,
           block_reason="history_unreadable"),
    Source("unsubscribes.csv", "unsubscribes", ("customer_id", "date"), unsubscribe_row,
           block_reason=PERMANENT_BLOCK),
]


def read_rows(path: Path, columns: tuple):
    """Yield (line number, row). Raises ImportAborted if the file is unusable."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            missing = [c for c in columns if c not in (reader.fieldnames or [])]
            if missing:
                raise ImportAborted(f"{path.name}: missing columns {', '.join(missing)}")
            return [(reader.line_num, row) for row in reader]
    except FileNotFoundError:
        raise ImportAborted(f"{path.name}: file not found") from None
    except UnicodeDecodeError:
        raise ImportAborted(f"{path.name}: not UTF-8. Save it as 'CSV UTF-8'") from None
    except csv.Error as error:
        raise ImportAborted(f"{path.name}: not a valid CSV file ({error})") from None


def load_file(conn, source: Source, rows: list, ctx: dict) -> FileResult:
    result = FileResult(rows_in=len(rows))
    seen: dict = {}
    accepted: list = []
    conflicting_consent: set = set()
    for line, row in rows:
        record_id = (row.get(source.columns[0]) or "").strip()
        try:
            if None in row:
                raise Reject("too many columns")
            if source.table == "customers" and record_id in seen:
                # Two rows for one person that disagree about consent: none (R-30).
                if (row.get("marketing_consent") or "").strip() != seen[record_id][5]:
                    conflicting_consent.add(record_id)
                raise Reject("duplicate customer_id")
            values = source.parse(row, ctx)
            # Every source table has its id in the first column.
            if source.is_source_table:
                key = values[0] if source.key_length == 1 else values[:source.key_length]
                if key in seen:
                    raise Reject("duplicate " + " and ".join(source.columns[:source.key_length]))
                seen[key] = values
            accepted.append(values)
        except Reject as reason:
            result.rejected.append((line, record_id, str(reason)))
            customer_id = (row.get("customer_id") or "").strip()
            if source.block_reason and customer_id:
                conn.execute("INSERT OR IGNORE INTO contact_blocks VALUES (?, ?)",
                             (customer_id, source.block_reason))

    for values in accepted:
        marks = ", ".join("?" * len(values))
        verb = "INSERT" if source.is_source_table else "INSERT OR IGNORE"
        # The table name comes from SOURCES above, never from the input.
        conn.execute(f"{verb} INTO {source.table} VALUES ({marks})", values)
    for customer_id in conflicting_consent:
        conn.execute("UPDATE customers SET consent = '' WHERE customer_id = ?", (customer_id,))
    result.loaded = len(accepted)
    return result


def apply_shop_edits(conn) -> None:
    """Shops the admin added or changed win over the export, and are never dropped."""
    conn.execute(
        "INSERT INTO stores SELECT * FROM shop_edits WHERE true ON CONFLICT(store_id) DO UPDATE"
        " SET name = excluded.name, city = excluded.city, km_from_north = excluded.km_from_north")


def _stock(conn) -> dict:
    return {(r[0], r[1]): r[2] for r in conn.execute(
        "SELECT frame_id, store_id, quantity FROM inventory")}


def import_data(conn, data_dir: Path, as_of: date, uploaded: bool = False) -> dict:
    """Replace the source tables with the files in data_dir. Returns results by file.

    An uploaded file does not say when it was exported. If its stock is exactly
    what is loaded already, the old stock time is kept, so that uploading the same
    export again does not put moved frames back.
    """
    files = {s.filename: read_rows(Path(data_dir) / s.filename, s.columns) for s in SOURCES}
    ctx: dict = {"as_of": as_of, "stock_time": file_time(Path(data_dir) / "inventory.csv")}
    results: dict = {}
    with conn:  # one transaction: commit on success, roll back on any error
        before = _stock(conn) if uploaded else None
        stock_time = uploaded and conn.execute("SELECT MAX(stock_time) FROM inventory").fetchone()[0]
        for table in reversed(db.SOURCE_TABLES):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("DELETE FROM contact_blocks WHERE reason <> ?", (PERMANENT_BLOCK,))
        for source in SOURCES:
            results[source.filename] = load_file(conn, source, files[source.filename], ctx)
            if source.is_source_table:
                key = source.columns[0]
                ids = {r[0] for r in conn.execute(f"SELECT {key} FROM {source.table}")}
                if source.table in ("stores", "customers") and not ids:
                    raise ImportAborted(f"{source.filename}: no usable rows")
                if source.table == "stores":     # before the rows that refer to a shop
                    apply_shop_edits(conn)
                    ids = {r[0] for r in conn.execute("SELECT store_id FROM stores")}
                ctx[source.table] = ids
        if stock_time and _stock(conn) == before:
            conn.execute("UPDATE inventory SET stock_time = ?", (stock_time,))
    return results


def import_lab_orders(conn, data_dir: Path, as_of: date) -> dict:
    """Replace only the orders, from the lab's daily file; the rest stays as loaded.

    Of the contact blocks, only those this file made before are cleared (R-28).
    A file with no usable row, or older than the loaded one, is refused: it would
    hide open orders.
    """
    source = next(s for s in SOURCES if s.table == "lab_orders")
    rows = read_rows(Path(data_dir) / source.filename, source.columns)
    newest = "SELECT MAX(last_update) FROM lab_orders"
    with conn:
        ctx = {"as_of": as_of,
               "customers": {r[0] for r in conn.execute("SELECT customer_id FROM customers")},
               "stores": {r[0] for r in conn.execute("SELECT store_id FROM stores")}}
        before = conn.execute(newest).fetchone()[0]
        conn.execute("DELETE FROM lab_orders")
        conn.execute("DELETE FROM contact_blocks WHERE reason = ?", (source.block_reason,))
        result = load_file(conn, source, rows, ctx)
        if not result.loaded:
            raise ImportAborted(f"{source.filename}: no usable rows")
        if before and conn.execute(newest).fetchone()[0] < before:
            raise ImportAborted(f"{source.filename}: older than the loaded file")
    return {source.filename: result}


def fill_lab_dates(conn, data_dir: Path, as_of: date) -> int:
    """Give orders imported by an earlier version the date of the lab's file.

    Only a row that still matches the file gets it; the rest stay without a date,
    so the order assistant hands them to staff. Returns how many were filled.
    """
    if not conn.execute("SELECT 1 FROM lab_orders WHERE last_update = ''").fetchone():
        return 0
    columns = ("order_id", "customer_id", "stage", "expected_date", "last_update")
    try:
        rows = read_rows(Path(data_dir) / "lab_orders.csv", columns)
    except ImportAborted:
        return 0
    filled = 0
    with conn:
        for _, row in rows:
            try:
                updated = day(row, "last_update", as_of)
            except Reject:
                continue
            filled += conn.execute(
                "UPDATE lab_orders SET last_update = ? WHERE last_update = '' AND order_id = ?"
                " AND customer_id = ? AND stage = ? AND expected_date = ?",
                (updated, *((row.get(c) or "").strip() for c in columns[:4]))).rowcount
    return filled


def fill_inventory(conn, data_dir: Path) -> int:
    """Stock for a database imported by an earlier version. Returns rows loaded."""
    if conn.execute("SELECT 1 FROM inventory").fetchone():
        return 0
    try:
        rows = read_rows(Path(data_dir) / "inventory.csv", ("frame_id", "store_id", "quantity"))
    except ImportAborted:
        return 0
    ctx = {"frames": {r[0] for r in conn.execute("SELECT frame_id FROM frames")},
           "stores": {r[0] for r in conn.execute("SELECT store_id FROM stores")},
           "stock_time": file_time(Path(data_dir) / "inventory.csv")}
    loaded = 0
    with conn:
        for _, row in rows:
            try:
                values = inventory_row(row, ctx)
            except Reject:
                continue
            loaded += conn.execute("INSERT OR IGNORE INTO inventory VALUES (?, ?, ?, ?)",
                                   values).rowcount
    return loaded


def safe_cell(value: str) -> str:
    """Stop a value from the input running as a formula when opened in Excel."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def write_rejects(path: Path, results: dict) -> int:
    """Only file, line, id and reason: the row itself holds personal data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [(name, line, safe_cell(record_id), reason)
            for name, result in results.items()
            for line, record_id, reason in result.rejected]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["file", "line", "record_id", "reason"])
        writer.writerows(rows)
    return len(rows)


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import the exported CSV files.")
    parser.add_argument("--data", type=Path, default=Path("data"))
    parser.add_argument("--db", type=Path, default=Path("var/clear_optics.db"))
    parser.add_argument("--rejects", type=Path, default=Path("var/rejects.csv"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)

    conn = db.connect(args.db)
    try:
        results = import_data(conn, args.data, args.as_of)
    except ImportAborted as error:
        print(f"Import stopped, nothing was changed. {error}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    print(f"{'file':<22}{'rows':>6}{'loaded':>8}{'rejected':>10}")
    for name, result in results.items():
        print(f"{name:<22}{result.rows_in:>6}{result.loaded:>8}{len(result.rejected):>10}")
    if write_rejects(args.rejects, results):
        print(f"Rejected rows and reasons: {args.rejects}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
