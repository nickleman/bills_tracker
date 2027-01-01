"""The bill detail page: category field and yearly payment totals."""

import re
from datetime import date, datetime

from httpx import AsyncClient

from app.database import get_database
from app.services.payment_service import YearTotal, totals_by_year
from tests.report_fixtures import make_bill, make_payment


async def _seed() -> str:
    db = get_database()
    bid = await make_bill(db, name="Water", category="utilities")
    for paid, amount in (
        (datetime(2024, 1, 1), 100.10),
        (datetime(2024, 12, 31), 200.20),
        (datetime(2026, 5, 1), 1500.0),
    ):
        await make_payment(db, bid, paid, amount)
    other = await make_bill(db, name="Gas")
    await make_payment(db, other, datetime(2024, 6, 1), 999.0)
    return bid


def _rows(html: str) -> list[list[str]]:
    table = re.search(r'<table id="year-totals".*?</table>', html, re.S)
    assert table
    return [
        [
            " ".join(re.sub(r"<[^>]+>", " ", cell).split())
            for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)
        ]
        for row in re.findall(r"<tr.*?</tr>", table[0], re.S)
    ]


async def test_totals_by_year_newest_first_for_this_bill_only(client: AsyncClient):
    bid = await _seed()
    assert await totals_by_year(get_database(), bid) == [
        YearTotal(year=2026, count=1, total=1500.0),
        YearTotal(year=2024, count=2, total=300.30),
    ]


async def test_page_lists_years_and_overall_total(client: AsyncClient):
    bid = await _seed()
    html = (await client.get(f"/bills/{bid}")).text
    rows = [[row[0], row[1], row[-1]] for row in _rows(html)]
    assert rows[0] == ["Year", "Payments", "Total paid"]
    assert rows[-2:] == [["2024", "2", "$300.30"], ["All years", "3", "$1,800.30"]]
    assert "$999.00" not in html


async def test_current_year_is_marked_so_far(client: AsyncClient):
    db = get_database()
    bid = await make_bill(db)
    year = date.today().year
    await make_payment(db, bid, datetime(year, 1, 1), 5.0)
    await make_payment(db, bid, datetime(year - 1, 1, 1), 5.0)
    rows = _rows((await client.get(f"/bills/{bid}")).text)
    assert [r[0] for r in rows[1:3]] == [f"{year} so far", str(year - 1)]


async def test_zero_only_payments_render(client: AsyncClient):
    db = get_database()
    bid = await make_bill(db)
    await make_payment(db, bid, datetime(2024, 1, 1), 0.0)
    rows = _rows((await client.get(f"/bills/{bid}")).text)
    assert rows[-1][-1] == "$0.00"


async def test_no_payments_has_no_table_and_allows_delete(client: AsyncClient):
    bid = await make_bill(get_database())
    html = (await client.get(f"/bills/{bid}")).text
    assert "year-totals" not in html
    assert "No payments recorded for this bill yet." in html
    assert f"/bills/{bid}/delete" in html


async def test_bill_with_payments_hides_delete(client: AsyncClient):
    bid = await _seed()
    assert f"/bills/{bid}/delete" not in (await client.get(f"/bills/{bid}")).text


async def test_category_is_a_labelled_field(client: AsyncClient):
    bid = await _seed()
    html = (await client.get(f"/bills/{bid}")).text
    assert re.search(r">Category</p>\s*<p[^>]*>Utilities</p>", html)
