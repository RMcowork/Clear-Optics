"""The fixed message templates (R-17 to R-20).

A WhatsApp message that the business starts must use a template Meta approved.
These have not been submitted, so META_APPROVED is False and the screen must say
so; live mode (R-43) checks the approval with Meta before it starts. Code fills
every variable; the model supplies at most {personal}.
"""

from __future__ import annotations

import re
from datetime import date

META_APPROVED = False
MAX_MESSAGE = 400                      # R-18
UNSUBSCRIBE_LINE = "להסרה מהדיוור השיבו: הסר"
WEEKDAYS = ["שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת", "ראשון"]  # date.weekday()

STANDARD = "standard"

_GLASSES = "היי {name}, כאן {store}. עברו לפחות שנתיים מאז בדיקת הראייה האחרונה אצלנו.{personal}"
_LENSES = "היי {name}, כאן {store}. ייתכן שהגיע הזמן לחדש את מלאי עדשות המגע.{personal}"
_HELLO = "היי {name}, כאן {store}."

# The manager picks a wording (R-63); the fixed words are never edited on screen.
# reason -> wording -> (label, with a suggested time, without one). The first is the default.
_TEXTS = {
    "glasses": {
        STANDARD: (
            "הנוסח הרגיל",
            _GLASSES + " נשמח לקבוע לך בדיקה, למשל ביום {when}."
                       " לאישור או לתיאום מועד אחר השיבו להודעה.",
            _GLASSES + " נשמח לקבוע לך בדיקה. השיבו להודעה ונתאם מועד."),
        "short": (
            "קצר",
            _HELLO + "{personal} אפשר לקבוע אצלנו בדיקת ראייה, למשל ביום {when}. השיבו להודעה.",
            _HELLO + "{personal} אפשר לקבוע אצלנו בדיקת ראייה. השיבו להודעה ונתאם מועד."),
        "warm": (
            "חם",
            _HELLO + " נשמח לראות אותך שוב, כי מאז בדיקת הראייה האחרונה אצלנו עברו לפחות"
                     " שנתיים.{personal} מתאים לך ביום {when}? השיבו להודעה לאישור או לתיאום"
                     " מועד אחר.",
            _HELLO + " נשמח לראות אותך שוב, כי מאז בדיקת הראייה האחרונה אצלנו עברו לפחות"
                     " שנתיים.{personal} השיבו להודעה ונתאם בדיקה."),
    },
    "lenses": {
        STANDARD: (
            "הנוסח הרגיל",
            _LENSES + " אפשר לעבור אלינו להצטייד, ואם נוח גם לקבוע בדיקה ביום {when}."
                      " השיבו להודעה.",
            _LENSES + " אפשר לעבור אלינו להצטייד. השיבו להודעה ונשמח לעזור."),
        "short": (
            "קצר",
            _HELLO + "{personal} מחדשים עדשות מגע? נשמח לעזור, ואפשר גם לקבוע בדיקה ביום"
                     " {when}. השיבו להודעה.",
            _HELLO + "{personal} מחדשים עדשות מגע? נשמח לעזור. השיבו להודעה."),
        "order": (
            "הזמנה מראש",
            _HELLO + " אפשר להזמין אצלנו מלאי חדש של עדשות מגע.{personal} ואם נוח, נקבע גם"
                     " בדיקה ביום {when}. השיבו להודעה.",
            _HELLO + " אפשר להזמין אצלנו מלאי חדש של עדשות מגע.{personal} השיבו להודעה"
                     " ונטפל בזה."),
    },
}


def template_id(reason: str, wording: str, timed: bool) -> str:
    """renewal_lenses_slot; renewal_lenses_short_open for another wording."""
    extra = "" if wording == STANDARD else f"_{wording}"
    return f"renewal_{reason}{extra}_{'slot' if timed else 'open'}"


WORDINGS = {reason: {key: value[0] for key, value in texts.items()}
            for reason, texts in _TEXTS.items()}
TEMPLATES = {template_id(reason, wording, timed): value[1 if timed else 2]
             for reason, texts in _TEXTS.items()
             for wording, value in texts.items()
             for timed in (True, False)}


def when_text(slot) -> str:
    day = date.fromisoformat(slot.date)
    return f"{WEEKDAYS[day.weekday()]}, {day.day}.{day.month} בשעה {slot.time}"


# With and without the suggested time and the personal sentence. Meta rejects an
# empty variable, so "no sentence" is a template of its own.
META_VARIANTS = [f"{template_id}{note}" for template_id in TEMPLATES for note in ("_note", "")]


def meta_body(variant: str) -> str:
    """The exact body to submit to Meta, with {{1}}, {{2}}... in order of appearance."""
    note = variant.endswith("_note")
    text = TEMPLATES[variant.removesuffix("_note")]
    if not note:
        text = text.replace("{personal}", "")
    else:
        text = text.replace("{personal}", " {personal}")
    for number, name in enumerate(re.findall(r"\{(\w+)\}", text), 1):
        text = text.replace("{%s}" % name, "{{%d}}" % number)
    return f"{text}\n{UNSUBSCRIBE_LINE}"


def _compose(reason: str, name: str, store: str, sentence: str, slot, wording: str):
    """Return (template_id, the values used, the full message)."""
    chosen = template_id(reason, wording, bool(slot))
    sentence = " ".join(sentence.split())       # Meta refuses runs of spaces in a variable
    if sentence and sentence[-1] not in ".!?":
        sentence += "."
    values = {"name": name, "store": store, "personal": sentence,
              "when": when_text(slot) if slot else ""}

    def fill() -> str:
        personal = f" {values['personal']}" if values["personal"] else ""
        body = TEMPLATES[chosen].format(**{**values, "personal": personal})
        return f"{body}\n{UNSUBSCRIBE_LINE}"

    message = fill()
    if len(message) > MAX_MESSAGE:
        values["personal"] = ""
        message = fill()
    if len(message) > MAX_MESSAGE:
        raise ValueError("message is too long even without the personal sentence")
    return chosen, values, message


def render(reason: str, name: str, store: str, sentence: str = "", slot=None,
           wording: str = STANDARD):
    """Return (template_id, full message exactly as it would be sent).

    If the sentence would push the message over the limit, it is dropped.
    """
    chosen, _, message = _compose(reason, name, store, sentence, slot, wording)
    return chosen, message


def call(reason: str, name: str, store: str, sentence: str = "", slot=None,
         wording: str = STANDARD):
    """Return (variant, its parameters in order, the message Meta will deliver)."""
    chosen, values, message = _compose(reason, name, store, sentence, slot, wording)
    note = "_note" if values["personal"] else ""
    text = TEMPLATES[chosen]
    params = [values[key] for key in re.findall(r"\{(\w+)\}", text) if values[key]]
    return chosen + note, params, message
