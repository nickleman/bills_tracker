import pytest
from bson import ObjectId
from httpx import AsyncClient

from app.models.payment import PaymentMethod

BILL_PAYLOAD = {
    "name": "Internet",
    "amount": 80.00,
    "due_date": "2025-02-20T00:00:00",
    "category": "utilities",
    "status": "upcoming",
    "recurring": True,
    "frequency": "monthly",
}

PAYMENT_PAYLOAD = {
    "amount_paid": 80.00,
    "paid_date": "2025-02-19T00:00:00",
    "payment_method": "bank_transfer",
}


@pytest.fixture
async def bill_id(client: AsyncClient) -> str:
    resp = await client.post("/api/v1/bills", json=BILL_PAYLOAD)
    assert resp.status_code == 201
    return resp.json()["id"]


async def create_payment(client: AsyncClient, bill_id: str, overrides: dict = {}) -> dict:
    payload = {**PAYMENT_PAYLOAD, "bill_id": bill_id, **overrides}
    resp = await client.post("/api/v1/payments", json=payload)
    assert resp.status_code == 201
    return resp.json()


class TestCreatePayment:
    async def test_creates_payment_and_advances_recurring_bill(
        self, client: AsyncClient, bill_id: str
    ):
        resp = await client.post(
            "/api/v1/payments",
            json={**PAYMENT_PAYLOAD, "bill_id": bill_id},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["amount_paid"] == 80.00
        assert data["bill_id"] == bill_id

        bill = (await client.get(f"/api/v1/bills/{bill_id}")).json()
        assert bill["status"] == "upcoming"
        # due_date advances by one month: 2025-02-20 → 2025-03-20
        assert bill["due_date"].startswith("2025-03-20")

    async def test_creates_payment_and_marks_non_recurring_bill_paid(self, client: AsyncClient):
        bill_id = (
            await client.post(
                "/api/v1/bills",
                json={
                    **BILL_PAYLOAD,
                    "recurring": False,
                    "frequency": None,
                },
            )
        ).json()["id"]
        await client.post("/api/v1/payments", json={**PAYMENT_PAYLOAD, "bill_id": bill_id})
        bill = (await client.get(f"/api/v1/bills/{bill_id}")).json()
        assert bill["status"] == "paid"

    async def test_rejects_missing_bill_id(self, client: AsyncClient):
        resp = await client.post("/api/v1/payments", json=PAYMENT_PAYLOAD)
        assert resp.status_code == 422

    async def test_rejects_negative_amount(self, client: AsyncClient, bill_id: str):
        resp = await client.post(
            "/api/v1/payments",
            json={**PAYMENT_PAYLOAD, "bill_id": bill_id, "amount_paid": -5},
        )
        assert resp.status_code == 422

    async def test_rejects_invalid_payment_method(self, client: AsyncClient, bill_id: str):
        resp = await client.post(
            "/api/v1/payments",
            json={**PAYMENT_PAYLOAD, "bill_id": bill_id, "payment_method": "bitcoin"},
        )
        assert resp.status_code == 422


class TestListPayments:
    async def test_returns_empty_list(self, client: AsyncClient):
        resp = await client.get("/api/v1/payments")
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_returns_created_payments(self, client: AsyncClient, bill_id: str):
        await create_payment(client, bill_id)
        resp = await client.get("/api/v1/payments")
        assert resp.status_code == 200
        assert len(resp.json()) == 1

    async def test_filters_by_bill_id(self, client: AsyncClient, bill_id: str):
        # Create a second bill
        resp2 = await client.post(
            "/api/v1/bills",
            json={**BILL_PAYLOAD, "name": "Phone", "amount": 50},
        )
        bill_id_2 = resp2.json()["id"]

        await create_payment(client, bill_id)
        await create_payment(client, bill_id_2)

        resp = await client.get(f"/api/v1/payments?bill_id={bill_id}")
        assert resp.status_code == 200
        assert len(resp.json()) == 1
        assert resp.json()[0]["bill_id"] == bill_id


class TestGetPayment:
    async def test_returns_payment_by_id(self, client: AsyncClient, bill_id: str):
        created = await create_payment(client, bill_id)
        resp = await client.get(f"/api/v1/payments/{created['id']}")
        assert resp.status_code == 200
        assert resp.json()["amount_paid"] == 80.00

    async def test_returns_404_for_missing_payment(self, client: AsyncClient):
        resp = await client.get("/api/v1/payments/000000000000000000000000")
        assert resp.status_code == 404


class TestDeletePayment:
    async def test_deletes_payment(self, client: AsyncClient, bill_id: str):
        created = await create_payment(client, bill_id)
        resp = await client.delete(f"/api/v1/payments/{created['id']}")
        assert resp.status_code == 204

        get_resp = await client.get(f"/api/v1/payments/{created['id']}")
        assert get_resp.status_code == 404

    async def test_returns_404_for_missing_payment(self, client: AsyncClient):
        resp = await client.delete("/api/v1/payments/000000000000000000000000")
        assert resp.status_code == 404


class TestPaymentWebForm:
    async def test_create_payment_redirects_to_dashboard(self, client: AsyncClient, bill_id: str):
        resp = await client.post(
            "/payments",
            data={
                "bill_id": bill_id,
                "amount_paid": "80.00",
                "paid_date": "2025-02-19",
                "payment_method": "bank_transfer",
            },
        )
        assert resp.status_code == 303
        assert resp.headers["location"] == "/"


class TestPaymentUnknownBill:
    async def test_api_create_payment_unknown_bill_404(self, client: AsyncClient):
        resp = await client.post(
            "/api/v1/payments", json={**PAYMENT_PAYLOAD, "bill_id": str(ObjectId())}
        )
        assert resp.status_code == 404
        assert (await client.get("/api/v1/payments")).json() == []

    async def test_web_create_payment_unknown_bill_404(self, client: AsyncClient):
        resp = await client.post(
            "/payments",
            data={
                "bill_id": str(ObjectId()),
                "amount_paid": "80.00",
                "paid_date": "2025-02-19",
                "payment_method": "bank_transfer",
            },
        )
        assert resp.status_code == 404
        assert (await client.get("/api/v1/payments")).json() == []


def test_card_methods() -> None:
    assert PaymentMethod("card").label == "Credit Card"
    assert PaymentMethod("debit_card").label == "Debit Card"


async def test_debit_payment_round_trip(client: AsyncClient, bill_id: str) -> None:
    payment = await create_payment(client, bill_id, {"payment_method": "debit_card"})
    assert payment["payment_method"] == "debit_card"
    assert "Debit Card" in (await client.get("/payments")).text
