"""One account's page: the bills that use it and what is paid from it each month."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from dateutil.relativedelta import relativedelta
from pymongo.asynchronous.database import AsyncDatabase

from app.models.account import Account
from app.models.bill import Bill
from app.models.payment import PaymentMethod
from app.services.account_service import list_accounts
from app.services.bill_service import ACTIVE
from app.services.category_service import category_names
from app.services.report_service import month_start, projected_payments

MONTHS_BACK = 12
MONTHS_AHEAD = 3


@dataclass(frozen=True)
class AccountMonth:
    label: str
    paid: float
    projected: float
    is_current: bool
    is_future: bool


@dataclass(frozen=True)
class PaidBefore:
    """A bill paid from the account that now has another usual account, or none."""

    bill: Bill
    amount: float
    day: date
    method: PaymentMethod
    usual_account: str | None


@dataclass(frozen=True)
class AccountReport:
    update: list[Bill]
    before: list[PaidBefore]
    months: list[AccountMonth]
    average: float
    highest: float
    next_projected: float


async def get_account_report(db: AsyncDatabase, account: Account, today: date) -> AccountReport:
    """Amounts are everything paid from the account, card bills included: unlike
    the reports, this is about the account, not about where the money was spent."""
    bills = {str(doc["_id"]): Bill(**doc) async for doc in db.bills.find(ACTIVE)}
    names = {a.id: a.name for a in await list_accounts(db)}
    cur = month_start(today)
    paid: dict[date, float] = defaultdict(float)
    latest_account: dict[str, str | None] = {}
    before: dict[str, PaidBefore] = {}
    first: date | None = None
    async for p in db.payments.find({}, sort=[("paid_date", -1)]):
        bill_id, day = str(p["bill_id"]), p["paid_date"].date()
        latest_account.setdefault(bill_id, p.get("account_id"))
        if p.get("account_id") != account.id:
            continue
        first = day
        paid[month_start(day)] += p["amount_paid"]
        bill = bills.get(bill_id)
        if bill and bill.account_id != account.id and bill_id not in before:
            usual = names.get(bill.account_id) if bill.account_id else None
            before[bill_id] = PaidBefore(
                bill, p["amount_paid"], day, PaymentMethod(p["payment_method"]), usual
            )

    projected: dict[date, float] = defaultdict(float)
    for e in await projected_payments(db, await category_names(db), today):
        if (bills[e.bill_id].account_id or latest_account.get(e.bill_id)) == account.id:
            projected[month_start(e.day)] += e.amount

    def month(offset: int) -> date:
        return cur + relativedelta(months=offset)

    # Averaged over complete months, from the first payment if that is more recent.
    complete = [
        month(i) for i in range(-MONTHS_BACK, 0) if first and month(i) >= month_start(first)
    ]
    return AccountReport(
        update=sorted(
            (b for b in bills.values() if b.account_id == account.id),
            key=lambda b: (not b.autopay, b.due_date, b.name.casefold()),
        ),
        before=list(before.values()),
        months=[
            AccountMonth(
                label=f"{month(i):%b %Y}",
                paid=round(paid[month(i)], 2) if i <= 0 else 0,
                projected=round(projected[month(i)], 2),
                is_current=i == 0,
                is_future=i > 0,
            )
            for i in range(-MONTHS_BACK, MONTHS_AHEAD + 1)
        ],
        average=round(sum(paid[m] for m in complete) / len(complete), 2) if complete else 0,
        highest=round(max(paid[month(i)] for i in range(-MONTHS_BACK, 1)), 2),
        next_projected=round(projected[month(1)], 2),
    )
