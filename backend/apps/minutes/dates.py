"""
Deadlines as people say them ("by Friday", "tomorrow 5 pm", "20th December", "end of the month"),
turned into a date (and a time when one is given), counted from the day of the meeting.

Only English is handled: the minutes are made from the English transcript (Hindi speech is
translated by Whisper). Anything that cannot be read is kept as the words that were said.
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = {
    name: index
    for index in range(1, 13)
    for name in (calendar.month_name[index].lower(), calendar.month_abbr[index].lower())
}
MONTHS["sept"] = 9
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_WEEKDAY = r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
_NUMBER_WORDS = {"one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10}


@dataclass
class Deadline:
    day: date
    at: time | None = None

    def as_datetime(self) -> datetime:
        return datetime.combine(self.day, self.at or time(0, 0))


def _weekday_index(word: str) -> int:
    word = word.lower()[:3]
    return [w[:3] for w in WEEKDAYS].index(word)


def _parse_time(text: str) -> time | None:
    t = text.lower()
    if re.search(r"\b(noon|midday)\b", t):
        return time(12, 0)
    if re.search(r"\b(eod|end of (the )?day|close of business|cob)\b", t):
        return time(18, 0)
    m = re.search(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?![a-z])", t)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        if not (1 <= hour <= 12 and minute < 60):
            return None
        pm = m.group(3).startswith("p")
        hour = hour % 12 + (12 if pm else 0)
        return time(hour, minute)
    m = re.search(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\s*(?:hrs|hours|h)?\b", t)
    if m and not re.search(r"\d[:.]\d{2}[:.]\d", t):
        return time(int(m.group(1)), int(m.group(2)))
    m = re.search(r"\b(\d{1,2})\s*o'?\s*clock\b", t)
    if m and 1 <= int(m.group(1)) <= 12:
        hour = int(m.group(1))
        return time(hour + 12 if hour < 8 else hour, 0)  # "by 5 o'clock" in an office means 5 PM
    return None


def _year_for(month: int, day: int, base: date) -> date | None:
    """A date without a year is the next one on or after the meeting (a deadline is not in the past)."""
    for year in (base.year, base.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            return None
        if candidate >= base - timedelta(days=7):
            return candidate
    return None


def _parse_day(text: str, base: date) -> date | None:
    t = text.lower()
    t = re.sub(r"\s+", " ", t)

    # ISO and numeric dates: 2026-12-20, 20/12/2026, 20-12, 20.12.26 (day first, as in India)
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})(?:[/.-](\d{2,4}))?\b", t)
    if m and not re.search(r"\d[:.]\d{2}\s*(am|pm|a\.m|p\.m)", m.group(0)):
        day, month = int(m.group(1)), int(m.group(2))
        if 1 <= month <= 12 and 1 <= day <= 31:
            if m.group(3):
                year = int(m.group(3))
                year += 2000 if year < 100 else 0
                try:
                    return date(year, month, day)
                except ValueError:
                    return None
            if m.group(0).count(".") == 0 or m.group(3):  # "5.30" is a time, not 5 March
                return _year_for(month, day, base)

    # 20th December (2026) / December 20(th)(, 2026)
    m = re.search(rf"\b{_DAY}\s+(?:of\s+)?{_MONTH}\b(?:,?\s+(\d{{4}}))?", t)
    if m:
        day, month, year = int(m.group(1)), MONTHS[m.group(2)[:3]], m.group(3)
        return _safe_date(int(year), month, day) if year else _year_for(month, day, base)
    m = re.search(rf"\b{_MONTH}\s+{_DAY}\b(?:,?\s+(\d{{4}}))?", t)
    if m:
        month, day, year = MONTHS[m.group(1)[:3]], int(m.group(2)), m.group(3)
        return _safe_date(int(year), month, day) if year else _year_for(month, day, base)

    if re.search(r"\bday after tomorrow\b", t):
        return base + timedelta(days=2)
    if re.search(r"\b(tomorrow|tmrw)\b", t):
        return base + timedelta(days=1)
    if re.search(r"\b(today|tonight|this evening|this afternoon|eod|end of (the )?day)\b", t):
        return base

    m = re.search(r"\bin (\d+|one|two|three|four|five|six|seven|ten|a|an) (day|week|month)s?\b", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUMBER_WORDS[m.group(1)]
        if m.group(2) == "day":
            return base + timedelta(days=n)
        if m.group(2) == "week":
            return base + timedelta(weeks=n)
        return _add_months(base, n)

    m = re.search(rf"\b{_WEEKDAY}\b", t)
    if m:
        ahead = (_weekday_index(m.group(1)) - base.weekday()) % 7
        return base + timedelta(days=ahead or 7)  # "on Monday", said on a Monday, is next week

    if re.search(r"\b(end of (the |this )?week|this week|weekend)\b", t):
        return base + timedelta(days=(4 - base.weekday()) % 7)  # Friday
    if re.search(r"\bnext week\b", t):
        return base + timedelta(days=7 - base.weekday())  # Monday of next week
    if re.search(r"\b(end of (the |this )?month|month[- ]end|this month)\b", t):
        return date(base.year, base.month, calendar.monthrange(base.year, base.month)[1])
    if re.search(r"\bnext month\b", t):
        return _add_months(base.replace(day=1), 1)
    return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def parse_deadline(text: str, base: date) -> Deadline | None:
    """The deadline in `text`, counted from `base` (the meeting day), or None if there is none."""
    if not text or not text.strip():
        return None
    day = _parse_day(text, base)
    at = _parse_time(text)
    if day is None and at is None:
        return None
    return Deadline(day or base, at)
