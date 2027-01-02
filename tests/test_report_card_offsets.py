"""Bills paid by credit card count once in the reports: not again as Credit Card."""

from datetime import date, datetime
from typing import Any

import pytest

from app.database import get_database
from app.models.report import MonthlyReport, MonthPoint, SummaryReport
from app.services import category_service, report_service
from tests.report_fixtures import make_bill, make_payment

T = date(2026, 12, 4)
START = date(2026, 7, 1)
END = date(2026, 12, 31)


async def _bill(name: str, category: str, *payments: tuple[datetime, float, str]) -> str:
    """A bill with nothing left to project, and its payments."""
    db = get_database()
    bid = await make_bill(db, name=name, category=category, status="paid")
    for day, amount, method in payments:
        await make_payment(db, bid, day, amount, method)
    return bid


async def _electric_and_visa(method: str = "card") -> str:
    await _bill("Electric", "utilities", (datetime(2026, 11, 20), 120, method))
    return await _bill("Visa", "credit_card", (datetime(2026, 12, 2), 500, "bank_transfer"))


async def _monthly() -> MonthlyReport:
    return await report_service.get_monthly_report(get_database(), START, END, T)


async def _summary() -> SummaryReport:
    return await report_service.get_summary_report(get_database(), START, END, T)


def _month(report: MonthlyReport, year: int, month: int) -> MonthPoint:
    return next(m for m in report.months if m.month == date(year, month, 1))


async def test_card_paid_bill_counts_once_monthly(client):
    await _electric_and_visa()
    r = await _monthly()
    nov, dec = _month(r, 2026, 11), _month(r, 2026, 12)
    assert (nov.paid, nov.paid_card_offsets) == (120, {})
    assert (dec.paid, dec.paid_by_category["credit_card"]) == (380, 380)
    assert dec.paid_card_offsets == {"utilities": 120}
    row = next(c for c in r.categories if c.category == "credit_card")
    assert row.total == 380
    assert r.card_offset == 120


async def test_card_paid_bill_counts_once_summary(client):
    await _electric_and_visa()
    s = await _summary()
    assert (s.paid_this_month, s.paid_this_month_count, s.last_month) == (380, 1, 120)
    assert [(c.name, c.amount) for c in s.category_totals] == [
        ("Credit Card", 380),
        ("Utilities", 120),
    ]
    assert s.weekly[-1].total == 380
    assert s.card_offset == 120


async def test_last_month_column_and_average_are_net(client):
    await _bill("Electric", "utilities", (datetime(2026, 11, 1), 120, "card"))
    await _bill("Visa", "credit_card", (datetime(2026, 11, 20), 500, "check"))
    r = await _monthly()
    row = next(c for c in r.categories if c.category == "credit_card")
    assert (row.last_month, row.monthly_average) == (380, 380)
    s = await _summary()
    assert (s.last_month, s.monthly_average) == (500, 500)


async def test_debit_never_subtracted(client):
    await _electric_and_visa("debit_card")
    r, s = await _monthly(), await _summary()
    assert _month(r, 2026, 12).paid == 500
    assert (r.card_offset, s.card_offset, s.paid_this_month) == (0, 0, 500)


async def test_no_card_bill_changes_nothing(client):
    await _bill("Electric", "utilities", (datetime(2026, 11, 20), 120, "card"))
    r = await _monthly()
    assert (_month(r, 2026, 11).paid, r.card_offset) == (120, 0)
    assert "credit_card" not in {c.category for c in r.categories}


async def test_charge_before_range_still_subtracted(client):
    await _bill("Electric", "utilities", (datetime(2026, 6, 25), 40, "card"))
    await _bill("Visa", "credit_card", (datetime(2026, 7, 3), 100, "check"))
    r = await _monthly()
    assert _month(r, 2026, 7).paid == 60


async def test_summary_ignores_offsets_outside_range(client):
    await _electric_and_visa()
    s = await report_service.get_summary_report(get_database(), START, date(2026, 11, 30), T)
    assert s.card_offset == 0
    assert [(c.name, c.amount) for c in s.category_totals] == [("Utilities", 120)]


async def test_renamed_category(client):
    await category_service.update_category(get_database(), "credit_card", name="Plastic")
    await _electric_and_visa()
    s = await _summary()
    assert [(c.name, c.amount) for c in s.category_totals] == [("Plastic", 380), ("Utilities", 120)]


async def test_deleted_category_changes_nothing(client):
    await get_database().categories.delete_one({"key": "credit_card"})
    await _electric_and_visa()
    r = await _monthly()
    assert (_month(r, 2026, 12).paid, r.card_offset) == (500, 0)


async def test_card_bill_paid_by_card_is_not_a_charge(client):
    await _bill("Visa", "credit_card", (datetime(2026, 12, 1), 200, "card"))
    await _bill("Store card", "credit_card", (datetime(2026, 12, 2), 300, "check"))
    r = await _monthly()
    assert (_month(r, 2026, 12).paid, r.card_offset) == (500, 0)


async def test_payment_recorded_ahead(client):
    await _bill("Electric", "utilities", (datetime(2026, 12, 10), 50, "card"))
    await _bill(
        "Visa",
        "credit_card",
        (datetime(2026, 12, 8), 200, "check"),
        (datetime(2026, 12, 20), 200, "check"),
    )
    dec = _month(await _monthly(), 2026, 12)
    assert dec.paid == 400
    assert (dec.paid_by_category["credit_card"], dec.paid_by_category["utilities"]) == (350, 50)


async def test_payment_next_month_later_this_week(client):
    """Weekly totals reach past the month's end, so matching does too."""
    await _bill("Electric", "utilities", (datetime(2026, 12, 20), 50, "card"))
    await _bill("Visa", "credit_card", (datetime(2027, 1, 2), 200, "check"))
    today = date(2026, 12, 31)
    s = await report_service.get_summary_report(get_database(), START, END, today)
    assert s.weekly[-1].total == 150


async def test_fully_offset_card_keeps_series_and_row(client):
    await _bill("Electric", "utilities", (datetime(2026, 12, 1), 100, "card"))
    await _bill("Visa", "credit_card", (datetime(2026, 12, 2), 100, "check"))
    r = await _monthly()
    assert "credit_card" in {m.category for m in r.category_meta}
    assert _month(r, 2026, 12).paid_by_category["credit_card"] == 0
    row = next(c for c in r.categories if c.category == "credit_card")
    assert str(row.total) == "0.0"


async def _netflix_and_visa(**netflix: Any) -> str:
    db = get_database()
    monthly = {"recurring": True, "frequency": "monthly"}
    fields = {"due_date": datetime(2026, 12, 15), "amount": 20.0, **monthly, **netflix}
    bid = await make_bill(db, name="Netflix", category="subscription", **fields)
    await make_bill(
        db,
        name="Visa",
        category="credit_card",
        due_date=datetime(2026, 12, 28),
        amount=300.0,
        **monthly,
    )
    return bid


async def test_projection_autopay(client):
    await _netflix_and_visa(autopay=True, autopay_method="card")
    r = await _monthly()
    for m in r.months[5:]:
        assert (m.projected, m.projected_by_category["credit_card"]) == (300, 280)
        assert (m.projected_card_offsets, m.paid_card_offsets) == ({"subscription": 20}, {})
    assert r.card_offset == 80
    row = next(c for c in r.categories if c.category == "credit_card")
    assert row.next_projected == 280
    s = await _summary()
    assert (s.projected_next_month, s.card_offset) == (300, 0)


@pytest.mark.parametrize(
    ("last_method", "autopay", "expected"),
    [
        ("card", {}, 280),
        ("check", {}, 300),
        ("card", {"autopay": True, "autopay_method": "bank_transfer"}, 300),
        ("card", {"autopay": True}, 280),
        ("check", {"autopay_method": "card"}, 280),
        ("card", {"autopay_method": "check"}, 300),
    ],
)
async def test_projection_method(client, last_method, autopay, expected):
    bid = await _netflix_and_visa(**autopay)
    db = get_database()
    other = "check" if last_method == "card" else "card"
    await make_payment(db, bid, datetime(2026, 10, 15), 20, other)
    await make_payment(db, bid, datetime(2026, 11, 15), 20, last_method)
    jan = _month(await _monthly(), 2027, 1)
    assert jan.projected_by_category["credit_card"] == expected


async def test_by_bill_stays_gross(client):
    visa = await _electric_and_visa()
    rows = await report_service.get_bill_rows(get_database(), T)
    assert next(r for r in rows if r.id == visa).trailing_12 == 500


@pytest.mark.parametrize(
    ("due", "visa_paid", "january"),
    [
        # Overdue, so expected today; the January 2 bill is also due before the card is.
        (datetime(2026, 12, 2), datetime(2026, 12, 4), 160),
        (datetime(2026, 12, 4), datetime(2026, 12, 4), 80),  # due today
        (datetime(2026, 12, 5), datetime(2026, 12, 6), 80),  # card payment recorded ahead
    ],
)
async def test_unpaid_bill_never_reduces_an_actual_payment(client, due, visa_paid, january):
    db = get_database()
    monthly = {"recurring": True, "frequency": "monthly"}
    await make_bill(
        db, name="Internet", category="utilities", amount=80.0, due_date=due,
        autopay=True, autopay_method="card", **monthly,
    )  # fmt: skip
    visa = await make_bill(
        db, name="Visa", category="credit_card", due_date=datetime(2027, 1, 3), **monthly
    )
    await make_payment(db, visa, visa_paid, 500, "check")
    s = await _summary()
    assert (s.paid_this_month, s.weekly[-1].total, s.card_offset) == (500, 500, 0)
    assert [(c.name, c.amount) for c in s.category_totals] == [("Credit Card", 500)]
    r = await _monthly()
    dec, jan = _month(r, 2026, 12), _month(r, 2027, 1)
    assert (dec.paid, dec.projected, dec.paid_card_offsets) == (500, 80, {})
    assert jan.projected_card_offsets == {"utilities": january}


async def test_accounts_do_not_change_the_reports_yet(client):
    await _netflix_and_visa(autopay=True, autopay_method="card")
    await _electric_and_visa()
    before = (await _monthly(), await _summary())
    db = get_database()
    account = {"$set": {"account_id": "f" * 24}}
    await db.bills.update_many({}, account)
    await db.payments.update_many({}, account)
    assert (await _monthly(), await _summary()) == before
