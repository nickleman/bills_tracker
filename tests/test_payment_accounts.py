"""The account a payment was made from: the form, the list and the API."""

import html as htmllib
import json
import re
from datetime import datetime
from typing import Any

from app.database import get_database
from app.models.account import Account, AccountCreate, AccountType
from app.services import account_service
from tests.report_fixtures import make_bill, make_payment

API = "/api/v1/payments"
DAY = datetime(2026, 12, 2)


async def add(name: str = "Checking", type: str = "bank", **fields: Any) -> Account:
    data = AccountCreate(name=name, type=AccountType(type), **fields)
    return await account_service.create_account(get_database(), data)


async def pay(bill: str, account: Account | None, amount: float, method: str = "check") -> None:
    db = get_database()
    await make_payment(db, bill, DAY, amount, method)
    if account:
        await db.payments.update_one(
            {"bill_id": bill, "amount_paid": amount}, {"$set": {"account_id": account.id}}
        )


def form(bill: str, account: str, method: str = "check", **extra: str) -> dict[str, str]:
    return {
        "bill_id": bill,
        "amount_paid": "45.5",
        "paid_date": "2026-12-02",
        "payment_method": method,
        "account_id": account,
        **extra,
    }


def amounts(page: str) -> list[str]:
    return re.findall(r"text-green-700\">\$([\d.]+)</td>", page)


async def test_form_saves_the_account(client):
    checking = await add()
    bill = await make_bill(get_database(), name="Water")
    assert (await client.post("/payments", data=form(bill, checking.id))).status_code == 303
    assert (await client.post("/payments", data=form(bill, ""))).status_code == 303
    saved = (await client.get(API)).json()
    assert sorted(str(p["account_id"]) for p in saved) == sorted([checking.id, "None"])


async def test_mismatch_shows_the_form_again_and_saves_nothing(client):
    checking = await add()
    db = get_database()
    bill = await make_bill(db, name="Water")
    r = await client.post("/payments", data=form(bill, checking.id, "card", notes="Keep me"))
    page = htmllib.unescape(r.text)
    assert r.status_code == 422 and "needs a credit card account" in page
    assert "Keep me" in page and 'value="45.5"' in page and 'value="2026-12-02"' in page
    for value in (bill, checking.id, "card"):
        assert re.search(rf'<option value="{value}"[^>]*\sselected', page), value
    assert await db.payments.count_documents({}) == 0
    saved = await db.bills.find_one({"name": "Water"})
    assert saved and saved["status"] == "upcoming"


async def test_card_cannot_pay_its_own_bill(client):
    bill = await make_bill(get_database(), name="Visa bill", category="credit_card")
    visa = await add("Visa", "credit_card", card_bill_id=bill)
    r = await client.post("/payments", data=form(bill, visa.id, "card"))
    assert r.status_code == 422 and "its own bill" in htmllib.unescape(r.text)


async def test_form_carries_each_bills_defaults(client):
    checking, old = await add(), await add("Old bank")
    await add("Unused old bank")
    db = get_database()
    water = await make_bill(
        db, name="Water", account_id=checking.id, autopay=True, autopay_method="paypal_venmo"
    )
    gas = await make_bill(db, name="Gas", account_id=old.id, autopay_method="check")
    cash = await make_bill(db, name="Cleaner", autopay_method="cash")
    await make_bill(db, name="Plain")
    for account in await account_service.list_accounts(db):
        if "ld bank" in account.name:
            await account_service.set_archived(db, account.id, True)
    page = (await client.get(f"/payments/new?bill_id={water}")).text
    found = re.search(r'<script type="application/json" id="bill-defaults">(.*?)</script>', page)
    assert found
    assert json.loads(found.group(1)) == {
        water: {"account": checking.id, "method": "paypal_venmo"},
        gas: {"account": old.id, "method": "check"},
        cash: {"account": "", "method": "cash"},
    }
    assert "payment-form.js" in page
    assert "Old bank (archived)" in page and "Unused old bank" not in page


async def test_form_without_accounts(client):
    await make_bill(get_database(), name="Water")
    page = (await client.get("/payments/new")).text
    assert 'id="account_id"' not in page and "Add an account" in page


async def _three_payments() -> tuple[Account, Account]:
    checking, savings = await add(), await add("Savings")
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, checking, 1)
    await pay(bill, savings, 2)
    await pay(bill, None, 3)
    return checking, savings


async def test_list_shows_and_searches_the_account_name(client):
    await _three_payments()
    page = (await client.get("/payments")).text
    assert "Checking" in page and "Savings" in page
    assert amounts((await client.get("/payments/table?q=savi water")).text) == ["2.00"]


async def test_filter_by_account_or_none(client):
    checking, _ = await _three_payments()
    for value, expected in ((checking.id, ["1.00"]), ("none", ["3.00"])):
        r = await client.get(f"/payments/table?account={value}")
        assert amounts(r.text) == expected
        assert f"account={value}" in r.headers["HX-Replace-Url"]
        page = (await client.get(f"/payments?account={value}")).text
        assert re.search(rf'<option value="{value}"\s+selected', page)
    assert len(amounts((await client.get("/payments/table?account=")).text)) == 3
    assert amounts((await client.get(f"/payments/table?account={'f' * 24}")).text) == []


async def test_filter_survives_paging_and_deleting(client):
    checking = await add()
    db = get_database()
    bill = await make_bill(db, name="Water")
    for n in range(51):
        await pay(bill, checking, n + 1)
    page = (await client.get(f"/payments?account={checking.id}")).text
    assert re.search(rf'href="/payments\?account={checking.id}&amp;page=2"', page)
    delete = re.search(r'action="(/payments/\w+/delete\?account=\w+)"', page)
    assert delete
    r = await client.post(delete.group(1))
    assert r.headers["location"] == f"/payments?account={checking.id}"


async def test_empty_filter_result_says_so(client):
    checking = await add()
    await pay(await make_bill(get_database(), name="Water"), None, 3)
    page = (await client.get(f"/payments?account={checking.id}")).text
    assert "No payments match" in page and "Record your first payment" not in page


async def test_api(client):
    checking, visa = await add(), await add("Visa", "credit_card")
    bill = await make_bill(get_database(), name="Water")
    body = {"bill_id": bill, "amount_paid": 5, "paid_date": "2026-12-02T00:00:00"}
    r = await client.post(API, json={**body, "account_id": checking.id})
    assert (r.status_code, r.json()["account_id"]) == (201, checking.id)
    assert r.json()["account_name"] == "Checking"
    await client.post(API, json=body)
    assert len((await client.get(API)).json()) == 2
    assert len((await client.get(f"{API}?account_id={checking.id}")).json()) == 1
    assert len((await client.get(f"{API}?account_id=none")).json()) == 1
    bad = {**body, "account_id": visa.id, "payment_method": "check"}
    assert (await client.post(API, json=bad)).status_code == 422
    assert (await client.post(API, json={**body, "account_id": "f" * 24})).status_code == 404


async def test_archived_account_can_still_take_old_payments(client):
    old = await add("Old bank")
    await account_service.set_archived(get_database(), old.id, True)
    bill = await make_bill(get_database(), name="Water")
    assert (await client.post("/payments", data=form(bill, old.id))).status_code == 303
