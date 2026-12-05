from datetime import date

from dateutil.relativedelta import relativedelta

from app.services.report_service import (
    ReportRange,
    average_of_last,
    change_pct,
    horizon_end,
    month_end,
    month_starts,
    project_occurrences,
    resolve_range,
    week_starts,
)

T = date(2026, 12, 4)
M = relativedelta(months=1)


def test_month_end() -> None:
    assert month_end(date(2026, 12, 4)) == date(2026, 12, 31)
    assert month_end(date(2028, 2, 29)) == date(2028, 2, 29)
    assert month_end(date(2026, 4, 1)) == date(2026, 4, 30)


def test_resolve_range():
    assert resolve_range(ReportRange("12m"), T, None) == (date(2026, 1, 1), date(2026, 12, 31))
    assert resolve_range(ReportRange("6m"), T, None) == (date(2026, 7, 1), date(2026, 12, 31))
    assert resolve_range(ReportRange("24m"), T, None) == (date(2025, 1, 1), date(2026, 12, 31))
    assert resolve_range(ReportRange("all"), T, date(2024, 3, 15)) == (
        date(2024, 3, 1),
        date(2026, 12, 31),
    )
    assert resolve_range(ReportRange("all"), T, None) == (date(2026, 12, 1), date(2026, 12, 31))


def test_month_starts_spans_year():
    assert month_starts(date(2026, 10, 1), date(2027, 1, 15)) == [
        date(2026, 10, 1),
        date(2026, 11, 1),
        date(2026, 12, 1),
        date(2027, 1, 1),
    ]


def test_horizon_end():
    assert horizon_end(T) == date(2027, 3, 31)


def test_project_monthly_future():
    assert project_occurrences(date(2026, 12, 20), M, T, horizon_end(T)) == [
        date(2026, 12, 20),
        date(2027, 1, 20),
        date(2027, 2, 20),
        date(2027, 3, 20),
    ]


def test_project_month_end_no_drift():
    assert project_occurrences(date(2027, 1, 31), M, T, horizon_end(T)) == [
        date(2027, 1, 31),
        date(2027, 2, 28),
        date(2027, 3, 31),
    ]


def test_project_overdue_counts_once_then_continues():
    assert project_occurrences(date(2026, 10, 15), M, T, horizon_end(T)) == [
        T,
        date(2026, 12, 15),
        date(2027, 1, 15),
        date(2027, 2, 15),
        date(2027, 3, 15),
    ]


def test_project_due_today_is_not_overdue():
    assert project_occurrences(T, M, T, horizon_end(T))[0:2] == [T, date(2027, 1, 4)]


def test_project_weekly():
    occ = project_occurrences(date(2026, 12, 7), relativedelta(weeks=1), T, horizon_end(T))
    assert len(occ) == 17 and occ[0] == date(2026, 12, 7) and occ[-1] == date(2027, 3, 29)


def test_project_yearly_outside_horizon():
    assert project_occurrences(date(2027, 7, 1), relativedelta(years=1), T, horizon_end(T)) == []


def test_project_non_recurring():
    h = horizon_end(T)
    assert project_occurrences(date(2026, 11, 1), None, T, h) == [T]
    assert project_occurrences(date(2027, 2, 10), None, T, h) == [date(2027, 2, 10)]
    assert project_occurrences(date(2027, 6, 1), None, T, h) == []


def test_week_starts():
    w = week_starts(T, 12)
    assert len(w) == 12 and w[0] == date(2026, 9, 14) and w[-1] == date(2026, 11, 30)


def test_change_pct():
    assert change_pct(1200, 1000) == 20
    assert change_pct(900, 1000) == -10
    assert change_pct(500, 0) is None


def test_average_of_last():
    assert average_of_last([120, 110, 100, 90]) == 110
    assert average_of_last([50]) == 50
    assert average_of_last([]) is None


def test_project_overdue_cadence_landing_on_today():
    # Missed Nov 4 cycle (shown as today) plus the Dec 4 cycle that is due today.
    assert project_occurrences(date(2026, 11, 4), M, T, horizon_end(T)) == [
        T,
        T,
        date(2027, 1, 4),
        date(2027, 2, 4),
        date(2027, 3, 4),
    ]
