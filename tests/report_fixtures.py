"""Direct-insert helpers for report tests (bypass the API so due dates don't advance)."""

from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

import pytest
from pymongo.asynchronous.database import AsyncDatabase

NOW = datetime(2026, 12, 1)


async def make_bill(db: AsyncDatabase, **fields: Any) -> str:
    doc: dict[str, Any] = {
        "name": "Bill",
        "amount": 100.0,
        "due_date": datetime(2026, 12, 20),
        "category": "other",
        "status": "upcoming",
        "recurring": False,
        "frequency": None,
        "autopay": False,
        "autopay_method": None,
        "notes": None,
        "created_at": NOW,
        "updated_at": NOW,
        "archived_at": None,
    }
    doc.update(fields)
    res = await db.bills.insert_one(doc)
    return str(res.inserted_id)


async def make_payment(
    db: AsyncDatabase, bill_id: str, paid: datetime, amount: float, method: str = "card"
) -> None:
    await db.payments.insert_one(
        {
            "bill_id": bill_id,
            "amount_paid": amount,
            "paid_date": paid,
            "payment_method": method,
            "notes": None,
            "created_at": NOW,
        }
    )


async def seed_monthly(db: AsyncDatabase) -> dict[str, str]:
    electric = await make_bill(
        db,
        name="Electric",
        category="utilities",
        recurring=True,
        frequency="monthly",
        due_date=datetime(2026, 12, 20),
        amount=100.0,
    )
    for m, amt in ((6, 90), (7, 100), (8, 110), (11, 120)):
        await make_payment(db, electric, datetime(2026, m, 20), amt)
    rent = await make_bill(
        db,
        name="Rent",
        category="rent",
        recurring=True,
        frequency="monthly",
        due_date=datetime(2027, 1, 1),
        amount=1500.0,
    )
    for m in (11, 12):
        await make_payment(db, rent, datetime(2026, m, 1), 1500, "bank_transfer")
    old = await make_bill(
        db,
        name="Old insurance",
        category="insurance",
        due_date=datetime(2026, 12, 10),
        amount=300.0,
        archived_at=datetime(2026, 10, 1),
    )
    await make_payment(db, old, datetime(2026, 9, 5), 300, "check")
    return {"Electric": electric, "Rent": rent, "Old insurance": old}


async def seed_bills(db: AsyncDatabase) -> dict[str, str]:
    electric = await make_bill(
        db, name="Electric", category="utilities", recurring=True, frequency="monthly",
        autopay=True, autopay_method="card",
    )  # fmt: skip
    await make_payment(db, electric, datetime(2025, 6, 10), 100)
    await make_payment(db, electric, datetime(2026, 6, 10), 130)
    netflix = await make_bill(db, name="Netflix", category="subscription")
    await make_payment(db, netflix, datetime(2026, 11, 1), 50)
    zoo = await make_bill(db, name="Zoo Insurance", category="insurance")
    gym = await make_bill(
        db, name="Old Gym", category="subscription", archived_at=datetime(2026, 12, 3)
    )
    await make_payment(db, gym, datetime(2026, 12, 2), 200)
    return {"Electric": electric, "Netflix": netflix, "Zoo Insurance": zoo, "Old Gym": gym}


@pytest.fixture
def fixed_today() -> Iterator[date]:
    """Pin the reports `get_today` dependency to Friday 2026-12-04."""
    from app.main import app
    from app.routes.reports import get_today

    today = date(2026, 12, 4)
    app.dependency_overrides[get_today] = lambda: today
    yield today
    app.dependency_overrides.pop(get_today, None)
