from datetime import UTC, datetime

from httpx import AsyncClient

from app.models.base import PyObjectId
from app.models.bill import Bill, BillCategory, BillSortKey, BillStatus, SortDir
from app.services.bill_service import sort_and_filter
from tests.test_bills import create_bill

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def mk(
    name: str,
    amount: float = 10.0,
    day: int = 1,
    category: BillCategory = BillCategory.other,
    status: BillStatus = BillStatus.upcoming,
) -> Bill:
    return Bill(
        _id=PyObjectId("64b000000000000000000000"),
        name=name,
        amount=amount,
        due_date=datetime(2026, 3, day),
        category=category,
        status=status,
        created_at=NOW,
        updated_at=NOW,
    )


def names(bills: list[Bill]) -> list[str]:
    return [b.name for b in bills]


def test_default_is_due_asc():
    bills = [mk("A", day=20), mk("B", day=5), mk("C", day=10)]
    assert names(sort_and_filter(bills)) == ["B", "C", "A"]


def test_name_sort_casefolds():
    bills = [mk("bank"), mk("Apple"), mk("cable")]
    assert names(sort_and_filter(bills, sort=BillSortKey.name)) == ["Apple", "bank", "cable"]
    assert names(sort_and_filter(bills, sort=BillSortKey.name, dir=SortDir.desc)) == [
        "cable",
        "bank",
        "Apple",
    ]


def test_amount_sort_desc_ties_by_name():
    bills = [mk("Zed", 50), mk("Abe", 50), mk("Mid", 10)]
    out = sort_and_filter(bills, sort=BillSortKey.amount, dir=SortDir.desc)
    assert names(out) == ["Abe", "Zed", "Mid"]


def test_status_order():
    bills = [
        mk("P", status=BillStatus.paid),
        mk("U", status=BillStatus.upcoming),
        mk("O", status=BillStatus.overdue),
    ]
    assert names(sort_and_filter(bills, sort=BillSortKey.status)) == ["O", "U", "P"]


def test_paid_view_treats_all_as_paid():
    bills = [
        mk("Charlie", status=BillStatus.paid),
        mk("Alpha", status=BillStatus.upcoming),
        mk("Bravo", status=BillStatus.overdue),
    ]
    out = sort_and_filter(bills, sort=BillSortKey.status, paid_view=True)
    assert names(out) == ["Alpha", "Bravo", "Charlie"]


def test_category_sort_by_value():
    bills = [
        mk("1", category=BillCategory.utilities),
        mk("2", category=BillCategory.insurance),
        mk("3", category=BillCategory.rent),
    ]
    assert names(sort_and_filter(bills, sort=BillSortKey.category)) == ["2", "3", "1"]


def test_due_sort():
    bills = [mk("A", day=9), mk("B", day=3), mk("C", day=6)]
    out = sort_and_filter(bills, sort=BillSortKey.due, dir=SortDir.desc)
    assert names(out) == ["A", "C", "B"]


def test_search_case_insensitive_substring():
    bills = [mk("Electric Bill"), mk("Water")]
    assert names(sort_and_filter(bills, q="  ELEC ")) == ["Electric Bill"]


def test_search_metachars_literal():
    bills = [mk("Odd (.*) name"), mk("Other"), mk("Plain")]
    assert names(sort_and_filter(bills, q="(.*")) == ["Odd (.*) name"]


def test_empty_search_no_filter():
    assert len(sort_and_filter([mk("A"), mk("B")], q="   ")) == 2


async def test_api_sort_and_q(client: AsyncClient):
    await create_bill(client, {"name": "Alpha Bill"})
    await create_bill(client, {"name": "Zeta Bill"})
    await create_bill(client, {"name": "Water"})
    resp = await client.get("/api/v1/bills?sort=name&dir=desc&q=bill")
    assert resp.status_code == 200
    assert [b["name"] for b in resp.json()] == ["Zeta Bill", "Alpha Bill"]


async def test_api_invalid_sort_422(client: AsyncClient):
    assert (await client.get("/api/v1/bills?sort=bogus")).status_code == 422


async def test_api_invalid_dir_422(client: AsyncClient):
    assert (await client.get("/api/v1/bills?dir=sideways")).status_code == 422


# ---------------------------------------------------------------------------
# Web table partial
# ---------------------------------------------------------------------------


async def test_bills_page_no_store(client: AsyncClient):
    resp = await client.get("/bills")
    assert "no-store" in resp.headers["cache-control"]


async def test_bills_page_has_search_box(client: AsyncClient):
    html = (await client.get("/bills")).text
    assert '<input type="search" name="q"' in html
    assert 'autocomplete="off"' in html
    assert 'hx-get="/bills/table"' in html


async def test_bills_page_default_marks_due_asc(client: AsyncClient):
    await create_bill(client)
    html = (await client.get("/bills")).text
    assert 'aria-sort="ascending"' in html
    assert "Due Date ▲" in html
    assert "hx-push-url" not in html


async def test_table_partial_sort_name_desc(client: AsyncClient):
    for n in ("Alpha", "Zeta", "Mid"):
        await create_bill(client, {"name": n})
    html = (await client.get("/bills/table?sort=name&dir=desc")).text
    assert "<html" not in html
    assert html.index("Zeta") < html.index("Mid") < html.index("Alpha")
    assert 'aria-sort="descending"' in html
    assert "Name ▼" in html


async def test_table_partial_header_toggles(client: AsyncClient):
    await create_bill(client)
    html = (await client.get("/bills/table?sort=name&dir=asc")).text
    assert '"sort": "name", "dir": "desc"' in html
    for key in ("category", "due", "amount", "status"):
        assert f'"sort": "{key}", "dir": "asc"' in html
    assert 'name="sort" value="name"' in html
    assert 'name="dir" value="asc"' in html


async def test_table_partial_search_no_match_escaped(client: AsyncClient):
    await create_bill(client)
    html = (await client.get("/bills/table", params={"q": "<script>x"})).text
    assert "No bills match" in html
    assert "&lt;script&gt;x" in html
    assert "<script>x" not in html


async def test_table_partial_keeps_status_filter(client: AsyncClient):
    await create_bill(client, {"name": "Late One", "status": "overdue"})
    await create_bill(client, {"name": "Fine One", "status": "upcoming"})
    html = (await client.get("/bills/table?status=overdue&sort=name")).text
    assert "Late One" in html
    assert "Fine One" not in html
    html = (await client.get("/bills/table?status=paid")).text
    assert "Late One" not in html


async def test_table_partial_overdue_empty_state(client: AsyncClient):
    await create_bill(client, {"status": "upcoming"})
    html = (await client.get("/bills/table?status=overdue")).text
    assert "No overdue bills — great work!" in html


async def test_table_partial_archived(client: AsyncClient):
    bill = await create_bill(client, {"name": "Old Gym"})
    await create_bill(client, {"name": "Live Rent"})
    resp = await client.post(f"/bills/{bill['id']}/archive")
    assert resp.status_code in (200, 303)
    html = (await client.get("/bills/table?archived=1&q=gym")).text
    assert "Old Gym" in html
    assert "Live Rent" not in html
    assert "/unarchive" in html


async def test_table_partial_invalid_sort_422(client: AsyncClient):
    assert (await client.get("/bills/table?sort=bogus")).status_code == 422
    assert (await client.get("/bills/table?dir=up")).status_code == 422
