"""The bill dropdown on the Record Payment form."""

import html as htmllib
import re
from datetime import datetime

from httpx import AsyncClient

from app.database import get_database
from tests.report_fixtures import make_bill


def _groups(page: str) -> dict[str, list[str]]:
    """Option labels by optgroup label."""
    return {
        label: [
            htmllib.unescape(" ".join(o.split()))
            for o in re.findall(r"<option[^>]*>(.*?)</option>", body, re.S)
        ]
        for label, body in re.findall(r'<optgroup label="([^"]*)">(.*?)</optgroup>', page, re.S)
    }


def _selected(page: str) -> list[str]:
    return re.findall(r'<option value="(\w+)"\s+selected', page)


async def _seed() -> dict[str, str]:
    db = get_database()
    return {
        name: await make_bill(db, name=name, status=status, due_date=due, **extra)
        for name, status, due, extra in (
            (
                "Water",
                "upcoming",
                datetime(2027, 2, 10),
                {"recurring": True, "frequency": "monthly"},
            ),
            ("Gas", "overdue", datetime(2026, 12, 1), {"recurring": True, "frequency": "monthly"}),
            ("dentist", "paid", datetime(2026, 5, 4), {}),
            ("Clinic", "paid", datetime(2026, 5, 14), {}),
            ("Old Gym", "paid", datetime(2026, 1, 1), {"archived_at": datetime(2026, 2, 1)}),
        )
    }


async def test_lists_due_bills_then_paid_bills(client: AsyncClient):
    await _seed()
    assert _groups((await client.get("/payments/new")).text) == {
        "Due": ["Gas ($100.00)", "Water ($100.00)"],
        "Paid": ["Clinic", "dentist"],
    }


async def test_empty_groups_are_left_out(client: AsyncClient):
    await make_bill(get_database(), name="Clinic", status="paid")
    assert list(_groups((await client.get("/payments/new")).text)) == ["Paid"]


async def test_preselects_paid_and_overdue_bills(client: AsyncClient):
    ids = await _seed()
    for name in ("Clinic", "Gas", "Water"):
        page = (await client.get(f"/payments/new?bill_id={ids[name]}")).text
        assert _selected(page) == [ids[name]], name


async def test_paying_a_paid_one_time_bill_again(client: AsyncClient):
    ids = await _seed()
    for paid in ("2026-06-01", "2026-09-15"):
        resp = await client.post(
            "/payments",
            data={"bill_id": ids["Clinic"], "amount_paid": "25.49", "paid_date": paid},
        )
        assert resp.status_code == 303
    bill = (await client.get(f"/api/v1/bills/{ids['Clinic']}")).json()
    assert bill["status"] == "paid"
    assert len((await client.get(f"/api/v1/payments?bill_id={ids['Clinic']}")).json()) == 2


async def test_forms_offer_both_cards(client: AsyncClient) -> None:
    for url in ("/payments/new", "/bills/new"):
        page = (await client.get(url)).text
        options = {
            value: " ".join(label.split())
            for value, label in re.findall(r'<option value="(\w+)"[^>]*>(.*?)</option>', page, re.S)
        }
        assert options["card"] == "Credit Card"
        assert options["debit_card"] == "Debit Card"
