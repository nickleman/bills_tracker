import enum
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.models.bill import (
    Bill,
    BillCreate,
    BillFrequency,
    BillSortKey,
    BillStatus,
    BillUpdate,
    SortDir,
)
from app.models.category import OTHER_KEY, CategoryNames
from app.services.account_service import require_usable

# Matches bills where archived_at is null or missing (legacy documents)
ACTIVE: dict = {"archived_at": None}


class DeleteResult(enum.StrEnum):
    deleted = "deleted"
    not_found = "not_found"
    has_payments = "has_payments"


async def _is_recurring_paid_this_cycle(db: AsyncDatabase, bill: Bill) -> bool:
    """Return True if a recurring bill has a payment within 7 days before its previous due date."""
    if not bill.frequency:
        return False
    delta = BillFrequency(bill.frequency).as_delta()
    prev_due = bill.due_date - delta
    threshold = prev_due - timedelta(days=7)
    return bool(
        await db.payments.find_one(
            {
                "bill_id": bill.id,
                "paid_date": {"$gte": threshold, "$lte": bill.due_date},
            }
        )
    )


async def get_all_bills(
    db: AsyncDatabase, status: str | None = None, archived: bool = False
) -> list[Bill]:
    if archived:
        cursor = db.bills.find({"archived_at": {"$ne": None}})
        return sorted([Bill(**doc) async for doc in cursor], key=lambda b: b.name.casefold())

    if status == "paid":
        # Bills explicitly marked paid (non-recurring and any edge-case recurring)
        bills: list[Bill] = []
        async for doc in db.bills.find({**ACTIVE, "status": "paid"}).sort("due_date", 1):
            bills.append(Bill(**doc))
        # Recurring bills whose current cycle has been paid (status stays "upcoming")
        recurring_query = {**ACTIVE, "recurring": True, "status": {"$ne": "paid"}}
        async for doc in db.bills.find(recurring_query).sort("due_date", 1):
            bill = Bill(**doc)
            if await _is_recurring_paid_this_cycle(db, bill):
                bills.append(bill)
        return sorted(bills, key=lambda b: b.due_date)

    query: dict = {**ACTIVE}
    if status:
        query["status"] = status
    bills = []
    async for doc in db.bills.find(query).sort("due_date", 1):
        bills.append(Bill(**doc))
    return bills


_STATUS_RANK = {BillStatus.overdue: 0, BillStatus.upcoming: 1, BillStatus.paid: 2}


def sort_and_filter(
    bills: list[Bill],
    q: str | None = None,
    sort: BillSortKey = BillSortKey.due,
    dir: SortDir = SortDir.asc,
    paid_view: bool = False,
    names: CategoryNames | None = None,
) -> list[Bill]:
    """Filter by name substring, then sort. Ties always break by name asc, due date asc."""
    needle = (q or "").strip().casefold()
    if needle:
        bills = [b for b in bills if needle in b.name.casefold()]

    def primary(b: Bill) -> Any:
        match sort:
            case BillSortKey.name:
                return b.name.casefold()
            case BillSortKey.category:
                if names is None:
                    return (b.category == OTHER_KEY, b.category.casefold())
                # Unknown keys display as Other, so they sort with it, last.
                return (
                    b.category == OTHER_KEY or b.category not in names,
                    names[b.category].casefold(),
                )
            case BillSortKey.due:
                return b.due_date
            case BillSortKey.amount:
                return b.amount
            case BillSortKey.status:
                return _STATUS_RANK[BillStatus.paid if paid_view else BillStatus(b.status)]
            case _:
                return b.due_date

    # Two stable passes: tie-break first, then primary (reverse keeps ties in tie-break order).
    ordered = sorted(bills, key=lambda b: (b.name.casefold(), b.due_date))
    return sorted(ordered, key=primary, reverse=dir == SortDir.desc)


async def any_bills_exist(db: AsyncDatabase) -> bool:
    return await db.bills.count_documents(ACTIVE, limit=1) > 0


async def get_bill(db: AsyncDatabase, bill_id: str) -> Bill | None:
    if not ObjectId.is_valid(bill_id):
        return None
    doc = await db.bills.find_one({"_id": ObjectId(bill_id)})
    return Bill(**doc) if doc else None


async def create_bill(db: AsyncDatabase, data: BillCreate) -> Bill:
    """Raises AccountError when the bill can't be paid from its account."""
    method = data.autopay_method if data.autopay else None
    account_id = await require_usable(db, data.account_id, method, None)
    now = datetime.now(UTC)
    doc = data.model_dump()
    doc["account_id"] = account_id
    doc["created_at"] = now
    doc["updated_at"] = now
    result = await db.bills.insert_one(doc)
    doc["_id"] = result.inserted_id
    return Bill(**doc)


async def update_bill(db: AsyncDatabase, bill_id: str, data: BillUpdate) -> Bill | None:
    """Raises AccountError when the bill, as changed, can't be paid from its account."""
    current = await get_bill(db, bill_id)
    if current is None:
        return None
    updates = {k: v for k, v in data.model_dump().items() if v is not None}
    if "account_id" in data.model_fields_set:
        updates["account_id"] = data.account_id
    if data.autopay is False or (
        "autopay_method" in data.model_fields_set and data.autopay_method is None
    ):
        updates["autopay_method"] = None
    if not updates:
        return current
    changed = current.model_copy(update=updates)
    method = changed.autopay_method if changed.autopay else None
    account_id = await require_usable(db, changed.account_id, method, current.id)
    if "account_id" in updates:
        updates["account_id"] = account_id
    updates["updated_at"] = datetime.now(UTC)
    await db.bills.update_one({"_id": ObjectId(bill_id)}, {"$set": updates})
    return await get_bill(db, bill_id)


async def archive_bill(db: AsyncDatabase, bill_id: str) -> Bill | None:
    if not ObjectId.is_valid(bill_id):
        return None
    now = datetime.now(UTC)
    # Only touch unarchived bills so re-archiving keeps the original timestamp
    await db.bills.update_one(
        {"_id": ObjectId(bill_id), **ACTIVE},
        {"$set": {"archived_at": now, "updated_at": now}},
    )
    return await get_bill(db, bill_id)


async def unarchive_bill(db: AsyncDatabase, bill_id: str) -> Bill | None:
    if not ObjectId.is_valid(bill_id):
        return None
    await db.bills.update_one(
        {"_id": ObjectId(bill_id)},
        {"$set": {"archived_at": None, "updated_at": datetime.now(UTC)}},
    )
    return await get_bill(db, bill_id)


async def bill_has_payments(db: AsyncDatabase, bill_id: str) -> bool:
    return await db.payments.count_documents({"bill_id": bill_id}, limit=1) > 0


async def delete_bill(db: AsyncDatabase, bill_id: str) -> DeleteResult:
    if not ObjectId.is_valid(bill_id):
        return DeleteResult.not_found
    bill_id = str(ObjectId(bill_id))  # lower case, as payments and accounts store it
    if not await db.bills.count_documents({"_id": ObjectId(bill_id)}, limit=1):
        return DeleteResult.not_found
    if await bill_has_payments(db, bill_id):
        return DeleteResult.has_payments
    result = await db.bills.delete_one({"_id": ObjectId(bill_id)})
    await db.accounts.update_many({"card_bill_id": bill_id}, {"$set": {"card_bill_id": None}})
    return DeleteResult.deleted if result.deleted_count else DeleteResult.not_found


async def get_dashboard_stats(db: AsyncDatabase, days_out: int = 7) -> dict:
    now = datetime.now(UTC)
    dashboard_window_date = now + timedelta(days=days_out)

    total = await db.bills.count_documents(ACTIVE)
    overdue = await db.bills.count_documents({**ACTIVE, "status": "overdue"})
    upcoming = await db.bills.count_documents({**ACTIVE, "status": "upcoming"})

    status_paid = await db.bills.count_documents({**ACTIVE, "status": "paid"})
    recurring_paid = 0
    async for bill_doc in db.bills.find({**ACTIVE, "recurring": True, "status": {"$ne": "paid"}}):
        if await _is_recurring_paid_this_cycle(db, Bill(**bill_doc)):
            recurring_paid += 1
    paid = status_paid + recurring_paid

    due_soon: list[Bill] = []
    async for doc in db.bills.find(
        {**ACTIVE, "status": "upcoming", "due_date": {"$lte": dashboard_window_date}}
    ).sort("due_date", 1):
        due_soon.append(Bill(**doc))

    last_paid: dict[str, dict] = {}
    if due_soon:
        pipeline = [
            {"$match": {"bill_id": {"$in": [bill.id for bill in due_soon]}}},
            {"$sort": {"paid_date": -1}},
            {
                "$group": {
                    "_id": "$bill_id",
                    "amount": {"$first": "$amount_paid"},
                    "date": {"$first": "$paid_date"},
                }
            },
        ]
        async for doc in await db.payments.aggregate(pipeline):
            last_paid[doc["_id"]] = {"amount": doc["amount"], "date": doc["date"]}

    return {
        "total": total,
        "paid": paid,
        "overdue": overdue,
        "upcoming": upcoming,
        "due_soon": due_soon,
        "last_paid": last_paid,
    }
