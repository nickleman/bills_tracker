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
