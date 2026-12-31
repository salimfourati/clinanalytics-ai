"""Trusted UTC calendar boundaries for all natural-language queries."""
from datetime import date, datetime, timedelta, timezone
import json


def _month_start(day, offset=0):
    index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def utc_calendar(reference=None):
    """Return ISO dates; every range uses an exclusive upper bound."""
    day = reference if reference is not None else datetime.now(timezone.utc).date()
    if type(day) is not date:
        raise TypeError("reference must be a calendar date")
    month = _month_start(day)
    quarter = _month_start(day, -((day.month - 1) % 3))
    week = day - timedelta(days=day.weekday())
    tomorrow = day + timedelta(days=1)
    year = date(day.year, 1, 1)
    def bounds(start, end):
        return [start.isoformat(), end.isoformat()]
    return {
        "timezone": "UTC", "reference_date": day.isoformat(),
        "today": bounds(day, tomorrow),
        "yesterday": bounds(day - timedelta(days=1), day),
        "this_week": bounds(week, week + timedelta(days=7)),
        "last_week": bounds(week - timedelta(days=7), week),
        "this_month": bounds(month, _month_start(day, 1)),
        "last_month": bounds(_month_start(day, -1), month),
        "this_quarter": bounds(quarter, _month_start(quarter, 3)),
        "last_quarter": bounds(_month_start(quarter, -3), quarter),
        "this_year": bounds(year, date(day.year + 1, 1, 1)),
        "last_year": bounds(date(day.year - 1, 1, 1), year),
        "last_7_calendar_days_including_today": bounds(day - timedelta(days=6), tomorrow),
        "last_30_calendar_days_including_today": bounds(day - timedelta(days=29), tomorrow),
    }


def parse_utc_period(value):
    """Parse ISO calendar dates/timestamps from PostgreSQL, never arbitrary prose."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        import re
        if re.fullmatch(r"\d{4}-\d{2}", value):
            value += "-01"
        if not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:?\d{2})?)?",
            value,
        ):
            raise ValueError("Expected ISO calendar period")
        parsed = datetime.fromisoformat(value)
    else:
        raise ValueError("Expected ISO calendar period")
    return (parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None
            else parsed.astimezone(timezone.utc))


def display_utc_period(value):
    if value.time() == datetime.min.time():
        return value.date().isoformat()
    return value.isoformat()


def calendar_context(reference=None):
    return ("TRUSTED SERVER CALENDAR (UTC; each pair is [inclusive start, exclusive end]). "
            "Use these dates for relative calendar requests, not the latest date in the dataset. "
            "Explicit dates from the user take precedence over defaults. "
            + json.dumps(utc_calendar(reference), ensure_ascii=False, sort_keys=True))
