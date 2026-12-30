#!/usr/bin/env python3
"""Draws the charts used in docs/spec.md and docs/rollout-90.md.

    python3 docs/img/make_charts.py

The numbers are copied from those documents: change them in both places.
Layout runs right to left, like the Hebrew text around it.
"""

from __future__ import annotations

from pathlib import Path

OUT = Path(__file__).resolve().parent
W = 760

INK, MUTED, GRID, SURFACE = "#191919", "#666666", "#dddddd", "#ffffff"
BLUE, ORANGE, GRAY = "#257de0", "#f47230", "#a8a8a8"
RAMP = {"prep": "#cde0f7", "pilot": "#6aa6ea", "all": "#1c62b4"}


def text(x, y, content, size=13, color=INK, anchor="start", bold=False) -> str:
    """Hebrew text. With direction rtl, anchor "start" is the right edge."""
    weight = ' font-weight="700"' if bold else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{color}" '
            f'direction="rtl" text-anchor="{anchor}"{weight}>{content}</text>')


def bar(right, y, width, height, color, round_end=True) -> str:
    """A bar that grows leftwards from `right`, rounded at its far end only."""
    left = right - width
    r = min(4, width / 2) if round_end else 0
    return (f'<path d="M{right:.1f},{y} H{left + r:.1f} Q{left:.1f},{y} {left:.1f},{y + r} '
            f'V{y + height - r} Q{left:.1f},{y + height} {left + r:.1f},{y + height} '
            f'H{right:.1f} Z" fill="{color}"/>')


def key(x, y, color, label) -> str:
    return f'<rect x="{x - 12}" y="{y - 10}" width="12" height="12" rx="3" fill="{color}"/>' \
        + text(x - 18, y, label, 12, MUTED)


def save(name, height, title, parts) -> None:
    body = "\n".join(parts)
    (OUT / name).write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height}" '
        f'viewBox="0 0 {W} {height}" role="img" aria-label="{title}" '
        'font-family="Arial, Helvetica, sans-serif">\n'
        f'<rect width="{W}" height="{height}" rx="10" fill="{SURFACE}" stroke="{GRID}"/>\n'
        f'{text(W - 24, 32, title, 17, bold=True)}\n{body}\n</svg>\n', encoding="utf-8")


def kpi() -> None:
    """Today against target: one panel per request, each on its own scale."""
    panels = [
        ("1. חזרה לבדיקה בזמן", "31%", 31, "38%", 38, 40, "תוך 12 חודשים"),
        ("2. שיחות מצב הזמנה ביום", "140", 140, "70", 70, 140, "60 יום מהעלייה"),
        ("3. העברות שלא נענות", "30%", 30, "מתחת ל-10%", 10, 40, "60 יום מהעלייה"),
    ]
    parts = [key(W - 24, 56, GRAY, "היום"), key(W - 90, 56, BLUE, "יעד [הנחה]")]
    for i, (name, now_label, now, goal_label, goal, scale, when) in enumerate(panels):
        right = W - 24 - i * 245
        base = 220
        parts.append(text(right, 88, name, 13, bold=True))
        parts.append(f'<line x1="{right - 215}" y1="{base}" x2="{right}" y2="{base}" stroke="{GRID}"/>')
        for x, value, label, color in ((right - 40, now, now_label, GRAY),
                                       (right - 125, goal, goal_label, BLUE)):
            h = 100 * value / scale
            parts.append(f'<path d="M{x - 55},{base} V{base - h + 4} Q{x - 55},{base - h} {x - 51},{base - h} '
                         f'H{x - 4} Q{x},{base - h} {x},{base - h + 4} V{base} Z" fill="{color}"/>')
            parts.append(text(x - 27, base - h - 8, label, 15, anchor="middle", bold=True))
        parts.append(text(right - 107, base + 20, when, 12, MUTED, "middle"))
    save("kpi.svg", 260, "מדדי הצלחה: היום מול היעד", parts)


def value_cost() -> None:
    rows = [  # name, first-year cost, yearly value (thousand ILS), note
        ("1. חידושים", 119, 800, "ערך = מכירות, לא רווח. בהיענות 2%: 320"),
        ("2. מצב הזמנה", 67, 65, "ביעד של 50% פחות שיחות. אם כולן: 130"),
        ("3. העברות", 77, 900, "אם רבע מהלא־נענות הן עסקה אבודה. אם כולן: 3,600"),
    ]
    right, span, top = 610, 520, 900
    parts = [key(W - 24, 56, ORANGE, "עלות שנה ראשונה"), key(W - 170, 56, BLUE, "ערך שנתי משוער")]
    y = 82
    for name, cost, value, note in rows:
        parts.append(text(W - 24, y + 22, name, 14, bold=True))
        for offset, amount, color in ((0, cost, ORANGE), (20, value, BLUE)):
            width = span * amount / top
            parts.append(bar(right, y + offset, width, 18, color))
            parts.append(text(right - width - 8, y + offset + 14, str(amount), 13, anchor="start"))
        parts.append(text(right, y + 56, note, 12, MUTED))
        y += 82
    parts.append(f'<line x1="{right}" y1="76" x2="{right}" y2="{y - 20}" stroke="{GRID}"/>')
    parts.append(text(W - 24, y + 6, "באלפי ₪. הערך הוא לשנה מלאה; בשנה הראשונה יהיה נמוך יותר בגלל ההרחבה ההדרגתית.", 12, MUTED))
    save("value-cost.svg", y + 24, "עלות מול ערך, לפי בקשה", parts)


def budget() -> None:
    rows = [  # name, tools and models, retainer (ILS a month)
        ("בקשה 1", 600, 0),
        ("שלוש הבקשות", 1150, 0),
        ("שימוש כפול", 2300, 0),
        ("שלוש + ריטיינר", 1150, 8000),
    ]
    right, span, top, ceiling = 610, 540, 10000, 7000
    parts = [key(W - 24, 56, BLUE, "כלים ומודלים"), key(W - 150, 56, ORANGE, "ריטיינר שירות")]
    y = 92
    for name, tools, retainer in rows:
        parts.append(text(W - 24, y + 14, name, 13, bold=True))
        width = span * tools / top
        parts.append(bar(right, y, width, 18, BLUE, round_end=not retainer))
        end = right - width
        if retainer:
            extra = span * retainer / top
            parts.append(bar(end - 2, y, extra - 2, 18, ORANGE))
            end -= extra
        parts.append(text(end - 8, y + 14, f"{tools + retainer:,}", 13))
        y += 36
    x = right - span * ceiling / top
    parts.append(f'<line x1="{x}" y1="74" x2="{x}" y2="{y - 6}" stroke="{INK}" stroke-width="2" stroke-dasharray="5 4"/>')
    parts.append(text(x - 8, 82, "תקרה: 7,000", 12, bold=True))
    parts.append(text(W - 24, y + 12, "₪ בחודש. הריטיינר חורג מהתקרה רק אם היא כוללת גם את שכר השירות (שאלה פתוחה).", 12, MUTED))
    save("budget.svg", y + 30, "עלות חודשית מול התקרה", parts)


def timeline() -> None:
    rows = [  # name, [(first day, last day, stage, label)]
        ("1. חידושים", [(0, 30, "prep", "הכנה"), (30, 60, "pilot", "פיילוט"), (60, 90, "all", "14 חנויות")]),
        ("2. מצב הזמנה", [(0, 60, "prep", "אפיון ובנייה"), (60, 90, "pilot", "פיילוט"), (90, 120, "all", "14 חנויות")]),
        ("3. העברות", [(0, 120, "prep", "איסוף, ספירת מלאי והכנה"), (120, 150, "pilot", "פיילוט"), (150, 180, "all", "14 חנויות")]),
    ]
    right, span = 640, 610

    def at(day):
        return right - span * day / 180

    parts = [key(W - 24, 56, RAMP["prep"], "הכנה"), key(W - 100, 56, RAMP["pilot"], "פיילוט בשתי חנויות"),
             key(W - 250, 56, RAMP["all"], "כל החנויות")]
    for day in (30, 60, 90, 150):  # gates, behind the bars
        parts.append(f'<line x1="{at(day)}" y1="74" x2="{at(day)}" y2="{76 + 38 * len(rows)}" '
                     f'stroke="{INK}" stroke-dasharray="3 3"/>')
    y = 80
    for name, stages in rows:
        parts.append(text(W - 24, y + 19, name, 13, bold=True))
        for first, last, stage, label in stages:
            parts.append(f'<rect x="{at(last) + 1:.1f}" y="{y}" width="{span * (last - first) / 180 - 2:.1f}" '
                         f'height="28" rx="4" fill="{RAMP[stage]}"/>')
            parts.append(text((at(first) + at(last)) / 2, y + 19, label, 12,
                              SURFACE if stage == "all" else INK, "middle"))
        y += 38
    for day in (0, 30, 60, 90, 120, 150, 180):
        label = f"שער {day}" if day in (30, 60, 90, 150) else f"יום {day}" if day else "התחלה"
        parts.append(text(at(day), y + 14, label, 11, MUTED, "middle"))
    save("timeline.svg", y + 30, "לוח זמנים: 90 יום וההמשך", parts)


if __name__ == "__main__":
    for chart in (kpi, value_cost, budget, timeline):
        chart()
    print("wrote", ", ".join(sorted(p.name for p in OUT.glob("*.svg"))))
