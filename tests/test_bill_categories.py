from datetime import datetime, timedelta, timezone

from httpx import AsyncClient

from app.database import get_database
from app.services import category_service

FORM = {
    "name": "Gas",
    "amount": "50",
    "due_date": "2026-12-20",
    "status": "upcoming",
}


async def _stored_category(db) -> str:
    doc = await db.bills.find_one({})
    assert doc is not None
    return doc["category"]


async def _count(db) -> int:
    return await db.categories.count_documents({})


async def _bill(db, category: str, name: str = "B") -> str:
    now = datetime.now(timezone.utc)
    due = now.replace(tzinfo=None) + timedelta(days=2)  # inside the dashboard window
    r = await db.bills.insert_one(
        {
            "name": name,
            "amount": 10.0,
            "due_date": due,
            "category": category,
            "status": "upcoming",
            "recurring": False,
            "frequency": None,
            "autopay": False,
            "autopay_method": None,
            "notes": None,
            "created_at": now,
            "updated_at": now,
            "archived_at": None,
        }
    )
    return str(r.inserted_id)


async def test_form_has_datalist(client: AsyncClient):
    html = (await client.get("/bills/new")).text
    assert 'name="category"' in html
    assert 'list="category-options"' in html
    assert 'value="Other"' in html
    assert '<datalist id="category-options">' in html
    assert '<option value="Medical">' in html


async def test_form_edit_prefills_name(client: AsyncClient):
    bid = await _bill(get_database(), "credit_card")
    html = (await client.get(f"/bills/{bid}/edit")).text
    assert 'value="Credit Card"' in html


async def test_create_with_existing_name_casefold(client: AsyncClient):
    db = get_database()
    before = await _count(db)
    r = await client.post("/bills", data={**FORM, "category": "  medical "})
    assert r.status_code == 303
    assert await _stored_category(db) == "medical"
    assert await _count(db) == before


async def test_create_with_new_name(client: AsyncClient):
    db = get_database()
    await client.post("/bills", data={**FORM, "category": "Pets"})
    assert await category_service.get_category(db, "pets")
    assert await _stored_category(db) == "pets"


async def test_create_blank_category_is_other(client: AsyncClient):
    db = get_database()
    await client.post("/bills", data={**FORM, "category": "  "})
    assert await _stored_category(db) == "other"


async def test_create_too_long_category_422(client: AsyncClient):
    r = await client.post("/bills", data={**FORM, "category": "x" * 41})
    assert r.status_code == 422


async def test_invalid_form_creates_no_category(client: AsyncClient):
    db = get_database()
    r = await client.post("/bills", data={**FORM, "category": "Ghost", "due_date": "not-a-date"})
    assert r.status_code == 422
    assert await category_service.get_category(db, "ghost") is None


async def test_edit_with_new_name(client: AsyncClient):
    db = get_database()
    bid = await _bill(db, "other")
    r = await client.post(f"/bills/{bid}/edit", data={**FORM, "category": "Car"})
    assert r.status_code == 303
    assert await category_service.get_category(db, "car")
    assert (await client.get(f"/api/v1/bills/{bid}")).json()["category"] == "car"


API = {"name": "A", "amount": 5, "due_date": "2026-12-20T00:00:00"}


async def test_api_unknown_category_422(client: AsyncClient):
    r = await client.post("/api/v1/bills", json={**API, "category": "nope"})
    assert r.status_code == 422
    assert r.json() == {"detail": "Unknown category"}
    bid = await _bill(get_database(), "other")
    r = await client.put(f"/api/v1/bills/{bid}", json={"category": "nope"})
    assert r.status_code == 422
    assert r.json() == {"detail": "Unknown category"}


async def test_api_known_key_ok(client: AsyncClient):
    r = await client.post("/api/v1/bills", json={**API, "category": "credit_card"})
    assert r.status_code == 201
    assert r.json()["category"] == "credit_card"
    bid = r.json()["id"]
    r = await client.put(f"/api/v1/bills/{bid}", json={"category": "rent"})
    assert r.status_code == 200
    assert r.json()["category"] == "rent"


async def test_names_shown_and_follow_rename(client: AsyncClient):
    db = get_database()
    bid = await _bill(db, "credit_card")
    urls = ["/bills", "/", f"/bills/{bid}"]
    for u in urls:
        assert "Credit Card" in (await client.get(u)).text, u
    await category_service.update_category(db, "credit_card", name="Cards")
    for u in urls:
        t = (await client.get(u)).text
        assert "Cards" in t and "Credit Card" not in t, u


async def test_unknown_key_shows_other(client: AsyncClient):
    await _bill(get_database(), "gone")
    assert "Other" in (await client.get("/bills")).text


async def test_category_sort_by_name_other_last(client: AsyncClient):
    db = get_database()
    await category_service.update_category(db, "rent", name="Apartment")
    for key, name in (
        ("other", "b-other"),
        ("taxes", "b-taxes"),
        ("gone", "b-gone"),
        ("credit_card", "b-card"),
        ("rent", "b-rent"),
    ):
        await _bill(db, key, name)
    html = (await client.get("/bills/table?sort=category")).text
    order = ["b-rent", "b-card", "b-taxes", "b-gone", "b-other"]  # ties break by name
    pos = [html.index(n) for n in order]
    assert pos == sorted(pos)
    html = (await client.get("/bills/table?sort=category&dir=desc")).text
    assert html.index("b-other") < html.index("b-rent")


async def test_hostile_name_escaped(client: AsyncClient):
    await category_service.create_category(get_database(), "<script>x</script>")
    html = (await client.get("/bills/new")).text
    assert "&lt;script&gt;" in html
    assert "<script>x" not in html


async def _stored(db, bid: str) -> str:
    from bson import ObjectId

    doc = await db.bills.find_one({"_id": ObjectId(bid)})
    assert doc is not None
    return doc["category"]


async def test_edit_form_has_category_original(client: AsyncClient):
    bid = await _bill(get_database(), "credit_card")
    html = (await client.get(f"/bills/{bid}/edit")).text
    assert 'name="category_original" value="Credit Card"' in html
    assert 'name="category_original" value="Other"' in (await client.get("/bills/new")).text


async def test_stale_form_after_merge_keeps_bill(client: AsyncClient):
    db = get_database()
    typo = await category_service.create_category(db, "Typo")
    bid = await _bill(db, typo.key)
    await category_service.merge_category(db, typo.key, "medical")
    before = await _count(db)
    r = await client.post(
        f"/bills/{bid}/edit",
        data={**FORM, "category": "Typo", "category_original": "Typo"},
    )
    assert r.status_code == 303
    assert await _stored(db, bid) == "medical"
    assert await category_service.get_category(db, "typo") is None
    assert await _count(db) == before


async def test_stale_form_after_rename_keeps_bill(client: AsyncClient):
    db = get_database()
    bid = await _bill(db, "taxes")
    await category_service.update_category(db, "taxes", name="Tax")
    before = await _count(db)
    r = await client.post(
        f"/bills/{bid}/edit",
        data={**FORM, "category": "Taxes", "category_original": "Taxes"},
    )
    assert r.status_code == 303
    assert await _stored(db, bid) == "taxes"
    assert await _count(db) == before


async def test_changed_category_still_applies(client: AsyncClient):
    db = get_database()
    bid = await _bill(db, "taxes")
    r = await client.post(
        f"/bills/{bid}/edit",
        data={**FORM, "category": "Medical", "category_original": "Taxes"},
    )
    assert r.status_code == 303
    assert await _stored(db, bid) == "medical"


async def test_edit_nonexistent_bill_creates_no_category(client: AsyncClient):
    db = get_database()
    before = await _count(db)
    r = await client.post(
        f"/bills/{'a' * 24}/edit",
        data={**FORM, "category": "Brand New", "category_original": "Other"},
    )
    assert r.status_code == 404
    assert await _count(db) == before


async def test_create_invalid_recurring_creates_no_category(client: AsyncClient):
    db = get_database()
    before = await _count(db)
    r = await client.post("/bills", data={**FORM, "category": "Ghost", "recurring": "on"})
    assert r.status_code >= 400
    assert await category_service.get_category(db, "ghost") is None
    assert await _count(db) == before
