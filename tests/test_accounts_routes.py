"""The Accounts page, its forms and /api/v1/accounts."""

import html as htmllib
import re
from datetime import datetime

from app.database import get_database
from tests.report_fixtures import make_bill

API = "/api/v1/accounts"


async def create(client, name="Checking", type="bank", **fields) -> dict:
    r = await client.post(API, json={"name": name, "type": type, **fields})
    assert r.status_code == 201, r.text
    return r.json()


def text(r) -> str:
    return htmllib.unescape(r.text)


async def test_sidebar_links_to_accounts_after_categories(client):
    page = (await client.get("/")).text
    assert page.index('href="/categories"') < page.index('href="/accounts"')
    assert page.index('href="/accounts"') < page.index('href="/payments"')


async def test_empty_page(client):
    r = await client.get("/accounts")
    assert r.status_code == 200 and "No accounts yet" in r.text


async def test_create_and_list(client):
    form = {"name": "Checking", "type": "bank", "notes": "Joint", "card_bill_id": ""}
    r = await client.post("/accounts", data=form)
    assert (r.status_code, r.headers["location"]) == (303, "/accounts")
    page = text(await client.get("/accounts"))
    assert "Checking" in page and "Bank account" in page


async def test_list_counts_active_bills(client):
    account = await create(client)
    db = get_database()
    await make_bill(db, name="Water", account_id=account["id"])
    await make_bill(db, name="Old", account_id=account["id"], archived_at=datetime(2026, 1, 1))
    page = (await client.get("/accounts")).text
    row = re.search(rf'<tr data-account="{account["id"]}".*?</tr>', page, re.S)
    assert row and re.search(r'data-bills="1"', row.group(0))
    assert "/delete" not in row.group(0)
    assert "1 active bill still uses it" in htmllib.unescape(row.group(0))


async def test_form_offers_only_credit_card_bills(client):
    db = get_database()
    visa = await make_bill(db, name="Visa bill", category="credit_card")
    await make_bill(db, name="Water", category="utilities")
    page = (await client.get("/accounts/new")).text
    assert "Visa bill" in page and "Water" not in page
    account = await create(client, "Visa", "credit_card", card_bill_id=visa)
    page = (await client.get(f"/accounts/{account['id']}/edit")).text
    assert re.search(rf'value="{visa}"\s+selected', page)
    assert re.search(r'value="credit_card"\s+selected', page)


async def test_form_keeps_a_linked_bill_that_changed_category(client):
    db = get_database()
    visa = await make_bill(db, name="Visa bill", category="credit_card")
    account = await create(client, "Visa", "credit_card", card_bill_id=visa)
    await db.bills.update_many({}, {"$set": {"category": "other"}})
    page = (await client.get(f"/accounts/{account['id']}/edit")).text
    assert re.search(rf'value="{visa}"\s+selected', page)


async def test_form_errors_keep_what_was_typed(client):
    await create(client, "Checking")
    form = {"name": "checking", "type": "other", "notes": "Keep me", "card_bill_id": ""}
    r = await client.post("/accounts", data=form)
    assert r.status_code == 422
    assert "already exists" in r.text and "Keep me" in r.text
    assert re.search(r'value="other"\s+selected', r.text)
    r = await client.post("/accounts", data={**form, "name": "New", "notes": "x" * 501})
    assert r.status_code == 422 and "Notes can be up to 500 characters" in r.text


async def test_edit(client):
    account = await create(client, notes="Old")
    url = f"/accounts/{account['id']}/edit"
    form = {"name": "Main", "type": "bank", "notes": "", "card_bill_id": ""}
    r = await client.post(url, data=form)
    assert r.status_code == 303
    saved = (await client.get(f"{API}/{account['id']}")).json()
    assert (saved["name"], saved["notes"]) == ("Main", None)
    r = await client.post(url, data={**form, "name": " "})
    assert r.status_code == 422 and "Names must be" in r.text


async def test_archive_filter(client):
    account = await create(client)
    base = f"/accounts/{account['id']}"
    assert (await client.post(f"{base}/archive")).status_code == 303
    assert "Checking" not in (await client.get("/accounts")).text
    assert "Checking" in (await client.get("/accounts?archived=true")).text
    assert (await client.post(f"{base}/unarchive")).status_code == 303
    assert "Checking" in (await client.get("/accounts")).text


async def test_delete(client):
    account = await create(client)
    url = f"/accounts/{account['id']}"
    bill = await make_bill(get_database(), name="Water", account_id=account["id"])
    assert (await client.post(f"{url}/delete")).status_code == 409
    assert (await client.delete(f"{API}/{account['id']}")).status_code == 409
    await client.delete(f"/api/v1/bills/{bill}")
    assert f"{url}/delete" in (await client.get("/accounts")).text
    assert (await client.post(f"{url}/delete")).status_code == 303
    assert (await client.get(API)).json() == []


async def test_unknown_account_is_404(client):
    missing = "f" * 24
    for path in ("edit", "archive", "unarchive", "delete"):
        call = client.get if path == "edit" else client.post
        assert (await call(f"/accounts/{missing}/{path}")).status_code == 404, path
    form = {"name": "X", "type": "bank"}
    assert (await client.post(f"/accounts/{missing}/edit", data=form)).status_code == 404
    assert (await client.get(f"{API}/{missing}")).status_code == 404
    assert (await client.patch(f"{API}/{missing}", json={})).status_code == 404
    assert (await client.post(f"{API}/{missing}/archive")).status_code == 404
    assert (await client.delete(f"{API}/{missing}")).status_code == 404


async def test_api(client):
    account = await create(client, " Savings ", notes="Rainy day")
    assert account["name"] == "Savings" and account["active_bills"] == 0
    url = f"{API}/{account['id']}"
    r = await client.patch(url, json={"notes": None})
    assert (r.status_code, r.json()["notes"], r.json()["name"]) == (200, None, "Savings")
    await make_bill(get_database(), name="Water", account_id=account["id"])
    archived = (await client.post(f"{url}/archive")).json()
    assert archived["archived_at"] and archived["active_bills"] == 1
    assert (await client.get(API)).json() == []
    assert len((await client.get(f"{API}?archived=true")).json()) == 1
    assert (await client.post(f"{url}/unarchive")).json()["archived_at"] is None


async def test_api_errors(client):
    await create(client)
    for body, status in (
        ({"name": "CHECKING"}, 409),
        ({"name": ""}, 422),
        ({"name": "X", "type": "nope"}, 422),
        ({"name": "X", "type": "credit_card", "card_bill_id": "f" * 24}, 422),
    ):
        assert (await client.post(API, json=body)).status_code == status, body


async def test_names_are_escaped(client):
    await create(client, "'); alert(1); ('<b>")
    page = (await client.get("/accounts")).text
    assert "<b>" not in page and "confirm('" not in page


async def test_edit_explains_a_type_change_that_breaks_bills(client):
    account = await create(client, "Visa", "credit_card")
    await make_bill(
        get_database(), name="A", autopay=True, autopay_method="card", account_id=account["id"]
    )
    form = {"name": "Visa", "type": "bank", "notes": "", "card_bill_id": ""}
    r = await client.post(f"/accounts/{account['id']}/edit", data=form)
    assert r.status_code == 422 and "1 of this account's bills" in htmllib.unescape(r.text)
