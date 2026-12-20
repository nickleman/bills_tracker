from datetime import UTC, datetime, timedelta

from bson import ObjectId
from httpx import AsyncClient

from app.database import get_database
from app.services import bill_service
from app.services.bill_service import DeleteResult

BILL_PAYLOAD = {
    "name": "Electric Bill",
    "amount": 150.00,
    "due_date": "2025-02-15T00:00:00",
    "category": "utilities",
    "status": "upcoming",
    "recurring": True,
    "frequency": "monthly",
}


async def create_bill(client: AsyncClient, overrides: dict | None = None) -> dict:
    payload = {**BILL_PAYLOAD, **(overrides or {})}
    resp = await client.post("/api/v1/bills", json=payload)
    assert resp.status_code == 201
    return resp.json()


async def pay_bill(client: AsyncClient, bill_id: str, paid_date: datetime) -> None:
    resp = await client.post(
        "/api/v1/payments",
        json={
            "bill_id": bill_id,
            "amount_paid": 150.00,
            "paid_date": paid_date.isoformat(),
            "payment_method": "bank_transfer",
        },
    )
    assert resp.status_code == 201


def soon(days: int = 3) -> datetime:
    return (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0)


async def test_archive_sets_archived_at_and_preserves_status_and_due_date(client: AsyncClient):
    db = get_database()
    bill = await create_bill(client)
    before = await bill_service.get_bill(db, bill["id"])
    archived = await bill_service.archive_bill(db, bill["id"])
    assert before is not None and archived is not None
    assert archived.archived_at is not None
    assert archived.status == before.status
    assert archived.due_date == before.due_date


async def test_unarchive_clears_archived_at(client: AsyncClient):
    db = get_database()
    bill = await create_bill(client)
    before = await bill_service.get_bill(db, bill["id"])
    await bill_service.archive_bill(db, bill["id"])
    restored = await bill_service.unarchive_bill(db, bill["id"])
    assert before is not None and restored is not None
    assert restored.archived_at is None
    assert restored.status == before.status
    assert restored.due_date == before.due_date


async def test_archive_is_idempotent(client: AsyncClient):
    db = get_database()
    bill = await create_bill(client)
    first = await bill_service.archive_bill(db, bill["id"])
    second = await bill_service.archive_bill(db, bill["id"])
    assert first is not None and second is not None
    assert second.archived_at is not None
    assert second.archived_at == first.archived_at


async def test_archive_unknown_or_invalid_id_returns_none(client: AsyncClient):
    db = get_database()
    for bad_id in ("nope", str(ObjectId())):
        assert await bill_service.archive_bill(db, bad_id) is None
        assert await bill_service.unarchive_bill(db, bad_id) is None


async def test_get_all_bills_excludes_archived(client: AsyncClient):
    db = get_database()
    keep = await create_bill(client, {"name": "Keep"})
    gone = await create_bill(client, {"name": "Gone"})
    await bill_service.archive_bill(db, gone["id"])
    assert [b.id for b in await bill_service.get_all_bills(db)] == [keep["id"]]
    result = await bill_service.get_all_bills(db, status="upcoming")
    assert [b.id for b in result] == [keep["id"]]


async def test_get_all_bills_archived_returns_only_archived_sorted_by_name(client: AsyncClient):
    db = get_database()
    zeta = await create_bill(client, {"name": "Zeta"})
    alpha = await create_bill(client, {"name": "Alpha"})
    await create_bill(client, {"name": "Active"})
    await bill_service.archive_bill(db, zeta["id"])
    await bill_service.archive_bill(db, alpha["id"])
    result = await bill_service.get_all_bills(db, archived=True)
    assert [b.name for b in result] == ["Alpha", "Zeta"]


async def test_get_all_bills_archived_sorts_names_case_insensitively(client: AsyncClient):
    db = get_database()
    for name in ("Zeta", "alpha", "Beta"):
        bill = await create_bill(client, {"name": name})
        await bill_service.archive_bill(db, bill["id"])
    result = await bill_service.get_all_bills(db, archived=True)
    assert [b.name for b in result] == ["alpha", "Beta", "Zeta"]


async def test_paid_filter_excludes_archived_recurring_paid_this_cycle(client: AsyncClient):
    db = get_database()
    due = soon()
    bill = await create_bill(client, {"due_date": due.isoformat()})
    await pay_bill(client, bill["id"], due - timedelta(days=1))
    assert bill["id"] in [b.id for b in await bill_service.get_all_bills(db, status="paid")]
    await bill_service.archive_bill(db, bill["id"])
    assert bill["id"] not in [b.id for b in await bill_service.get_all_bills(db, status="paid")]


async def test_legacy_bill_without_archived_at_field_is_active(client: AsyncClient):
    db = get_database()
    now = datetime.now(UTC)
    await db.bills.insert_one(
        {
            "name": "Legacy",
            "amount": 10.0,
            "due_date": now + timedelta(days=5),
            "category": "utilities",
            "status": "upcoming",
            "recurring": False,
            "created_at": now,
            "updated_at": now,
        }
    )
    assert [b.name for b in await bill_service.get_all_bills(db)] == ["Legacy"]
    assert await bill_service.any_bills_exist(db) is True


async def test_dashboard_stats_exclude_archived(client: AsyncClient):
    db = get_database()
    due = soon()
    one_off = {"due_date": due.isoformat(), "recurring": False, "frequency": None}
    await create_bill(client, {"name": "Active", **one_off})
    archived_upcoming = await create_bill(client, {"name": "Archived", **one_off})
    archived_paid = await create_bill(client, {"name": "ArchivedPaid", "due_date": due.isoformat()})
    await pay_bill(client, archived_paid["id"], due - timedelta(days=1))
    await bill_service.archive_bill(db, archived_upcoming["id"])
    await bill_service.archive_bill(db, archived_paid["id"])

    stats = await bill_service.get_dashboard_stats(db)
    assert stats["total"] == 1
    assert stats["upcoming"] == 1
    assert stats["paid"] == 0
    assert len(stats["due_soon"]) == 1


async def test_any_bills_exist_false_when_all_archived(client: AsyncClient):
    db = get_database()
    bill = await create_bill(client)
    await bill_service.archive_bill(db, bill["id"])
    assert await bill_service.any_bills_exist(db) is False


async def test_delete_without_payments_deletes(client: AsyncClient):
    db = get_database()
    bill = await create_bill(client)
    assert await bill_service.delete_bill(db, bill["id"]) == DeleteResult.deleted
    assert await bill_service.get_bill(db, bill["id"]) is None


async def test_delete_with_payments_refused(client: AsyncClient):
    db = get_database()
    due = soon()
    bill = await create_bill(client, {"due_date": due.isoformat()})
    await pay_bill(client, bill["id"], due - timedelta(days=1))
    assert await bill_service.bill_has_payments(db, bill["id"]) is True
    assert await bill_service.delete_bill(db, bill["id"]) == DeleteResult.has_payments
    assert await bill_service.get_bill(db, bill["id"]) is not None


async def test_delete_unknown_returns_not_found(client: AsyncClient):
    db = get_database()
    for bad_id in ("nope", str(ObjectId())):
        assert await bill_service.delete_bill(db, bad_id) == DeleteResult.not_found


class TestArchiveApi:
    async def test_api_archive_returns_bill_with_archived_at(self, client: AsyncClient):
        bill = await create_bill(client)
        resp = await client.post(f"/api/v1/bills/{bill['id']}/archive")
        assert resp.status_code == 200
        assert resp.json()["archived_at"] is not None

    async def test_api_unarchive_returns_bill_without_archived_at(self, client: AsyncClient):
        bill = await create_bill(client)
        await client.post(f"/api/v1/bills/{bill['id']}/archive")
        resp = await client.post(f"/api/v1/bills/{bill['id']}/unarchive")
        assert resp.status_code == 200
        assert resp.json()["archived_at"] is None

    async def test_api_archive_and_unarchive_unknown_id_404(self, client: AsyncClient):
        for bad_id in ("nope", str(ObjectId())):
            for action in ("archive", "unarchive"):
                resp = await client.post(f"/api/v1/bills/{bad_id}/{action}")
                assert resp.status_code == 404

    async def test_api_list_excludes_archived_by_default(self, client: AsyncClient):
        active = await create_bill(client, {"name": "Active"})
        gone = await create_bill(client, {"name": "Gone"})
        await client.post(f"/api/v1/bills/{gone['id']}/archive")
        resp = await client.get("/api/v1/bills")
        assert [b["id"] for b in resp.json()] == [active["id"]]

    async def test_api_list_archived_true_returns_archived_only(self, client: AsyncClient):
        await create_bill(client, {"name": "Active"})
        gone = await create_bill(client, {"name": "Gone"})
        await client.post(f"/api/v1/bills/{gone['id']}/archive")
        resp = await client.get("/api/v1/bills", params={"archived": "true"})
        assert [b["id"] for b in resp.json()] == [gone["id"]]

    async def test_api_get_archived_bill_still_works(self, client: AsyncClient):
        bill = await create_bill(client)
        await client.post(f"/api/v1/bills/{bill['id']}/archive")
        resp = await client.get(f"/api/v1/bills/{bill['id']}")
        assert resp.status_code == 200

    async def test_api_delete_with_payments_409(self, client: AsyncClient):
        bill = await create_bill(client)
        await pay_bill(client, bill["id"], soon(-1))
        resp = await client.delete(f"/api/v1/bills/{bill['id']}")
        assert resp.status_code == 409
        assert resp.json()["detail"] == "Bill has payments; archive it instead"

    async def test_api_delete_without_payments_204(self, client: AsyncClient):
        bill = await create_bill(client)
        resp = await client.delete(f"/api/v1/bills/{bill['id']}")
        assert resp.status_code == 204

    async def test_api_delete_unknown_404(self, client: AsyncClient):
        resp = await client.delete(f"/api/v1/bills/{ObjectId()}")
        assert resp.status_code == 404

    async def test_api_put_cannot_set_archived_at(self, client: AsyncClient):
        bill = await create_bill(client)
        resp = await client.put(
            f"/api/v1/bills/{bill['id']}", json={"archived_at": "2025-01-01T00:00:00"}
        )
        assert resp.status_code == 200
        assert resp.json()["archived_at"] is None
        got = await client.get(f"/api/v1/bills/{bill['id']}")
        assert got.json()["archived_at"] is None


class TestArchiveWeb:
    async def test_web_archive_redirects_to_bills(self, client: AsyncClient):
        bill = await create_bill(client)
        resp = await client.post(f"/bills/{bill['id']}/archive")
        assert resp.status_code == 303
        assert resp.headers["location"] == "/bills"
        archived = await bill_service.get_bill(get_database(), bill["id"])
        assert archived is not None and archived.archived_at is not None

    async def test_web_unarchive_redirects_to_detail(self, client: AsyncClient):
        bill = await create_bill(client)
        await client.post(f"/bills/{bill['id']}/archive")
        resp = await client.post(f"/bills/{bill['id']}/unarchive")
        assert resp.status_code == 303
        assert resp.headers["location"] == f"/bills/{bill['id']}"
        restored = await bill_service.get_bill(get_database(), bill["id"])
        assert restored is not None and restored.archived_at is None

    async def test_web_archive_unknown_404(self, client: AsyncClient):
        missing = str(ObjectId())
        assert (await client.post(f"/bills/{missing}/archive")).status_code == 404
        assert (await client.post(f"/bills/{missing}/unarchive")).status_code == 404

    async def test_bills_list_hides_archived(self, client: AsyncClient):
        bill = await create_bill(client, {"name": "Hidden Gym"})
        await client.post(f"/bills/{bill['id']}/archive")
        assert "Hidden Gym" not in (await client.get("/bills")).text
        assert "Hidden Gym" in (await client.get("/bills?archived=1")).text

    async def test_bills_list_shows_archive_not_delete_button(self, client: AsyncClient):
        bill = await create_bill(client)
        text = (await client.get("/bills")).text
        assert f"/bills/{bill['id']}/archive" in text
        assert f"/bills/{bill['id']}/delete" not in text

    async def test_archived_list_shows_unarchive(self, client: AsyncClient):
        bill = await create_bill(client)
        await client.post(f"/bills/{bill['id']}/archive")
        text = (await client.get("/bills?archived=1")).text
        assert f"/bills/{bill['id']}/unarchive" in text

    async def test_detail_shows_delete_only_without_payments(self, client: AsyncClient):
        bill = await create_bill(client)
        url = f"/bills/{bill['id']}/delete"
        assert url in (await client.get(f"/bills/{bill['id']}")).text
        await pay_bill(client, bill["id"], soon(-1))
        assert url not in (await client.get(f"/bills/{bill['id']}")).text

    async def test_detail_archived_shows_badge_and_unarchive(self, client: AsyncClient):
        bill = await create_bill(client)
        await client.post(f"/bills/{bill['id']}/archive")
        text = (await client.get(f"/bills/{bill['id']}")).text
        assert f"Archived {datetime.now(UTC).strftime('%b %d, %Y')}" in text
        assert f"/bills/{bill['id']}/unarchive" in text
        assert f'/bills/{bill["id"]}/archive"' not in text

    async def test_web_delete_with_payments_409(self, client: AsyncClient):
        bill = await create_bill(client)
        await pay_bill(client, bill["id"], soon(-1))
        resp = await client.post(f"/bills/{bill['id']}/delete")
        assert resp.status_code == 409

    async def test_web_delete_unknown_404(self, client: AsyncClient):
        resp = await client.post(f"/bills/{ObjectId()}/delete")
        assert resp.status_code == 404

    async def test_payment_form_dropdown_excludes_archived(self, client: AsyncClient):
        bill = await create_bill(client, {"name": "Hidden Gym"})
        await client.post(f"/bills/{bill['id']}/archive")
        assert "Hidden Gym" not in (await client.get("/payments/new")).text

    async def test_web_delete_without_payments_redirects(self, client: AsyncClient):
        bill = await create_bill(client)
        resp = await client.post(f"/bills/{bill['id']}/delete")
        assert resp.status_code == 303
        assert resp.headers["location"] == "/bills"
        assert await bill_service.get_bill(get_database(), bill["id"]) is None

    async def test_archive_confirm_escapes_apostrophe(self, client: AsyncClient):
        await create_bill(client, {"name": "Bob's Gym"})
        text = (await client.get("/bills")).text
        assert "confirm('Archive Bob" not in text
        assert "onsubmit='return confirm(\"Archive Bob\\u0027s Gym?\")'" in text

    async def test_payments_page_shows_archived_bill_payments(self, client: AsyncClient):
        bill = await create_bill(client, {"name": "Old Gym"})
        await pay_bill(client, bill["id"], soon(-1))
        await client.post(f"/bills/{bill['id']}/archive")
        text = (await client.get("/payments")).text
        assert "Old Gym" in text
        assert "Unknown" not in text

    async def test_archived_tab_empty_state(self, client: AsyncClient):
        await create_bill(client)
        text = (await client.get("/bills?archived=1")).text
        assert "No archived bills." in text
        assert "Add your first bill" not in text

    async def test_detail_archived_hides_record_payment(self, client: AsyncClient):
        bill = await create_bill(client)
        link = f"/payments/new?bill_id={bill['id']}"
        assert link in (await client.get(f"/bills/{bill['id']}")).text
        await client.post(f"/bills/{bill['id']}/archive")
        assert link not in (await client.get(f"/bills/{bill['id']}")).text
