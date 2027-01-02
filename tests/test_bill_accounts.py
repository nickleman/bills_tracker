"""A bill's usual account: the form, the bill's page and the API."""

import html as htmllib
import re
from datetime import datetime
from typing import Any

from bson import ObjectId

from app.database import get_database
from app.models.account import Account, AccountCreate, AccountType
from app.services import account_service
from tests.report_fixtures import make_bill

API = "/api/v1/bills"
FORM = {
    "name": "Water",
    "amount": "45",
    "due_date": "2026-12-20",
    "category": "utilities",
    "status": "upcoming",
    "recurring": "on",
    "frequency": "monthly",
}
AUTOPAY_CARD = {"autopay": "on", "autopay_method": "card"}


async def add(name: str = "Checking", type: str = "bank", **fields: Any) -> Account:
    data = AccountCreate(name=name, type=AccountType(type), **fields)
    return await account_service.create_account(get_database(), data)


async def stored(name: str = "Water") -> dict[str, Any]:
    doc = await get_database().bills.find_one({"name": name})
    assert doc
    return doc


def options(page: str) -> dict[str, bool]:
    """The account dropdown: label to whether it's selected."""
    found = re.search(r'<select id="account_id".*?</select>', page, re.S)
    assert found
    return {
        htmllib.unescape(" ".join(label.split())): "selected" in attrs
        for attrs, label in re.findall(r"<option([^>]*)>(.*?)</option>", found.group(0), re.S)
    }


async def test_form_saves_changes_and_clears_the_account(client):
    checking, savings = await add(), await add("Savings")
    r = await client.post("/bills", data={**FORM, "account_id": checking.id})
    assert r.status_code == 303
    bill = await stored()
    assert bill["account_id"] == checking.id
    edit = f"/bills/{bill['_id']}/edit"
    assert options((await client.get(edit)).text)["Checking"]
    await client.post(edit, data={**FORM, "account_id": savings.id})
    assert (await stored())["account_id"] == savings.id
    await client.post(edit, data={**FORM, "account_id": ""})
    assert (await stored())["account_id"] is None


async def test_no_account_by_default(client):
    await client.post("/bills", data=FORM)
    assert (await stored())["account_id"] is None


async def test_form_post_without_the_field_keeps_the_account(client):
    """A page opened before an upgrade posts no account at all."""
    checking = await add()
    bill = await make_bill(get_database(), name="Water", account_id=checking.id)
    await client.post(f"/bills/{bill}/edit", data=FORM)
    assert (await stored())["account_id"] == checking.id


async def test_archived_account_offered_only_where_used(client):
    old = await add("Old bank")
    await add("Checking")
    bill = await make_bill(get_database(), name="Water", account_id=old.id)
    await account_service.set_archived(get_database(), old.id, True)
    assert options((await client.get(f"/bills/{bill}/edit")).text) == {
        "— None —": False,
        "Checking": False,
        "Old bank (archived)": True,
    }
    assert "Old bank (archived)" not in options((await client.get("/bills/new")).text)


async def test_no_accounts_points_to_the_accounts_page(client):
    page = (await client.get("/bills/new")).text
    assert 'id="account_id"' not in page and "Add an account" in page


async def test_mismatch_shows_the_form_again_with_everything_typed(client):
    checking = await add()
    data = {**FORM, **AUTOPAY_CARD, "account_id": checking.id, "notes": "Keep me"}
    r = await client.post("/bills", data=data)
    assert r.status_code == 422
    assert "needs a credit card account" in r.text and "Keep me" in r.text
    assert options(r.text)["Checking"]
    assert await get_database().bills.count_documents({}) == 0

    bill = await make_bill(get_database(), name="Water")
    r = await client.post(f"/bills/{bill}/edit", data={**data, "name": "Renamed"})
    assert r.status_code == 422 and 'value="Renamed"' in r.text
    assert f'action="/bills/{bill}/edit"' in r.text
    assert (await stored())["autopay"] is False


async def test_unknown_account_is_refused(client):
    for account_id in ("nope", "f" * 24):
        r = await client.post("/bills", data={**FORM, "account_id": account_id})
        assert r.status_code == 422 and "no longer exists" in r.text


async def test_card_not_allowed_on_its_own_bill(client):
    db = get_database()
    bill = await make_bill(db, name="Visa bill", category="credit_card")
    visa = await add("Visa", "credit_card", card_bill_id=bill)
    data = {**FORM, "name": "Visa bill", "category": "credit_card", "account_id": visa.id}
    r = await client.post(f"/bills/{bill}/edit", data=data)
    assert r.status_code == 422 and "its own bill" in htmllib.unescape(r.text)
    r = await client.put(f"{API}/{bill}", json={"account_id": visa.id})
    assert r.status_code == 422


async def test_detail_shows_the_account(client):
    checking = await add()
    bill = await make_bill(get_database(), name="Water", account_id=checking.id)
    page = (await client.get(f"/bills/{bill}")).text
    assert "Usually paid from" in page and "Checking" in page
    assert (
        "Usually paid from"
        not in (await client.get(f"/bills/{await make_bill(get_database(), name='Gas')}")).text
    )


async def test_api_sets_keeps_and_clears(client):
    checking = await add()
    body = {"name": "Water", "amount": 45, "due_date": "2026-12-20T00:00:00"}
    r = await client.post(API, json={**body, "account_id": checking.id})
    assert (r.status_code, r.json()["account_id"]) == (201, checking.id)
    url = f"{API}/{r.json()['id']}"
    assert (await client.put(url, json={"amount": 50})).json()["account_id"] == checking.id
    assert (await client.put(url, json={"account_id": None})).json()["account_id"] is None


async def test_api_checks_the_bill_as_it_will_be(client):
    checking, visa = await add(), await add("Visa", "credit_card")
    db = get_database()
    on_card = await make_bill(db, name="A", autopay=True, autopay_method="card", account_id=visa.id)
    r = await client.put(f"{API}/{on_card}", json={"account_id": checking.id})
    assert r.status_code == 422
    r = await client.put(f"{API}/{on_card}", json={"autopay_method": "check"})
    assert r.status_code == 422
    both = {"account_id": checking.id, "autopay_method": "check"}
    assert (await client.put(f"{API}/{on_card}", json=both)).status_code == 200
    r = await client.post(
        API,
        json={"name": "B", "amount": 1, "due_date": "2026-12-20T00:00:00", "account_id": "f" * 24},
    )
    assert r.status_code == 404


async def test_turning_autopay_off_keeps_the_method(client):
    visa, checking = await add("Visa", "credit_card"), await add()
    bill = await make_bill(
        get_database(), name="Water", autopay=True, autopay_method="card", account_id=visa.id
    )
    assert (await client.put(f"{API}/{bill}", json={"autopay": False})).status_code == 200
    assert (await stored())["autopay_method"] == "card"
    r = await client.put(f"{API}/{bill}", json={"account_id": checking.id})
    assert r.status_code == 422  # the method counts without autopay too


async def test_form_saves_a_method_without_autopay(client):
    await client.post("/bills", data={**FORM, "autopay_method": "check"})
    bill = await stored()
    assert (bill["autopay"], bill["autopay_method"]) == (False, "check")
    page = htmllib.unescape((await client.get(f"/bills/{bill['_id']}")).text)
    assert re.search(r"Usual payment method</p>\s*<p[^>]*>\s*Check\s*<", page)
    edit = f"/bills/{bill['_id']}/edit"
    assert re.search(r'value="check"\s+selected', (await client.get(edit)).text)
    await client.post(edit, data=FORM)  # a form without the field
    assert (await stored())["autopay_method"] == "check"
    await client.post(edit, data={**FORM, "autopay_method": "debit_card"})
    assert (await stored())["autopay_method"] == "debit_card"
    await client.post(edit, data={**FORM, "autopay_method": ""})
    assert (await stored())["autopay_method"] is None


async def test_new_bill_checks_its_method_without_autopay(client):
    checking = await add()
    r = await client.post(
        "/bills", data={**FORM, "autopay_method": "card", "account_id": checking.id}
    )
    assert r.status_code == 422 and await get_database().bills.count_documents({}) == 0


async def test_error_on_a_form_without_the_method_keeps_it_selected(client):
    checking = await add()
    bill = await make_bill(get_database(), name="Water", autopay_method="card")
    r = await client.post(f"/bills/{bill}/edit", data={**FORM, "account_id": checking.id})
    assert r.status_code == 422 and re.search(r'value="card"\s+selected', r.text)


async def test_deleting_a_bill_unlinks_its_card(client):
    db = get_database()
    bill = await make_bill(db, name="Visa bill", category="credit_card")
    visa = await add("Visa", "credit_card", card_bill_id=bill)
    assert (await client.delete(f"{API}/{bill}")).status_code == 204
    account = await account_service.get_account(db, visa.id)
    assert account and account.card_bill_id is None


async def test_old_bills_have_no_account(client):
    bill = await make_bill(get_database(), name="Old", archived_at=datetime(2026, 1, 1))
    assert (await client.get(f"{API}/{bill}")).json()["account_id"] is None


async def test_error_keeps_a_changed_category(client):
    """Correcting the account after an error must still save the new category."""
    checking = await add()
    bill = await make_bill(get_database(), name="Water", category="rent")
    data = {**FORM, **AUTOPAY_CARD, "category_original": "rent", "account_id": checking.id}
    page = (await client.post(f"/bills/{bill}/edit", data=data)).text
    assert 'name="category_original" value="rent"' in page
    assert re.search(r'value="utilities"\s+selected', page)


async def test_blank_autopay_method_is_cleared_not_kept(client):
    visa = await add("Visa", "credit_card")
    bill = await make_bill(get_database(), name="Water", autopay=True, autopay_method="debit_card")
    data = {**FORM, "autopay": "on", "autopay_method": "", "account_id": visa.id}
    assert (await client.post(f"/bills/{bill}/edit", data=data)).status_code == 303
    saved = await stored()
    assert (saved["autopay"], saved["autopay_method"]) == (True, None)


async def test_error_on_an_old_form_keeps_the_account_selected(client):
    checking = await add()
    bill = await make_bill(get_database(), name="Water", account_id=checking.id)
    r = await client.post(f"/bills/{bill}/edit", data={**FORM, **AUTOPAY_CARD})
    assert r.status_code == 422 and options(r.text)["Checking"]


async def test_uppercase_ids_follow_the_same_rules(client):
    db = get_database()
    # An id with letters, so that upper case differs.
    bill = await make_bill(
        db, _id=ObjectId("aaaaaaaaaaaaaaaaaaaaaaaa"), name="Visa bill", category="credit_card"
    )
    visa = await add("Visa", "credit_card", card_bill_id=bill)
    r = await client.put(f"{API}/{bill.upper()}", json={"account_id": visa.id})
    assert r.status_code == 422
    await db.accounts.insert_one(
        {"_id": ObjectId("bbbbbbbbbbbbbbbbbbbbbbbb"), "name": "B", "type": "bank"}
        | {"created_at": datetime(2026, 1, 1)}
    )
    upper = "B" * 24
    body = {"bill_id": bill.upper(), "amount_paid": 1, "paid_date": "2026-12-02T00:00:00"}
    r = await client.post("/api/v1/payments", json={**body, "account_id": upper})
    assert (r.json()["bill_id"], r.json()["account_id"]) == (bill, upper.lower())
    form = {"bill_id": bill, "amount_paid": "2", "paid_date": "2026-12-02"}
    await client.post("/payments", data={**form, "payment_method": "check", "account_id": upper})
    assert await db.payments.count_documents({"account_id": upper.lower()}) == 2
    assert (await client.delete(f"/api/v1/accounts/{upper}")).status_code == 409
    assert (await client.delete(f"{API}/{bill.upper()}")).status_code == 409
    await client.post("/bills", data={**FORM, "account_id": upper})
    assert (await stored())["account_id"] == upper.lower()


async def test_notes_can_be_removed(client):
    bill = await make_bill(get_database(), name="Water", notes="Old note")
    edit = f"/bills/{bill}/edit"
    await client.post(edit, data=FORM)  # a form without the field
    assert (await stored())["notes"] == "Old note"
    await client.post(edit, data={**FORM, "notes": ""})
    assert (await stored())["notes"] is None
    await client.put(f"{API}/{bill}", json={"notes": "New note"})
    await client.put(f"{API}/{bill}", json={"amount": 50})
    assert (await stored())["notes"] == "New note"
    await client.put(f"{API}/{bill}", json={"notes": None})
    assert (await stored())["notes"] is None


async def test_error_keeps_removed_notes_removed(client):
    checking = await add()
    bill = await make_bill(get_database(), name="Water", notes="Old note")
    data = {**FORM, **AUTOPAY_CARD, "account_id": checking.id}
    r = await client.post(f"/bills/{bill}/edit", data={**data, "notes": ""})
    assert r.status_code == 422 and "Old note" not in r.text
    r = await client.post(f"/bills/{bill}/edit", data=data)
    assert r.status_code == 422 and "Old note" in r.text


async def test_too_long_notes_are_refused(client):
    bill = await make_bill(get_database(), name="Water", notes="Old note")
    r = await client.post(f"/bills/{bill}/edit", data={**FORM, "notes": "x" * 501})
    assert r.status_code == 422
    assert (await stored())["notes"] == "Old note"
