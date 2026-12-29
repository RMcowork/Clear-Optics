"""The fixed message templates (R-17 to R-20).

A WhatsApp message that the business starts must use a template Meta approved.
These have not been submitted, so META_APPROVED is False and the screen must say
so. Code fills every variable; the model supplies at most {personal}.
"""

from __future__ import annotations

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


def render(reason: str, name: str, store: str, sentence: str = "", slot=None):
    """Return (template_id, full message exactly as it would be sent).

    If the sentence would push the message over the limit, it is dropped.
    """
    template_id = f"renewal_{reason}_{'slot' if slot else 'open'}"
    sentence = sentence.strip()
    if sentence and sentence[-1] not in ".!?":
        sentence += "."

    def fill(personal: str) -> str:
        body = TEMPLATES[template_id].format(
            name=name, store=store, personal=personal,
            when=when_text(slot) if slot else "")
        return f"{body}\n{UNSUBSCRIBE_LINE}"

    message = fill(f" {sentence}" if sentence else "")
    if len(message) > MAX_MESSAGE:
        message = fill("")
    if len(message) > MAX_MESSAGE:
        raise ValueError("message is too long even without the personal sentence")
    return template_id, message
