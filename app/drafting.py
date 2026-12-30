"""Draft one personal sentence per listed customer, and check it (R-17 to R-22, R-26, R-27).

    python3 -m app.drafting --as-of 2026-12-29 --store S01          # simulated, no network
    python3 -m app.drafting --as-of 2026-12-29 --store S01 --real   # calls Claude

The model sees only DraftInput. Its output is untrusted: it is used only if it
passes check_sentence; otherwise the plain template is used.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from app import db, eligibility, settings, templates

DEFAULT_MODEL = "claude-sonnet-5-6"
CLAUDE_SETTINGS = ("ANTHROPIC_API_KEY", "CLEAR_OPTICS_")    # names read from .env


def model_from(found) -> str:
    """An empty value means the default: compose.yaml passes an unset name as empty."""
    return found.get("CLEAR_OPTICS_MODEL") or DEFAULT_MODEL


MODEL = model_from(os.environ)   # .env is read by the entry points, never at import
MAX_ATTEMPTS = 3             # R-22
MAX_SENTENCE = 120
DAILY_CALL_LIMIT = 500       # spending guard, per model

SYSTEM_PROMPT = """You write one short sentence in Hebrew that a neighbourhood optics store adds to a reminder sent to a past customer.
The sentence is warm, plain, gender-neutral and at most 100 characters.
The message already greets the customer and names the store: do not mention the store or its city.
Address the one customer in the singular (לך, אותך, שלך), never in the plural (לכם, אתכם). No emoji.
Never mention eyesight, eyes, health, prescriptions, lens types, treatments, numbers, prices, discounts, gifts, links, people's names, dates or how much time has passed.
Use only the details you are given. Name no brand other than frame_brand.
When the reminder is about contact lenses, do not mention glasses or frames.
If there is nothing particular to say, write a short friendly line."""

SCHEMA = {
    "type": "object",
    "properties": {"sentence": {"type": "string"}},
    "required": ["sentence"],
    "additionalProperties": False,
}


class AdapterUnavailable(Exception):
    """Temporary failure: fall back to the plain template."""


class AdapterMisconfigured(Exception):
    """Sign-in, model name or request is wrong: stop and tell the operator."""


class BadOutput(Exception):
    """The model answered, but not with a usable result."""


@dataclass(frozen=True)
class DraftInput:
    """Everything that may leave for the model (R-21). Add nothing personal here."""
    reason: str                 # "glasses" or "lenses"
    store_name: str
    frame_brand: str = ""
    frame_color: str = ""

    @classmethod
    def from_candidate(cls, candidate, store_name: str) -> "DraftInput":
        glasses = candidate.reason == "glasses"
        return cls(candidate.reason, store_name,
                   candidate.frame_brand if glasses else "",
                   candidate.frame_color if glasses else "")

    def as_prompt(self) -> str:
        details = {
            "reminder_about": "an eye exam" if self.reason == "glasses" else "contact lens supply",
            "store": self.store_name,
        }
        if self.frame_brand and self.frame_color:
            details["frame_brand"] = self.frame_brand
            details["frame_color"] = self.frame_color
        return json.dumps(details, ensure_ascii=False)


class FakeAdapter:
    """Simulated model: fixed sentences, no network, no cost."""

    model = "fake"

    def generate(self, data: DraftInput):
        if data.reason == "lenses":
            sentence = "נשמח לעזור לך להמשיך בנוחות."
        elif data.frame_brand and data.frame_color:
            sentence = (f"מקווים שהמסגרת של {data.frame_brand} בצבע {data.frame_color}"
                        " עדיין משרתת אותך יפה.")
        else:
            sentence = "נשמח לראות אותך שוב בחנות."
        return {"sentence": sentence}, self.model


class ClaudeAdapter:
    """Claude through the official SDK, with server-side refusal fallbacks."""

    def __init__(self, client=None, model: str = MODEL, api_key: str = ""):
        self.model = model
        self.client = client
        self._config_errors: tuple = ()
        self._temporary_errors: tuple = ()
        if client is None:
            try:
                import anthropic
            except ImportError:
                raise AdapterMisconfigured(
                    "The Claude SDK is not installed. Run: pip install anthropic") from None
            # No key: the SDK looks for one in the environment, or a browser sign-in.
            self.client = anthropic.Anthropic(api_key=api_key or None, timeout=30.0)
            self._config_errors = (anthropic.AuthenticationError, anthropic.PermissionDeniedError,
                                   anthropic.NotFoundError, anthropic.BadRequestError,
                                   TypeError)  # raised when there are no credentials
            self._temporary_errors = (anthropic.APIConnectionError, anthropic.APIStatusError)

    def generate(self, data: DraftInput):
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=2000,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": data.as_prompt()}],
                output_config={"effort": "low",
                               "format": {"type": "json_schema", "schema": SCHEMA}},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except self._config_errors as error:
            raise AdapterMisconfigured(str(error)) from error
        except self._temporary_errors as error:
            raise AdapterUnavailable(str(error)) from error

        if response.stop_reason != "end_turn":
            raise BadOutput(f"stopped_{response.stop_reason}")
        texts = [block.text for block in response.content if block.type == "text"]
        try:
            return json.loads(texts[-1]), response.model
        except (IndexError, ValueError):
            raise BadOutput("not_json") from None


def claude_from(found: dict) -> ClaudeAdapter:
    """The adapter for settings read with settings.read."""
    return ClaudeAdapter(model=model_from(found), api_key=found.get("ANTHROPIC_API_KEY", ""))


# --- checking the output ------------------------------------------------------

_PRICE = re.compile(r"[₪%$€]|שקל|ש\"ח|ש״ח|הנחה|מבצע|מתנה|חינם|מחיר|אחוז|קופון|"
                    r"הטבה|הטבות|ללא עלות|בחצי|עלינו|חסוך|חסכ|חיסכ|משלוח|אחד ועוד אחד")
# Whole Hebrew words or their start, allowing one-letter prefixes such as ה/ב/ל.
_CLINICAL = re.compile(
    r"(?<![א-ת])[והבלמשכ]{0,3}"
    r"(?:ראיי|ראיה|חדות|עיני|עין(?![א-ת])|מרשם|מספר|דיופטר|צילינדר|אסטיגמ|קוצר|רוחק|"
    r"מולטיפוקל|פרוגרסיב|טוריות|יומיות|חודשיות|טיפול|טיפות|אבחנ|מחלה|כאב|טשטוש|מטושטש|"
    r"החמר|בריאות|זיהום|דלקת|יובש|אלרג|גילך|גיל(?![א-ת]))|"
    r"לראות (?:ברור|טוב|חד|יותר)|לא מתאימ")
# The model is not told any date, so a time span in its sentence is made up.
_TIME = re.compile(r"שנים|שנתיים|חודשים|חודשיים|שבועות|שבועיים|לפני שנה|שנה שעברה")


def check_sentence(sentence, data: DraftInput, known_brands: set) -> str:
    """Return "" if the sentence may be used, otherwise why not (R-17, R-19, R-26).

    Used for model output and, later, for a manager's own edit (R-13).
    """
    if not isinstance(sentence, str) or not sentence.strip():
        return "empty"
    s = sentence.strip()
    if len(s) > MAX_SENTENCE:
        return "too_long"
    if "\n" in s or "\r" in s:
        return "multi_line"
    if any(ch.isdigit() for ch in s):
        return "digits"
    if re.search(r"[A-Za-z@{}]", s):          # also catches links
        return "latin_or_link"
    if not re.search(r"[א-ת]", s):
        return "not_hebrew"
    if _PRICE.search(s):
        return "price_or_offer"
    if _CLINICAL.search(s):
        return "clinical"
    if _TIME.search(s):
        return "time_claim"
    if any(brand in s for brand in known_brands if brand != data.frame_brand):
        return "unknown_product"
    if data.reason == "lenses" and ("משקפ" in s or "מסגרת" in s):
        return "glasses_in_lens_message"
    return ""


# --- drafting -----------------------------------------------------------------

@dataclass
class Draft:
    candidate: object
    sentence: str               # "" means the plain template
    template_id: str
    text: str                   # exactly what would be sent
    model: str


def _record(conn, customer_id, week, model, attempt, sentence, problem) -> None:
    with conn:                  # kept even if a later step fails (R-27)
        conn.execute(
            "INSERT INTO draft_attempts (created_at, week_start, customer_id, model,"
            " attempt, sentence, problem) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (datetime.now().isoformat(timespec="seconds"), week, customer_id, model,
             attempt, sentence, problem))


def _calls_today(conn, model: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM draft_attempts WHERE model = ? AND substr(created_at, 1, 10) = ?",
        (model, date.today().isoformat())).fetchone()[0]


def draft_for(conn, candidate, store_name: str, adapter, known_brands: set, week: str,
              daily_limit: int = DAILY_CALL_LIMIT):
    """Return (sentence, model). The sentence is "" if no attempt passed."""
    data = DraftInput.from_candidate(candidate, store_name)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        if _calls_today(conn, adapter.model) >= daily_limit:
            break
        sentence, served_by = "", adapter.model
        try:
            output, served_by = adapter.generate(data)
            if not isinstance(output, dict) or set(output) != {"sentence"}:
                problem = "wrong_shape"
            else:
                sentence = output["sentence"] if isinstance(output["sentence"], str) else ""
                problem = check_sentence(output["sentence"], data, known_brands)
        except BadOutput as error:
            problem = str(error)
        except AdapterUnavailable:
            problem = "unavailable"
        _record(conn, candidate.customer_id, week, adapter.model, attempt, sentence, problem)
        if not problem:
            return sentence.strip(), served_by
    return "", adapter.model


def draft_lists(conn, as_of: date, adapter, only_store: str = "",
                daily_limit: int = DAILY_CALL_LIMIT, lists: dict | None = None) -> dict:
    """Return {store_id: [Draft]} for this week's lists. Nothing is sent.

    A sentence already drafted this week is reused, so reopening a list costs nothing.
    Pass `lists` from build_weekly_lists() to draft exactly those, not a new computation.
    """
    week = eligibility.week_start(as_of).isoformat()
    names = {r["store_id"]: r["name"] for r in conn.execute("SELECT * FROM stores")}
    brands = {r[0] for r in conn.execute("SELECT DISTINCT brand FROM frames")}
    drafts: dict = {}
    if lists is None:
        lists = eligibility.build_weekly_lists(conn, as_of)
    for store_id, store in lists.items():
        if only_store and store_id != only_store:
            continue
        drafts[store_id] = []
        for c in store.selected:
            saved = conn.execute(
                "SELECT sentence, model FROM drafts"
                " WHERE customer_id = ? AND week_start = ? AND reason = ?",
                (c.customer_id, week, c.reason)).fetchone()
            data = DraftInput.from_candidate(c, names[store_id])
            if (saved and saved["sentence"] and saved["model"].startswith(adapter.model)
                    and not check_sentence(saved["sentence"], data, brands)):
                sentence, model = saved["sentence"], saved["model"]
            else:
                sentence, model = draft_for(conn, c, names[store_id], adapter, brands, week,
                                            daily_limit)
                with conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO drafts VALUES (?, ?, ?, ?, ?, ?)",
                        (c.customer_id, week, c.reason, sentence, model,
                         datetime.now().isoformat(timespec="seconds")))
            template_id, text = templates.render(c.reason, c.first_name, names[store_id],
                                                 sentence, c.slot)
            drafts[store_id].append(Draft(c, sentence, template_id, text, model))
    return drafts


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draft this week's messages. Sends nothing.")
    parser.add_argument("--db", type=Path, default=Path("var/clear_optics.db"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--store", default="", help="one store, for example S01")
    parser.add_argument("--real", action="store_true", help="call Claude (costs money)")
    parser.add_argument("--env-file", type=Path, default=settings.ENV_FILE,
                        help="where the key and model name are read from")
    args = parser.parse_args(argv)
    if not args.db.exists():
        print(f"No database at {args.db}. Run: python3 -m app.importer", file=sys.stderr)
        return 1

    conn = db.connect(args.db)
    try:
        adapter = (claude_from(settings.read(args.env_file, os.environ, CLAUDE_SETTINGS))
                   if args.real else FakeAdapter())
        drafts = draft_lists(conn, args.as_of, adapter, args.store)
    except AdapterMisconfigured as error:
        print(f"Cannot call Claude: {error}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    for store_id, items in drafts.items():
        for d in items:
            print(f"\n[{store_id} {d.candidate.customer_id} {d.template_id}]\n{d.text}")
    total = [d for items in drafts.values() for d in items]
    print(f"\n{len(total)} drafts, {sum(not d.sentence for d in total)} without a personal "
          f"sentence. Nothing was sent. Templates approved by Meta: no.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
