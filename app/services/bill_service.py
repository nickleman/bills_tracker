from datetime import datetime, timedelta, timezone
from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase
from app.models.bill import Bill, BillCreate, BillFrequency, BillUpdate


async def _is_recurring_paid_this_cycle(db: AsyncDatabase, bill: Bill) -> bool:
    """Return True if a recurring bill has a payment within 7 days before its previous due date."""
    if not bill.frequency:
        return False
    delta = BillFrequency(bill.frequency).as_delta()
    prev_due = bill.due_date - delta
    threshold = prev_due - timedelta(days=7)
    return bool(await db.payments.find_one({
        "bill_id": bill.id,
        "paid_date": {"$gte": threshold, "$lte": bill.due_date},
    }))


async def get_all_bills(db: AsyncDatabase, status: str | None = None) -> list[Bill]:
    if status == "paid":
        # Bills explicitly marked paid (non-recurring and any edge-case recurring)
        bills: list[Bill] = []
        async for doc in db.bills.find({"status": "paid"}).sort("due_date", 1):
            bills.append(Bill(**doc))
        # Recurring bills whose current cycle has been paid (status stays "upcoming")
        async for doc in db.bills.find({"recurring": True, "status": {"$ne": "paid"}}).sort("due_date", 1):
            bill = Bill(**doc)
            if await _is_recurring_paid_this_cycle(db, bill):
                bills.append(bill)
        return sorted(bills, key=lambda b: b.due_date)

    query: dict = {}
    if status:
        query["status"] = status
    bills = []
    async for doc in db.bills.find(query).sort("due_date", 1):
        bills.append(Bill(**doc))
    return bills


async def any_bills_exist(db: AsyncDatabase) -> bool:
    return await db.bills.count_documents({}, limit=1) > 0


async def get_bill(db: AsyncDatabase, bill_id: str) -> Bill | None:
    if not ObjectId.is_valid(bill_id):
        return None
    doc = await db.bills.find_one({"_id": ObjectId(bill_id)})
    return Bill(**doc) if doc else None


async def create_bill(db: AsyncDatabase, data: BillCreate) -> Bill:
    now = datetime.now(timezone.utc)
    doc = data.model_dump()
    doc["created_at"] = now
    doc["updated_at"] = now
    result = await db.bills.insert_one(doc)
    created = await db.bills.find_one({"_id": result.inserted_id})
    return Bill(**created)


async def update_bill(db: AsyncDatabase, bill_id: str, data: BillUpdate) -> Bill | None:
    if not ObjectId.is_valid(bill_id):
        return None
    updates = {k: v for k, v in data.model_dump().items() if v is not None}
    if data.autopay is False:
        updates["autopay_method"] = None
    if not updates:
        return await get_bill(db, bill_id)
    updates["updated_at"] = datetime.now(timezone.utc)
    await db.bills.update_one({"_id": ObjectId(bill_id)}, {"$set": updates})
    return await get_bill(db, bill_id)


async def delete_bill(db: AsyncDatabase, bill_id: str) -> bool:
    if not ObjectId.is_valid(bill_id):
        return False
    result = await db.bills.delete_one({"_id": ObjectId(bill_id)})
    return result.deleted_count > 0


async def get_dashboard_stats(db: AsyncDatabase, days_out: int = 7) -> dict:
    now = datetime.now(timezone.utc)
    dashboard_window_date = now + timedelta(days=days_out)

    total = await db.bills.count_documents({})
    overdue = await db.bills.count_documents({"status": "overdue"})
    upcoming = await db.bills.count_documents({"status": "upcoming"})

    status_paid = await db.bills.count_documents({"status": "paid"})
    recurring_paid = 0
    async for bill_doc in db.bills.find({"recurring": True, "status": {"$ne": "paid"}}):
        if await _is_recurring_paid_this_cycle(db, Bill(**bill_doc)):
            recurring_paid += 1
    paid = status_paid + recurring_paid

    due_soon: list[Bill] = []
    async for doc in db.bills.find(
        {"status": "upcoming", "due_date": {"$lte": dashboard_window_date}}
    ).sort("due_date", 1):
        due_soon.append(Bill(**doc))

    last_paid: dict[str, dict] = {}
    if due_soon:
        pipeline = [
            {"$match": {"bill_id": {"$in": [bill.id for bill in due_soon]}}},
            {"$sort": {"paid_date": -1}},
            {"$group": {
                "_id": "$bill_id",
                "amount": {"$first": "$amount_paid"},
                "date": {"$first": "$paid_date"},
            }},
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
