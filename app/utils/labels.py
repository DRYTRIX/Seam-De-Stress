"""Localized labels for dates, durations and due dates, shared by templates."""

from datetime import date

from flask_babel import format_date, ngettext
from flask_babel import gettext as _

_DATE_PATTERNS = {"short": "EEE d", "medium": "EEE d MMM", "long": "EEEE d MMMM", "weekday": "EEEE", "weekday_short": "EEE"}


def day_label(day, style="long"):
    """The year is only added when the date is far enough away to be ambiguous."""
    pattern = _DATE_PATTERNS[style]
    if style in ("medium", "long") and abs((day - date.today()).days) > 180:
        pattern += " y"
    return format_date(day, pattern)


def sentence_start(text):
    """Dutch and French day names are lowercase; str.capitalize() would also
    lowercase the rest of the string."""
    return text[:1].upper() + text[1:]


def duration_label(minutes):
    hours, rest = divmod(int(minutes), 60)
    if not hours and rest:
        return _("%(minutes)s min", minutes=rest)
    if not rest:
        return _("%(hours)sh", hours=hours)
    return _("%(hours)sh %(minutes)s", hours=hours, minutes=f"{rest:02d}")


def due_label(order):
    due = order.promised_date
    days = (due - date.today()).days if due else None
    if days is None:
        label = _("no date")
    elif days < 0:
        label = ngettext("%(num)s day late", "%(num)s days late", -days)
    elif days == 0:
        label = _("due today")
    elif days == 1:
        label = _("due tomorrow")
    else:
        label = day_label(due, "weekday" if days < 7 else "medium")
    if order.express:
        return _("Express, %(due)s", due=label)
    return sentence_start(label)
