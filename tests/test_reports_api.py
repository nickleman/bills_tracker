from bson import ObjectId
from httpx import AsyncClient

from app.database import get_database
from tests.report_fixtures import fixed_today, seed_bills, seed_monthly  # noqa: F401

BASE = "/api/v1/reports"


async def test_summary(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    await seed_monthly(get_database())
    r = await client.get(f"{BASE}/summary")
    assert r.status_code == 200
    body = r.json()
    for key in ("paid_this_month", "weekly", "methods", "category_totals"):
        assert key in body
    assert len(body["weekly"]) == 12


async def test_monthly_range_6m(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    await seed_monthly(get_database())
    r = await client.get(f"{BASE}/monthly?range=6m")
    assert r.status_code == 200
    assert len(r.json()["months"]) == 9


async def test_monthly_default_range(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    await seed_monthly(get_database())
    r = await client.get(f"{BASE}/monthly")
    assert r.status_code == 200
    assert len(r.json()["months"]) == 15


async def test_invalid_range_422(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    for path in ("/monthly", "/summary", f"/bills/{ObjectId()}"):
        r = await client.get(f"{BASE}{path}?range=3y")
        assert r.status_code == 422, path


async def test_bills_filter_sort(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    await seed_bills(get_database())
    r = await client.get(f"{BASE}/bills?sort=recent&q=net")
    assert r.status_code == 200
    assert [b["name"] for b in r.json()] == ["Netflix"]


async def test_bills_bad_sort_422(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    r = await client.get(f"{BASE}/bills?sort=bogus")
    assert r.status_code == 422


async def test_bills_archived(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    await seed_bills(get_database())
    default = [b["name"] for b in (await client.get(f"{BASE}/bills")).json()]
    assert "Old Gym" not in default
    r = await client.get(f"{BASE}/bills?archived=true")
    assert "Old Gym" in [b["name"] for b in r.json()]


async def test_bill_detail(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    ids = await seed_bills(get_database())
    r = await client.get(f"{BASE}/bills/{ids['Netflix']}")
    assert r.status_code == 200
    assert r.json()["row"]["name"] == "Netflix"


async def test_bill_detail_not_found(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    for bid in ("notanid", str(ObjectId())):
        r = await client.get(f"{BASE}/bills/{bid}")
        assert r.status_code == 404
        assert r.json() == {"detail": "Bill not found"}


async def test_bills_q_stripped(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    await seed_bills(get_database())
    r = await client.get(f"{BASE}/bills", params={"q": "  net  "})
    assert [b["name"] for b in r.json()] == ["Netflix"]
    r = await client.get(f"{BASE}/bills", params={"q": "  "})
    assert len(r.json()) == 3


async def test_bills_category_filter(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    await seed_bills(get_database())
    r = await client.get(f"{BASE}/bills?category=insurance")
    assert r.status_code == 200
    assert [b["name"] for b in r.json()] == ["Zoo Insurance"]
    assert (await client.get(f"{BASE}/bills?category=bogus")).status_code == 422


async def test_bill_detail_points_and_recent(client: AsyncClient, fixed_today) -> None:  # noqa: F811
    ids = await seed_bills(get_database())
    r = await client.get(f"{BASE}/bills/{ids['Electric']}?range=12m")
    body = r.json()
    # 12m range starts 2026-01-01: the 2025 payment is outside the points but still "recent".
    assert body["points"] == [{"date": "2026-06-10", "amount": 130}]
    assert body["count"] == 1 and body["average"] == 130
    assert body["recent"] == [
        {"date": "2026-06-10", "amount": 130, "method": "Credit Card"},
        {"date": "2025-06-10", "amount": 100, "method": "Credit Card"},
    ]
    r = await client.get(f"{BASE}/bills/{ids['Electric']}?range=24m")
    assert [p["date"] for p in r.json()["points"]] == ["2025-06-10", "2026-06-10"]
