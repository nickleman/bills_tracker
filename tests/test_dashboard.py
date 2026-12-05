from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient


class TestDashboardDays:
    async def test_default_renders_without_days_param(self, client: AsyncClient):
        resp = await client.get("/")
        assert resp.status_code == 200

    async def test_query_param_sets_cookie(self, client: AsyncClient):
        resp = await client.get("/?days=14")
        assert resp.status_code == 200
        assert resp.cookies.get("dashboard_days") == "14"

    async def test_cookie_used_as_default_on_next_visit(self, client: AsyncClient):
        # First visit with explicit param — capture the cookie the server sets
        first = await client.get("/?days=21")
        assert first.cookies.get("dashboard_days") == "21"

        # Simulate a return visit: no query param, but cookie in the jar
        # days=21 maps to the "3 Weeks" label in the template
        resp = await client.get("/", headers={"Cookie": "dashboard_days=21"})
        assert resp.status_code == 200
        assert "3 Weeks" in resp.text

    async def test_query_param_overrides_cookie(self, client: AsyncClient):
        client.cookies.set("dashboard_days", "30")
        resp = await client.get("/?days=7")
        assert resp.status_code == 200
        assert "7 Days" in resp.text
        assert resp.cookies.get("dashboard_days") == "7"

    async def test_no_cookie_set_when_no_query_param(self, client: AsyncClient):
        resp = await client.get("/")
        assert "dashboard_days" not in resp.cookies

    async def test_rejects_days_below_minimum(self, client: AsyncClient):
        resp = await client.get("/?days=0")
        assert resp.status_code == 422

    async def test_rejects_days_above_maximum(self, client: AsyncClient):
        resp = await client.get("/?days=366")
        assert resp.status_code == 422

    @pytest.mark.parametrize(
        "days,label",
        [
            (7, "7 Days"),
            (14, "2 Weeks"),
            (21, "3 Weeks"),
            (30, "1 Month"),
        ],
    )
    async def test_preset_labels_in_heading(self, client: AsyncClient, days: int, label: str):
        resp = await client.get(f"/?days={days}")
        assert resp.status_code == 200
        assert label in resp.text


class TestDashboardPrevPaid:
    _bill_payload = {
        "name": "Internet",
        "amount": 80.00,
        "due_date": (datetime.now(UTC) + timedelta(days=3)).isoformat(),
        "category": "utilities",
        "status": "upcoming",
        "recurring": True,
        "frequency": "monthly",
    }

    async def test_shows_na_when_no_prior_payment(self, client: AsyncClient):
        await client.post("/api/v1/bills", json=self._bill_payload)
        resp = await client.get("/")
        assert resp.status_code == 200
        assert "N/A" in resp.text

    async def test_shows_last_payment_amount(self, client: AsyncClient):
        # Create the bill
        bill = (await client.post("/api/v1/bills", json=self._bill_payload)).json()

        # Paying a recurring bill advances the due date instead of marking paid,
        # so the bill re-appears in due_soon automatically.
        await client.post(
            "/api/v1/payments",
            json={
                "bill_id": bill["id"],
                "amount_paid": 75.50,
                "paid_date": datetime.now(UTC).isoformat(),
                "payment_method": "bank_transfer",
            },
        )

        resp = await client.get("/", params={"days": 40})
        assert resp.status_code == 200
        assert "$75.50" in resp.text


class TestDashboardRecurring:
    _due_date = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0)

    _bill_payload = {
        "name": "Streaming",
        "amount": 15.00,
        "category": "subscription",
        "status": "upcoming",
        "recurring": True,
        "frequency": "monthly",
    }

    async def test_recurring_bill_reappears_after_payment(self, client: AsyncClient):
        bill = (
            await client.post(
                "/api/v1/bills",
                json={
                    **self._bill_payload,
                    "due_date": self._due_date.isoformat(),
                },
            )
        ).json()

        # Pay the bill
        await client.post(
            "/api/v1/payments",
            json={
                "bill_id": bill["id"],
                "amount_paid": 15.00,
                "paid_date": datetime.now(UTC).isoformat(),
                "payment_method": "card",
            },
        )

        # Bill is still upcoming (due date advanced by one month)
        updated = (await client.get(f"/api/v1/bills/{bill['id']}")).json()
        assert updated["status"] == "upcoming"

        # Next due date is one month out — use a 40-day window to catch it
        resp = await client.get("/", params={"days": 40})
        assert resp.status_code == 200
        assert "Streaming" in resp.text

    async def test_paid_stat_counts_recently_paid_recurring_bill(self, client: AsyncClient):
        due_date = self._due_date
        bill = (
            await client.post(
                "/api/v1/bills",
                json={
                    **self._bill_payload,
                    "due_date": due_date.isoformat(),
                },
            )
        ).json()

        # Pay within 7 days before the (current) due date
        paid_date = due_date - timedelta(days=2)
        await client.post(
            "/api/v1/payments",
            json={
                "bill_id": bill["id"],
                "amount_paid": 15.00,
                "paid_date": paid_date.isoformat(),
                "payment_method": "card",
            },
        )

        # After payment, due_date has advanced one month. Previous due_date was
        # `due_date`, and the payment was 2 days before it — within the 7-day
        # window — so this bill should count toward the "paid" stat.
        resp = await client.get("/")
        assert resp.status_code == 200
        # Parse the paid count from the page (it appears in its own stat card)
        assert ">1<" in resp.text  # paid count card shows 1

    async def test_paid_stat_excludes_stale_payment(self, client: AsyncClient):
        due_date = self._due_date
        bill = (
            await client.post(
                "/api/v1/bills",
                json={
                    **self._bill_payload,
                    "due_date": due_date.isoformat(),
                },
            )
        ).json()

        # Pay 30 days BEFORE the due date (outside the 7-day window for prev cycle)
        paid_date = due_date - timedelta(days=30)
        await client.post(
            "/api/v1/payments",
            json={
                "bill_id": bill["id"],
                "amount_paid": 15.00,
                "paid_date": paid_date.isoformat(),
                "payment_method": "card",
            },
        )

        resp = await client.get("/")
        assert resp.status_code == 200
        assert ">0<" in resp.text  # paid count shows 0
