from datetime import date, datetime

from app.database import get_database
from app.models.bill import BillCategory
from app.services import report_service
from tests.report_fixtures import make_bill, make_payment, seed_monthly

T = date(2026, 12, 4)


async def test_monthly_report_6m(client):
    db = get_database()
    await seed_monthly(db)
    r = await report_service.get_monthly_report(db, date(2026, 7, 1), T, T)
    assert [m.label for m in r.months] == [
        "Jul 2026", "Aug 2026", "Sep 2026", "Oct 2026", "Nov 2026",
        "Dec 2026", "Jan 2027", "Feb 2027", "Mar 2027",
    ]  # fmt: skip
    assert [m.paid for m in r.months] == [100, 110, 300, 0, 1620, 1500, 0, 0, 0]
    assert [m.projected for m in r.months] == [0, 0, 0, 0, 0, 110, 1610, 1610, 1610]
    assert r.months[5].is_current and r.months[6].is_future
    assert r.months[2].paid_by_category[BillCategory.insurance] == 300
    assert len(r.months[0].projected_by_category) == 6
    rows = {c.category: c for c in r.categories}
    assert [c.category for c in r.categories] == [
        BillCategory.rent,
        BillCategory.utilities,
        BillCategory.insurance,
    ]
    u = rows[BillCategory.utilities]
    assert (u.last_month, u.monthly_average, u.total, u.next_projected) == (120, 66, 330, 110)
    assert (rows[BillCategory.rent].monthly_average, rows[BillCategory.rent].total) == (300, 3000)
    assert rows[BillCategory.insurance].next_projected == 0
    assert r.has_payments is True


async def test_summary_report(client):
    db = get_database()
    await seed_monthly(db)
    s = await report_service.get_summary_report(db, date(2026, 7, 1), T, T)
    assert (s.paid_this_month, s.paid_this_month_count, s.last_month) == (1500, 1, 1620)
    assert (s.projected_next_month, s.monthly_average) == (1610, 426)
    assert [(c.name, c.amount) for c in s.category_totals] == [
        ("Rent", 3000),
        ("Utilities", 330),
        ("Insurance", 300),
    ]
    assert [(m.name, m.count) for m in s.methods] == [
        ("Card", 3),
        ("Bank Transfer", 2),
        ("Check", 1),
    ]
    assert len(s.weekly) == 12
    assert s.weekly[-1].total == 1500
    assert s.weekly[0].week_start == date(2026, 9, 14)


async def test_range_all_starts_at_earliest_payment(client):
    db = get_database()
    await seed_monthly(db)
    assert await report_service.get_range(db, "all", T) == (date(2026, 6, 1), T)
    assert await report_service.get_range(db, "6m", T) == (date(2026, 7, 1), T)


async def test_range_boundaries(client):
    db = get_database()
    bid = await make_bill(db, name="X", category="other")
    await make_payment(db, bid, datetime(2026, 7, 1, 0, 0), 10)
    await make_payment(db, bid, datetime(2026, 12, 4, 23, 30), 20)
    await make_payment(db, bid, datetime(2026, 12, 5), 40)
    r = await report_service.get_monthly_report(db, date(2026, 7, 1), T, T)
    assert r.months[0].paid == 10
    assert r.months[5].paid == 20
    assert sum(m.paid for m in r.months) == 30
    assert r.categories[0].total == 30


async def test_empty_db(client):
    db = get_database()
    r = await report_service.get_monthly_report(db, date(2026, 12, 1), T, T)
    assert r.has_payments is False
    assert len(r.months) == 4
    assert r.categories == []
    s = await report_service.get_summary_report(db, date(2026, 12, 1), T, T)
    assert s.monthly_average == 0
    assert s.methods == []
    assert len(s.weekly) == 12
    assert s.has_payments is False


async def test_projection_uses_bill_amount_without_payments_and_skips_paid_nonrecurring(client):
    db = get_database()
    await make_bill(
        db,
        name="Gym",
        category="subscription",
        recurring=True,
        frequency="monthly",
        due_date=datetime(2027, 1, 15),
        amount=40.0,
    )
    await make_bill(
        db,
        name="Done",
        category="other",
        status="paid",
        due_date=datetime(2027, 1, 10),
        amount=75.0,
    )
    proj = await report_service.get_projection(db, T)
    assert sorted(proj) == [
        date(2026, 12, 1), date(2027, 1, 1), date(2027, 2, 1), date(2027, 3, 1),
    ]  # fmt: skip
    assert proj[date(2026, 12, 1)][BillCategory.subscription] == 0
    for m in (date(2027, 1, 1), date(2027, 2, 1), date(2027, 3, 1)):
        assert proj[m][BillCategory.subscription] == 40
        assert proj[m][BillCategory.other] == 0
        assert len(proj[m]) == 6
