import re
from datetime import UTC, datetime
from typing import Literal

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.models.category import OTHER_KEY, PALETTE, Category, CategoryNames

ErrorCode = Literal["invalid", "duplicate", "not_found", "in_use", "protected", "same"]

MAX_NAME_LENGTH = 40
SEEDED_MARKER = "categories_seeded"

# (key, name, colour) in seeding order; Education and Taxes are auto-coloured.
_SEED: list[tuple[str, str, str]] = [
    ("utilities", "Utilities", "#f47230"),
    ("rent", "Rent", "#257de0"),
    ("insurance", "Insurance", "#00b894"),
    ("subscription", "Subscription", "#ee7fac"),
    ("loan", "Loan", "#f2a600"),
    (OTHER_KEY, "Other", "#008a17"),
    ("medical", "Medical", "#6a4ce2"),
    ("credit_card", "Credit Card", "#ec4647"),
]
_SEED_AUTO: list[tuple[str, str]] = [("education", "Education"), ("taxes", "Taxes")]


class CategoryError(Exception):
    def __init__(self, code: ErrorCode, count: int | None = None) -> None:
        super().__init__(code)
        self.code: ErrorCode = code
        self.count = count


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug or "category"


def clean_name(name: str) -> str:
    cleaned = name.strip()
    if not cleaned or len(cleaned) > MAX_NAME_LENGTH:
        raise CategoryError("invalid")
    return cleaned


def next_color(used: list[str]) -> str:
    for color in PALETTE:
        if color not in used:
            return color
    # All slots taken: least-used, ties to the lowest slot (min is stable).
    return min(PALETTE, key=used.count)


def _sort_key(cat: Category) -> tuple[bool, str]:
    return (cat.key == OTHER_KEY, cat.name.casefold())


def _doc(key: str, name: str, color: str) -> dict:
    return {"key": key, "name": name, "color": color, "created_at": datetime.now(UTC)}


async def _insert_if_absent(db: AsyncDatabase, key: str, name: str, color: str) -> None:
    """Insert a category if its key is absent; safe to race and to repeat.

    The unique index on ``key`` makes a plain insert do the job of an upsert
    with ``$setOnInsert``, which TinyMongo does not support.
    """
    try:
        await db.categories.insert_one(_doc(key, name, color))
    except DuplicateKeyError:
        pass  # already present, perhaps inserted by another worker


async def ensure_categories(db: AsyncDatabase) -> None:
    """Seed defaults and orphan bill categories once, idempotently.

    Seeding runs until the `meta` marker exists, and the marker is written only
    after every seed write succeeded, so a crash mid-seed is completed on the
    next start. `other` is restored on every start.
    """
    other = next(s for s in _SEED if s[0] == OTHER_KEY)
    if await db.meta.find_one({"_id": SEEDED_MARKER}):
        await _insert_if_absent(db, *other)
        return
    used: list[str] = []
    for key, name, color in _SEED:
        await _insert_if_absent(db, key, name, color)
        used.append(color)
    for key, name in _SEED_AUTO:
        color = next_color(used)
        await _insert_if_absent(db, key, name, color)
        used.append(color)
    seeded = {key for key, _, _ in _SEED} | {key for key, _ in _SEED_AUTO}
    for value in sorted(await db.bills.distinct("category")):
        if not isinstance(value, str) or not value or value in seeded:
            continue
        color = next_color([c.color for c in await list_categories(db)])
        await _insert_if_absent(db, value, value.replace("_", " ").title(), color)
    await db.meta.update_one(
        {"_id": SEEDED_MARKER}, {"$set": {"at": datetime.now(UTC)}}, upsert=True
    )


async def list_categories(db: AsyncDatabase) -> list[Category]:
    cats = [Category.model_validate(d) async for d in db.categories.find({})]
    return sorted(cats, key=_sort_key)


async def get_category(db: AsyncDatabase, key: str) -> Category | None:
    doc = await db.categories.find_one({"key": key})
    return Category.model_validate(doc) if doc else None


async def category_names(db: AsyncDatabase) -> CategoryNames:
    return CategoryNames({c.key: c.name for c in await list_categories(db)})


async def colors(db: AsyncDatabase) -> dict[str, str]:
    return {c.key: c.color for c in await list_categories(db)}


async def bill_counts(db: AsyncDatabase) -> dict[str, int]:
    """Bills per category key, active and archived alike."""
    rows = db.bills.aggregate([{"$group": {"_id": "$category", "n": {"$sum": 1}}}])
    return {r["_id"]: r["n"] async for r in await rows}


async def find_by_name(db: AsyncDatabase, name: str) -> Category | None:
    wanted = name.strip().casefold()
    for cat in await list_categories(db):
        if cat.name.casefold() == wanted:
            return cat
    return None


async def _name_taken(db: AsyncDatabase, name: str, exclude_key: str | None = None) -> bool:
    found = await find_by_name(db, name)
    return found is not None and found.key != exclude_key


async def create_category(db: AsyncDatabase, name: str, color: str | None = None) -> Category:
    name = clean_name(name)
    if color is not None and color not in PALETTE:
        raise CategoryError("invalid")
    if await _name_taken(db, name):
        raise CategoryError("duplicate")
    if color is None:
        color = next_color([c.color for c in await list_categories(db)])
    base = slugify(name)
    n = 1
    while True:
        key = base if n == 1 else f"{base}_{n}"
        doc = _doc(key, name, color)
        try:
            await db.categories.insert_one(doc)
        except DuplicateKeyError:
            n += 1
            continue
        return Category.model_validate(doc)


async def resolve_or_create(db: AsyncDatabase, typed: str) -> str:
    typed = typed.strip()
    if not typed:
        return OTHER_KEY
    existing = await find_by_name(db, typed)
    if existing:
        return existing.key
    return (await create_category(db, typed)).key


async def update_category(
    db: AsyncDatabase, key: str, name: str | None = None, color: str | None = None
) -> Category:
    current = await get_category(db, key)
    if current is None:
        raise CategoryError("not_found")
    changes: dict[str, str] = {}
    if name is not None:
        name = clean_name(name)
        if await _name_taken(db, name, exclude_key=key):
            raise CategoryError("duplicate")
        changes["name"] = name
    if color is not None:
        if color not in PALETTE:
            raise CategoryError("invalid")
        changes["color"] = color
    if not changes:
        return current
    await db.categories.update_one({"key": key}, {"$set": changes})
    return current.model_copy(update=changes)


async def merge_category(db: AsyncDatabase, source: str, into: str) -> int:
    if source == into:
        raise CategoryError("same")
    if source == OTHER_KEY:
        raise CategoryError("protected")
    if await get_category(db, source) is None or await get_category(db, into) is None:
        raise CategoryError("not_found")
    # Bills first, source last: a failed merge can simply be re-run.
    result = await db.bills.update_many({"category": source}, {"$set": {"category": into}})
    await db.categories.delete_one({"key": source})
    return result.modified_count


async def delete_category(db: AsyncDatabase, key: str) -> None:
    if key == OTHER_KEY:
        raise CategoryError("protected")
    if await get_category(db, key) is None:
        raise CategoryError("not_found")
    used = await db.bills.count_documents({"category": key})
    if used:
        raise CategoryError("in_use", count=used)
    await db.categories.delete_one({"key": key})
