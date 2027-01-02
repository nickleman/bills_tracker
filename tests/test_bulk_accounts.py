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


REVIEW = f"{URL}/review"


async def ids(**query: Any) -> list[str]:
    return [str(p["_id"]) async for p in get_database().payments.find(query)]


async def test_selected_payments_only(client):
    ally = await add()
    bill = await make_bill(get_database(), name="Water")
    for _ in range(60):
        await pay(bill, "ally")
    picked = (await ids())[:2] + (await ids())[-1:]  # on both pages of the list
    data = {"q": "ally", "sort": "amount", "dir": "asc", "page": "2", "to": ally.id}
    data["ids"] = ",".join(picked)
    shown = await client.post(REVIEW, data=data)
    assert shown.status_code == 200
    assert "3 payments will be set to Ally, from the 3 you selected" in words(shown)
    assert await by_account() == {None: 60}
    r = await client.post(URL, data={**data, "fingerprint": fingerprint(shown)})
    assert r.headers["location"] == "/payments?q=ally&sort=amount&dir=asc&page=2"
    assert sorted(await ids(account_id=ally.id)) == sorted(picked)


async def test_empty_or_bad_selection_never_means_everything(client):
    ally = await add()
    await pay(await make_bill(get_database(), name="Water"), None)
    for value in ({}, {"ids": ""}, {"ids": ","}, {"ids": "nope"}):
        r = await client.post(REVIEW, data={"to": ally.id, **value})
        assert r.status_code == 200 and "No payments to change" in words(r)
        assert 'name="fingerprint"' not in r.text
        r = await client.post(URL, data={"to": ally.id, **value, "fingerprint": "x"})
        assert r.status_code == 409
    assert await by_account() == {None: 1}


async def test_selection_skips_and_reports(client):
    ally, chase = await add(), await add("Chase")
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, None)
    await pay(bill, None, account=chase.id)
    picked = [*await ids(), "f" * 24]
    data = {"ids": ",".join(picked), "account": "none", "to": ally.id}
    page = words(await client.post(REVIEW, data=data))
    assert "1 payment will be set to Ally, from the 3 you selected" in page
    assert "1 skipped: already has an account" in page
    assert "1 skipped: no longer exists" in page


async def test_selection_deleted_while_reviewing(client):
    ally = await add()
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, None)
    await pay(bill, None)
    picked = await ids()
    data = {"ids": ",".join(picked), "to": ally.id}
    shown = await client.post(REVIEW, data=data)
    await client.delete(f"/api/v1/payments/{picked[0]}")
    r = await client.post(URL, data={**data, "fingerprint": fingerprint(shown)})
    assert r.status_code == 409 and f'name="ids" value="{data["ids"]}"' in r.text
    assert await by_account() == {None: 1}


async def test_all_results_keep_the_place_in_the_list(client):
    ally = await add()
    await pay(await make_bill(get_database(), name="Water"), None)
    r = await apply(client, sort="bill", dir="asc", to=ally.id)
    assert r.headers["location"] == "/payments?sort=bill&dir=asc"


async def test_list_has_checkboxes_only_with_accounts(client):
    bill = await make_bill(get_database(), name="Water")
    await pay(bill, "ally")
    assert "data-select" not in (await client.get("/payments")).text
    await add()
    page = (await client.get("/payments?q=ally")).text
    (payment,) = await ids()
    boxes = re.findall(r"<input[^>]*data-select[^>]*>", page)
    assert len(boxes) == 2 and all("disabled" in b for b in boxes)
    assert f'data-select="{payment}"' in page and 'data-filter="?q=ally"' in page
    assert "payment-select.js" in page
    table = (await client.get("/payments/table?q=ally&sort=bill&dir=asc")).text
    assert 'data-filter="?q=ally"' in table  # sorting keeps the selection
