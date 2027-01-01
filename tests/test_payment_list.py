"""Search, sorting and paging on the payments page."""

import re
from datetime import datetime, timedelta

import pytest
from bson import ObjectId
from httpx import AsyncClient

from app.database import get_database
from app.models.bill import SortDir
from app.models.payment import Payment, PaymentSortKey
from app.services.payment_service import PAGE_SIZE, page_links, paginate, sort_and_filter


def make(name: str, amount: float, day: int, method: str = "card", notes: str | None = None):
    return Payment(
        _id=str(ObjectId()),
        bill_id=str(ObjectId()),
        bill_name=name,
        amount_paid=amount,
        paid_date=datetime(2026, 3, day),
        payment_method=method,
        notes=notes,
        created_at=datetime(2026, 3, day),
    )


@pytest.fixture
def payments() -> list[Payment]:
    return [
        make("water", 30, 1, "check"),
        make("Netflix", 1800, 3, "paypal_venmo", "Paid through: Ally"),
        make("Mortgage", 20, 2, "bank_transfer"),
    ]


def names(payments: list[Payment]) -> list[str | None]:
    return [p.bill_name for p in payments]


class TestSortAndFilter:
    def test_defaults_to_newest_first(self, payments):
        assert names(sort_and_filter(payments)) == ["Netflix", "Mortgage", "water"]

    @pytest.mark.parametrize(
        ("key", "expected"),
        [
            (PaymentSortKey.bill, ["Mortgage", "Netflix", "water"]),
            (PaymentSortKey.date, ["water", "Mortgage", "Netflix"]),
            (PaymentSortKey.amount, ["Mortgage", "water", "Netflix"]),
            (PaymentSortKey.method, ["Mortgage", "water", "Netflix"]),
        ],
    )
    def test_sorts_both_directions(self, payments, key, expected):
        assert names(sort_and_filter(payments, sort=key, dir=SortDir.asc)) == expected
        assert names(sort_and_filter(payments, sort=key, dir=SortDir.desc)) == expected[::-1]

    def test_ties_break_newest_first_in_both_directions(self):
        rows = [make("Gas", 5, 1), make("Gas", 5, 9), make("Gas", 5, 4)]
        for direction in SortDir:
            got = sort_and_filter(rows, sort=PaymentSortKey.bill, dir=direction)
            assert [p.paid_date.day for p in got] == [9, 4, 1]

    @pytest.mark.parametrize(
        ("q", "expected"),
        [
            ("NETFLIX", ["Netflix"]),
            ("ally", ["Netflix"]),
            ("bank transfer", ["Mortgage"]),
            ("mar 02, 2026", ["Mortgage"]),
            ("$1,800.00", ["Netflix"]),
            ("1800", ["Netflix"]),
            ("netflix 2026", ["Netflix"]),
            ("netflix 2025", []),
            ("  ", ["Netflix", "Mortgage", "water"]),
        ],
    )
    def test_every_search_word_must_match(self, payments, q, expected):
        assert names(sort_and_filter(payments, q=q)) == expected


class TestPaginate:
    @pytest.mark.parametrize(
        ("total", "page", "expected"),
        [
            (0, 1, (1, 1, 0, 0, 0)),
            (50, 1, (1, 1, 1, 50, 50)),
            (51, 2, (2, 2, 51, 51, 1)),
            (51, 99, (2, 2, 51, 51, 1)),
            (51, 0, (1, 2, 1, 50, 50)),
        ],
    )
    def test_bounds(self, total, page, expected):
        rows = [make("x", 1, 1)] * total
        got = paginate(rows, page, size=50)
        assert (got.page, got.pages, got.first, got.last, len(got.items)) == expected
        assert got.total == total

    @pytest.mark.parametrize(
        ("page", "pages", "expected"),
        [
            (1, 1, [1]),
            (2, 3, [1, 2, 3]),
            (1, 21, [1, 2, None, 21]),
            (10, 21, [1, None, 9, 10, 11, None, 21]),
            (4, 21, [1, 2, 3, 4, 5, None, 21]),
            (21, 21, [1, None, 20, 21]),
        ],
    )
    def test_page_links(self, page, pages, expected):
        assert page_links(page, pages) == expected


@pytest.fixture
async def seeded(client: AsyncClient) -> AsyncClient:
    """PAGE_SIZE + 5 Gas payments (amounts 1..n, oldest first) and one Cable payment."""
    db = get_database()
    bills = {"Gas": ObjectId(), "Cable": ObjectId()}
    now = datetime(2026, 1, 1)
    for name, oid in bills.items():
        await db.bills.insert_one({"_id": oid, "name": name, "amount": 1.0, "due_date": now})
    rows = [("Gas", float(i)) for i in range(1, PAGE_SIZE + 6)] + [("Cable", 999.0)]
    await db.payments.insert_many(
        [
            {
                "bill_id": str(bills[name]),
                "amount_paid": amount,
                "paid_date": now + timedelta(days=i),
                "payment_method": "card",
                "notes": None,
                "created_at": now,
            }
            for i, (name, amount) in enumerate(rows)
        ]
    )
    return client


def amounts(html: str) -> list[str]:
    return re.findall(r"text-green-700\">\$([\d,.]+)</td>", html)


class TestPaymentsPage:
    async def test_first_page_is_newest_and_limited(self, seeded: AsyncClient):
        html = (await seeded.get("/payments")).text
        assert len(amounts(html)) == PAGE_SIZE
        assert amounts(html)[0] == "999.00"
        assert f"1–{PAGE_SIZE} of {PAGE_SIZE + 6}" in html
        assert "<html" in html

    async def test_second_page_has_the_rest(self, seeded: AsyncClient):
        html = (await seeded.get("/payments?page=2")).text
        assert amounts(html) == [f"{n}.00" for n in range(6, 0, -1)]

    async def test_page_past_the_end_shows_last(self, seeded: AsyncClient):
        assert len(amounts((await seeded.get("/payments?page=99")).text)) == 6

    async def test_table_partial_searches_and_sorts(self, seeded: AsyncClient):
        resp = await seeded.get("/payments/table?q=gas&sort=amount&dir=asc")
        assert "<html" not in resp.text
        assert amounts(resp.text)[:2] == ["1.00", "2.00"]
        assert "999.00" not in resp.text
        assert 'aria-sort="ascending"' in resp.text
        assert "/payments?q=gas&amp;sort=amount&amp;dir=asc&amp;page=2" in resp.text

    async def test_table_partial_updates_address_bar(self, seeded: AsyncClient):
        resp = await seeded.get("/payments/table?q=gas&sort=amount&dir=asc&page=2")
        url = resp.headers["HX-Replace-Url"]
        assert url == "/payments?q=gas&sort=amount&dir=asc&page=2"
        assert amounts((await seeded.get(url)).text) == amounts(resp.text)

    async def test_default_view_has_clean_url(self, seeded: AsyncClient):
        resp = await seeded.get("/payments/table?q=&sort=date&dir=desc")
        assert resp.headers["HX-Replace-Url"] == "/payments"

    async def test_search_box_keeps_escaped_query(self, seeded: AsyncClient):
        html = (await seeded.get("/payments", params={"q": '"><b>x'})).text
        assert "<b>x" not in html
        assert "No payments match" in html

    async def test_bill_filter_survives(self, seeded: AsyncClient):
        bill = await get_database().bills.find_one({"name": "Gas"})
        assert bill
        html = (await seeded.get(f"/payments?bill_id={bill['_id']}")).text
        assert f"of {PAGE_SIZE + 5}" in html
        assert f'name="bill_id" value="{bill["_id"]}"' in html
        assert f"bill_id={bill['_id']}&amp;page=2" in html

    async def test_empty_state(self, client: AsyncClient):
        html = (await client.get("/payments")).text
        assert "No payments recorded yet." in html
        assert "payment-pages" not in html

    async def test_rejects_bad_parameters(self, client: AsyncClient):
        assert (await client.get("/payments?sort=nope")).status_code == 422
        assert (await client.get("/payments?page=0")).status_code == 422

    async def test_delete_returns_to_same_view(self, seeded: AsyncClient):
        html = (await seeded.get("/payments?q=gas&page=2")).text
        match = re.search(r'action="(/payments/\w+/delete[^"]*)"', html)
        assert match
        resp = await seeded.post(match[1].replace("&amp;", "&"))
        assert resp.status_code == 303
        assert resp.headers["location"] == "/payments?q=gas&page=2"

    async def test_orphaned_payment_shows_unknown(self, client: AsyncClient):
        await get_database().payments.insert_one(
            {
                "bill_id": str(ObjectId()),
                "amount_paid": 7.0,
                "paid_date": datetime(2026, 1, 1),
                "created_at": datetime(2026, 1, 1),
            }
        )
        assert "Unknown" in (await client.get("/payments")).text

    async def test_api_still_returns_everything(self, seeded: AsyncClient):
        assert len((await seeded.get("/api/v1/payments")).json()) == PAGE_SIZE + 6
