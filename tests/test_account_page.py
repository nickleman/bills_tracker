"""One account's page: the bills to update if it changes, and what leaves it each month."""

import html as htmllib
import re
from datetime import date, datetime
from typing import Any

import pytest

from app.database import get_database
from app.models.account import Account, AccountCreate, AccountType
from app.services import account_service
from app.services.account_report_service import AccountReport, get_account_report
from tests.report_fixtures import fixed_today, make_bill, make_payment  # noqa: F401

T = date(2026, 12, 4)
MONTHLY = {"recurring": True, "frequency": "monthly"}


async def add(name: str = "Checking", type: str = "bank", **fields: Any) -> Account:
    data = AccountCreate(name=name, type=AccountType(type), **fields)
    return await account_service.create_account(get_database(), data)


async def pay(bill: str, account: Account | None, day: datetime, amount: float, method="check"):
    db = get_database()
    await make_payment(db, bill, day, amount, method)
    await db.payments.update_one(
        {"bill_id": bill, "paid_date": day},
        {"$set": {"account_id": account.id if account else None}},
    )


async def report(account: Account) -> AccountReport:
    return await get_account_report(get_database(), account, T)


async def test_bills_to_update_autopay_first_then_by_due_date(client):
    checking, db = await add(), get_database()
    for name, day, auto in (("A", 5, False), ("B", 20, True), ("C", 9, True), ("D", 2, False)):
        await make_bill(
            db, name=name, account_id=checking.id, autopay=auto, due_date=datetime(2026, 12, day)
        )
    await make_bill(db, name="Old", account_id=checking.id, archived_at=datetime(2026, 1, 1))
    await make_bill(db, name="Elsewhere")
    assert [b.name for b in (await report(checking)).update] == ["C", "B", "D", "A"]


async def test_paid_before_lists_bills_with_another_or_no_usual_account(client):
    checking, savings, db = await add(), await add("Savings"), get_database()
    tax = await make_bill(db, name="Car tax", status="paid")
    gas = await make_bill(db, name="Gas", account_id=savings.id)
    usual = await make_bill(db, name="Usual", account_id=checking.id)
    old = await make_bill(db, name="Old", archived_at=datetime(2026, 1, 1))
    await pay(tax, checking, datetime(2019, 3, 3), 210)  # long ago still counts
    await pay(tax, checking, datetime(2018, 3, 3), 190)
    await pay(gas, checking, datetime(2026, 5, 1), 30)
    await pay(gas, savings, datetime(2026, 6, 1), 31)
    for bill in (usual, old):
        await pay(bill, checking, datetime(2026, 5, 2), 5)
    before = (await report(checking)).before
    assert [(b.bill.name, b.amount, b.day) for b in before] == [
        ("Gas", 30, date(2026, 5, 1)),
        ("Car tax", 210, date(2019, 3, 3)),
    ]
    assert before[0].usual_account == "Savings" and before[1].usual_account is None


async def test_months_count_the_full_amount_including_card_bills(client):
    checking, db = await add(), get_database()
    visa_bill = await make_bill(db, name="Visa bill", category="credit_card", status="paid")
    water = await make_bill(db, name="Water", category="utilities", status="paid")
    visa = await add("Visa", "credit_card", card_bill_id=visa_bill)
    await pay(water, visa, datetime(2026, 11, 1), 120, "card")
    await pay(visa_bill, checking, datetime(2026, 11, 20), 500, "bank_transfer")
    await pay(visa_bill, checking, datetime(2026, 12, 2), 300, "bank_transfer")
    bank = await report(checking)
    assert len(bank.months) == 16
    assert (bank.months[0].label, bank.months[-1].label) == ("Dec 2025", "Mar 2027")
    assert [m.paid for m in bank.months[11:13]] == [500, 300]
    assert bank.months[12].is_current and bank.months[13].is_future
    assert (bank.average, bank.highest, bank.next_projected) == (500, 500, 0)
    assert (await report(visa)).average == 120


async def test_average_covers_12_complete_months_at_most(client):
    checking, db = await add(), get_database()
    bill = await make_bill(db, name="Rent", status="paid")
    await pay(bill, checking, datetime(2025, 11, 1), 9999)  # too long ago
    for month in (1, 2, 3):
        await pay(bill, checking, datetime(2026, month, 1), 400)
    r = await report(checking)
    assert (r.average, r.highest) == (100, 400)


async def test_average_starts_at_the_first_payment(client):
    checking, db = await add(), get_database()
    bill = await make_bill(db, name="Rent", status="paid")
    await pay(bill, checking, datetime(2026, 10, 1), 400)
    assert (await report(checking)).average == 200


async def test_projection_follows_the_usual_account_then_the_latest_payment(client):
    checking, savings, db = await add(), await add("Savings"), get_database()
    due = {"due_date": datetime(2027, 1, 10), **MONTHLY}
    await make_bill(db, name="Usual", amount=100.0, account_id=checking.id, **due)
    latest = await make_bill(db, name="Latest", amount=20.0, **due)
    await pay(latest, savings, datetime(2026, 10, 1), 20)
    await pay(latest, checking, datetime(2026, 11, 1), 20)
    moved = await make_bill(db, name="Moved", amount=3.0, account_id=savings.id, **due)
    await pay(moved, checking, datetime(2026, 11, 2), 3)
    await make_bill(db, name="Unknown", amount=7.0, **due)
    assert (await report(checking)).next_projected == 120
    assert (await report(savings)).next_projected == 3


async def test_unused_account(client, fixed_today):  # noqa: F811
    checking = await add()
    r = await report(checking)
    assert (r.average, r.highest, r.next_projected, r.update, r.before) == (0, 0, 0, [], [])
    page = await client.get(f"/accounts/{checking.id}")
    assert page.status_code == 200 and "No bills use this account" in page.text
    assert "<canvas" not in page.text


async def test_page(client, fixed_today):  # noqa: F811
    checking, db = await add(notes="Joint one"), get_database()
    water = await make_bill(
        db, name="Water", account_id=checking.id, autopay=True, autopay_method="paypal_venmo"
    )
    gas = await make_bill(db, name="Gas", status="paid")
    await pay(gas, checking, datetime(2026, 11, 3), 210)
    page = htmllib.unescape((await client.get(f"/accounts/{checking.id}")).text)
    for needle in ("Update these if it changes", "Paid from here before", "Joint one", "$210.00"):
        assert needle in page
    assert f'href="/bills/{water}"' in page and "PayPal/Venmo" in page
    assert f'action="/accounts/{checking.id}/bills/{gas}"' in page
    assert "chart.umd.min.js" in page and "reports.js" in page
    assert 'data-chart="monthly-total"' in page and "Out per month" in page
    assert f'href="/accounts/{checking.id}"' in (await client.get("/accounts")).text
    bill_page = (await client.get(f"/bills/{water}")).text
    assert f'href="/accounts/{checking.id}"' in bill_page


async def test_card_page_shows_its_bill_and_who_pays_it(client, fixed_today):  # noqa: F811
    checking, db = await add(), get_database()
    bill = await make_bill(db, name="Visa bill", category="credit_card", account_id=checking.id)
    visa = await add("Visa", "credit_card", card_bill_id=bill)
    await pay(await make_bill(db, name="Gas"), visa, datetime(2026, 11, 3), 9, "card")
    page = (await client.get(f"/accounts/{visa.id}")).text
    assert f'href="/bills/{bill}"' in page and f'href="/accounts/{checking.id}"' in page
    assert "Charged per month" in page
    unlinked = await add("Store card", "credit_card")
    assert "No bill linked" in (await client.get(f"/accounts/{unlinked.id}")).text


async def test_archived_account_page_still_lists_its_bills(client):
    checking, db = await add(), get_database()
    await make_bill(db, name="Water", account_id=checking.id)
    await account_service.set_archived(db, checking.id, True)
    page = htmllib.unescape((await client.get(f"/accounts/{checking.id}")).text)
    assert "Water" in page and "1 active bill still uses it" in page


async def test_set_as_usual_account(client):
    checking, db = await add(), get_database()
    bill = await make_bill(db, name="Gas")
    r = await client.post(f"/accounts/{checking.id}/bills/{bill}")
    assert (r.status_code, r.headers["location"]) == (303, f"/accounts/{checking.id}")
    saved = await db.bills.find_one({"name": "Gas"})
    assert saved and saved["account_id"] == checking.id


async def test_set_as_usual_sets_the_method_shown(client, fixed_today):  # noqa: F811
    checking, savings, db = await add(), await add("Savings"), get_database()
    gas = await make_bill(db, name="Gas", account_id=savings.id, autopay_method="cash")
    await pay(gas, checking, datetime(2026, 5, 1), 30, "check")
    await pay(gas, checking, datetime(2026, 4, 1), 30, "debit_card")
    await pay(gas, savings, datetime(2026, 6, 1), 31, "bank_transfer")
    page = htmllib.unescape((await client.get(f"/accounts/{checking.id}")).text)
    section = page[page.index("Paid from here before") :]
    section = section[: section.index("</section>")]
    assert "Usually paid from Savings · Cash" in section and "Check" in section
    found = re.search(r'name="method" value="(\w+)"', section)
    assert found and found.group(1) == "check"
    await client.post(f"/accounts/{checking.id}/bills/{gas}", data={"method": "check"})
    saved = await db.bills.find_one({"name": "Gas"})
    assert saved and (saved["account_id"], saved["autopay_method"]) == (checking.id, "check")
    page = htmllib.unescape((await client.get(f"/accounts/{checking.id}")).text)
    assert re.search(r"<span[^>]*>Check</span>", page)  # listed without autopay


async def test_set_as_usual_explains_a_refusal(client):
    checking, db = await add(), get_database()
    bill = await make_bill(db, name="Gas", autopay=True, autopay_method="card")
    r = await client.post(f"/accounts/{checking.id}/bills/{bill}")
    assert r.status_code == 303
    page = (await client.get(r.headers["location"])).text
    assert "needs a credit card account" in page
    saved = await db.bills.find_one({"name": "Gas"})
    assert saved and saved.get("account_id") is None
    assert "<script>x" not in (await client.get(f"/accounts/{checking.id}?error=<script>x")).text


@pytest.mark.parametrize("path", ["/accounts/{m}", "/accounts/nope"])
async def test_unknown_account_page(client, path):
    assert (await client.get(path.format(m="f" * 24))).status_code == 404


async def test_set_as_usual_unknown(client):
    checking = await add()
    bill = await make_bill(get_database(), name="Gas")
    assert (await client.post(f"/accounts/{'f' * 24}/bills/{bill}")).status_code == 404
    assert (await client.post(f"/accounts/{checking.id}/bills/{'f' * 24}")).status_code == 404


async def test_account_named_script_is_escaped(client, fixed_today):  # noqa: F811
    nasty = await add("</script><b>x")
    bill = await make_bill(get_database(), name="Gas", account_id=nasty.id)
    await pay(bill, nasty, datetime(2026, 11, 3), 1)
    page = (await client.get(f"/accounts/{nasty.id}")).text
    assert "</script><b>" not in page
    assert re.search(r'id="report-monthly">\{', page)
