from datetime import UTC

from httpx import AsyncClient

BILL_PAYLOAD = {
    "name": "Electric Bill",
    "amount": 150.00,
    "due_date": "2025-02-15T00:00:00",
    "category": "utilities",
    "status": "upcoming",
    "recurring": True,
    "frequency": "monthly",
}


async def create_bill(client: AsyncClient, overrides: dict = {}) -> dict:
    payload = {**BILL_PAYLOAD, **overrides}
    resp = await client.post("/api/v1/bills", json=payload)
    assert resp.status_code == 201
    return resp.json()


class TestCreateBill:
    async def test_creates_bill_with_valid_data(self, client: AsyncClient):
        resp = await client.post("/api/v1/bills", json=BILL_PAYLOAD)
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Electric Bill"
        assert data["amount"] == 150.00
        assert data["category"] == "utilities"
        assert data["status"] == "upcoming"
        assert data["recurring"] is True
        assert data["frequency"] == "monthly"
        assert "id" in data

    async def test_rejects_negative_amount(self, client: AsyncClient):
        resp = await client.post("/api/v1/bills", json={**BILL_PAYLOAD, "amount": -10})
        assert resp.status_code == 422

    async def test_rejects_missing_name(self, client: AsyncClient):
        payload = {k: v for k, v in BILL_PAYLOAD.items() if k != "name"}
        resp = await client.post("/api/v1/bills", json=payload)
        assert resp.status_code == 422

    async def test_rejects_invalid_category(self, client: AsyncClient):
        resp = await client.post("/api/v1/bills", json={**BILL_PAYLOAD, "category": "invalid"})
        assert resp.status_code == 422


class TestListBills:
    async def test_returns_empty_list(self, client: AsyncClient):
        resp = await client.get("/api/v1/bills")
        assert resp.status_code == 200
        assert resp.json() == []

    async def test_returns_created_bills(self, client: AsyncClient):
        await create_bill(client)
        await create_bill(client, {"name": "Water Bill", "amount": 40.00})
        resp = await client.get("/api/v1/bills")
        assert resp.status_code == 200
        assert len(resp.json()) == 2

    async def test_filters_by_status(self, client: AsyncClient):
        await create_bill(client, {"status": "upcoming"})
        await create_bill(
            client, {"name": "Rent", "amount": 1200, "status": "paid", "frequency": "monthly"}
        )
        resp = await client.get("/api/v1/bills?status=paid")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data) == 1
        assert data[0]["status"] == "paid"

    async def test_paid_filter_includes_recurring_paid_this_cycle(self, client: AsyncClient):
        from datetime import datetime, timedelta

        # Create a recurring bill due in 3 days
        due = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0)
        bill = await create_bill(
            client,
            {
                "due_date": due.isoformat(),
                "status": "upcoming",
                "recurring": True,
                "frequency": "monthly",
            },
        )
        # Pay it — due date advances, status stays "upcoming"
        await client.post(
            "/api/v1/payments",
            json={
                "bill_id": bill["id"],
                "amount_paid": 150.00,
                "paid_date": (due - timedelta(days=1)).isoformat(),
                "payment_method": "bank_transfer",
            },
        )
        resp = await client.get("/api/v1/bills?status=paid")
        assert resp.status_code == 200
        ids = [b["id"] for b in resp.json()]
        assert bill["id"] in ids

    async def test_paid_filter_excludes_unpaid_recurring(self, client: AsyncClient):
        await create_bill(client, {"status": "upcoming"})
        resp = await client.get("/api/v1/bills?status=paid")
        assert resp.status_code == 200
        assert resp.json() == []


class TestGetBill:
    async def test_returns_bill_by_id(self, client: AsyncClient):
        created = await create_bill(client)
        resp = await client.get(f"/api/v1/bills/{created['id']}")
        assert resp.status_code == 200
        assert resp.json()["name"] == "Electric Bill"

    async def test_returns_404_for_missing_bill(self, client: AsyncClient):
        resp = await client.get("/api/v1/bills/000000000000000000000000")
        assert resp.status_code == 404

    async def test_returns_404_for_invalid_id(self, client: AsyncClient):
        resp = await client.get("/api/v1/bills/not-an-id")
        assert resp.status_code == 404


class TestUpdateBill:
    async def test_updates_status(self, client: AsyncClient):
        created = await create_bill(client)
        resp = await client.put(f"/api/v1/bills/{created['id']}", json={"status": "paid"})
        assert resp.status_code == 200
        assert resp.json()["status"] == "paid"

    async def test_updates_amount(self, client: AsyncClient):
        created = await create_bill(client)
        resp = await client.put(f"/api/v1/bills/{created['id']}", json={"amount": 200.00})
        assert resp.status_code == 200
        assert resp.json()["amount"] == 200.00

    async def test_returns_404_for_missing_bill(self, client: AsyncClient):
        resp = await client.put("/api/v1/bills/000000000000000000000000", json={"status": "paid"})
        assert resp.status_code == 404


class TestDeleteBill:
    async def test_deletes_bill(self, client: AsyncClient):
        created = await create_bill(client)
        resp = await client.delete(f"/api/v1/bills/{created['id']}")
        assert resp.status_code == 204

        get_resp = await client.get(f"/api/v1/bills/{created['id']}")
        assert get_resp.status_code == 404

    async def test_returns_404_for_missing_bill(self, client: AsyncClient):
        resp = await client.delete("/api/v1/bills/000000000000000000000000")
        assert resp.status_code == 404


class TestBillWebForms:
    async def test_edit_form_submit_button_says_save_changes(self, client: AsyncClient):
        bill = await create_bill(client)
        resp = await client.get(f"/bills/{bill['id']}/edit")
        assert resp.status_code == 200
        assert "Save Changes" in resp.text

    async def test_new_form_submit_button_says_add_bill(self, client: AsyncClient):
        resp = await client.get("/bills/new")
        assert resp.status_code == 200
        assert "Add Bill" in resp.text
        assert "Save Changes" not in resp.text
