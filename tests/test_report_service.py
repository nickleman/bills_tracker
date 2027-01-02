from datetime import date, datetime

from app.database import get_database
from app.services import report_service
from app.services.report_service import ReportRange
from tests.report_fixtures import make_bill, make_payment, seed_monthly

T = date(2026, 12, 4)
E = date(2026, 12, 31)  # range end: last day of the current month


async def test_monthly_report_6m(client):
    db = get_database()
    await seed_monthly(db)
    r = await report_service.get_monthly_report(db, date(2026, 7, 1), E, T)
    assert [m.label for m in r.months] == [
        "Jul 2026", "Aug 2026", "Sep 2026", "Oct 2026", "Nov 2026",
        "Dec 2026", "Jan 2027", "Feb 2027", "Mar 2027",
    ]  # fmt: skip
    assert [m.paid for m in r.months] == [100, 110, 300, 0, 1620, 1500, 0, 0, 0]
    assert [m.projected for m in r.months] == [0, 0, 0, 0, 0, 110, 1610, 1610, 1610]
    assert r.months[5].is_current and r.months[6].is_future
    assert r.months[2].paid_by_category["insurance"] == 300
    assert set(r.months[0].projected_by_category) == {"rent", "utilities", "insurance", "other"}
    rows = {c.category: c for c in r.categories}
    assert [c.category for c in r.categories] == [
        "insurance",
        "rent",
        "utilities",
    ]
    u = rows["utilities"]
    assert (u.last_month, u.monthly_average, u.total, u.next_projected) == (120, 66, 330, 110)
    assert (rows["rent"].monthly_average, rows["rent"].total) == (300, 3000)
    assert rows["insurance"].next_projected == 0
    assert r.has_payments is True


async def test_summary_report(client):
    db = get_database()
    await seed_monthly(db)
    s = await report_service.get_summary_report(db, date(2026, 7, 1), E, T)
    assert (s.paid_this_month, s.paid_this_month_count, s.last_month) == (1500, 1, 1620)
    assert (s.projected_next_month, s.monthly_average) == (1610, 426)
    assert [(c.name, c.amount) for c in s.category_totals] == [
        ("Rent", 3000),
        ("Utilities", 330),
        ("Insurance", 300),
    ]
    assert [(m.name, m.count) for m in s.methods] == [
        ("Credit Card", 3),
        ("Bank Transfer", 2),
        ("Check", 1),
    ]
    assert len(s.weekly) == 12
    assert s.weekly[-1].total == 1500
    assert s.weekly[0].week_start == date(2026, 9, 14)


async def test_range_all_starts_at_earliest_payment(client):
    db = get_database()
    await seed_monthly(db)
    assert await report_service.get_range(db, ReportRange("all"), T) == (date(2026, 6, 1), E)
    assert await report_service.get_range(db, ReportRange("6m"), T) == (date(2026, 7, 1), E)


async def test_range_boundaries(client):
    db = get_database()
    bid = await make_bill(db, name="X", category="other")
    await make_payment(db, bid, datetime(2026, 6, 30, 23, 59), 5)  # before range start
    await make_payment(db, bid, datetime(2026, 7, 1, 0, 0), 10)
    await make_payment(db, bid, datetime(2026, 12, 4, 23, 30), 20)
    await make_payment(db, bid, datetime(2026, 12, 31, 23, 59), 40)  # last day of month
    await make_payment(db, bid, datetime(2027, 1, 1), 80)  # next month: never counts
    r = await report_service.get_monthly_report(db, date(2026, 7, 1), E, T)
    assert r.months[0].paid == 10
    assert r.months[5].paid == 60
    assert sum(m.paid for m in r.months) == 70
    assert r.categories[0].total == 70


async def test_future_dated_payment_this_month_counts_next_month_does_not(client):
    db = get_database()
    bid = await make_bill(
        db, name="X", category="other", status="paid", due_date=datetime(2027, 1, 20)
    )
    await make_payment(db, bid, datetime(2026, 12, 20), 70, "check")
    await make_payment(db, bid, datetime(2027, 1, 5), 900, "check")
    start, end = await report_service.get_range(db, ReportRange("6m"), T)
    m = await report_service.get_monthly_report(db, start, end, T)
    assert m.months[5].paid == 70
    assert sum(p.paid for p in m.months) == 70
    assert m.categories[0].total == 70
    s = await report_service.get_summary_report(db, start, end, T)
    assert (s.paid_this_month, s.paid_this_month_count) == (70, 1)
    assert [(c.name, c.amount) for c in s.category_totals] == [("Other", 70)]
    assert [(x.name, x.count) for x in s.methods] == [("Check", 1)]
    # Dec 20 is next week, not this one; the week bucket ends Sunday Dec 6.
    assert s.weekly[-1].total == 0


async def test_weekly_includes_later_this_week(client):
    db = get_database()
    bid = await make_bill(db, name="X", category="other")
    await make_payment(db, bid, datetime(2026, 12, 6, 12), 25)  # Sunday, after Friday today
    await make_payment(db, bid, datetime(2026, 12, 7), 99)  # next Monday
    start, end = await report_service.get_range(db, ReportRange("6m"), T)
    s = await report_service.get_summary_report(db, start, end, T)
    assert s.weekly[-1].week_start == date(2026, 11, 30)
    assert s.weekly[-1].total == 25


async def test_monthly_average_ignores_months_before_tracking(client):
    db = get_database()
    bid = await make_bill(db, name="X", category="utilities")
    for m, amt in ((9, 30), (10, 60), (11, 90)):
        await make_payment(db, bid, datetime(2026, m, 10), amt)
    start, end = await report_service.get_range(db, ReportRange("12m"), T)
    assert start == date(2026, 1, 1)
    m = await report_service.get_monthly_report(db, start, end, T)
    assert m.categories[0].monthly_average == 60  # (30+60+90)/3, not /11
    s = await report_service.get_summary_report(db, start, end, T)
    assert s.monthly_average == 60


async def test_monthly_average_zero_when_no_complete_month(client):
    db = get_database()
    bid = await make_bill(db, name="X", category="utilities")
    await make_payment(db, bid, datetime(2026, 12, 2), 50)
    start, end = await report_service.get_range(db, ReportRange("12m"), T)
    m = await report_service.get_monthly_report(db, start, end, T)
    assert m.categories[0].monthly_average == 0
    s = await report_service.get_summary_report(db, start, end, T)
    assert s.monthly_average == 0


async def test_zero_and_partial_payments_count(client):
    db = get_database()
    bid = await make_bill(
        db, name="Var", category="utilities", recurring=True, frequency="monthly",
        due_date=datetime(2027, 1, 10), amount=200.0,
    )  # fmt: skip
    await make_payment(db, bid, datetime(2026, 12, 1), 0)  # zero
    await make_payment(db, bid, datetime(2026, 11, 10), 50)  # partial
    await make_payment(db, bid, datetime(2026, 10, 10), 100)
    await make_payment(db, bid, datetime(2026, 9, 10), 900)  # outside last 3
    start, end = await report_service.get_range(db, ReportRange("6m"), T)
    m = await report_service.get_monthly_report(db, start, end, T)
    assert m.months[5].paid == 0 and m.months[4].paid == 50
    s = await report_service.get_summary_report(db, start, end, T)
    assert s.paid_this_month_count == 1  # the zero-amount payment still counts
    assert [(x.name, x.count) for x in s.methods] == [("Credit Card", 4)]
    # projection uses the average of the last three payments: (0 + 50 + 100) / 3
    assert m.months[6].projected == 50


async def test_empty_db(client):
    db = get_database()
    r = await report_service.get_monthly_report(db, date(2026, 12, 1), E, T)
    assert r.has_payments is False
    assert len(r.months) == 4
    assert r.categories == []
    s = await report_service.get_summary_report(db, date(2026, 12, 1), E, T)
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
    assert proj[date(2026, 12, 1)]["subscription"] == 0
    for m in (date(2027, 1, 1), date(2027, 2, 1), date(2027, 3, 1)):
        assert proj[m]["subscription"] == 40
        assert proj[m]["other"] == 0
