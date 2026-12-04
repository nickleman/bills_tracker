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
