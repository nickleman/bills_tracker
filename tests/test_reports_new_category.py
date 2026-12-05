from datetime import date, datetime

from app.database import get_database
from app.services import report_service
from tests.report_fixtures import fixed_today, make_bill, make_payment  # noqa: F401

T = date(2026, 12, 4)
START = date(2026, 7, 1)
END = date(2026, 12, 31)


async def _seed() -> str:
    db = get_database()
    bid = await make_bill(db, name="Visa", category="credit_card", amount=75.0)
    await make_payment(db, bid, datetime(2026, 12, 2), 75.0)
    return bid


async def test_services_count_new_category_under_its_key(client):
    bid = await _seed()
    db = get_database()
    m = await report_service.get_monthly_report(db, START, END, T)
    cur = next(x for x in m.months if x.is_current)
    assert cur.paid_by_category["credit_card"] == 75
    s = await report_service.get_summary_report(db, START, END, T)
    assert [(c.name, c.amount) for c in s.category_totals] == [("Credit Card", 75)]
    rows = await report_service.get_bill_rows(db, T)
    assert [r.id for r in rows] == [bid]


async def test_report_pages_ok_with_new_category(client, fixed_today):  # noqa: F811
    await _seed()
    for url in (
        "/reports",
        "/reports/monthly",
        "/reports/bills",
        "/api/v1/reports/monthly",
    ):
        assert (await client.get(url)).status_code == 200, url
