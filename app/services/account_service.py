"""Accounts that bills and payments are paid from, and the rules for using them."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal

from bson import ObjectId
from pymongo.asynchronous.database import AsyncDatabase

from app.models.account import Account, AccountCreate, AccountType, AccountUpdate
from app.models.payment import PaymentMethod
from app.services.card_offsets import CREDIT_CARD_KEY

MAX_NAME_LENGTH = 40
CARD_ACCOUNT_METHODS = {PaymentMethod.card, PaymentMethod.paypal_venmo, PaymentMethod.other}

UseError = Literal["own_bill", "needs_card", "card_method"]
ErrorCode = (
    UseError | Literal["invalid", "duplicate", "not_found", "in_use", "bad_bill", "conflict"]
)

MESSAGES: dict[str, str] = {
    "own_bill": "A card can't pay its own bill.",
    "needs_card": "The Credit Card method needs a credit card account, or no account.",
    "card_method": "A credit card account only works with Credit Card, PayPal/Venmo or Other.",
    "invalid": f"Names must be 1–{MAX_NAME_LENGTH} characters.",
    "duplicate": "An account with that name already exists.",
    "not_found": "That account no longer exists.",
    "in_use": "That account is used by bills or payments; archive it instead.",
    "bad_bill": "A card's bill must be a bill in the Credit Card category.",
}


class AccountError(Exception):
    def __init__(self, code: ErrorCode, count: int | None = None) -> None:
        super().__init__(code)
        self.code: ErrorCode = code
        self.count = count

    @property
    def message(self) -> str:
        if self.code == "conflict":
            return (
                f"That doesn't fit {self.count} of this account's bills and payments: "
                "their payment method doesn't match, or the card would pay its own bill."
            )
        return MESSAGES[self.code]


@dataclass
class Usage:
    active_bills: int = 0
    in_use: bool = False
    last_paid: date | None = None


def check_use(
    account: Account | None, method: PaymentMethod | None, bill_id: str | None
) -> UseError | None:
    """Why this account can't pay the bill by this method; None when it can."""
    if account is None:
        return None
    if account.type != AccountType.credit_card:
        return "needs_card" if method == PaymentMethod.card else None
    if bill_id is not None and bill_id == account.card_bill_id:
        return "own_bill"
    return None if method is None or method in CARD_ACCOUNT_METHODS else "card_method"


async def require_usable(
    db: AsyncDatabase, account_id: str | None, method: PaymentMethod | None, bill_id: str | None
) -> str | None:
    """The account's id as stored, or AccountError if it's unknown or doesn't fit.
    No account always fits."""
    if account_id is None:
        return None
    account = await get_account(db, account_id)
    if account is None:
        raise AccountError("not_found")
    if code := check_use(account, method, bill_id):
        raise AccountError(code)
    return account.id


async def list_accounts(db: AsyncDatabase, archived: bool | None = None) -> list[Account]:
    """Accounts by name: active, archived, or (by default) both."""
    accounts = [Account(**doc) async for doc in db.accounts.find({})]
    if archived is not None:
        accounts = [a for a in accounts if (a.archived_at is not None) == archived]
    return sorted(accounts, key=lambda a: a.name.casefold())


async def choices(db: AsyncDatabase, selected: str | None = None) -> list[Account]:
    """Accounts to offer in a form: the active ones, plus the one already chosen."""
    return [a for a in await list_accounts(db) if a.archived_at is None or a.id == selected]


async def get_account(db: AsyncDatabase, account_id: str) -> Account | None:
    if not ObjectId.is_valid(account_id):
        return None
    doc = await db.accounts.find_one({"_id": ObjectId(account_id)})
    return Account(**doc) if doc else None


async def _require(db: AsyncDatabase, account_id: str) -> Account:
    account = await get_account(db, account_id)
    if account is None:
        raise AccountError("not_found")
    return account


async def _clean_name(db: AsyncDatabase, name: str | None, exclude_id: str | None = None) -> str:
    cleaned = (name or "").strip()
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise AccountError("invalid")
    for other in await list_accounts(db):
        if other.id != exclude_id and other.name.casefold() == cleaned.casefold():
            raise AccountError("duplicate")
    return cleaned


async def _require_card_bill(db: AsyncDatabase, bill_id: str) -> None:
    valid = ObjectId.is_valid(bill_id)
    bill = await db.bills.find_one({"_id": ObjectId(bill_id)}) if valid else None
    if bill is None or bill.get("category") != CREDIT_CARD_KEY:
        raise AccountError("bad_bill")


async def create_account(db: AsyncDatabase, data: AccountCreate) -> Account:
    doc = data.model_dump()
    doc["name"] = await _clean_name(db, data.name)
    doc["notes"] = (data.notes or "").strip() or None
    if data.type != AccountType.credit_card:
        doc["card_bill_id"] = None
    elif data.card_bill_id is not None:
        await _require_card_bill(db, data.card_bill_id)
    doc |= {"created_at": datetime.now(UTC), "archived_at": None}
    result = await db.accounts.insert_one(doc)
    return await _require(db, str(result.inserted_id))


async def _count_conflicts(db: AsyncDatabase, account: Account) -> int:
    """Bills and payments already using the account that it wouldn't fit."""
    count = 0
    async for bill in db.bills.find({"account_id": account.id}):
        method = bill.get("autopay_method") if bill.get("autopay") else None
        count += bool(
            check_use(account, PaymentMethod(method) if method else None, str(bill["_id"]))
        )
    async for p in db.payments.find({"account_id": account.id}):
        count += bool(check_use(account, PaymentMethod(p["payment_method"]), str(p["bill_id"])))
    return count


async def update_account(db: AsyncDatabase, account_id: str, data: AccountUpdate) -> Account:
    current = await _require(db, account_id)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes:
        changes["name"] = await _clean_name(db, data.name, exclude_id=current.id)
    if "notes" in changes:
        changes["notes"] = (data.notes or "").strip() or None
    if changes.get("type") is None:
        changes.pop("type", None)
    changed = current.model_copy(update=changes)
    if changed.type != AccountType.credit_card:
        changes["card_bill_id"] = changed.card_bill_id = None
    elif changed.card_bill_id is not None and changed.card_bill_id != current.card_bill_id:
        await _require_card_bill(db, changed.card_bill_id)
    if (changed.type, changed.card_bill_id) != (current.type, current.card_bill_id):
        if count := await _count_conflicts(db, changed):
            raise AccountError("conflict", count)
    if changes:
        await db.accounts.update_one({"_id": ObjectId(account_id)}, {"$set": changes})
    return await _require(db, account_id)


async def set_archived(db: AsyncDatabase, account_id: str, archived: bool) -> Account:
    account = await _require(db, account_id)
    if (account.archived_at is not None) != archived:
        value = datetime.now(UTC) if archived else None
        await db.accounts.update_one(
            {"_id": ObjectId(account_id)}, {"$set": {"archived_at": value}}
        )
    return await _require(db, account_id)


async def delete_account(db: AsyncDatabase, account_id: str) -> None:
    account = await _require(db, account_id)
    for collection in (db.bills, db.payments):
        if await collection.count_documents({"account_id": account.id}, limit=1):
            raise AccountError("in_use")
    await db.accounts.delete_one({"_id": ObjectId(account_id)})


async def usage(db: AsyncDatabase) -> dict[str, Usage]:
    """How each account is used; accounts nothing points to are left out."""
    out: dict[str, Usage] = {}
    async for bill in db.bills.find({"account_id": {"$ne": None}}):
        u = out.setdefault(bill["account_id"], Usage(in_use=True))
        u.active_bills += bill.get("archived_at") is None
    async for p in db.payments.find({"account_id": {"$ne": None}}):
        u = out.setdefault(p["account_id"], Usage(in_use=True))
        u.last_paid = max(u.last_paid or date.min, p["paid_date"].date())
    return out
