from datetime import date, datetime

import pytest
from httpx import AsyncClient

from app.database import get_database
from app.services import report_service
from app.services.report_service import (
    ReportRange,
    make_range,
    parse_cookie,
    parse_month,
    resolve_range,
)
from tests.report_fixtures import (  # noqa: F401
    fixed_today,
    make_bill,
    make_payment,
    seed_bills,
)

T = date(2026, 12, 4)
BASE = "/api/v1/reports"
C2025 = ReportRange("custom", date(2025, 1, 1), date(2025, 12, 1))


def test_parse_month() -> None:
    assert parse_month("2025-01") == date(2025, 1, 1)
    for bad in ("2025-13", "2025-1", "2025-01-05", "abc", ""):
        with pytest.raises(ValueError):
            parse_month(bad)


def test_make_range_custom() -> None:
    assert make_range("custom", "2025-01", "2025-12", T) == C2025


def test_make_range_swaps() -> None:
    assert make_range("custom", "2025-12", "2025-01", T) == C2025


def test_make_range_clamps_future_end() -> None:
    assert make_range("custom", "2026-01", "2027-06", T).end_month == date(2026, 12, 1)
    r = make_range("custom", "2027-02", "2027-06", T)
    assert (r.start_month, r.end_month) == (date(2026, 12, 1), date(2026, 12, 1))


def test_make_range_errors() -> None:
    for args in (("2025-01", None), (None, None), ("2025-1", "2025-02")):
        with pytest.raises(ValueError):
            make_range("custom", *args, T)


def test_make_range_preset_ignores_months() -> None:
    assert make_range("6m", "2025-01", "2025-02", T) == ReportRange("6m")


def test_cookie_value_and_query() -> None:
    assert C2025.cookie_value() == "custom:2025-01:2025-12"
    assert C2025.query() == {"range": "custom", "from": "2025-01", "to": "2025-12"}
    assert ReportRange("12m").query() == {"range": "12m"}
    assert ReportRange("12m").cookie_value() == "12m"


def test_parse_cookie() -> None:
    assert parse_cookie("custom:2025-01:2025-12", T) == C2025
    assert parse_cookie("24m", T) == ReportRange("24m")
    for bad in ("custom:2025-01", "custom:bad:2025-01", "junk", "custom", None):
        assert parse_cookie(bad, T) is None


def test_resolve_range_custom() -> None:
    assert resolve_range(C2025, T, None) == (date(2025, 1, 1), date(2025, 12, 31))
    mar = ReportRange("custom", date(2025, 3, 1), date(2025, 3, 1))
    assert resolve_range(mar, T, None) == (date(2025, 3, 1), date(2025, 3, 31))


async def _seed_monthly_bill() -> None:
    db = get_database()
    bid = await make_bill(
        db, recurring=True, frequency="monthly", due_date=datetime(2026, 12, 20), amount=100.0
    )
    await make_payment(db, bid, datetime(2025, 3, 10), 40)
    await make_payment(db, bid, datetime(2025, 11, 5), 60)


async def test_monthly_past_range_no_projection(client: AsyncClient) -> None:
    await _seed_monthly_bill()
    r = await report_service.get_monthly_report(
        get_database(), date(2025, 1, 1), date(2025, 12, 31), T
    )
    assert len(r.months) == 12
    assert r.months[-1].label == "Dec 2025"
    assert all(m.projected == 0 for m in r.months)
    assert r.months[2].paid == 40
    assert r.months[10].paid == 60


async def test_monthly_current_range_keeps_projection(client: AsyncClient) -> None:
    await _seed_monthly_bill()
    start, end = resolve_range(ReportRange("12m"), T, None)
    r = await report_service.get_monthly_report(get_database(), start, end, T)
    assert len(r.months) == 15
    assert r.months[-1].label == "Mar 2027"


async def test_month_options(client: AsyncClient) -> None:
    db = get_database()
    assert await report_service.month_options(db, T) == [date(2026, 12, 1)]
    await _seed_monthly_bill()
    opts = await report_service.month_options(db, T)
    assert len(opts) == 22
    assert opts[0] == date(2025, 3, 1)
    assert opts[-1] == date(2026, 12, 1)


async def test_api_monthly_custom(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    r = await client.get(f"{BASE}/monthly?range=custom&from=2025-01&to=2025-03")
    assert r.status_code == 200
    body = r.json()
    assert body["start"] == "2025-01-01"
    assert body["end"] == "2025-03-31"
    assert len(body["months"]) == 3


async def test_api_summary_custom(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    await _seed_monthly_bill()
    r = await client.get(f"{BASE}/summary?range=custom&from=2025-01&to=2025-03")
    assert r.status_code == 200
    assert len(r.json()["weekly"]) == 12


async def test_api_bill_detail_custom(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    ids = await seed_bills(get_database())
    r = await client.get(f"{BASE}/bills/{ids['Electric']}?range=custom&from=2025-06&to=2025-06")
    assert r.status_code == 200
    points = r.json()["points"]
    assert [(p["date"], p["amount"]) for p in points] == [("2025-06-10", 100.0)]


async def test_api_custom_missing_to_422(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    r = await client.get(f"{BASE}/monthly?range=custom&from=2025-01")
    assert r.status_code == 422


async def test_api_custom_bad_month_422(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    r = await client.get(f"{BASE}/monthly?range=custom&from=2025-13&to=2025-12")
    assert r.status_code == 422


async def test_summary_tiles_ignore_range(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    db = get_database()
    bid = await make_bill(
        db, recurring=True, frequency="monthly", due_date=datetime(2026, 12, 20), amount=100.0
    )
    await make_payment(db, bid, datetime(2026, 11, 5), 70)
    await make_payment(db, bid, datetime(2026, 12, 2), 80)
    await make_payment(db, bid, datetime(2025, 2, 2), 10)
    keys = ("paid_this_month", "paid_this_month_count", "last_month", "projected_next_month")
    base = (await client.get(f"{BASE}/summary?range=12m")).json()
    past = (await client.get(f"{BASE}/summary?range=custom&from=2025-01&to=2025-03")).json()
    assert base["paid_this_month"] == 80
    assert base["last_month"] == 70
    assert base["projected_next_month"] > 0
    assert {k: past[k] for k in keys} == {k: base[k] for k in keys}


async def test_category_last_month_ignores_range(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    db = get_database()
    bid = await make_bill(db, category="utilities")
    await make_payment(db, bid, datetime(2025, 2, 2), 10)
    await make_payment(db, bid, datetime(2026, 11, 5), 70)

    async def last(query: str) -> float:
        body = (await client.get(f"{BASE}/monthly?{query}")).json()
        return {c["category"]: c for c in body["categories"]}["utilities"]["last_month"]

    assert await last("range=12m") == 70
    assert await last("range=custom&from=2025-01&to=2025-03") == 70


def test_make_range_floors_start_month() -> None:
    assert report_service.make_range("custom", "0001-01", "2025-03", T).start_month == date(
        2000, 1, 1
    )
    both = report_service.make_range("custom", "0001-01", "0002-01", T)
    assert (both.start_month, both.end_month) == (date(2000, 1, 1), date(2000, 1, 1))


async def test_api_custom_swaps_and_clamps(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    r = await client.get(f"{BASE}/monthly?range=custom&from=2025-03&to=2025-01")
    assert (r.json()["start"], r.json()["end"]) == ("2025-01-01", "2025-03-31")
    r = await client.get(f"{BASE}/monthly?range=custom&from=2026-11&to=2027-06")
    assert (r.json()["start"], r.json()["end"]) == ("2026-11-01", "2026-12-31")
