"""Which payments move a recurring bill's due date forward."""

import pytest
from httpx import AsyncClient


async def _bill(client: AsyncClient, due: str, frequency: str | None, **fields) -> str:
    resp = await client.post(
        "/api/v1/bills",
        json={
            "name": "Water",
            "amount": 100,
            "due_date": f"{due}T00:00:00",
            "recurring": frequency is not None,
            "frequency": frequency,
            **fields,
        },
    )
    assert resp.status_code == 201
    return resp.json()["id"]


async def _pay(client: AsyncClient, bill_id: str, paid_date: str) -> dict:
    """Record a payment and return the bill as it is afterwards."""
    resp = await client.post(
        "/api/v1/payments",
        json={"bill_id": bill_id, "amount_paid": 100, "paid_date": paid_date},
    )
    assert resp.status_code == 201
    return (await client.get(f"/api/v1/bills/{bill_id}")).json()


@pytest.mark.parametrize(
    ("due", "frequency", "paid", "expected"),
    [
        # Current period: early, on time and late payments all move it one period.
        ("2027-02-10", "quarterly", "2026-11-11", "2027-05-10"),
        ("2027-02-10", "quarterly", "2027-02-03", "2027-05-10"),
        ("2027-02-10", "quarterly", "2027-02-10", "2027-05-10"),
        ("2027-02-10", "quarterly", "2027-02-25", "2027-05-10"),
        ("2026-09-08", "yearly", "2026-08-11", "2027-09-08"),
        ("2027-01-08", "weekly", "2027-01-02", "2027-01-15"),
        # Earlier periods: only recorded.
        ("2027-02-10", "quarterly", "2026-11-10", "2027-02-10"),
        ("2027-02-10", "quarterly", "2026-02-03", "2027-02-10"),
        ("2027-02-10", "quarterly", "2019-02-11", "2027-02-10"),
        ("2027-09-08", "yearly", "2026-08-11", "2027-09-08"),
    ],
)
async def test_due_date_after_payment(client: AsyncClient, due, frequency, paid, expected):
    bill_id = await _bill(client, due, frequency)
    bill = await _pay(client, bill_id, f"{paid}T00:00:00")
    assert bill["due_date"].startswith(expected)
    assert len((await client.get(f"/api/v1/payments?bill_id={bill_id}")).json()) == 1


async def test_old_payment_leaves_overdue_bill_overdue(client: AsyncClient):
    bill_id = await _bill(client, "2026-12-10", "monthly", status="overdue")
    assert (await _pay(client, bill_id, "2025-06-10T00:00:00"))["status"] == "overdue"
    assert (await _pay(client, bill_id, "2026-12-20T00:00:00"))["status"] == "upcoming"


async def test_timezone_aware_paid_date_is_accepted(client: AsyncClient):
    bill_id = await _bill(client, "2027-02-10", "quarterly")
    assert (await _pay(client, bill_id, "2026-02-03T12:00:00Z"))["due_date"].startswith(
        "2027-02-10"
    )


async def test_old_payment_still_marks_one_time_bill_paid(client: AsyncClient):
    bill_id = await _bill(client, "2026-12-10", None)
    assert (await _pay(client, bill_id, "2026-01-05T00:00:00"))["status"] == "paid"


async def test_web_form_old_payment_keeps_due_date(client: AsyncClient):
    bill_id = await _bill(client, "2027-02-10", "quarterly")
    resp = await client.post(
        "/payments", data={"bill_id": bill_id, "amount_paid": "264.46", "paid_date": "2026-02-03"}
    )
    assert resp.status_code == 303
    bill = (await client.get(f"/api/v1/bills/{bill_id}")).json()
    assert bill["due_date"].startswith("2027-02-10")
