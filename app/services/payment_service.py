import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.models.account import Account
from app.models.bill import BillFrequency, SortDir
from app.models.payment import Payment, PaymentCreate, PaymentSortKey
from app.services.account_service import (
    AccountError,
    check_use,
    get_account,
    list_accounts,
    require_usable,
)

PAGE_SIZE = 50
NO_ACCOUNT = "none"


async def get_all_payments(
    db: AsyncDatabase, bill_id: str | None = None, account: str | None = None
) -> list[Payment]:
    """Payments, newest first. `account` is an account's id, or NO_ACCOUNT."""
    query: dict = {}
    if account:
        query["account_id"] = None if account == NO_ACCOUNT else account
    if bill_id and ObjectId.is_valid(bill_id):
        query["bill_id"] = bill_id
    names = {str(b["_id"]): b["name"] async for b in db.bills.find({}, {"name": 1})}
    accounts = {a.id: a.name for a in await list_accounts(db)}
    payments = []
    async for doc in db.payments.find(query).sort("paid_date", -1):
        doc["bill_name"] = names.get(str(doc["bill_id"]), "Unknown")
        doc["account_name"] = accounts.get(doc.get("account_id"))
        payments.append(Payment(**doc))
    return payments


def _search_text(p: Payment) -> str:
    """Everything the row displays, plus the amount without separators."""
    return " ".join(
        (
            p.bill_name or "",
            p.payment_method.label,
            p.account_name or "",
            p.notes or "",
            p.paid_date.strftime("%b %d, %Y"),
            f"${p.amount_paid:,.2f}",
            f"{p.amount_paid:.2f}",
        )
    ).casefold()


def sort_and_filter(
    payments: list[Payment],
    q: str | None = None,
    sort: PaymentSortKey = PaymentSortKey.date,
    dir: SortDir = SortDir.desc,
) -> list[Payment]:
    """Keep payments matching every word of q, then sort. Ties break newest first, then by name."""
    words = (q or "").casefold().split()
    if words:
        payments = [p for p in payments if all(w in _search_text(p) for w in words)]

    def primary(p: Payment) -> Any:
        match sort:
            case PaymentSortKey.bill:
                return (p.bill_name or "").casefold()
            case PaymentSortKey.amount:
                return p.amount_paid
            case PaymentSortKey.method:
                return p.payment_method.label.casefold()
            case _:
                return p.paid_date

    # Stable passes, least significant first; the id keeps page boundaries deterministic.
    ordered = sorted(payments, key=lambda p: ((p.bill_name or "").casefold(), p.id))
    ordered.sort(key=lambda p: p.paid_date, reverse=True)
    return sorted(ordered, key=primary, reverse=dir == SortDir.desc)


@dataclass(frozen=True)
class YearTotal:
    year: int
    count: int
    total: float


async def totals_by_year(db: AsyncDatabase, bill_id: str) -> list[YearTotal]:
    """What was paid on a bill in each calendar year that has payments, newest first."""
    amounts: defaultdict[int, list[float]] = defaultdict(list)
    async for doc in db.payments.find({"bill_id": bill_id}):
        amounts[doc["paid_date"].year].append(doc["amount_paid"])
    return [
        YearTotal(year=year, count=len(paid), total=round(sum(paid), 2))
        for year, paid in sorted(amounts.items(), reverse=True)
    ]


@dataclass(frozen=True)
class PaymentPage:
    items: list[Payment]
    page: int
    pages: int
    total: int
    first: int
    last: int


def paginate(payments: list[Payment], page: int, size: int = PAGE_SIZE) -> PaymentPage:
    """Slice out one page, clamping the page number to the pages that exist."""
    total = len(payments)
    pages = max(1, -(-total // size))
    page = min(max(page, 1), pages)
    start = (page - 1) * size
    items = payments[start : start + size]
    return PaymentPage(
        items=items,
        page=page,
        pages=pages,
        total=total,
        first=start + 1 if items else 0,
        last=start + len(items),
    )


def page_links(page: int, pages: int) -> list[int | None]:
    """Page numbers to link: first, last and the current page's neighbours. None marks a gap."""
    shown = sorted({1, pages, *range(max(1, page - 1), min(pages, page + 1) + 1)})
    links: list[int | None] = []
    previous = 0
    for n in shown:
        if n - previous == 2:
            links.append(n - 1)
        elif n - previous > 2:
            links.append(None)
        links.append(n)
        previous = n
    return links


async def get_payment(db: AsyncDatabase, payment_id: str) -> Payment | None:
    if not ObjectId.is_valid(payment_id):
        return None
    doc = await db.payments.find_one({"_id": ObjectId(payment_id)})
    if not doc:
        return None
    bill = await db.bills.find_one({"_id": ObjectId(doc["bill_id"])})
    doc["bill_name"] = bill["name"] if bill else "Unknown"
    account = await get_account(db, doc["account_id"]) if doc.get("account_id") else None
    doc["account_name"] = account.name if account else None
    return Payment(**doc)


async def create_payment(db: AsyncDatabase, data: PaymentCreate) -> Payment | None:
    """Raises AccountError when the account can't be used for this payment."""
    if not ObjectId.is_valid(data.bill_id):
        return None
    bill_doc = await db.bills.find_one({"_id": ObjectId(data.bill_id)})
    if not bill_doc:
        return None
    account_id = await require_usable(db, data.account_id, data.payment_method, data.bill_id)
    now = datetime.now(UTC)
    doc = data.model_dump()
    doc["account_id"] = account_id
    doc["created_at"] = now
    result = await db.payments.insert_one(doc)

    if bill_doc.get("recurring") and bill_doc.get("frequency"):
        due = bill_doc["due_date"]
        delta = BillFrequency(bill_doc["frequency"]).as_delta()
        # A payment made by the previous due date belongs to an earlier period,
        # so it is only recorded: the current period is still unpaid.
        if data.paid_date.date() > (due - delta).date():
            await db.bills.update_one(
                {"_id": ObjectId(data.bill_id)},
                {"$set": {"status": "upcoming", "due_date": due + delta, "updated_at": now}},
            )
    else:
        await db.bills.update_one(
            {"_id": ObjectId(data.bill_id)},
            {"$set": {"status": "paid", "updated_at": now}},
        )

    return await get_payment(db, str(result.inserted_id))


async def delete_payment(db: AsyncDatabase, payment_id: str) -> bool:
    if not ObjectId.is_valid(payment_id):
        return False
    result = await db.payments.delete_one({"_id": ObjectId(payment_id)})
    return result.deleted_count > 0


@dataclass(frozen=True)
class BulkPlan:
    """What setting one account on many payments would do."""

    account: Account | None
    change: list[Payment]
    skipped: Counter[str]
    fingerprint: str


async def plan_bulk_account(
    db: AsyncDatabase, payments: list[Payment], to: str, replace: bool = False
) -> BulkPlan:
    """Work out which payments would be set to account `to`, and why others are skipped.

    `to` can be NO_ACCOUNT, which clears them. Raises AccountError if there is no
    such account. The fingerprint identifies exactly these changes.
    """
    account = None if to == NO_ACCOUNT else await get_account(db, to)
    if account is None and to != NO_ACCOUNT:
        raise AccountError("not_found")
    target = account.id if account else None
    change: list[Payment] = []
    skipped: Counter[str] = Counter()
    for p in payments:
        if p.account_id == target:
            skipped["same"] += 1
        elif p.account_id and account and not replace:
            skipped["has_account"] += 1
        elif code := check_use(account, p.payment_method, p.bill_id):
            skipped["own_bill" if code == "own_bill" else "method"] += 1
        else:
            change.append(p)
    parts = [to, *sorted(f"{p.id}:{p.account_id}" for p in change)]
    return BulkPlan(account, change, skipped, hashlib.sha256("|".join(parts).encode()).hexdigest())


async def apply_bulk_account(db: AsyncDatabase, plan: BulkPlan) -> None:
    await db.payments.update_many(
        {"_id": {"$in": [ObjectId(p.id) for p in plan.change]}},
        {"$set": {"account_id": plan.account.id if plan.account else None}},
    )
