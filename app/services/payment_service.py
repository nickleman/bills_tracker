from datetime import datetime, timezone
from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase
from app.models.bill import BillFrequency
from app.models.payment import Payment, PaymentCreate


async def get_all_payments(db: AsyncDatabase, bill_id: str | None = None) -> list[Payment]:
    query: dict = {}
    if bill_id and ObjectId.is_valid(bill_id):
        query["bill_id"] = bill_id
    payments = []
    async for doc in db.payments.find(query).sort("paid_date", -1):
        bill = await db.bills.find_one({"_id": ObjectId(doc["bill_id"])})
        doc["bill_name"] = bill["name"] if bill else "Unknown"
        payments.append(Payment(**doc))
    return payments


async def get_payment(db: AsyncDatabase, payment_id: str) -> Payment | None:
    if not ObjectId.is_valid(payment_id):
        return None
    doc = await db.payments.find_one({"_id": ObjectId(payment_id)})
    if not doc:
        return None
    bill = await db.bills.find_one({"_id": ObjectId(doc["bill_id"])})
    doc["bill_name"] = bill["name"] if bill else "Unknown"
    return Payment(**doc)


async def create_payment(db: AsyncDatabase, data: PaymentCreate) -> Payment | None:
    if not ObjectId.is_valid(data.bill_id):
        return None
    bill_doc = await db.bills.find_one({"_id": ObjectId(data.bill_id)})
    if not bill_doc:
        return None
    now = datetime.now(timezone.utc)
    doc = data.model_dump()
    doc["created_at"] = now
    result = await db.payments.insert_one(doc)

    if bill_doc.get("recurring") and bill_doc.get("frequency"):
        delta = BillFrequency(bill_doc["frequency"]).as_delta()
        next_due = bill_doc["due_date"] + delta
        await db.bills.update_one(
            {"_id": ObjectId(data.bill_id)},
            {"$set": {"status": "upcoming", "due_date": next_due, "updated_at": now}},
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
