"""Setting one account on every payment a search finds."""

import html as htmllib
import re
from datetime import datetime
from typing import Any

from app.database import get_database
from app.models.account import Account, AccountCreate, AccountType
from app.services import account_service
from tests.report_fixtures import make_bill, make_payment

URL = "/payments/set-account"
DAY = datetime(2026, 3, 2)


async def add(name: str = "Ally", type: str = "bank", **fields: Any) -> Account:
    data = AccountCreate(name=name, type=AccountType(type), **fields)
    return await account_service.create_account(get_database(), data)


async def pay(bill: str, notes: str | None, method: str = "check", account: str | None = None):
    db = get_database()
    await make_payment(db, bill, DAY, 10, method)
    await db.payments.update_one(
        {"bill_id": bill, "notes": None, "account_id": {"$exists": False}},
        {"$set": {"notes": notes or "-", "account_id": account}},
    )


async def by_account() -> dict[str | None, int]:
    out: dict[str | None, int] = {}
    async for p in get_database().payments.find({}):
        out[p.get("account_id")] = out.get(p.get("account_id"), 0) + 1
    return out


def words(r) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", r.text)).split())


def fingerprint(r) -> str:
    found = re.search(r'name="fingerprint" value="(\w+)"', r.text)
    assert found, r.text
    return found.group(1)


async def apply(client, **params: str):
    shown = await client.get(URL, params=params)
    return await client.post(URL, data={**params, "fingerprint": fingerprint(shown)})


async def test_sets_every_page_of_results_and_nothing_else(client):
    ally = await add()
    db = get_database()
    bill = await make_bill(db, name="Water")
    for _ in range(60):
        await pay(bill, "via ally")
    await pay(bill, "via chase")
    before = {p["_id"]: p async for p in db.payments.find({})}
    bill_before = await db.bills.find_one({})

    shown = await client.get(URL, params={"q": "ally", "to": ally.id})
    assert shown.status_code == 200 and "60 payments will be set to Ally" in words(shown)
    assert await by_account() == {None: 61}  # looking changes nothing

    r = await apply(client, q="ally", to=ally.id)
    assert (r.status_code, r.headers["location"]) == (303, "/payments?q=ally")
    assert await by_account() == {ally.id: 60, None: 1}
    async for p in db.payments.find({}):
        old = before[p["_id"]]
        assert {**p, "account_id": None} == {**old, "account_id": None}
    assert await db.bills.find_one({}) == bill_before


async def test_skips_and_says_why(client):
    db = get_database()
    visa_bill = await make_bill(db, name="Visa bill", category="credit_card")
    water = await make_bill(db, name="Water")
    visa = await add("Visa", "credit_card", card_bill_id=visa_bill)
    other = await add("Other bank")
    await pay(water, None, "card")
    await pay(water, None, "check")
    await pay(water, None, "check")
    await pay(visa_bill, None, "card")
    await pay(water, None, "card", other.id)
    page = words(await client.get(URL, params={"to": visa.id}))
    assert "1 payment will be set to Visa" in page
    assert "2 skipped: the payment method doesn't go with this account" in page
    assert "1 skipped: a card can't pay its own bill" in page
    assert "1 skipped: already has an account" in page
    await apply(client, to=visa.id)
    assert (await by_account())[visa.id] == 1


async def test_replace_existing_accounts(client):
    ally, chase = await add(), await add("Chase")
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, None, account=ally.id)
    await pay(bill, None, account=chase.id)
    page = words(await client.get(URL, params={"to": chase.id, "replace": "on"}))
    assert "1 payment will be set to Chase" in page
    assert "1 skipped: already on this account" in page
    await apply(client, to=chase.id, replace="on")
    assert await by_account() == {chase.id: 2}


async def test_clear_accounts(client):
    ally = await add()
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, None, account=ally.id)
    shown = await client.get(URL, params={"account": ally.id, "to": "none"})
    assert "1 payment will be set to no account" in words(shown)
    r = await apply(client, account=ally.id, to="none")
    assert r.headers["location"] == f"/payments?account={ally.id}"
    assert await by_account() == {None: 1}


async def test_stale_confirmation_changes_nothing(client):
    ally = await add()
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, "ally")
    params = {"q": "ally", "to": ally.id}
    old = fingerprint(await client.get(URL, params=params))
    await pay(bill, "ally")
    r = await client.post(URL, data={**params, "fingerprint": old})
    assert r.status_code == 409 and "changed since" in words(r)
    assert "2 payments will be set to Ally" in words(r)
    assert await by_account() == {None: 2}
    r = await client.post(URL, data={**params, "fingerprint": fingerprint(r)})
    assert r.status_code == 303 and await by_account() == {ally.id: 2}


async def test_respects_bill_and_account_filters(client):
    ally = await add()
    db = get_database()
    water, gas = await make_bill(db, name="Water"), await make_bill(db, name="Gas")
    await pay(water, None)
    await pay(gas, None)
    shown = await client.get(URL, params={"bill_id": gas, "account": "none", "to": ally.id})
    assert "1 payment will be set" in words(shown)


async def test_nothing_to_change(client):
    ally = await add()
    r = await client.get(URL, params={"q": "zzz", "to": ally.id})
    assert "No payments to change" in words(r) and 'name="fingerprint"' not in r.text


async def test_unknown_account(client):
    for to in ("", "nope", "f" * 24):
        assert (await client.get(URL, params={"to": to})).status_code == 404
        r = await client.post(URL, data={"to": to, "fingerprint": "x"})
        assert r.status_code == 404


async def test_list_offers_it_for_the_current_results(client):
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, "ally")
    assert URL not in (await client.get("/payments")).text  # no accounts yet
    old = await add("Old bank")
    await account_service.set_archived(get_database(), old.id, True)
    page = (await client.get("/payments?q=ally&account=none")).text
    section = page[page.index(f'action="{URL}"') :]
    section = section[: section.index("</form>")]
    assert 'name="q" value="ally"' in section and 'name="account" value="none"' in section
    assert "Old bank (archived)" in section  # old payments often came from closed accounts
    assert URL not in (await client.get("/payments/table?q=zzz")).text


async def test_confirmation_shows_accounts_being_replaced(client):
    ally, chase = await add(), await add("Chase")
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, None, account=ally.id)
    await pay(bill, None)
    page = words(await client.get(URL, params={"to": chase.id, "replace": "on"}))
    assert "1 of them already has an account, which will be replaced" in page
    assert page.count("Now: Ally") == 1
    page = words(await client.get(URL, params={"to": chase.id}))
    assert "will be replaced" not in page
