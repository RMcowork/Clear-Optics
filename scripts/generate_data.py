"""Generate the synthetic data set for Optica Tzalul (fictional client).

Deterministic: the same seed and AS_OF date give byte-identical files.
Every person, phone number, brand and message here is invented.

    python3 scripts/generate_data.py            # writes into data/
"""

from __future__ import annotations

import argparse
import calendar
import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 2026
AS_OF = date(2026, 12, 29)

STORES = [  # five stores (assumption); km_from_north orders them by distance
    ("S01", "אופטיקה צלול, סניף חיפה", "חיפה", 0),
    ("S02", "אופטיקה צלול, סניף נתניה", "נתניה", 65),
    ("S03", "אופטיקה צלול, סניף תל אביב", "תל אביב", 95),
    ("S04", "אופטיקה צלול, סניף ראשון לציון", "ראשון לציון", 108),
    ("S05", "אופטיקה צלול, סניף באר שבע", "באר שבע", 205),
]
STORE_IDS = [s[0] for s in STORES]

FIRST_NAMES = ["נועה", "איתי", "מאיה", "עומר", "תמר", "יונתן", "שירה", "אורי", "ליאור",
               "הילה", "דניאל", "רוני", "גיל", "ענבל", "אסף", "מיכל", "עידו", "יעל",
               "אלון", "שני", "בר", "טל", "נדב", "קרן", "רועי", "אפרת"]
LAST_NAMES = ["אלמוג", "ברקת", "גפן", "דקלי", "הדס", "ורדי", "זית", "חרוב", "טללים",
              "יסמין", "כלנית", "לוטם", "מרווה", "נרקיס", "סביון", "ענבר", "פטל",
              "צבעוני", "קידה", "רותם", "שקד", "תאנה"]

BRANDS = ["צוקית", "נחלית", "ענברית", "דוכיפת", "חצב"]
COLORS = ["שחור", "חום", "שקוף", "זהב", "כסף", "כחול", "בורדו"]
SIZE_PAIRS = [(48, 50), (50, 52), (52, 54), (54, 56)]

STAGES_IN_PROGRESS = ["התקבלה במעבדה", "בחיתוך עדשות", "בציפוי", "בבקרת איכות", "בדרך לחנות"]
STAGE_READY = "מוכנה לאיסוף"

CUSTOMER_FIELDS = ["customer_id", "first_name", "last_name", "phone", "home_store",
                   "marketing_consent", "consent_date", "last_exam_date",
                   "r_sphere", "r_cyl", "r_axis", "l_sphere", "l_cyl", "l_axis", "pd"]


def add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def days_ago(days: int) -> date:
    return AS_OF - timedelta(days=days)


def build_catalog(rng: random.Random):
    """20 models x 3 colors x 2 sizes = 120 catalog entries, plus stock in 5 stores."""
    frames = []
    number = 101
    for brand in BRANDS:
        for _ in range(4):
            colors = rng.sample(COLORS, 3)
            sizes = rng.choice(SIZE_PAIRS)
            price = rng.randrange(450, 1650, 50)
            for color in colors:
                for size in sizes:
                    frames.append({"frame_id": f"F{len(frames) + 1:03d}", "brand": brand,
                                   "model": f"{brand} {number}", "color": color,
                                   "size": size, "price_ils": price})
            number += 1
    inventory = [{"frame_id": f["frame_id"], "store_id": store,
                  "quantity": rng.choices([0, 1, 2, 3], weights=[40, 35, 18, 7])[0]}
                 for f in frames for store in STORE_IDS]
    return frames, inventory


class Builder:
    def __init__(self, rng: random.Random, frames: list[dict]):
        self.rng = rng
        self.frames = frames
        self.customers: list[dict] = []
        self.purchases: list[dict] = []
        self.orders: list[dict] = []
        self.messages: list[dict] = []
        self.unsubscribes: list[dict] = []
        self.edge_cases: list[dict] = []

    def customer(self, exam: date, consent: str = "yes", store: str | None = None) -> dict:
        n = len(self.customers) + 1
        rng = self.rng
        sphere = lambda: f"{rng.randrange(-24, 17) / 4:+.2f}"
        cyl = lambda: f"{-rng.randrange(0, 9) / 4:.2f}"
        row = {
            "customer_id": f"C{n:03d}",
            "first_name": rng.choice(FIRST_NAMES),
            "last_name": rng.choice(LAST_NAMES),
            "phone": f"050-000-{n:04d}",
            "home_store": store or STORE_IDS[(n - 1) % len(STORE_IDS)],
            "marketing_consent": consent,
            "consent_date": (exam.isoformat() if consent else ""),
            "last_exam_date": exam.isoformat(),
            "r_sphere": sphere(), "r_cyl": cyl(), "r_axis": rng.randrange(0, 180),
            "l_sphere": sphere(), "l_cyl": cyl(), "l_axis": rng.randrange(0, 180),
            "pd": rng.randrange(56, 71),
        }
        self.customers.append(row)
        return row

    def glasses(self, customer: dict, bought: date, frame: dict | None = None) -> dict:
        frame = frame or self.rng.choice(self.frames)
        row = {"customer_id": customer["customer_id"], "purchase_date": bought.isoformat(),
               "product_type": "glasses", "frame_id": frame["frame_id"],
               "amount_ils": frame["price_ils"] + self.rng.randrange(250, 900, 50),
               "supply_days": ""}
        self.purchases.append(row)
        return row

    def lenses(self, customer: dict, supply_end_in_days: int, supply: int | None = None,
               earlier: int = 0) -> None:
        """Latest lens purchase ends supply_end_in_days from AS_OF (negative = ago)."""
        supply = supply or self.rng.choice([30, 90, 180])
        latest = AS_OF + timedelta(days=supply_end_in_days - supply)
        for k in range(earlier, -1, -1):
            self.purchases.append({
                "customer_id": customer["customer_id"],
                "purchase_date": (latest - timedelta(days=supply * k)).isoformat(),
                "product_type": "lenses", "frame_id": "",
                "amount_ils": supply * self.rng.choice([4, 5, 6]), "supply_days": supply})

    def order(self, customer: dict, ordered: date, stage: str) -> None:
        self.glasses(customer, ordered)
        self.orders.append({
            "order_id": f"O-{10001 + len(self.orders)}",
            "customer_id": customer["customer_id"],
            "store_id": customer["home_store"],
            "order_date": ordered.isoformat(),
            "stage": stage,
            "expected_date": (ordered + timedelta(days=self.rng.randrange(7, 11))).isoformat(),
            "last_update": AS_OF.isoformat()})

    def sent(self, customer: dict, ago: int) -> None:
        self.messages.append({"customer_id": customer["customer_id"],
                              "sent_date": days_ago(ago).isoformat(), "message_type": "renewal"})

    def edge(self, customer: dict, case: str, rule: str, expected: str, reason: str = "") -> None:
        self.edge_cases.append({"customer_id": customer["customer_id"], "case": case,
                                "rule": rule, "expected": expected, "reason": reason})


def build_edge_cases(b: Builder) -> None:
    """C001-C016: one customer per boundary in qa/business-rules.md."""
    two_years = add_months(AS_OF, -24)

    def due(exam: date = days_ago(900), consent: str = "yes") -> dict:
        c = b.customer(exam, consent)
        b.glasses(c, exam)
        return c

    b.edge(due(two_years), "exam exactly 24 months ago", "R-02", "eligible", "glasses")
    b.edge(due(two_years + timedelta(days=1)), "exam one day short of 24 months", "R-02",
           "excluded", "not_due")
    for offset, case, expected in [(-60, "lenses ran out exactly 60 days ago", "eligible"),
                                   (-61, "lenses ran out 61 days ago", "excluded"),
                                   (14, "lenses run out in exactly 14 days", "eligible"),
                                   (15, "lenses run out in 15 days", "excluded")]:
        c = b.customer(days_ago(300))
        b.lenses(c, offset, supply=90)
        b.edge(c, case, "R-03", expected, "lenses" if expected == "eligible" else "not_due")
    b.edge(due(consent="no"), "due, consent refused", "R-01", "excluded", "no_consent")
    b.edge(due(consent=""), "due, consent not recorded", "R-01", "excluded", "no_consent")
    c = due()
    b.unsubscribes.append({"customer_id": c["customer_id"], "date": days_ago(30).isoformat()})
    b.edge(c, "due, unsubscribed although export says yes", "R-01", "excluded", "unsubscribed")
    c = due()
    b.sent(c, 89)
    b.edge(c, "messaged 89 days ago", "R-04", "excluded", "recently_contacted")
    c = due()
    b.sent(c, 90)
    b.edge(c, "messaged exactly 90 days ago", "R-04", "eligible", "glasses")
    c = due()
    b.sent(c, 250)
    b.sent(c, 100)
    b.edge(c, "two messages in the last 12 months", "R-04", "excluded", "yearly_limit")
    c = due()
    b.order(c, days_ago(4), "בציפוי")
    b.edge(c, "due but has an open order", "R-05", "excluded", "open_order")
    c = due()
    b.lenses(c, 3, supply=90)
    b.edge(c, "glasses and lenses both due", "R-06", "eligible", "lenses")
    b.edge(due(days_ago(1500)), "exam more than 36 months ago", "R-09", "eligible", "glasses")
    c = due()
    b.sent(c, 400)
    b.edge(c, "one message more than a year ago", "R-04", "eligible", "glasses")


def build_population(b: Builder) -> None:
    """C017-C150: 57 waiting for glasses, 35 glasses due, 26 lenses due, 16 not due."""
    rng = b.rng
    segments = ["waiting"] * 57 + ["glasses"] * 35 + ["lenses"] * 26 + ["not_due"] * 16
    rng.shuffle(segments)
    latest_due_exam = add_months(AS_OF, -24) - timedelta(days=3)
    waiting = []

    for segment in segments:
        consent = rng.choices(["yes", "no", ""], weights=[75, 17, 8])[0]
        if segment == "waiting":
            ordered = days_ago(rng.randrange(1, 8))
            waiting.append(b.customer(ordered, consent))
        elif segment == "glasses":
            exam = latest_due_exam - timedelta(days=rng.randrange(0, 1000))
            c = b.customer(exam, consent)
            if rng.random() < 0.3:
                b.glasses(c, exam - timedelta(days=rng.randrange(700, 1100)))
            b.glasses(c, exam)
        elif segment == "lenses":
            c = b.customer(days_ago(rng.randrange(100, 600)), consent)
            b.lenses(c, rng.randrange(-55, 13), earlier=rng.randrange(0, 3))
        else:
            exam = days_ago(rng.randrange(60, 650))
            c = b.customer(exam, consent)
            b.glasses(c, exam)

    # 59 orders for the 57 waiting customers (two of them ordered two pairs);
    # with the open-order edge case that makes 60.
    order_customers = waiting + waiting[:2]
    for index, c in enumerate(order_customers):
        if index < 8:        # delayed: expected date already passed
            ordered, stage = days_ago(rng.randrange(11, 17)), rng.choice(STAGES_IN_PROGRESS[:4])
        elif index < 18:     # ready for pickup
            ordered, stage = days_ago(rng.randrange(8, 14)), STAGE_READY
        else:                # in progress and on time
            age = rng.randrange(1, 7)
            ordered, stage = days_ago(age), STAGES_IN_PROGRESS[min(age - 1, 4)]
        c["last_exam_date"] = ordered.isoformat()
        c["consent_date"] = ordered.isoformat() if c["marketing_consent"] else ""
        b.order(c, ordered, stage)

    contactable = [c for c in b.customers[16:] if c["marketing_consent"] == "yes"
                   and c not in waiting]
    picked = rng.sample(contactable, 10)
    for c in picked[:4]:
        b.unsubscribes.append({"customer_id": c["customer_id"],
                               "date": days_ago(rng.randrange(20, 300)).isoformat()})
    for c in picked[4:]:
        b.sent(c, rng.randrange(20, 320))


def build_transfer_messages(rng: random.Random, frames: list[dict], inventory: list[dict]):
    """30 WhatsApp-group style requests with the expected parse, for request 3."""
    stock = {(r["frame_id"], r["store_id"]): r["quantity"] for r in inventory}
    complete = [
        "למישהו יש {model} {color} במידה {size}? לקוחה מחכה לי פה",
        "היי, צריך {model} {color} {size} בדחיפות 🙏",
        "מי יכול להעביר אלינו {model} בצבע {color}, מידה {size}?",
        "את ה{color} של {model} ב-{size} יש למישהו?",
        "{model} {size} {color} אצל מישהו?",
        "בוקר טוב, לקוח רוצה {model} צבע {color} מידה {size}. מי שולח?",
    ]
    partial = {
        "size": "צריכים {model} {color}, יש למישהו?",
        "color": "למישהו יש {model} במידה {size}?",
        "model": "מישהו עם הדגם ה{color} של {brand} במידה {size}?",
    }
    kinds = ["complete"] * 22 + ["size"] * 3 + ["color"] * 3 + ["model"] * 2
    rng.shuffle(kinds)
    rows = []
    for index, kind in enumerate(kinds, start=1):
        store = rng.choice(STORE_IDS)
        # Asked for by a store that has none, while another store has it.
        candidates = [f for f in frames
                      if stock[(f["frame_id"], store)] == 0
                      and any(stock[(f["frame_id"], s)] > 0 for s in STORE_IDS if s != store)]
        frame = rng.choice(candidates)
        template = rng.choice(complete) if kind == "complete" else partial[kind]
        sent_day = days_ago((30 - index) // 6)
        rows.append({
            "message_id": f"M{index:02d}",
            "sent_at": f"{sent_day.isoformat()} {9 + (index * 7) % 11:02d}:{(index * 13) % 60:02d}",
            "store_id": store,
            "sender": rng.choice(FIRST_NAMES),
            "text": template.format(**frame),
            "expected_frame_id": frame["frame_id"] if kind == "complete" else "",
            "expected_missing": "" if kind == "complete" else kind,
        })
    rows.sort(key=lambda r: r["sent_at"])
    for number, row in enumerate(rows, start=1):  # ids follow chat order
        row["message_id"] = f"M{number:02d}"
    return rows


def build_slots(rng: random.Random) -> list[dict]:
    rows = []
    for offset in range(1, 15):
        day = AS_OF + timedelta(days=offset)
        if day.weekday() == 5:  # Saturday
            continue
        times = ["09:30", "11:00"] if day.weekday() == 4 else ["10:00", "12:00", "16:00", "17:30"]
        for store in STORE_IDS:
            for time in times:
                rows.append({"slot_id": f"A{len(rows) + 1:04d}", "store_id": store,
                             "date": day.isoformat(), "time": time,
                             "status": "free" if rng.random() < 0.4 else "taken"})
    return rows


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    # utf-8-sig so that Excel shows the Hebrew correctly.
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def generate(out_dir: Path) -> None:
    rng = random.Random(SEED)
    frames, inventory = build_catalog(rng)
    builder = Builder(rng, frames)
    build_edge_cases(builder)
    build_population(builder)
    transfers = build_transfer_messages(rng, frames, inventory)
    slots = build_slots(rng)
    purchases = [{"purchase_id": f"P{n:04d}", **row}
                 for n, row in enumerate(builder.purchases, start=1)]
    stores = [dict(zip(["store_id", "name", "city", "km_from_north"], s)) for s in STORES]

    out_dir.mkdir(parents=True, exist_ok=True)
    tables = {
        "stores.csv": stores,
        "customers.csv": builder.customers,
        "purchases.csv": purchases,
        "lab_orders.csv": builder.orders,
        "frames.csv": frames,
        "inventory.csv": inventory,
        "transfer_messages.csv": transfers,
        "calendar_slots.csv": slots,
        "message_history.csv": builder.messages,
        "unsubscribes.csv": builder.unsubscribes,
        "edge_cases.csv": builder.edge_cases,
    }
    for name, rows in tables.items():
        fields = CUSTOMER_FIELDS if name == "customers.csv" else list(rows[0])
        write_csv(out_dir / name, rows, fields)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path,
                        default=Path(__file__).resolve().parent.parent / "data")
    args = parser.parse_args()
    generate(args.out)
    print(f"Wrote synthetic data to {args.out} (as of {AS_OF})")
