"""Request 3: the transfer agent (R-47 to R-53).

An employee writes what is needed; the agent works out model, colour and size,
asks for what is missing, and lists the branches that have the frame. Stock and
tasks are code only. No frame moves until the sending store confirms it is on
the shelf, and nothing is sent: a task has a link that opens WhatsApp with the
text ready.

Without a key, messages are read by the fixed rules here (`understand`). With a
key, app/agent.py holds a free conversation using the lookups here, and these
rules take over when it cannot answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from urllib.parse import quote

from app import review

MAX_MESSAGE = 1200      # room for a minute of speech (R-53)
MAX_CANDIDATES = 12

COLOR_FORMS = {
    "שחור": "שחור", "שחורה": "שחור", "כסף": "כסף", "כסוף": "כסף", "כסופה": "כסף",
    "זהב": "זהב", "זהוב": "זהב", "מוזהב": "זהב", "שקוף": "שקוף", "שקופה": "שקוף",
    "כחול": "כחול", "כחולה": "כחול", "בורדו": "בורדו", "חום": "חום", "חומה": "חום",
}
REQUEST_WORDS = {"מישהו", "צריך", "צריכים", "צריכה", "לקוח", "לקוחה", "יכול"}
_NOT = {"לא", "בלי"}
_NOT_A_SIZE_AFTER = {"בן", "בת", "גיל"}                  # an age, not a size
_NOT_A_SIZE_BEFORE = {"שקל", "שח", "דקות", "שנים"}
_BETWEEN_NOT_AND_VALUE = {"את", "צבע", "בצבע", "מידה", "במידה", "ב", "ה"}
FIELDS = (("model", "דגם"), ("color", "צבע"), ("size", "מידה"))
STATUS_LABELS = {"waiting": "ממתינה לאישור הסניף", "confirmed": "אושרה: המסגרת על המדף",
                 "not_found": "לא נמצאה על המדף"}
SAMPLES = ["היי, צריך חצב 118 זהב 54 בדחיפות", "צריכים דוכיפת 113 כסף, יש למישהו?",
           "מישהו עם הדגם השחור של צוקית במידה 50?"]


class TransferError(Exception):
    """A task cannot be opened. The message is the reason."""


# --- the catalog ------------------------------------------------------------

def frame_label(model: str, color: str, size: int) -> str:
    return f"{model}, {color}, מידה {size}"


class Catalog:
    def __init__(self, rows):
        self.frames = [dict(r) for r in rows]
        for f in self.frames:
            f["label"] = frame_label(f["model"], f["color"], f["size"])
        self.by_id = {f["frame_id"]: f for f in self.frames}
        self.by_label = {f["label"]: f for f in self.frames}
        self.brand_of = {f["model"]: f["brand"] for f in self.frames}
        self.brands = set(self.brand_of.values())
        self.colors = {f["color"] for f in self.frames}
        self.sizes = {f["size"] for f in self.frames}
        self.numbers = {}            # "102" -> "צוקית 102"
        for model in self.brand_of:
            number = re.search(r"\d+", model)
            if number:
                self.numbers[number[0]] = model

    @classmethod
    def load(cls, conn) -> "Catalog":
        return cls(conn.execute(
            "SELECT frame_id, brand, model, color, size FROM frames ORDER BY frame_id"))


@dataclass(frozen=True)
class Request:
    """What the employee is looking for, as far as they have said."""
    model: str = ""
    color: str = ""
    size: int = 0
    brand: str = ""

    def missing(self) -> list:
        return [label for name, label in FIELDS if not getattr(self, name)]


# --- numbers written as words -----------------------------------------------

_UNITS = {"אפס": 0, "אחת": 1, "אחד": 1, "שתיים": 2, "שתים": 2, "שניים": 2, "שלוש": 3,
          "שלושה": 3, "ארבע": 4, "ארבעה": 4, "חמש": 5, "חמישה": 5, "שש": 6, "שישה": 6,
          "שבע": 7, "שבעה": 7, "שמונה": 8, "תשע": 9, "תשעה": 9}
_TENS = {"עשרים": 20, "שלושים": 30, "ארבעים": 40, "חמישים": 50, "שישים": 60, "ששים": 60,
         "שבעים": 70, "שמונים": 80, "תשעים": 90}
_TEEN = {"עשרה", "עשר"}


def _number_word(word: str) -> tuple:
    """Return (kind, value, joined with ו, prefix) or ("", 0, False, "")."""
    prefix = ""
    for _ in range(3):
        rest = word[len(prefix):]
        for kind, known in (("unit", _UNITS), ("tens", _TENS),
                            ("hundred", {"מאה": 100}), ("ten", dict.fromkeys(_TEEN, 10))):
            if rest in known:
                return kind, known[rest], "ו" in prefix, prefix.replace("ו", "")
        if not rest or rest[0] not in "והבל":
            break
        prefix += rest[0]
    return "", 0, False, ""


def numerals(text: str) -> str:
    """Speech-to-text writes "מאה ושתיים": turn it into "102"."""
    words = [(m.start(), m.end(), *_number_word(m[0])) for m in re.finditer(r"[א-ת]+", text)]
    found, i = [], 0                         # (start, end, what to write)
    while i < len(words):
        start, end, kind, value, _, prefix = words[i]
        if not kind:
            i += 1
            continue
        total, j = 0, i

        def take(*kinds, joined=False):
            nonlocal total, j, end
            if j >= len(words):
                return ""
            next_start, next_end, k, v, with_and, _ = words[j]
            if (k not in kinds or (joined and not with_and)
                    or (j > i and not re.fullmatch(r"[ \-]+", text[end:next_start]))):
                return ""
            total, end, j = total + v, next_end, j + 1
            return k

        hundred = take("hundred")
        if take("tens"):
            take("unit", joined=True)
        elif take("unit"):
            take("ten")                      # "שתים עשרה"
        else:
            take("ten")
        found.append((start, end, prefix + ("-" if prefix else "") + str(total)))
        i = max(j, i + 1)
    for start, end, number in reversed(found):
        text = text[:start] + number + text[end:]
    return text


# --- reading a message with rules -------------------------------------------

def _forms(word: str):
    """The word, and the word without ו/ה/ב/ל/של prefixes."""
    yield word
    for _ in range(3):
        if len(word) > 2 and word[0] in "ובלהשמ":
            word = word[1:]
            yield word


def _first(word: str, known) -> str:
    return next((f for f in _forms(word) if f in known), "")


def parse_rules(message: str, previous: Request, catalog: Catalog) -> tuple:
    """Return (request, the fields that got more than one value). Never guesses."""
    text = re.sub(r"\d{1,2}[:.]\d{2}", " ", scrub(numerals(message)))    # times are not sizes
    tokens = re.findall(r"\d+|[א-ת]+|[,.;:!?]", text)
    models, brands, colors, sizes = set(), set(), set(), set()
    denied, unknown_model, asked = set(), False, False
    for i, token in enumerate(tokens):
        back = i - 1
        while back >= 0 and tokens[back] in _BETWEEN_NOT_AND_VALUE:
            back -= 1
        negated = back >= 0 and tokens[back] in _NOT       # punctuation ends a "no"
        if token.isdigit():
            if len(token) == 3 and token in catalog.numbers:
                models.add(catalog.numbers[token])
            elif len(token) == 3 and i and _first(tokens[i - 1], catalog.brands):
                unknown_model = True
            elif (len(token) == 2 and 40 <= int(token) <= 65
                  and not (i and tokens[i - 1] in _NOT_A_SIZE_AFTER)
                  and not (i + 1 < len(tokens) and tokens[i + 1] in _NOT_A_SIZE_BEFORE)):
                (denied if negated else sizes).add(int(token))
            continue
        brand = _first(token, catalog.brands)
        color = COLOR_FORMS.get(_first(token, COLOR_FORMS), "")
        if brand:
            brands.add(brand)
        elif color in catalog.colors:
            (denied if negated else colors).add(color)
        asked = asked or bool(_first(token, REQUEST_WORDS))

    ambiguous = {name for name, found in
                 (("model", models), ("color", colors), ("size", sizes)) if len(found) > 1}
    model = next(iter(models)) if len(models) == 1 else ""
    if model and brands and brands != {catalog.brand_of[model]}:
        model, ambiguous = "", ambiguous | {"model"}            # "חצב 102" is צוקית
    brands = brands or {catalog.brand_of[m] for m in models}
    fresh = ((asked and (models or brands))
             or (models and previous.model and models != {previous.model})
             or (brands and previous.brand and previous.brand not in brands))
    base = Request() if fresh else previous

    if models or unknown_model or "model" in ambiguous:
        new_model = "" if unknown_model else model
    else:
        new_model = base.model
    color = (next(iter(colors)) if len(colors) == 1 else "") if colors else (
        "" if base.color in denied else base.color)
    size = (next(iter(sizes)) if len(sizes) == 1 else 0) if sizes else (
        0 if base.size in denied else base.size)
    if new_model:
        brand = catalog.brand_of[new_model]
    else:
        brand = next(iter(brands)) if len(brands) == 1 else base.brand
    return Request(new_model, color, size, brand), ambiguous


# --- questions about the catalog --------------------------------------------

_FIELD_WORDS = {"דגם": "model", "דגמים": "model", "צבע": "color", "צבעים": "color",
                "מידה": "size", "מידות": "size"}
_QUESTIONS = (                  # "which models", "what colours", "are there other sizes"
    re.compile(r"(?<![א-ת])[ובלהשמ]{0,2}(?:איזה|איזו|אילו|אלו|מה|מהם|מהן)\s+(?:עוד\s+)?ה?"
               r"(דגמים|דגם|צבעים|צבע|מידות|מידה)(?![א-ת])"),
    re.compile(r"(?<![א-ת])יש\s+(?:עוד\s+)?(דגמים|צבעים|מידות)(?![א-ת])"),
    re.compile(r"(?<![א-ת])(דגמים|צבעים|מידות)\s+(?:ש?יש)(?![א-ת])"),
)


def question(message: str, catalog: Catalog) -> str:
    """"model", "color" or "size" when the message asks which there are, else ""."""
    found = next(filter(None, (pattern.search(message) for pattern in _QUESTIONS)), None)
    if not found:
        return ""
    field = _FIELD_WORDS[found[1]]
    said = parse_rules(message, Request(), catalog)[0]
    return "" if getattr(said, field) else field        # "צוקית 102, איזה דגם זה" names it


def _options(field: str, request: Request, catalog: Catalog) -> str:
    """What the catalog holds for one field, narrowed by what is already known."""
    known = {name: value for name, value in
             (("brand", request.brand), ("model", request.model), ("color", request.color),
              ("size", request.size)) if value and name != field}
    matches = [f for f in catalog.frames if all(f[k] == v for k, v in known.items())]
    what, ask = {"model": ("דגמים", "איזה דגם?"), "color": ("צבעים", "איזה צבע?"),
                 "size": ("מידות", "איזו מידה?")}[field]
    said = [v for v in (request.model or request.brand, request.color,
                        f"מידה {request.size}" if request.size else "") if v]
    head = f"{what} בקטלוג" + (f" ({', '.join(said)})" if said else "")
    if not matches:
        return f"{head}: אין. כתבו פרטים אחרים."
    if field != "model":
        values = sorted({f[field] for f in matches})
        return f"{head}: {', '.join(str(v) for v in values)}. {ask}"
    brands: dict = {}
    for frame in matches:                       # "צוקית 101, 102 · נחלית 105"
        brands.setdefault(frame["brand"], set()).add(
            frame["model"].removeprefix(frame["brand"]).strip())
    listed = " · ".join(f"{brand} {', '.join(sorted(models))}" for brand, models in brands.items())
    return f"{head}: {listed}. {ask}"


# --- what may be sent to a model (app/agent.py) -----------------------------

_WHATSAPP_PREFIX = re.compile(
    r"^\s*\[?\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?,? \d{1,2}:\d{2}(?::\d{2})?\]?\s*-?\s*[^:\n]{1,40}:",
    re.MULTILINE)
# A recording is sent without the employee reading it first, so these also cover
# how speech-to-text writes things: commas, "מאות", month names, words for values.
_GAP = r"(?:[\s\-.,()]|מאות|מאתיים|אלף|[והבל](?=-?\d))"       # between the digits of a phone
_HALF = r"(?:וחצי|ורבע|נקודה\s*\d{1,2}|,\s*(?:00|25|50|75)(?!\d))"
_MONTH = "(?:ינואר|פברואר|מרץ|מרס|אפריל|מאי|יוני|יולי|אוגוסט|ספטמבר|אוקטובר|נובמבר|דצמבר)"
_DAY = r"(?:\d{1,2}|[והבל]{0,2}(?:ראשון|שני|שלישי|רביעי|חמישי|שישי|שביעי|שמיני|תשיעי|עשירי))"
_PRIVATE = (
    re.compile(r"\S+@\S+"),
    re.compile(rf"\+\d(?:{_GAP}*\d){{6,14}}"),                  # international number
    re.compile(rf"(?<!\d)0(?:{_GAP}*\d){{7,9}}(?!\d)"),         # local number
    re.compile(r"\d{7,}"),
    re.compile(r"(?<!\d)\d(?!\d)(?:[\s\-.,]+\d(?!\d)){6,}"),      # digits read one by one
    re.compile(r"(?<!\d)\d{1,2}[./]\d{1,2}[./]\d{2,4}(?!\d)"),  # date
    re.compile(rf"(?<![א-ת\d])(?:[והבל]-?)?{_DAY}\s*[בל]-?{_MONTH}(?![א-ת])"
               r"(?:,?\s*(?:(?:19|20)\d\d|ב?אלף(?:[\s\-]|מאות|ו|\d)*))?"),
    re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)"),                    # a year
    re.compile(r"(?<![א-ת])[והבל]{0,2}(?:[צס]י?לינדר|ספרה|ספירה|ציר|אדיציה|עין\s*(?:ימין|שמאל))"
               rf"\s*:?\s*(?:(?:מינוס|פלוס|[+\-−])\s*)?\d+(?:\s*{_HALF}|\s+\d{{1,3}}(?!\d))*"),
    re.compile(r"[+\-−]?\s?(?<!\d)\d{1,2}[.,]\d{1,2}(?!\d)"),   # prescription-like value
    re.compile(r"(?<![א-ת\d])[+\-−][0-2]?\d(?!\d)"),            # signed, too small to be a size
    re.compile(rf"(?:מינוס|פלוס)\s*(?:\d+(?:\s*{_HALF})?|חצי|רבע|שלושת רבעי)"),  # spoken
    re.compile(r"(?<!\d)\d{1,2}\s*(?:וחצי|ורבע|נקודה\s*\d{1,2})(?![א-ת])"),
)


def scrub(message: str, names: set = frozenset()) -> str:
    """Drop what must not reach a model: phone numbers, dates, values, known names."""
    text = _WHATSAPP_PREFIX.sub(" ", message[:MAX_MESSAGE])
    for pattern in _PRIVATE:
        text = pattern.sub(" ", text)
    if names:
        text = re.sub(r"[א-ת]+", lambda m: "" if _first(m[0], names) else m[0], text)
    return re.sub(r"[ \t]+", " ", text).strip()


def customer_names(conn, catalog: Catalog) -> set:
    rows = conn.execute("SELECT first_name, last_name FROM customers")
    words = {word for row in rows for name in row for word in re.findall(r"[א-ת]+", name)}
    return words - catalog.colors - catalog.brands - set(COLOR_FORMS)


# --- reading a message without a model --------------------------------------

def understand(message: str, previous: Request, catalog: Catalog) -> tuple:
    """Read a message with the fixed rules.

    Return (request, ambiguous fields, who read it: label, question or rules).
    """
    picked = catalog.by_label.get(message.strip())      # a candidate button: nothing to read
    if picked:
        return (Request(picked["model"], picked["color"], picked["size"], picked["brand"]),
                set(), "label")
    asked = question(message, catalog)
    if asked:
        request = parse_rules(message, previous, catalog)[0]
        return replace(request, **{asked: 0 if asked == "size" else ""}), set(), "question"
    request, ambiguous = parse_rules(message, previous, catalog)
    return request, ambiguous, "rules"


# --- stock ------------------------------------------------------------------

def available(conn, frame_id: str, store_id: str) -> int:
    """Listed stock, less tasks still holding a frame.

    A task decided before the stock file was written is taken to be in its
    figures already. "Not on the shelf" means none there until a newer file.
    """
    row = conn.execute("SELECT quantity, stock_time FROM inventory"
                       " WHERE frame_id = ? AND store_id = ?", (frame_id, store_id)).fetchone()
    if not row:
        return 0
    tasks = conn.execute(
        "SELECT status, COUNT(*) FROM transfers WHERE frame_id = ? AND from_store = ?"
        " AND (status = 'waiting' OR decided_at > ?) GROUP BY status",
        (frame_id, store_id, row["stock_time"]))
    held = dict(tasks.fetchall())
    if held.get("not_found"):
        return 0
    return max(0, row["quantity"] - held.get("waiting", 0) - held.get("confirmed", 0))


def branches(conn, frame_id: str, store_id: str, exclude=()) -> list:
    """Other stores that have the frame, nearest first."""
    here = conn.execute("SELECT km_from_north FROM stores WHERE store_id = ?",
                        (store_id,)).fetchone()
    stores = conn.execute("SELECT store_id, name, km_from_north FROM stores"
                          " WHERE store_id <> ?", (store_id,)).fetchall()
    stores.sort(key=lambda s: (abs(s["km_from_north"] - here["km_from_north"]), s["store_id"]))
    found = [{"store_id": s["store_id"], "name": s["name"],
              "qty": available(conn, frame_id, s["store_id"])}
             for s in stores if s["store_id"] not in exclude]
    return [s for s in found if s["qty"] > 0]


# --- the agent's answer -----------------------------------------------------

def card(conn, store_id: str, frame_ids: list, catalog: Catalog) -> dict | None:
    """The buttons for frames picked by id, in the shape `result` returns."""
    frames = [catalog.by_id[i] for i in frame_ids if i in catalog.by_id][:MAX_CANDIDATES]
    if not frames:
        return None
    one = frames[0] if len(frames) == 1 else None
    return {
        "frame_id": one["frame_id"] if one else "",
        "frame_label": one["label"] if one else "",
        "candidates": [] if one else
        [{"frame_id": f["frame_id"], "label": f["label"]} for f in frames],
        "branches": branches(conn, one["frame_id"], store_id) if one else [],
    }


def result(conn, store_id: str, request: Request, catalog: Catalog) -> dict | None:
    if request == Request():
        return None
    wanted = {name: value for name, value in
              (("model", request.model), ("color", request.color), ("size", request.size)) if value}
    if not request.model and request.brand:
        wanted["brand"] = request.brand
    matches = [f for f in catalog.frames if all(f[k] == v for k, v in wanted.items())]
    frame = matches[0] if not request.missing() and len(matches) == 1 else None
    if not matches and request.model:       # no such combination: show what the model has
        matches = [f for f in catalog.frames if f["model"] == request.model]
    candidates = [] if frame or len(matches) > MAX_CANDIDATES else matches
    return {
        "frame_id": frame["frame_id"] if frame else "",
        "frame_label": frame["label"] if frame else "",
        "candidates": [{"frame_id": f["frame_id"], "label": f["label"]} for f in candidates],
        "branches": branches(conn, frame["frame_id"], store_id) if frame else [],
    }


def answer(request: Request, ambiguous: set, found: dict | None, asked: str = "",
           catalog: Catalog | None = None, nothing_new: bool = False) -> str:
    """`asked` is a field the message asked about (needs `catalog`); `nothing_new`
    means the message added nothing to what was already understood."""
    if asked:
        return _options(asked, request, catalog)
    if nothing_new:
        return "לא זיהיתי בהודעה פרט חדש. " + answer(request, ambiguous, found)
    if found is None:
        return "לא זיהיתי מסגרת. כתבו דגם, צבע ומידה, למשל: צוקית 102, כסף, 54."
    if found["frame_id"]:
        head = f"מצאתי: {found['frame_label']}."
        return head + (" בחרו מאיזה סניף להביא." if found["branches"]
                       else " לפי המלאי הרשום היא לא נמצאת באף סניף אחר.")
    missing = request.missing()
    if not missing:
        return (f"אין בקטלוג {frame_label(request.model, request.color, request.size)}."
                " בחרו מהאפשרויות או כתבו שוב.")
    brand = f"מותג {request.brand}" if request.brand else ""     # not mistaken for a model
    said = [v for v in (request.model or brand, request.color,
                        f"מידה {request.size}" if request.size else "") if v]
    parts = [f"הבנתי: {', '.join(said)}."] if said else []
    unclear = [label for name, label in FIELDS if name in ambiguous]
    if unclear:
        parts.append(f"כתבתם יותר מאפשרות אחת ל: {', '.join(unclear)}.")
    parts.append(f"חסר: {', '.join(missing)}. מה?")
    return " ".join(parts)


# --- tasks ------------------------------------------------------------------

def _now() -> str:
    return datetime.now().isoformat()


def create(conn, actor: str, store_id: str, frame_id: str, from_store: str) -> str:
    """Open a task asking `from_store` to send a frame to `store_id`; return its label."""
    catalog = Catalog.load(conn)
    frame = catalog.by_id.get(frame_id)
    if not frame or from_store == store_id:
        raise TransferError("unknown")
    conn.execute("BEGIN IMMEDIATE")     # two presses must not both take the last frame
    try:
        if not conn.execute(
                "SELECT 1 FROM transfers WHERE status = 'waiting' AND to_store = ?"
                " AND from_store = ? AND frame_id = ?", (store_id, from_store, frame_id)).fetchone():
            if available(conn, frame_id, from_store) < 1:
                raise TransferError("no_stock")
            conn.execute(
                "INSERT INTO transfers (created_at, frame_id, frame_label, from_store, to_store,"
                " status) VALUES (?, ?, ?, ?, ?, 'waiting')",
                (_now(), frame_id, frame["label"], from_store, store_id))
            review.log(conn, actor, store_id, "", "transfer_opened",
                       f"{frame_id} {from_store}>{store_id}")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return frame["label"]


def decide(conn, actor: str, store_id: str, transfer_id: int, status: str) -> bool:
    """The sending store says whether the frame is on the shelf. False: not theirs."""
    with conn:
        changed = conn.execute(
            "UPDATE transfers SET status = ?, decided_at = ? WHERE transfer_id = ?"
            " AND from_store = ? AND status = 'waiting'",
            (status, _now(), transfer_id, store_id)).rowcount
        if changed:
            row = conn.execute("SELECT * FROM transfers WHERE transfer_id = ?",
                               (transfer_id,)).fetchone()
            review.log(conn, actor, store_id, "", f"transfer_{status}",
                       f"{row['frame_id']} {row['from_store']}>{row['to_store']}")
    return bool(changed)


def _share_url(label: str, sender: str, receiver: str) -> str:
    text = (f"בקשת העברת מסגרת\n{label}\nמסניף: {sender}\nלסניף: {receiver}\n"
            "נא לבדוק במדף ולאשר במערכת.")
    return "https://wa.me/?text=" + quote(text)


def _next_store(conn, task) -> dict | None:
    """For a frame that was not on the shelf: the next branch to ask, once."""
    same = conn.execute(
        "SELECT transfer_id, from_store, status FROM transfers WHERE to_store = ?"
        " AND frame_id = ?", (task["to_store"], task["frame_id"])).fetchall()
    if any(t["transfer_id"] > task["transfer_id"] for t in same):
        return None                   # already asked again
    tried = {t["from_store"] for t in same if t["status"] == "not_found"}
    found = branches(conn, task["frame_id"], task["to_store"], tried)
    return {"store_id": found[0]["store_id"], "name": found[0]["name"]} if found else None


def tasks(conn, store_id: str) -> tuple:
    """Return (asked of this store, asked by this store), newest first."""
    names = dict(conn.execute("SELECT store_id, name FROM stores").fetchall())
    both = []
    for mine, other in (("from_store", "to_store"), ("to_store", "from_store")):
        rows = conn.execute(           # the column names are fixed just above
            f"SELECT * FROM transfers WHERE {mine} = ?"
            " ORDER BY status = 'waiting' DESC, transfer_id DESC LIMIT 50", (store_id,)).fetchall()
        both.append([{
            "transfer_id": r["transfer_id"], "created": r["created_at"],
            "frame_id": r["frame_id"], "frame_label": r["frame_label"],
            "other_store": names.get(r[other], r[other]), "status": r["status"],
            "status_label": STATUS_LABELS[r["status"]],
            "share_url": _share_url(r["frame_label"], names.get(r["from_store"], r["from_store"]),
                                    names.get(r["to_store"], r["to_store"])),
            "next_store": _next_store(conn, r)
            if mine == "to_store" and r["status"] == "not_found" else None,
        } for r in rows])
    return both[0], both[1]
