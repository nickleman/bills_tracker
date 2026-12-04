"""Reports & graphs: pure date and projection helpers."""

from datetime import date, timedelta
from typing import Literal

from dateutil.relativedelta import relativedelta

RangeKey = Literal["6m", "12m", "24m", "all"]

_RANGE_MONTHS: dict[str, int] = {"6m": 6, "12m": 12, "24m": 24}


def month_start(d: date) -> date:
    return d.replace(day=1)


def resolve_range(key: RangeKey, today: date, earliest_payment: date | None) -> tuple[date, date]:
    """Return (start, end) for a range key; end is always today."""
    if key == "all":
        return month_start(earliest_payment or today), today
    months = _RANGE_MONTHS[key]
    return month_start(today) - relativedelta(months=months - 1), today


def month_starts(start: date, end: date) -> list[date]:
    """First-of-month for every month touching [start, end]."""
    out: list[date] = []
    cur = month_start(start)
    while cur <= end:
        out.append(cur)
        cur += relativedelta(months=1)
    return out


def horizon_end(today: date) -> date:
    """Last day of the month three months after today's month."""
    return month_start(today) + relativedelta(months=4) - timedelta(days=1)


def project_occurrences(
    due: date, delta: relativedelta | None, today: date, horizon: date
) -> list[date]:
    """Projected due dates up to the horizon.

    An overdue occurrence is returned dated today; recurring bills then
    continue on their original schedule (computed from `due` to avoid drift).
    """
    if delta is None:
        d = today if due < today else due
        return [d] if d <= horizon else []
    out: list[date] = []
    if due < today:
        out.append(today)
    k = 0
    while due + delta * k < today:
        k += 1
    while (d := due + delta * k) <= horizon:
        out.append(d)
        k += 1
    return out


def week_starts(today: date, count: int) -> list[date]:
    """Mondays, oldest first; the last is this week's Monday."""
    monday = today - timedelta(days=today.weekday())
    return [monday - timedelta(weeks=count - 1 - i) for i in range(count)]


def change_pct(trailing: float, prior: float) -> int | None:
    if not prior:
        return None
    return round((trailing - prior) / prior * 100)


def average_of_last(amounts_newest_first: list[float], n: int = 3) -> float | None:
    recent = amounts_newest_first[:n]
    if not recent:
        return None
    return sum(recent) / len(recent)
