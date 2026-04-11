from datetime import datetime, timedelta, timezone
from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase
from app.models.bill import Bill, BillCreate, BillUpdate


async def get_all_bills(db: AsyncDatabase, status: str | None = None) -> list[Bill]:
    query: dict = {}
    if status:
        query["status"] = status
    bills = []
    async for doc in db.bills.find(query).sort("due_date", 1):
        bills.append(Bill(**doc))
    return bills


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
    paid = await db.bills.count_documents({"status": "paid"})
    overdue = await db.bills.count_documents({"status": "overdue"})
    upcoming = await db.bills.count_documents({"status": "upcoming"})

    due_soon: list[Bill] = []
    async for doc in db.bills.find(
        {"status": "upcoming", "due_date": {"$lte": dashboard_window_date}}
    ).sort("due_date", 1):
        due_soon.append(Bill(**doc))

    return {
        "total": total,
        "paid": paid,
        "overdue": overdue,
        "upcoming": upcoming,
        "due_soon": due_soon,
    }
