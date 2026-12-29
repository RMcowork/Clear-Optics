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

_GLASSES = "היי {name}, כאן {store}. עברו לפחות שנתיים מאז בדיקת הראייה האחרונה אצלנו.{personal}"
_LENSES = "היי {name}, כאן {store}. ייתכן שהגיע הזמן לחדש את מלאי עדשות המגע.{personal}"

TEMPLATES = {
    "renewal_glasses_slot":
        _GLASSES + " נשמח לקבוע לך בדיקה, למשל ביום {when}."
                   " לאישור או לתיאום מועד אחר השיבו להודעה.",
    "renewal_glasses_open":
        _GLASSES + " נשמח לקבוע לך בדיקה. השיבו להודעה ונתאם מועד.",
    "renewal_lenses_slot":
        _LENSES + " אפשר לעבור אלינו להצטייד, ואם נוח גם לקבוע בדיקה ביום {when}."
                  " השיבו להודעה.",
    "renewal_lenses_open":
        _LENSES + " אפשר לעבור אלינו להצטייד. השיבו להודעה ונשמח לעזור.",
}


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


def _compose(reason: str, name: str, store: str, sentence: str, slot):
    """Return (template_id, the values used, the full message)."""
    template_id = f"renewal_{reason}_{'slot' if slot else 'open'}"
    sentence = " ".join(sentence.split())       # Meta refuses runs of spaces in a variable
    if sentence and sentence[-1] not in ".!?":
        sentence += "."
    values = {"name": name, "store": store, "personal": sentence,
              "when": when_text(slot) if slot else ""}

    def fill() -> str:
        personal = f" {values['personal']}" if values["personal"] else ""
        body = TEMPLATES[template_id].format(**{**values, "personal": personal})
        return f"{body}\n{UNSUBSCRIBE_LINE}"

    message = fill()
    if len(message) > MAX_MESSAGE:
        values["personal"] = ""
        message = fill()
    if len(message) > MAX_MESSAGE:
        raise ValueError("message is too long even without the personal sentence")
    return template_id, values, message


def render(reason: str, name: str, store: str, sentence: str = "", slot=None):
    """Return (template_id, full message exactly as it would be sent).

    If the sentence would push the message over the limit, it is dropped.
    """
    template_id, _, message = _compose(reason, name, store, sentence, slot)
    return template_id, message


def call(reason: str, name: str, store: str, sentence: str = "", slot=None):
    """Return (variant, its parameters in order, the message Meta will deliver)."""
    template_id, values, message = _compose(reason, name, store, sentence, slot)
    note = "_note" if values["personal"] else ""
    text = TEMPLATES[template_id]
    params = [values[key] for key in re.findall(r"\{(\w+)\}", text) if values[key]]
    return template_id + note, params, message
