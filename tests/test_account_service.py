"""Accounts: the list itself, and which bills and methods each account can be used with."""

from datetime import datetime
from typing import Any

import pytest

from app.database import get_database
from app.models.account import Account, AccountCreate, AccountType, AccountUpdate
from app.models.payment import PaymentMethod
from app.services import account_service
from app.services.account_service import AccountError, check_use
from tests.report_fixtures import make_bill, make_payment

DAY = datetime(2026, 12, 2)
CARD_METHODS = {PaymentMethod.card, PaymentMethod.paypal_venmo, PaymentMethod.other}


async def add(name: str = "Checking", type: str = "bank", **fields: Any) -> Account:
    data = AccountCreate(name=name, type=AccountType(type), **fields)
    return await account_service.create_account(get_database(), data)


async def pay(bill_id: str, account_id: str, method: str) -> None:
    db = get_database()
    await make_payment(db, bill_id, DAY, 50, method)
    await db.payments.update_many({"bill_id": bill_id}, {"$set": {"account_id": account_id}})


async def fails(code: str, call: Any) -> AccountError:
    with pytest.raises(AccountError) as err:
        await call
    assert err.value.code == code
    return err.value


@pytest.mark.parametrize("method", list(PaymentMethod))
async def test_methods_by_account_type(client, method):
    bank, card, other = await add(), await add("Visa", "credit_card"), await add("Wallet", "other")
    assert check_use(card, method, None) == (None if method in CARD_METHODS else "card_method")
    expected = "needs_card" if method == PaymentMethod.card else None
    assert check_use(bank, method, None) == check_use(other, method, None) == expected
    assert check_use(None, method, "b1") is None


async def test_method_is_optional(client):
    assert check_use(await add("Visa", "credit_card"), None, "b1") is None


async def test_card_cannot_pay_its_own_bill(client):
    bill = await make_bill(get_database(), name="Visa bill", category="credit_card")
    card = await add("Visa", "credit_card", card_bill_id=bill)
    assert check_use(card, PaymentMethod.card, bill) == "own_bill"
    assert check_use(card, PaymentMethod.card, "another") is None


async def test_create_trims_and_lists_by_name(client):
    await add("  savings ", notes="  ")
    await add("Checking")
    accounts = await account_service.list_accounts(get_database())
    assert [(a.name, a.notes) for a in accounts] == [("Checking", None), ("savings", None)]


@pytest.mark.parametrize("name", ["", "   ", "x" * 41])
async def test_bad_names(client, name):
    await fails("invalid", add(name))


async def test_names_unique_ignoring_capitals(client):
    first, second = await add("Checking"), await add("Savings")
    await fails("duplicate", add(" CHECKING "))
    db = get_database()
    await fails(
        "duplicate", account_service.update_account(db, second.id, AccountUpdate(name="checking"))
    )
    renamed = await account_service.update_account(db, first.id, AccountUpdate(name="CHECKING"))
    assert renamed.name == "CHECKING"


async def test_card_bill_must_be_a_credit_card_bill(client):
    db = get_database()
    water = await make_bill(db, name="Water", category="utilities")
    await fails("bad_bill", add("Visa", "credit_card", card_bill_id=water))
    await fails("bad_bill", add("Visa", "credit_card", card_bill_id="f" * 24))


async def test_two_cards_can_share_a_bill(client):
    bill = await make_bill(get_database(), name="Visa bill", category="credit_card")
    one = await add("Visa 1", "credit_card", card_bill_id=bill)
    two = await add("Visa 2", "credit_card", card_bill_id=bill)
    assert one.card_bill_id == two.card_bill_id == bill


async def test_only_cards_keep_a_card_bill(client):
    db = get_database()
    bill = await make_bill(db, name="Visa bill", category="credit_card")
    assert (await add("Checking", card_bill_id=bill)).card_bill_id is None
    card = await add("Visa", "credit_card", card_bill_id=bill)
    changed = await account_service.update_account(
        db, card.id, AccountUpdate(type=AccountType.other)
    )
    assert changed.card_bill_id is None


async def test_moved_card_bill_keeps_its_link(client):
    db = get_database()
    bill = await make_bill(db, name="Visa bill", category="credit_card")
    card = await add("Visa", "credit_card", card_bill_id=bill)
    await db.bills.update_one({"name": "Visa bill"}, {"$set": {"category": "other"}})
    update = AccountUpdate(name="Visa card", card_bill_id=bill)
    assert (await account_service.update_account(db, card.id, update)).card_bill_id == bill


async def test_update_changes_only_what_was_sent(client):
    db = get_database()
    bill = await make_bill(db, name="Visa bill", category="credit_card")
    card = await add("Visa", "credit_card", card_bill_id=bill, notes="Blue one")
    same = await account_service.update_account(db, card.id, AccountUpdate(name="Visa 2"))
    assert (same.notes, same.card_bill_id) == ("Blue one", bill)
    cleared = await account_service.update_account(
        db, card.id, AccountUpdate(notes=None, card_bill_id=None)
    )
    assert (cleared.name, cleared.notes, cleared.card_bill_id) == ("Visa 2", None, None)
    assert await account_service.get_account(db, card.id) == cleared


async def test_type_change_refused_when_it_breaks_payments_or_bills(client):
    db = get_database()
    water = await make_bill(db, name="Water", category="utilities")
    checking = await add()
    await pay(water, checking.id, "check")
    to_card = AccountUpdate(type=AccountType.credit_card)
    err = await fails("conflict", account_service.update_account(db, checking.id, to_card))
    assert err.count == 1
    visa = await add("Visa", "credit_card")
    await make_bill(db, autopay=True, autopay_method="card", account_id=visa.id)
    to_bank = AccountUpdate(type=AccountType.bank)
    await fails("conflict", account_service.update_account(db, visa.id, to_bank))
    assert (await account_service.update_account(db, checking.id, AccountUpdate(name="Main"))).name


async def test_card_bill_refused_when_the_card_already_paid_it(client):
    db = get_database()
    bill = await make_bill(db, name="Visa bill", category="credit_card")
    visa = await add("Visa", "credit_card")
    await pay(bill, visa.id, "card")
    link = AccountUpdate(card_bill_id=bill)
    await fails("conflict", account_service.update_account(db, visa.id, link))


async def test_archive_and_unarchive(client):
    db = get_database()
    account = await add()
    archived = await account_service.set_archived(db, account.id, True)
    assert archived.archived_at is not None
    again = await account_service.set_archived(db, account.id, True)
    assert again.archived_at == archived.archived_at
    assert await account_service.list_accounts(db, archived=False) == []
    assert [a.id for a in await account_service.list_accounts(db, archived=True)] == [account.id]
    assert (await account_service.set_archived(db, account.id, False)).archived_at is None


async def test_delete_only_when_unused(client):
    db = get_database()
    water = await make_bill(db, name="Water", archived_at=DAY)
    paid, usual, unused = await add("Paid"), await add("Usual"), await add("Unused")
    await pay(water, paid.id, "check")
    await db.bills.update_one({"name": "Water"}, {"$set": {"account_id": usual.id}})
    await fails("in_use", account_service.delete_account(db, paid.id))
    await fails("in_use", account_service.delete_account(db, usual.id))
    await account_service.delete_account(db, unused.id)
    assert await account_service.get_account(db, unused.id) is None


@pytest.mark.parametrize("account_id", ["nope", "f" * 24])
async def test_unknown_account(client, account_id):
    db = get_database()
    assert await account_service.get_account(db, account_id) is None
    await fails("not_found", account_service.update_account(db, account_id, AccountUpdate()))
    await fails("not_found", account_service.set_archived(db, account_id, True))
    await fails("not_found", account_service.delete_account(db, account_id))
    await fails("not_found", account_service.require_usable(db, account_id, None, None))


async def test_require_usable(client):
    db = get_database()
    bank = await add()
    await account_service.require_usable(db, None, PaymentMethod.card, None)
    await account_service.require_usable(db, bank.id, PaymentMethod.check, None)
    await fails("needs_card", account_service.require_usable(db, bank.id, PaymentMethod.card, None))


async def test_usage(client):
    db = get_database()
    account = await add()
    await make_bill(db, name="Water", account_id=account.id)
    old = await make_bill(db, name="Old", account_id=account.id, archived_at=DAY)
    await pay(old, account.id, "check")
    await make_bill(db, name="No account")
    usage = (await account_service.usage(db))[account.id]
    assert (usage.active_bills, usage.in_use, usage.last_paid) == (1, True, DAY.date())
